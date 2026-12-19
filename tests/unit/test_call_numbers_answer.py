"""Numbers of a model's calls, the answer side (0.19.0's Task 11; design section 6): a JSON number of a tool call that
holds the fake of a value the conversation was shown comes back as the value where design section 6's eight conditions
all hold, else stays as the model wrote it and is reported, as in 0.18.0. ``NUMBERS_PUT_BACK`` holds it all back until
Task 12's last commit; the tests that put numbers back set it by the ``put_back`` fixture.

The table, row by row: `2145.1` and `2145.10` give `4500.0` and `4500.00`; `2145` stays (`number`); `2.1451e3` and
`-2145.1` stay (`ambiguous`); a value under 4 digits stays, reported; a phone's digits with and without its country code
come back; `698765432` (a landline that lost its leading 0) stays; a card of 16 digits comes back, one of 19 stays. In a
JSON document the token is read as the model wrote it; an object (Anthropic's whole answer, Gemini's arguments) holds
Python's numbers, read as Python writes them (its float's repr: `2145.10` and `2.1451e3` are `2145.1` there)."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

import httpx
import pytest
from hypothesis import HealthCheck, assume, event, given, settings
from hypothesis import strategies as st

from latet.engine import json_numbers
from latet.engine.json_numbers import comes_back, puts_back
from latet.engine.loose import loose_key, national_key
from latet.engine.types import EntityClass
from latet.engine.vault import Entity, Vault
from latet.gateway import mediate
from latet.gateway.app import GatewayConfig, create_app
from latet.gateway.mediate import MarkStopped, Mediator, Prepared, WSResponseRewriter
from latet.gateway.recorder import Recorder, reconstruct
from latet.protocols.rewrite import GUARD_ON_LOOP, LeftoverHeld, NumbersBack, held_words, marking
from latet.protocols.sse import serialize
from latet.storage.exchanges import ExchangeStore

from ..conftest import ROOT_KEY
from .test_conversation_loose import GEMINI, OPENAI, PROTOCOLS, _events, _sse, _stream, _whole
from .test_given_back import _body, _mediator, _prepare
from .test_unmask_checked import _learn

AMOUNT, AMOUNT_FAKE = "4500.00", "2145.1"
# The values a tool's result shows the conversation, each with its type and the fake the vault keeps for it.
SHOWN: dict[str, tuple[str, str, str]] = {
    "amount": ("DATA", AMOUNT, AMOUNT_FAKE),
    "small": ("DATA", "850.0", "214.5"),  # a value under 4 digits
    "qty": ("DATA", "120", "944"),
    "phone": ("PHONE", "+39 338 914 0233", "+39 313 697 6854"),
    "land": ("PHONE", "06 4455 6677", "06 9876 5432"),
    "card": ("CREDIT_CARD", "4539 1488 0343 6467", "4916 3385 0601 2748"),
    "long": ("CREDIT_CARD", "6011 0009 9013 9424 124", "6011 5555 4444 3333 114"),  # 19 digits: past 2^53
}
# Design section 6's table: what the model wrote, what the agent gets in a JSON document, and the reason reported where
# it stays (None: it comes back).
ROWS: dict[str, tuple[str, str, str | None]] = {
    "a": ("2145.1", "4500.0", None),
    "b": ("2145.10", "4500.00", None),
    "c": ("2145", "2145", "number"),  # cut
    "d": ("2.1451e3", "2.1451e3", "ambiguous"),  # an exponent
    "e": ("-2145.1", "-2145.1", "ambiguous"),  # a sign
    "f": ("214.5", "214.5", "ambiguous"),  # for 850.0: a value under 4 digits
    "g": ("944", "944", "ambiguous"),  # for 120
    "h": ("393136976854", "393389140233", None),  # a phone's digits
    "i": ("3136976854", "3389140233", None),  # without its country code
    "j": ("698765432", "698765432", "ambiguous"),  # its leading 0 lost
    "k": ("4916338506012748", "4539148803436467", None),  # a card of 16 digits
    "l": ("6011555544443333114", "6011555544443333114", "ambiguous"),  # of 19: past 2^53
}
# An object holds Python's numbers: `2145.10` and `2.1451e3` are the float 2145.1 there, which comes back.
OBJECT_BACK = {"b": 4500.0, "d": 4500.0}
OBJECTS = {"anthropic": False, "gemini": True}  # the protocols whose calls an answer gives as objects: whole, or both


@pytest.fixture
def put_back(monkeypatch):
    """``NUMBERS_PUT_BACK`` on, as Task 12's last commit set it."""
    monkeypatch.setattr(json_numbers, "NUMBERS_PUT_BACK", True)


@pytest.fixture
def switch_off(monkeypatch):
    """``NUMBERS_PUT_BACK`` off, as 0.18.0 and every commit before Task 12's last had it: what the switch holds back."""
    monkeypatch.setattr(json_numbers, "NUMBERS_PUT_BACK", False)


def _objects(protocol: str, stream: bool) -> bool:
    """Whether ``protocol``'s answer gives a call's arguments as an object (else as a JSON text)."""
    return protocol in OBJECTS and (OBJECTS[protocol] or not stream)


def _args(rows: dict[str, tuple[str, str, str | None]]) -> str:
    return "{" + ",".join(f'"{key}":{row[0]}' for key, row in rows.items()) + "}"


def _shown(
    protocol: str, stream: bool, shown: dict[str, tuple[str, str, str]] = SHOWN, mediator: Mediator | None = None
) -> tuple[Mediator, Prepared, dict[str, Entity]]:
    """A conversation of ``protocol`` whose tool's result showed ``shown`` (strict data mode masks them): the mediator,
    the request prepared, and the entities by name."""
    mediator = mediator or _mediator()
    learnt = {name: _learn(mediator.engine, etype, EntityClass.STRUCT, value, fake) for name, (etype, value, fake) in shown.items()}  # fmt: skip
    doc = json.dumps({name: value for name, (_, value, _) in shown.items()})
    prepared = _prepare(mediator, protocol, _turns(doc), stream=stream)
    for name, (_, value, _) in shown.items():
        assert value not in prepared.body.decode(), name
    return mediator, prepared, learnt


def _sent_args(protocol: str, sent: Prepared) -> list[Any]:
    """The arguments of each tool call of the request as it leaves: a JSON text, or an object."""
    body = json.loads(sent.body)
    if protocol == "chat":
        return [c["function"]["arguments"] for m in body["messages"] for c in m.get("tool_calls") or []]
    if protocol == "responses":
        return [item["arguments"] for item in body["input"] if item.get("type") == "function_call"]
    if protocol == "anthropic":
        blocks = [b for m in body["messages"] if isinstance(m["content"], list) for b in m["content"]]
        return [b["input"] for b in blocks if b.get("type") == "tool_use"]
    parts = [p for c in body["contents"] for p in c["parts"]]
    return [p["functionCall"]["args"] for p in parts if "functionCall" in p]


def _turns(doc: str) -> list[tuple[str, Any]]:
    return [("user", "Pay the invoice, please."), ("call", ("invoice", "{}")), ("result", doc)]


def _client_args(protocol: str, stream: bool, wire: bytes) -> str:
    """The arguments of the answer's tool call as the client got them: the JSON text, or the object written so."""
    if not stream:
        body = json.loads(wire)
        if protocol == "anthropic":
            return json.dumps(body["content"][1]["input"])
        if protocol == "chat":
            return body["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"]
        if protocol == "responses":
            return body["output"][1]["arguments"]
        return json.dumps(body["candidates"][0]["content"]["parts"][1]["functionCall"]["args"])
    events = _events(wire)
    if protocol == "anthropic":
        return "".join(e["delta"].get("partial_json", "") for e in events if e.get("index") == 1 and "delta" in e)
    if protocol == "chat":
        return "".join(
            call["function"].get("arguments", "")
            for e in events
            for choice in e.get("choices") or []
            for call in (choice.get("delta") or {}).get("tool_calls") or []
        )
    if protocol == "responses":
        deltas = "".join(e["delta"] for e in events if e["type"] == "response.function_call_arguments.delta")
        [done] = [e for e in events if e["type"] == "response.function_call_arguments.done"]
        [completed] = [e for e in events if e["type"] == "response.completed"]
        assert done["arguments"] == deltas and completed["response"]["output"][1]["arguments"] == deltas
        return deltas
    [args] = [
        part["functionCall"]["args"]
        for e in events
        for candidate in e.get("candidates") or []
        for part in candidate["content"]["parts"]
        if "functionCall" in part
    ]
    return json.dumps(args)


def _answer(mediator: Mediator, prepared: Prepared, protocol: str, stream: bool, args: str) -> bytes:
    """The provider's answer calling ``pay`` with ``args``, through the response transform: what the client got."""
    if stream:
        transform = mediator.response_transform(prepared, "text/event-stream", None)
        assert transform is not None
        wire = b"".join(transform.feed(serialize(kind, json.dumps(e))) for kind, e in _stream(protocol, "ok", args))
        return wire + transform.end()
    transform = mediator.response_transform(prepared, "application/json", None)
    assert transform is not None
    return transform.feed(json.dumps(_whole(protocol, "ok", args)).encode()) + transform.end()


_KEY = re.compile(r'"(\w+)":')


def _reported(prepared: Prepared) -> dict[str, str]:
    """The reasons the answer's tool call was reported for, by the key of the argument each place is in."""
    found: dict[str, str] = {}
    for block in prepared.checked:
        if not block.tool:
            continue
        keys = [(m.end(), m.group(1)) for m in _KEY.finditer(block.written)]
        for place in block.as_written():
            key = [name for end, name in keys if end <= place.start][-1]
            assert key not in found, key
            found[key] = place.reason
    return found


def _expected(protocol: str, stream: bool) -> tuple[Any, dict[str, str]]:
    """What the agent gets of ``ROWS`` (a JSON text, or the object's values) and what is reported, by argument."""
    if _objects(protocol, stream):
        got = {key: OBJECT_BACK.get(key, json.loads(back)) for key, (_, back, _) in ROWS.items()}
        reasons = {key: reason for key, (_, _, reason) in ROWS.items() if reason and key not in OBJECT_BACK}
        return got, reasons
    document = "{" + ",".join(f'"{key}":{back}' for key, (_, back, _) in ROWS.items()) + "}"
    return document, {key: reason for key, (_, _, reason) in ROWS.items() if reason}


# --- design section 6's table ---------------------------------------------------------------------------------------


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
def test_section_6s_table_row_by_row(protocol, stream):
    """Each row of the table in one call, on each protocol, streamed and whole: the numbers put back are the agent's,
    each in its token's place, the rest of the document as the model wrote it; those that stay are reported, each for
    its reason; the values put back are kept to be marked before the event that holds them goes out."""
    mediator, prepared, learnt = _shown(protocol, stream)
    wire = _answer(mediator, prepared, protocol, stream, _args(ROWS))
    got, reasons = _expected(protocol, stream)
    args = _client_args(protocol, stream, wire)
    assert (json.loads(args) if _objects(protocol, stream) else args) == got
    assert _reported(prepared) == reasons
    ctx = prepared.restored_by
    assert ctx is not None
    back = {learnt[name].id for name in ("amount", "phone", "card")}
    assert back <= ctx.to_mark
    assert not ctx.to_mark & {learnt[name].id for name in ("small", "qty", "land", "long")}


@pytest.mark.usefixtures("put_back")
def test_section_6s_table_in_a_websocket_turn():
    """A Codex WebSocket turn (Responses events over frames) restores its call's numbers as a streamed one does, and
    keeps the values put back to be marked before the frame that holds them goes out (Task 11's review, M6)."""
    mediator = _mediator()
    session = mediator.engine.session("ws:numbers")
    learnt = {
        name: _learn(mediator.engine, etype, EntityClass.STRUCT, value, fake)
        for name, (etype, value, fake) in SHOWN.items()
    }
    doc = json.dumps({name: value for name, (_, value, _) in SHOWN.items()})
    items = [
        {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Pay the invoice, please."}]},
        {"type": "function_call", "call_id": "call_1", "name": "invoice", "arguments": "{}"},
        {"type": "function_call_output", "call_id": "call_1", "output": doc},
    ]
    frame = json.dumps({"type": "response.create", "model": "gpt-4.1-mini", "input": items})
    _, prepared = mediator.mask_ws_frame(frame, session, OPENAI)
    assert prepared is not None and prepared.block_reason is None and AMOUNT not in json.dumps(prepared.document)
    rewriter = WSResponseRewriter(mediator, session)
    rewriter.observe(prepared)
    frames: list[str] = []
    for _, sent in _stream("responses", "ok", _args(ROWS)):
        frames.extend(rewriter.on_frame(json.dumps(sent)))
    wire = b"".join(f"data: {frame}\n\n".encode() for frame in frames)
    assert _client_args("responses", True, wire) == _expected("responses", True)[0]
    assert _reported(prepared) == _expected("responses", True)[1]
    ctx = prepared.restored_by
    assert ctx is not None
    assert {learnt[name].id for name in ("amount", "phone", "card")} <= ctx.to_mark
    assert not ctx.to_mark & {learnt[name].id for name in ("small", "qty", "land", "long")}


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
def test_a_value_of_10_to_the_minus_15_comes_back_and_one_under_it_stays(protocol, stream):
    """Condition 5's last bound, on both of its sides (Task 11's review, M6): a value of 10^-15, for a fake the model
    wrote with as many decimals, comes back and is marked, and leaves as its fake when the agent sends the call back; a
    value of 10^-16 stays, reported. Python's float of an object writes `7319.5` with one decimal: a rounding there,
    both stay (condition 6)."""
    shown = {"tiny": ("DATA", "0.000000000000001", "7319.5"), "tinier": ("DATA", "0.0000000000000001", "8213.5")}
    mediator, prepared, learnt = _shown(protocol, stream, shown)
    wire = _answer(mediator, prepared, protocol, stream, '{"a":7319.500000000000000,"b":8213.5000000000000000}')
    called = _client_args(protocol, stream, wire)
    ctx = prepared.restored_by
    assert ctx is not None and learnt["tinier"].id not in ctx.to_mark
    if _objects(protocol, stream):
        assert json.loads(called) == {"a": 7319.5, "b": 8213.5}
        assert _reported(prepared) == {"a": "ambiguous", "b": "ambiguous"} and not ctx.to_mark
        return
    assert called == '{"a":0.000000000000001,"b":8213.5000000000000000}'
    assert _reported(prepared) == {"b": "ambiguous"} and learnt["tiny"].id in ctx.to_mark
    mediator.engine.vault.mark(sorted(ctx.to_mark))  # as the gateway marks them before the answer goes out
    doc = json.dumps({name: value for name, (_, value, _) in shown.items()})
    turns = [*_turns(doc), ("call", ("pay", called)), ("result", "ok"), ("user", "Thanks.")]
    sent = _prepare(mediator, protocol, turns, stream=stream)
    assert sent.block_reason is None and "0.000000000000001" not in sent.body.decode()
    [args] = [a for a in _sent_args(protocol, sent) if a not in ("{}", {})]
    assert (json.loads(args) if isinstance(args, str) else args)["a"] == 7319.5


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_number_put_back_leaves_as_its_fake_when_the_call_is_sent_back(protocol):
    """The agent sends the call back as it got it, the numbers put back in it marked as given back: the next request
    holds none of them, nor any value the tool's result showed; each leaves as its fake, in its token's place."""
    shown = {name: SHOWN[name] for name in ("amount", "phone", "small")}
    mediator, prepared, _ = _shown(protocol, False, shown)
    args = '{"a":2145.1,"b":2145.10,"h":393136976854,"i":3136976854,"f":214.5}'
    wire = _answer(mediator, prepared, protocol, False, args)
    ctx = prepared.restored_by
    assert ctx is not None
    mediator.engine.vault.mark(sorted(ctx.to_mark))  # as the gateway marks them before the answer goes out
    called = _client_args(protocol, False, wire)
    assert json.loads(called) == {"a": 4500.0, "b": 4500.0, "h": 393389140233, "i": 3389140233, "f": 214.5}
    doc = json.dumps({name: value for name, (_, value, _) in shown.items()})
    turns = [*_turns(doc), ("call", ("pay", called)), ("result", "ok"), ("user", "Thanks.")]
    sent = _prepare(mediator, protocol, turns).body.decode()
    for value in ("4500", "389140233", "850", "4455"):
        assert value not in sent


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("where", ["another conversation", "after a restart"])
@pytest.mark.parametrize(
    ("shown", "args"),
    [
        (("DATA", "4500.00", "2145.1"), '{"a":2145.1}'),
        (("DATA", "4500.00", "2145.1"), '{"a":2145.10}'),
        (("DATA", "4500", "7319"), '{"a":7319.0}'),
    ],
    ids=["an amount", "an amount with its zeros", "an integer written with a point"],
)
def test_a_number_put_back_with_a_point_is_hidden_outside_its_conversation(protocol, where, shown, args):
    """Review 1's Important 1: a number put back with a point (`4500.0`, `4500.00`) is an amount by its token, read
    across the vault (``plain_number`` keeps the point): sent in another conversation, or in a daemon that restarted
    and holds none of what showed it, it leaves as its fake. Calls as JSON text and as objects alike."""
    mediator, prepared, _ = _shown(protocol, False, {"amount": shown})
    wire = _answer(mediator, prepared, protocol, False, args)
    ctx = prepared.restored_by
    assert ctx is not None
    mediator.engine.vault.mark(sorted(ctx.to_mark))  # as the gateway marks them before the answer goes out
    called = _client_args(protocol, False, wire)
    assert json.loads(called) == {"a": 4500.0}  # put back
    session = "other"
    if where == "after a restart":
        vault = mediator.engine.vault
        entities = vault.entities()
        marked = [e.id for e in entities if vault.is_marked(e.id)]
        mediator, session = _mediator(vault=Vault(ROOT_KEY, entities=entities, marked=marked)), "one"
    turns = [("user", "Go on."), ("call", ("pay", called)), ("result", "ok"), ("user", "Thanks.")]
    sent = _prepare(mediator, protocol, turns, session=session).body.decode()
    assert "4500" not in sent


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_models_own_numbers_with_no_value_behind_them_leave_as_written(protocol):
    """A model's own `2000.0` and `2000`, no value of the vault behind them: its call leaves as it wrote it."""
    mediator = _mediator()
    _learn(mediator.engine, "DATA", EntityClass.STRUCT, "4500.00", "2145.1")
    mediator.engine.vault.mark([e.id for e in mediator.engine.vault.entities()])
    args = {"timeout": 2000.0, "limit": 2000, "wait": 4.5e1}
    turns = [("user", "Go on."), ("call", ("wait", json.dumps(args))), ("result", "ok")]
    sent = _prepare(mediator, protocol, turns, session="other")
    assert sent.block_reason is None
    assert args in [json.loads(a) if isinstance(a, str) else a for a in _sent_args(protocol, sent)]


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_value_that_needs_more_decimals_than_the_model_wrote_is_refused(protocol):
    """Condition 6 (P16): `4500.05` for a model's `2145.1` would be a rounding: refused, reported; for `2145.10` it
    comes back with the model's two decimals, for `2145.100` with three."""
    shown = {"amount": ("DATA", "4500.05", AMOUNT_FAKE)}
    mediator, prepared, _ = _shown(protocol, False, shown)
    wire = _answer(mediator, prepared, protocol, False, '{"a":2145.1,"b":2145.10,"c":2145.100}')
    args = _client_args(protocol, False, wire)
    if _objects(protocol, False):  # Python's float writes each as 2145.1: one decimal, a rounding
        assert json.loads(args) == {"a": 2145.1, "b": 2145.1, "c": 2145.1}
        assert _reported(prepared) == {"a": "ambiguous", "b": "ambiguous", "c": "ambiguous"}
    else:
        assert args == '{"a":2145.1,"b":4500.05,"c":4500.050}'
        assert _reported(prepared) == {"a": "ambiguous"}


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_value_that_is_another_fakes_number_stays(protocol):
    """Condition 7: the amount's value `4500.00` is the number of another fake the conversation holds (`4500.0`, an
    invoice's total of `8800.00`): put back, the agent would send back a number the next request reads as that fake.
    It stays, reported; the other fake comes back as its own value."""
    shown = {"amount": ("DATA", AMOUNT, AMOUNT_FAKE), "total": ("DATA", "8800.00", "4500.0")}
    mediator, prepared, _ = _shown(protocol, False, shown)
    wire = _answer(mediator, prepared, protocol, False, '{"a":2145.1,"t":4500.0}')
    assert json.loads(_client_args(protocol, False, wire)) == {"a": 2145.1, "t": 8800.0}
    assert _reported(prepared) == {"a": "ambiguous"}


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_number_comes_back_at_the_turn_after_the_one_that_showed_it(protocol):
    """Rule 8 (``probe_r4_later``): a `DATA` number is restored by its value for every value the conversation was
    shown, not those of the request alone: `2145.10`, as a JSON number and in a string, comes back at the first turn
    and at the next, whose request masks nothing new."""
    mediator, prepared, _ = _shown(protocol, False, {"amount": SHOWN["amount"]})
    args = '{"amount":2145.10,"text":"2145.10"}'
    first = json.loads(_client_args(protocol, False, _answer(mediator, prepared, protocol, False, args)))
    doc = json.dumps({"amount": AMOUNT})
    later = _prepare(mediator, protocol, [*_turns(doc), ("said", "Found it."), ("user", "Pay it.")])
    assert later.current == frozenset()
    then = json.loads(_client_args(protocol, False, _answer(mediator, later, protocol, False, args)))
    assert first == then == {"amount": 4500.0, "text": AMOUNT}
    assert _reported(later) == {}


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", ["chat", "anthropic"])
def test_a_document_written_anew_for_two_keys_puts_its_numbers_back_too(protocol):
    """A key that is a fake beside the value it stands for: the document is written anew, leaf by leaf
    (``RestoreContext.json_checked``, ``restore_leaves``), and its numbers are read by the same test there: each comes
    back as its value or stays, reported, and the value put back is kept to be marked."""
    mediator, prepared, learnt = _shown(protocol, False, {"amount": SHOWN["amount"]})
    wire = _answer(mediator, prepared, protocol, False, '{"2145.1":2145.1,"4500.00":[2145.10,-2145.1]}')
    assert json.loads(_client_args(protocol, False, wire)) == {"2145.1": 4500.0, "4500.00": [4500.0, -2145.1]}
    ctx = prepared.restored_by
    assert ctx is not None and learnt["amount"].id in ctx.to_mark
    assert [block.places for block in prepared.checked if block.tool] != [[]]  # what stays is reported


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", ["chat", "responses"])
def test_a_document_written_anew_reads_its_numbers_as_an_objects(protocol):
    """A call written as a text that is written anew, leaf by leaf (a key that is a fake beside the value it stands
    for: ``RestoreContext.json_checked``), reads its numbers as Python's floats, as a call given as an object does
    (``RestoreContext.object_numbers``): `2145.10`, the fake of `4500.05`, comes back as `4500.05` there too, and is
    kept to be marked (Task 13's review, fix round 1's amendment)."""
    mediator, prepared, learnt = _shown(protocol, False, {"amount": ("DATA", "4500.05", "2145.10")})
    wire = _answer(mediator, prepared, protocol, False, '{"2145.10":2145.10,"4500.05":[2145.10]}')
    got = json.loads(_client_args(protocol, False, wire), parse_float=Decimal)
    assert got == {"2145.10": Decimal("4500.05"), "4500.05": [Decimal("4500.05")]}
    ctx = prepared.restored_by
    assert ctx is not None and learnt["amount"].id in ctx.to_mark


@pytest.mark.usefixtures("put_back")
def test_a_number_put_back_keeps_each_strings_record_whole():
    """P15 (Task 8): a number put back gives its place and its id like any replacement, so that each string of the
    document is still noted with the ids put back inside it and where (``RestoreContext.restored_in``)."""
    mediator, prepared, learnt = _shown("chat", False, {"amount": SHOWN["amount"]})
    assert prepared.session is not None
    ctx = mediator.restore_context(prepared.session, prepared.current, prepared)
    done = ctx.json_checked('{"a":2145.1,"s":"pay 2145.10 now","b":[2145.10]}')
    assert done.text == '{"a":4500.0,"s":"pay 4500.00 now","b":[4500.00]}'
    assert done.ids == [learnt["amount"].id] * 3
    assert len(done.spans) == len(done.sources) == 3
    assert [done.text[a:b] for a, b in done.spans] == ["4500.0", "4500.00", "4500.00"]
    assert ctx.restored_in == {"pay 2145.10 now": ("pay 4500.00 now", (learnt["amount"].id,), ((4, 11),))}


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_number_two_fakes_are_stays_reported_once(protocol):
    """Two fakes of the conversation that are one number (`2,145.1`, `2145.10`): a JSON number `2145.1` is neither's
    fake as written, and is put back as neither; it stays, reported once, `ambiguous`, as is an exponent that reads
    as both."""
    shown = {"one": ("DATA", "4,500.00", "2,145.1"), "two": ("DATA", "7,300.00", "2145.10")}
    mediator, prepared, _ = _shown(protocol, False, shown)
    wire = _answer(mediator, prepared, protocol, False, '{"a":2145.1,"e":21.451e2}')
    assert json.loads(_client_args(protocol, False, wire)) == {"a": 2145.1, "e": 2145.1}
    reasons = {"a": "ambiguous", "e": "ambiguous"}
    assert _reported(prepared) == reasons


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
def test_two_fakes_an_object_writes_alike_put_neither_back(protocol, stream):
    """`4500.05` (fake `2145.10`) and `7300.5` (fake `2145.1`): written as a text, each is its own fake as written
    (its decimals tell them apart), and each comes back. An object's float writes the model's `2145.10` and `2145.1`
    alike, and which fake the model wrote cannot be told (``NumbersBack.as_written`` answers None): neither is put
    back, streamed and whole; each stays as it came, reported `ambiguous`, and neither value is marked. Before, both
    came back as `7300.5`, the fake written `2145.1` (Task 13's review, fix round 1's amendment)."""
    shown = {"one": ("DATA", "4500.05", "2145.10"), "two": ("DATA", "7300.5", "2145.1")}
    mediator, prepared, learnt = _shown(protocol, stream, shown)
    wire = _answer(mediator, prepared, protocol, stream, '{"a":2145.10,"b":2145.1}')
    args = _client_args(protocol, stream, wire)
    ctx = prepared.restored_by
    assert ctx is not None
    ids = {entity.id for entity in learnt.values()}
    if _objects(protocol, stream):
        assert json.loads(args) == {"a": 2145.1, "b": 2145.1}
        assert _reported(prepared) == {"a": "ambiguous", "b": "ambiguous"}
        assert not ctx.to_mark & ids
    else:
        assert args == '{"a":4500.05,"b":7300.5}'
        assert _reported(prepared) == {}
        assert ids <= ctx.to_mark


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
@pytest.mark.parametrize("fake", ["-2145.10", "-2145.13"])
def test_a_refunds_fake_ending_in_zero_comes_back_with_its_sign_in_an_objects_call(protocol, stream, fake):
    """A refund (`-4500.05`, its fake `-2145.10`) whose fake the model writes in a call: an object's float writes it
    `-2145.1`, which no exact restore matches, and the match by the number's value holds its digits alone, the `-`
    before them (Task 16A, item 4). It is read with its token's sign, as the fake as written (``as_written``: `-2145.10`),
    and the refund comes back with its own, the `-` where it was: on every protocol, streamed and whole, reported for
    nothing. Before, the match was no whole token, and the tool got `-2145.1`, reported `ambiguous`. `-2145.13` drops
    no zero: the exact restore's, as before."""
    shown = {"refund": ("DATA", "-4500.05", fake)}
    mediator, prepared, learnt = _shown(protocol, stream, shown)
    wire = _answer(mediator, prepared, protocol, stream, f'{{"x":{fake},"y":[{fake}]}}')
    args = json.loads(_client_args(protocol, stream, wire), parse_float=Decimal)
    assert args == {"x": Decimal("-4500.05"), "y": [Decimal("-4500.05")]}
    assert _reported(prepared) == {}
    ctx = prepared.restored_by
    assert ctx is not None and learnt["refund"].id in ctx.to_mark


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
def test_a_models_integer_equal_to_an_all_zero_fake_stays_reported_where_the_wire_keeps_integers(protocol, stream):
    """`4500.05`, its fake `2145.00`: where the wire keeps an integer apart from a number with a point (a call written
    as a text; Anthropic's whole answer, read as Python's numbers), the model's `2145` is its own, no fake as written
    (condition 6), and stays, reported `ambiguous` (Task 13's re-review 1, Minor 2: Anthropic's whole answer gave the
    tool `4500.05` for it, reported for nothing). Gemini's numbers are doubles with no integer form on the wire, as
    JavaScript's are: the model's `2145.00` comes as `2145`, which is read as the one fake that is its number
    (``NumbersBack.as_written``, its integers too), and comes back as `4500.05`, streamed and whole (fix round 2's
    amendment: before, it stayed). A float's `2145.0`, an object's `2145.00`, comes back everywhere."""
    mediator, prepared, learnt = _shown(protocol, stream, {"amount": ("DATA", "4500.05", "2145.00")})
    wire = _answer(mediator, prepared, protocol, stream, '{"limit":2145,"a":2145.00}')
    args = _client_args(protocol, stream, wire)
    if protocol == "gemini":
        assert json.loads(args, parse_float=Decimal) == {"limit": Decimal("4500.05"), "a": Decimal("4500.05")}
        assert _reported(prepared) == {}
    else:
        if _objects(protocol, stream):
            assert json.loads(args, parse_float=Decimal) == {"limit": 2145, "a": Decimal("4500.05")}
        else:
            assert args == '{"limit":2145,"a":4500.05}'
        assert _reported(prepared) == {"limit": "ambiguous"}
    ctx = prepared.restored_by
    assert ctx is not None and learnt["amount"].id in ctx.to_mark


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
@pytest.mark.parametrize(
    ("shown", "model"),
    [
        ({"one": ("DATA", "4500.05", "2145.00"), "two": ("DATA", "7300", "2145")}, "2145"),
        ({"one": ("DATA", "4500.05", "2145.10"), "two": ("DATA", "7300.5", "2145.1")}, "2145.10"),
    ],
    ids=["an integer", "a number with a point"],
)
def test_on_gemini_two_fakes_that_are_one_number_put_neither_back(stream, shown, model):
    """Gemini's double writes the fakes `2145.00` (of `4500.05`) and `2145` (of `7300`) alike, `2145`, as it writes
    `2145.10` and `2145.1` alike: which fake the model wrote cannot be told, and neither is put back, streamed and
    whole; the number stays as it came, reported `ambiguous`, nothing marked (fix round 2's amendment: before, Gemini's
    `2145` came back as `7300`, its integer read as written)."""
    mediator, prepared, learnt = _shown("gemini", stream, shown)
    wire = _answer(mediator, prepared, "gemini", stream, '{"x":' + model + "}")
    assert json.loads(_client_args("gemini", stream, wire), parse_float=Decimal) == {"x": Decimal(model).normalize()}
    assert _reported(prepared) == {"x": "ambiguous"}
    ctx = prepared.restored_by
    assert ctx is not None and not ctx.to_mark & {entity.id for entity in learnt.values()}


# --- leftovers: hold --------------------------------------------------------------------------------------------------


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
def test_a_number_put_back_holds_no_call(protocol, stream):
    """Under `leftovers: hold` a call whose numbers all come back has no place: it passes, the numbers put back."""
    mediator, prepared, learnt = _shown(protocol, stream, {"amount": SHOWN["amount"], "phone": SHOWN["phone"]})
    mediator.leftovers = "hold"
    wire = _answer(mediator, prepared, protocol, stream, '{"amount":2145.1,"to":393136976854}')
    assert json.loads(_client_args(protocol, stream, wire)) == {"amount": 4500.0, "to": 393389140233}
    ctx = prepared.restored_by
    assert ctx is not None and ctx.guard is not None and ctx.guard.stop() is None
    assert {learnt["amount"].id, learnt["phone"].id} <= ctx.to_mark


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
def test_a_refused_one_does_under_leftovers_hold(protocol, stream):
    """Under `leftovers: hold` a call with a number that stays (a sign the fake does not have) is held: nothing of it
    goes on, the stop names the tool and the reason, and the value its other number put back is not marked."""
    mediator, prepared, learnt = _shown(protocol, stream, {"amount": SHOWN["amount"]})
    mediator.leftovers = "hold"
    if stream:
        events = _events(_answer(mediator, prepared, protocol, stream, '{"amount":2145.1,"back":-2145.1}'))
        assert "4500" not in json.dumps(events)
        last = events[-1]
        words = (last.get("error") or {}).get("message") or last.get("response", {}).get("error", {}).get("message")
        assert words == held_words("pay", ["ambiguous"])
    else:
        transform = mediator.response_transform(prepared, "application/json", None)
        assert transform is not None
        transform.feed(json.dumps(_whole(protocol, "ok", '{"amount":2145.1,"back":-2145.1}')).encode())
        with pytest.raises(LeftoverHeld) as held:  # nothing of the answer goes out
            transform.end()
        assert str(held.value) == held_words("pay", ["ambiguous"])
    ctx = prepared.restored_by
    assert ctx is not None and ctx.guard is not None and ctx.guard.stop() is not None
    if stream:  # a held call is marked once released, never before
        assert learnt["amount"].id not in ctx.to_mark


async def _through_the_gateway(
    tmp_path,
    protocol: str,
    stream: bool,
    args: str,
    shown: dict[str, tuple[str, str, str]] = SHOWN,
    hold: bool = False,
    later: Sequence[tuple[str, Any]] = (),
    absent: tuple[str, ...] = (),
):
    """``args`` answered through the real local gateway, recorder and store, to a request whose tool's result showed
    ``shown`` (and ``later`` turns after it, ``shown`` marked as given back before): what the client got, the
    exchange's detail and row, and the vault. ``absent``: more that the provider must not read."""
    mediator = _mediator()
    mediator.leftovers = "hold" if hold else "report"
    engine = mediator.engine
    learnt = [_learn(engine, etype, EntityClass.STRUCT, value, fake) for etype, value, fake in shown.values()]
    if later:
        engine.vault.mark([e.id for e in learnt])
    store = ExchangeStore(tmp_path / "exchanges.db", ROOT_KEY)
    recorder = Recorder(store, engine=engine, history="full")
    doc = json.dumps({name: value for name, (_, value, _) in shown.items()})
    body = json.dumps(_body(protocol, [*_turns(doc), *later], stream)).encode()
    if protocol == "anthropic":
        route, path, headers, query = _anthropic()
    elif protocol == "gemini":
        call = "streamGenerateContent" if stream else "generateContent"
        route, path = GEMINI, f"/gemini/v1beta/models/gemini-3-pro:{call}"
        headers, query = {"x-goog-api-key": "AIzaSyFAKE"}, "alt=sse" if stream else ""
    else:
        route, headers, query = OPENAI, {"authorization": "Bearer sk-test"}, ""
        path = "/openai/v1/chat/completions" if protocol == "chat" else "/openai/v1/responses"

    def provider(request: httpx.Request) -> httpx.Response:
        for value in (*(value for _, value, _ in shown.values()), *absent):
            assert value not in request.content.decode()
        if stream:
            return httpx.Response(
                200, headers={"content-type": "text/event-stream"}, stream=httpx.ByteStream(_sse(_stream(protocol, "ok", args)))
            )  # fmt: skip
        out = json.dumps(_whole(protocol, "ok", args)).encode()
        return httpx.Response(200, headers={"content-type": "application/json"}, stream=httpx.ByteStream(out))

    try:
        app = create_app(
            GatewayConfig(
                mediator=mediator,
                recorder=recorder,
                fixed_routes=[route],
                client=lambda: httpx.AsyncClient(transport=httpx.MockTransport(provider), trust_env=False),
            )
        )
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:5283") as client,
        ):
            url = f"{path}?{query}" if query else path
            response = await asyncio.wait_for(
                client.post(url, headers={**headers, "content-type": "application/json"}, content=body), 30
            )
        assert recorder.drain(30)
        [row] = store.list()[0]
        detail = store.detail(row["id"])
        assert detail is not None
        return response, detail, row, engine.vault
    finally:
        mediator.bridge_executor.shutdown(wait=True)
        mediator.executor.shutdown(wait=True)
        mediator.close()
        recorder.close()
        store.close()


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", ["anthropic", "gemini"])
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
def test_a_card_put_back_as_a_number_is_sent_back_hidden_in_an_objects_call(protocol, stream):
    """Review 1's Important 2: row k's card, put back as a JSON number and marked, sent back in a call given as an
    object (Anthropic's `input`, Gemini's `args`): the step writes its fake's digits in its place, and the final check
    reads them as a model's text of a request the gateway rewrote, as it reads a call's JSON text: the request leaves,
    the card hidden, never refused for it."""
    shown = {"card": SHOWN["card"]}
    mediator, prepared, _ = _shown(protocol, stream, shown)
    wire = _answer(mediator, prepared, protocol, stream, '{"c":4916338506012748}')
    ctx = prepared.restored_by
    assert ctx is not None
    mediator.engine.vault.mark(sorted(ctx.to_mark))  # as the gateway marks them before the answer goes out
    called = _client_args(protocol, stream, wire)
    assert json.loads(called) == {"c": 4539148803436467}
    doc = json.dumps({name: value for name, (_, value, _) in shown.items()})
    turns = [*_turns(doc), ("call", ("pay", called)), ("result", "ok"), ("user", "Thanks.")]
    sent = _prepare(mediator, protocol, turns, stream=stream)
    assert sent.block_reason is None and not [leak for leak in sent.leaks if leak.blocks]
    assert "4539148803436467" not in sent.body.decode() and {"c": 4916338506012748} in _sent_args(protocol, sent)


@pytest.mark.parametrize("protocol", ["anthropic", "gemini"])
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
def test_a_models_own_fake_card_in_an_objects_call_leaves_as_it_wrote_it(protocol, stream):
    """The model's own fake card, as a JSON number of a call given as an object and left so (the switch off): the
    request leaves with it, the card hidden, as it does in a call's JSON text."""
    shown = {"card": SHOWN["card"]}
    mediator, _, _ = _shown(protocol, stream, shown)
    doc = json.dumps({name: value for name, (_, value, _) in shown.items()})
    turns = [*_turns(doc), ("call", ("pay", '{"c": 4916338506012748}')), ("result", "ok"), ("user", "Thanks.")]
    sent = _prepare(mediator, protocol, turns, stream=stream)
    assert sent.block_reason is None and not [leak for leak in sent.leaks if leak.blocks]
    assert "4539148803436467" not in sent.body.decode() and {"c": 4916338506012748} in _sent_args(protocol, sent)


@pytest.mark.parametrize("protocol", ["anthropic", "gemini"])
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
def test_an_unknown_card_a_model_wrote_in_an_objects_call_stops_the_request(protocol, stream):
    """Fail closed, as in 0.18.0: a Luhn-valid card the vault does not know, written by the model as a JSON number of
    a call given as an object, is read by the final check and stops the request; only what the step wrote in it and a
    card's or a phone's fake of the vault pass (the coordinator's amendment of fix round 1)."""
    mediator = _mediator()
    turns = [("user", "Go."), ("call", ("pay", '{"c": 4111111111111111}')), ("result", "ok"), ("user", "Thanks.")]
    sent = _as_it_goes(mediator, protocol, turns, stream)
    assert sent.block_reason == "sensitive values would leave in clear: CREDIT_CARD[16]"


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", ["anthropic", "gemini"])
def test_a_number_the_step_wrote_passes_by_itself(protocol, monkeypatch):
    """The two ways through, apart: with no fake of the vault read by its digits (``_fakes_digits`` finding none), the
    card the step hid passes as what it wrote in this request (``Prepared.number_blocks``), and the model's own fake
    card, which the step did not write, stops the request."""
    monkeypatch.setattr(mediate, "_fakes_digits", lambda vault, texts: set())
    shown = {"card": SHOWN["card"]}
    mediator, prepared, _ = _shown(protocol, False, shown)
    wire = _answer(mediator, prepared, protocol, False, '{"c":4916338506012748}')
    ctx = prepared.restored_by
    assert ctx is not None
    mediator.engine.vault.mark(sorted(ctx.to_mark))
    called = _client_args(protocol, False, wire)
    doc = json.dumps({name: value for name, (_, value, _) in shown.items()})
    turns = [*_turns(doc), ("call", ("pay", called)), ("result", "ok"), ("user", "Thanks.")]
    sent = _as_it_goes(mediator, protocol, turns, False)
    assert sent.block_reason is None and "4539148803436467" not in sent.body.decode()
    own = [*_turns(doc), ("call", ("pay", '{"c": 4916338506012748}')), ("result", "ok"), ("user", "Thanks.")]
    assert _as_it_goes(mediator, protocol, own, False).block_reason == (
        "sensitive values would leave in clear: CREDIT_CARD[16]"
    )


def _as_it_goes(mediator: Mediator, protocol: str, turns: list[tuple[str, Any]], stream: bool) -> Prepared:
    """``_prepare``'s request on Anthropic or Gemini, refused or not."""
    body = json.dumps(_body(protocol, turns, stream)).encode()
    if protocol == "anthropic":
        route, path, headers, query = _anthropic()
    else:
        call = "streamGenerateContent" if stream else "generateContent"
        route, path = GEMINI, f"/gemini/v1beta/models/gemini-3-pro:{call}"
        headers, query = {"x-goog-api-key": "AIzaSyFAKE"}, "alt=sse" if stream else ""
    return mediator.prepare(route, "POST", path, {**headers, "session-id": "one"}, body, query=query)


@pytest.mark.parametrize("protocol", ["anthropic", "gemini"])
async def test_the_dashboard_lists_a_number_hidden_in_an_objects_call(tmp_path, protocol):
    """Review 1's Important 2 and Task 10's review minor 2: a number the step hid in a call given as an object is a
    text of the request's record, at its place, as it left, with what was hidden in it: the dashboard lists it."""
    shown = {"card": SHOWN["card"]}
    later = [("call", ("pay", '{"c": 4539148803436467, "n": 2}')), ("result", "ok"), ("user", "Thanks.")]
    _, detail, _, _ = await _through_the_gateway(
        tmp_path, protocol, False, '{"a":1}', shown, later=later, absent=("4539148803436467",)
    )
    found = [slot for slot in detail["request"]["slots"] if slot["masked"] == "4916338506012748"]
    assert len(found) == 1, [slot["path"] for slot in detail["request"]["slots"]]
    [slot] = found
    assert slot["path"].endswith(".c") and slot["kind"] == "tool_input" and slot["from_model"]
    assert [(r["type"], r["masked_start"], r["masked_end"]) for r in slot["replacements"]] == [("CREDIT_CARD", 0, 16)]


def _anthropic():
    from .test_conversation_loose import ANTHROPIC

    return ANTHROPIC, "/anthropic/v1/messages", {"x-api-key": "sk-ant-api-test"}, ""


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
async def test_the_recorders_restored_view_is_the_agents_bytes(tmp_path, protocol, stream):
    """The recorder reads a tool call by the same functions its answer was restored with: the history's restored
    arguments are what the client got, each number put back counted, and the gateway marked each before the answer
    went out."""
    response, detail, row, vault = await _through_the_gateway(tmp_path, protocol, stream, _args(ROWS))
    assert response.status_code == 200, response.text
    got = _client_args(protocol, stream, response.content)
    [call] = detail["response"]["tool_calls"]
    restored, spans = reconstruct(call["args"], call["spans"], vault)
    if _objects(protocol, stream):
        assert json.loads(restored) == json.loads(got)
    else:
        assert restored == got
    # Put back: the amount's `a` and `b`, the phone's two and the card (an object's `d` is the float 2145.1 too).
    assert row["restored"] == len(spans) == (6 if _objects(protocol, stream) else 5)
    for name in ("amount", "phone", "card"):
        found = vault.by_original(SHOWN[name][1])
        assert found is not None and vault.is_marked(found.id), name
    for name in ("small", "qty", "land", "long"):
        found = vault.by_original(SHOWN[name][1])
        assert found is not None and not vault.is_marked(found.id), name
    assert set(row["leftovers"]) <= {"number", "ambiguous", "digits"}


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
async def test_a_fake_ending_in_zero_put_back_in_an_objects_call_is_the_historys_too(tmp_path, protocol, stream):
    """`4500.05`, its fake `2145.10`: the model's `2145.10` comes back as `4500.05` on every protocol, under
    `leftovers: hold` (no place, the call passes), and the history's restored arguments are what the client got, the
    number counted as put back, none a leftover. Where the call comes as an object (Anthropic's whole answer,
    Gemini's), the answer, its check and the recorder (which keeps the object as JSON, `2145.1`) each read the number as
    the one fake of the conversation that is it, written with that fake's decimals (``NumbersBack.as_written``: Task
    13's review, fix round 1's amendment)."""
    shown = {"amount": ("DATA", "4500.05", "2145.10")}
    response, detail, row, vault = await _through_the_gateway(tmp_path, protocol, stream, '{"a":2145.10}', shown, hold=True)  # fmt: skip
    assert response.status_code == 200, response.text
    got = _client_args(protocol, stream, response.content)
    assert json.loads(got, parse_float=Decimal) == {"a": Decimal("4500.05")}
    [call] = detail["response"]["tool_calls"]
    restored, _ = reconstruct(call["args"], call["spans"], vault)
    assert json.loads(restored, parse_float=Decimal) == {"a": Decimal("4500.05")}
    assert row["restored"] == 1 and not row["leftovers"] and "leftover" not in row["flags"]
    found = vault.by_original("4500.05")
    assert found is not None and vault.is_marked(found.id)


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
async def test_a_geminis_whole_double_put_back_is_the_historys_too(tmp_path, stream):
    """`4500.05`, its fake `2145.00`, which Gemini's double writes `2145`: the model's `2145` comes back as `4500.05`
    under `leftovers: hold` (no place, the call passes), and the history, which keeps Gemini's call as JSON, reads it
    as the answer did (``NumbersBack.objects``, its integers too): its restored arguments are what the client got, the
    number counted as put back, none a leftover (fix round 2's amendment)."""
    shown = {"amount": ("DATA", "4500.05", "2145.00")}
    response, detail, row, vault = await _through_the_gateway(tmp_path, "gemini", stream, '{"a":2145}', shown, hold=True)  # fmt: skip
    assert response.status_code == 200, response.text
    got = _client_args("gemini", stream, response.content)
    assert json.loads(got, parse_float=Decimal) == {"a": Decimal("4500.05")}
    [call] = detail["response"]["tool_calls"]
    restored, _ = reconstruct(call["args"], call["spans"], vault)
    assert json.loads(restored, parse_float=Decimal) == {"a": Decimal("4500.05")}
    assert row["restored"] == 1 and not row["leftovers"] and "leftover" not in row["flags"]
    found = vault.by_original("4500.05")
    assert found is not None and vault.is_marked(found.id)


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", ["chat", "responses"])
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
@pytest.mark.parametrize("model", ["2145.10", "2145.1"], ids=["as shown", "its zero dropped"])
async def test_a_document_written_anew_is_the_historys_as_the_clients(tmp_path, protocol, stream, model):
    """`{"2145.10":1,"4500.05":2,"x":...}`, `2145.10` the fake of `4500.05`: a key that is a fake beside the value it
    stands for, so the answer writes the document anew, leaf by leaf, its numbers Python's floats read as an object's
    are (``RestoreContext.object_numbers``); the client gets `x` as `4500.05`, whether the model wrote `2145.10` or
    dropped its zero. The recorder reads such a document by ``NumbersBack.objects`` too, so that the history's `x` is
    what the client got (Task 13's re-review 1, Minor 3: it showed `2145.1` for the zero dropped). The key `2145.10`,
    which the client keeps as the model wrote it and the history restores, is older and outside this test."""
    shown = {"amount": ("DATA", "4500.05", "2145.10")}
    args = '{"2145.10":1,"4500.05":2,"x":' + model + "}"
    response, detail, _, vault = await _through_the_gateway(tmp_path, protocol, stream, args, shown)
    assert response.status_code == 200, response.text
    got = json.loads(_client_args(protocol, stream, response.content), parse_float=Decimal)
    assert got["x"] == Decimal("4500.05")
    [call] = detail["response"]["tool_calls"]
    restored, _ = reconstruct(call["args"], call["spans"], vault)
    assert json.loads(restored, parse_float=Decimal)["x"] == Decimal("4500.05")
    found = vault.by_original("4500.05")
    assert found is not None and vault.is_marked(found.id)


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
@pytest.mark.parametrize("long", [False, True], ids=["checked on the loop", "checked off the loop"])
async def test_a_held_call_through_the_gateway_marks_nothing(tmp_path, protocol, stream, long):
    """Under `leftovers: hold`, through the gateway, streamed and whole (Task 11's review, M6: a whole answer's marks
    asserted too), its call checked on the event loop or, longer than ``rewrite.GUARD_ON_LOOP``, on the engine's thread
    once the answer is restored (``Mediator.checked_off_loop``, then the hold, then the marks): a call held for a number
    that stays marks none of the values its other numbers would have put back (a held call is marked only once
    released); one whose numbers all come back passes, its values marked."""
    shown = {"amount": SHOWN["amount"]}
    pad = f',"note":"{"x" * (GUARD_ON_LOOP + 1024)}"' if long else ""
    held = '{"a":2145.1,"b":-2145.1' + pad + "}"
    response, _, row, vault = await _through_the_gateway(tmp_path / "held", protocol, stream, held, shown, hold=True)
    found = vault.by_original(AMOUNT)
    assert found is not None and not vault.is_marked(found.id)
    assert "4500" not in response.text and "leftover" in row["flags"]
    if not stream:
        assert response.status_code >= 400
    passed = '{"a":2145.1' + pad + "}"
    response, _, row, vault = await _through_the_gateway(
        tmp_path / "passed", protocol, stream, passed, shown, hold=True
    )
    found = vault.by_original(AMOUNT)
    assert found is not None and vault.is_marked(found.id)
    assert response.status_code == 200, response.text
    assert json.loads(_client_args(protocol, stream, response.content))["a"] == 4500.0


def _unmarked(ids: Any) -> list[str]:
    """A vault's store of marks that does not answer (its ``on_mark``)."""
    raise OSError("the disk is full")


SHAPES = [*((p, "streamed") for p in PROTOCOLS), *((p, "whole") for p in PROTOCOLS), ("responses", "websocket")]


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize(("protocol", "shape"), SHAPES)
async def test_a_number_put_back_whose_mark_fails_stops_the_answer(protocol, shape):
    """Task 11's review, M6: a call whose numbers come back (an amount, a phone's digits) while the store of marks does
    not answer: the answer stops before the event that holds them goes out (``MarkStopped``), a stream ending with
    Latet's error, a whole answer passing nothing, a WebSocket's turn failing; none of the values goes out, and the
    request reads the number by its mark alone, so none could come back unmarked."""
    mediator = _mediator(vault=Vault(ROOT_KEY, on_mark=_unmarked))
    args = '{"a":2145.1,"to":393136976854}'
    values = (b"4500", b"389140233")
    try:
        if shape == "websocket":
            session = mediator.engine.session("ws:numbers")
            for name in ("amount", "phone"):
                etype, value, fake = SHOWN[name]
                _learn(mediator.engine, etype, EntityClass.STRUCT, value, fake)
            doc = json.dumps({name: SHOWN[name][1] for name in ("amount", "phone")})
            items = [
                {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Pay it, please."}]},
                {"type": "function_call", "call_id": "call_1", "name": "invoice", "arguments": "{}"},
                {"type": "function_call_output", "call_id": "call_1", "output": doc},
            ]
            frame = json.dumps({"type": "response.create", "model": "gpt-4.1-mini", "input": items})
            _, prepared = mediator.mask_ws_frame(frame, session, OPENAI)
            assert prepared is not None and prepared.block_reason is None
            rewriter = WSResponseRewriter(mediator, session)
            rewriter.observe(prepared)
            frames: list[str] = []
            stopped: MarkStopped | None = None
            for _, sent in _stream("responses", "ok", args):
                try:
                    frames.extend(await rewriter.restored(json.dumps(sent)))
                except MarkStopped as error:
                    stopped = error
                    break
            assert stopped is not None and rewriter.stopped
            assert not any(value.decode() in frame for frame in frames for value in values)
            return
        stream = shape == "streamed"
        shown = {name: SHOWN[name] for name in ("amount", "phone")}
        mediator, prepared, _ = _shown(protocol, stream, shown, mediator=mediator)
        if not stream:
            transform = mediator.response_transform(prepared, "application/json", None)
            assert transform is not None
            async for piece in transform.restored(json.dumps(_whole(protocol, "ok", args)).encode()):
                assert piece == b""  # held until it is whole
            with pytest.raises(MarkStopped):
                await transform.restored_end()
            return
        transform = mediator.response_transform(prepared, "text/event-stream", None)
        assert transform is not None
        wire = b""
        for kind, event in _stream(protocol, "ok", args):
            async for piece in transform.restored(serialize(kind, json.dumps(event))):
                wire += piece
        wire += await transform.restored_end()
        assert transform.stopped == "MarkStopped"
        assert b"was not passed on" in wire and not any(value in wire for value in values)
    finally:
        mediator.executor.shutdown(wait=True)
        mediator.bridge_executor.shutdown(wait=True)
        mediator.marks_executor.shutdown(wait=True)
        mediator.close()


# --- Gemini's streamed arguments --------------------------------------------------------------------------------------


@pytest.mark.usefixtures("put_back")
def test_geminis_streamed_number_value_passes_as_it_came_and_is_reported():
    """A request that asks for its calls' arguments streamed in pieces puts no number back (``Prepared.numbers_back``):
    a piece's `numberValue` that holds a fake passes as it came, and is reported; a whole `args` of the same answer
    keeps its numbers too, reported."""
    mediator = _mediator()
    _learn(mediator.engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE)
    body = _body("gemini", _turns(json.dumps({"amount": AMOUNT})))
    body["toolConfig"] = {"functionCallingConfig": {"streamFunctionCallArguments": True}}
    path = "/gemini/v1beta/models/gemini-3-pro:streamGenerateContent"
    prepared = mediator.prepare(GEMINI, "POST", path, {"x-goog-api-key": "AIzaSyFAKE"}, json.dumps(body).encode(), query="alt=sse")  # fmt: skip
    assert prepared.block_reason is None and not prepared.numbers_back
    pieces = [
        {"jsonPath": "$.amount", "numberValue": 2145.1},
        {"jsonPath": "$.note", "stringValue": f"total {AMOUNT_FAKE}"},
    ]
    events = [
        {"candidates": [{"index": 0, "content": {"role": "model", "parts": [{"functionCall": {"name": "pay", "partialArgs": pieces, "willContinue": True}}]}}]},
        {"candidates": [{"index": 0, "content": {"role": "model", "parts": [{"functionCall": {"name": "pay", "args": {"amount": 2145.1}}}]}, "finishReason": "STOP"}]},
    ]  # fmt: skip
    transform = mediator.response_transform(prepared, "text/event-stream", None)
    assert transform is not None
    wire = b"".join(transform.feed(serialize(None, json.dumps(e))) for e in events) + transform.end()
    got = [
        part["functionCall"]
        for e in _events(wire)
        for candidate in e.get("candidates") or []
        for part in candidate["content"]["parts"]
        if "functionCall" in part
    ]
    numbers = [piece["numberValue"] for call in got for piece in call.get("partialArgs", []) if "numberValue" in piece]
    assert numbers == [2145.1]  # as it came
    strings = "".join(p["stringValue"] for call in got for p in call.get("partialArgs", []) if "stringValue" in p)
    assert strings == f"total {AMOUNT}"  # a string still comes back
    assert [call["args"] for call in got if "args" in call] == [{"amount": 2145.1}]
    reasons = [place.reason for block in prepared.checked if block.tool for place in block.places]
    assert reasons.count("ambiguous") == 2  # the piece's number and the whole call's


# --- the switch -------------------------------------------------------------------------------------------------------


@pytest.mark.usefixtures("switch_off")
@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
def test_numbers_stay_as_in_0_18_until_the_switch(protocol, stream):
    """With the switch off (``NUMBERS_PUT_BACK``, on since Task 12's last commit) every number of a call stays as the
    model wrote it and is reported as in 0.18.0 (an exponent unread, a landline's lost 0 by its last digits), and a
    `DATA` number by value comes back for the request's own values alone."""
    assert json_numbers.NUMBERS_PUT_BACK is False
    mediator, prepared, _ = _shown(protocol, stream)
    wire = _answer(mediator, prepared, protocol, stream, _args(ROWS))
    args = _client_args(protocol, stream, wire)
    if _objects(protocol, stream):
        assert json.loads(args) == json.loads(_args(ROWS))
    else:
        assert args == _args(ROWS)
    reasons = {key: "ambiguous" for key in "abefghikl"} | {"c": "number", "j": "digits"}
    if _objects(protocol, stream):
        reasons["d"] = "ambiguous"  # the float 2145.1: the exact fake
    assert _reported(prepared) == reasons
    doc = json.dumps({name: value for name, (_, value, _) in SHOWN.items()})
    later = _prepare(mediator, protocol, [*_turns(doc), ("said", "Found it."), ("user", "Pay it.")], stream=stream)
    assert later.current == frozenset()
    wire = _answer(mediator, later, protocol, stream, '{"text":"2145.10"}')
    assert json.loads(_client_args(protocol, stream, wire)) == {"text": "2145.10"}


def test_puts_back_says_no_until_the_switch_and_where_nothing_puts_numbers_back(put_back, monkeypatch):
    """The one test of both sides (the (*) rule): the switch, the request's word (``numbers_back``) and a conversation
    Latet keeps (not an application's) each say no alone; ``comes_back`` decides the rest."""
    mediator = _mediator()
    amount = _learn(mediator.engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE)
    session = mediator.engine.session("one")
    assert comes_back("2145.1", amount, ()) == "4500.0"
    assert puts_back("2145.1", amount, session, (), True)
    assert not puts_back("2145.1", amount, session, (), False)
    assert not puts_back("2145.1", amount, session, ("4500",), True)
    session.kept = False
    assert not puts_back("2145.1", amount, session, (), True)
    session.kept = True
    monkeypatch.setattr(json_numbers, "NUMBERS_PUT_BACK", False)
    assert not puts_back("2145.1", amount, session, (), True)


def _numbers_made(monkeypatch: pytest.MonkeyPatch) -> tuple[list[tuple[str, dict[str, str]]], list[str]]:
    """Each making of the numbers a conversation's fakes are (``json_numbers.fake_numbers``, made with
    ``shared_numbers`` in one pass: ``json_numbers.number_tables``, which both ask) from now on, wherever it is asked,
    with the phase the test was in then and what was made; and the phase, which the test moves."""
    made: list[tuple[str, dict[str, str]]] = []
    phase = ["prepared"]
    real = json_numbers.number_tables

    def counted(entities: Any) -> tuple[dict[str, str], frozenset[str]]:
        found = real(entities)
        made.append((phase[0], found[0]))
        return found

    monkeypatch.setattr(json_numbers, "number_tables", counted)
    return made, phase


@pytest.mark.usefixtures("put_back")
def test_the_numbers_of_a_conversations_fakes_are_made_once_where_its_request_is_prepared(monkeypatch):
    """Task 11's review, M5: the numbers the conversation's fakes are, which every JSON number of its answers' calls is
    read by (condition 7, and a number no restore matched), are made where its request is prepared, off the event loop,
    with its guard's tables (``Engine.ready_guard``), and kept with them (``ConversationScope.numbers``): its answers,
    restored on the event loop up to 64 KiB, read them made, one making for every answer. A value shown to it since has
    them made anew, and so has a Forget, the forgotten value's fake gone from them."""
    made, phase = _numbers_made(monkeypatch)
    mediator, prepared, learnt = _shown("chat", False, {"amount": SHOWN["amount"]})
    phase[0] = "answered"
    for _ in range(3):
        wire = _answer(mediator, prepared, "chat", False, '{"a":2145.1,"limit":10}')
        assert json.loads(_client_args("chat", False, wire)) == {"a": 4500.0, "limit": 10}
    assert [phase for phase, _ in made] == ["prepared"]
    assert AMOUNT_FAKE in made[0][1]
    phase[0] = "prepared"
    more = {"amount": SHOWN["amount"], "phone": SHOWN["phone"]}
    mediator, prepared, learnt = _shown("chat", False, more, mediator=mediator)  # a phone shown since
    phase[0] = "answered"
    wire = _answer(mediator, prepared, "chat", False, '{"a":2145.1,"to":393136976854}')
    assert json.loads(_client_args("chat", False, wire)) == {"a": 4500.0, "to": 393389140233}
    assert [phase for phase, _ in made] == ["prepared", "prepared"]
    assert {AMOUNT_FAKE, "393136976854"} <= made[1][1].keys()
    assert mediator.engine.vault.forget(learnt["amount"].id) is not None
    wire = _answer(mediator, prepared, "chat", False, '{"a":2145.1,"to":393136976854}')
    assert json.loads(_client_args("chat", False, wire)) == {"a": 2145.1, "to": 393389140233}
    assert [phase for phase, _ in made] == ["prepared", "prepared", "answered"]
    assert AMOUNT_FAKE not in made[2][1] and "393136976854" in made[2][1]


def _shared_made(monkeypatch: pytest.MonkeyPatch) -> tuple[list[str], list[str]]:
    """Each making of the numbers two fakes of a conversation or more are (``json_numbers.shared_numbers``, made with
    ``fake_numbers`` in one pass: ``json_numbers.number_tables``, which both ask) from now on, wherever it is asked, by
    the phase the test was in then; and the phase, which the test moves."""
    made: list[str] = []
    phase = ["prepared"]
    real = json_numbers.number_tables

    def counted(entities: Any) -> tuple[dict[str, str], frozenset[str]]:
        made.append(phase[0])
        return real(entities)

    monkeypatch.setattr(json_numbers, "number_tables", counted)
    return made, phase


@pytest.mark.usefixtures("put_back")
@pytest.mark.parametrize("protocol", ["anthropic", "gemini"])
def test_the_numbers_two_fakes_are_are_made_where_the_request_is_prepared(monkeypatch, protocol):
    """Task 13's re-review 1, Minor 1: the numbers two fakes of the conversation or more are
    (``ConversationScope.shared_numbers``), which every number of a call given as an object is read by
    (``NumbersBack.as_written``), are made where its request is prepared, off the event loop, beside the numbers its
    fakes are (``Engine.ready_guard``): its answers, restored on the event loop up to 64 KiB, read them made, one making
    for every answer (some 3 ms for 1,000 entities, 30 ms for 10,000)."""
    made, phase = _shared_made(monkeypatch)
    mediator, prepared, _ = _shown(protocol, False, {"amount": ("DATA", "4500.05", "2145.10")})
    phase[0] = "answered"
    for _ in range(3):
        wire = _answer(mediator, prepared, protocol, False, '{"a":2145.10}')
        assert json.loads(_client_args(protocol, False, wire), parse_float=Decimal) == {"a": Decimal("4500.05")}
    assert made == ["prepared"]


@pytest.mark.usefixtures("switch_off")
@pytest.mark.parametrize("protocol", ["chat", "anthropic"])
def test_until_the_switch_nothing_makes_the_numbers_of_a_conversations_fakes(monkeypatch, protocol):
    """With ``NUMBERS_PUT_BACK`` off no number of a call is put back nor read as a fake by its value: neither its
    request nor its answers make the numbers its fakes are, nor those two of them are (what they cost stays
    0.18.0's)."""
    made, _ = _numbers_made(monkeypatch)
    shared, _ = _shared_made(monkeypatch)
    mediator, prepared, _ = _shown(protocol, False, {"amount": SHOWN["amount"]})
    _answer(mediator, prepared, protocol, False, '{"a":2145.1,"limit":10}')
    assert made == [] and shared == []


def _other_script(number: str) -> str:
    """``number`` written in Arabic-Indic digits, its point as it is."""
    return "".join(chr(0x0660 + int(c)) if c.isdigit() else c for c in number)


@pytest.mark.usefixtures("put_back")
def test_a_value_that_would_not_be_marked_is_never_put_back_as_a_number():
    """The request reads a number of a call the agent sends back by its mark alone: a value that would not mark as
    given back (``marking`` says no: an entry no mark is taken for) stays its fake, refused."""
    mediator = _mediator()
    amount = _learn(mediator.engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE)
    session = mediator.engine.session("one")
    assert (
        NumbersBack(session, [amount], True, lambda entity_id, written: True).written("2145.1", amount.id) == "4500.0"
    )
    assert NumbersBack(session, [amount], True, lambda entity_id, written: False).written("2145.1", amount.id) is None
    assert NumbersBack(session, [amount], False, lambda entity_id, written: True).written("2145.1", amount.id) is None
    assert NumbersBack(session, [], True, lambda entity_id, written: True).written("2145.1", amount.id) is None


@pytest.mark.usefixtures("put_back")
def test_a_secrets_number_is_never_put_back_once_memory_let_go_of_its_entry():
    """N2 of 0.19.0's final review: a server's vault lets an entry go once its conversation's hold lapsed, and
    ``marking`` counts one memory does not hold as one that marks (its mark reads it from the store). The entity the
    conversation holds still says it is a secret: its number stays the fake, as it does with the entry in memory."""
    mediator = _mediator()
    vault = mediator.engine.vault
    secret = _learn(mediator.engine, "DATA", EntityClass.SECRET, AMOUNT, AMOUNT_FAKE)
    amount = _learn(mediator.engine, "DATA", EntityClass.STRUCT, "7300.00", "6187.4")
    session = mediator.engine.session("one")
    marks = marking(vault)
    assert marks is not None
    back = NumbersBack(session, [secret, amount], True, marks)
    assert back.written("2145.1", secret.id) is None  # in memory: a secret marks nothing
    with vault._lock:  # both let go of from memory, as a server's trim does
        vault._by_id.pop(secret.id)
        vault._by_id.pop(amount.id)
    marks = marking(vault)
    assert marks is not None and marks(secret.id, "4500.0")  # out of memory: its mark would decide
    back = NumbersBack(session, [secret, amount], True, marks)
    assert back.written("2145.1", secret.id) is None
    assert back.written("6187.4", amount.id) == "7300.0"  # a strict value's is put back, as before


@pytest.mark.parametrize(
    ("token", "value", "fake", "back"),
    [
        ("2145.1", "4500.00", "2145.1", "4500.0"),
        ("2145.10", "4500.00", "2145.1", "4500.00"),
        ("2145", "4500.00", "2145.1", None),  # another number
        ("2.1451e3", "4500.00", "2145.1", None),  # condition 2: an exponent
        ("+2145.1", "4500.00", "2145.1", None),
        ("02145.1", "4500.00", "2145.1", None),
        (_other_script("2145.1"), "4500.00", "2145.1", None),  # digits of another script
        ("-2145.1", "4500.00", "2145.1", None),  # condition 3: a sign the fake does not have
        ("-2145.1", "-4500.00", "-2145.1", "-4500.0"),  # the fake's sign, the value's own
        ("2145.1", _other_script("4500") + ".00", "2145.1", None),  # a value written in another script
        ("214.5", "850.0", "214.5", None),  # condition 4: 3 digits in the value
        ("9007199254740992", "4539148803436467", "9007199254740992", "4539148803436467"),  # 2^53
        ("9007199254740993", "4539148803436467", "9007199254740993", None),  # condition 5: past 2^53
        ("1234.5678901234567", "4500.00", "1234.5678901234567", None),  # 17 significant digits
        ("0.000000000000001", "4500.00", "0.000000000000001", "4500.000000000000000"),  # a fake of 10^-15
        ("0.0000000000000001", "4500.00", "0.0000000000000001", None),  # condition 5: a fake under 10^-15
        ("7319.500000000000000", "0.000000000000001", "7319.5", "0.000000000000001"),  # a value of 10^-15
        ("7319.5000000000000000", "0.0000000000000001", "7319.5", None),  # condition 5: a value under 10^-15
        ("2145.1", "4500.05", "2145.1", None),  # condition 6: a rounding
        ("2145.10", "4500.05", "2145.1", "4500.05"),
        ("2145.1", "4,500.00", "2,145.1", "4500.0"),  # a value grouped by threes: its plain number
        ("7319", "4500", "7319", "4500"),
        ("7319.0", "4500", "7319", "4500.0"),
    ],
)
def test_comes_back_reads_conditions_2_to_6(token, value, fake, back):
    entity = Entity(id="e", etype="DATA", eclass=EntityClass.STRUCT, original=value, surrogate=fake, counter=0, created=0.0, rule="test")  # fmt: skip
    assert comes_back(token, entity, ()) == back


def test_a_value_too_long_for_a_double_stays_and_reads_nothing_past_it():
    """Condition 5 with a value of 5,000 digits (past what Python reads as an int from a text): it stays, read by its
    length alone."""
    entity = Entity(id="e", etype="DATA", eclass=EntityClass.STRUCT, original="9" * 5000, surrogate="7319", counter=0, created=0.0, rule="test")  # fmt: skip
    assert comes_back("7319", entity, ()) is None


def test_comes_back_reads_a_phones_and_a_cards_digits():
    phone = Entity(id="p", etype="PHONE", eclass=EntityClass.STRUCT, original="+39 338 914 0233", surrogate="+39 313 697 6854", counter=0, created=0.0, rule="test")  # fmt: skip
    land = Entity(id="l", etype="PHONE", eclass=EntityClass.STRUCT, original="06 4455 6677", surrogate="06 9876 5432", counter=0, created=0.0, rule="test")  # fmt: skip
    card = Entity(id="c", etype="CREDIT_CARD", eclass=EntityClass.STRUCT, original="4539 1488 0343 6467", surrogate="4916 3385 0601 2748", counter=0, created=0.0, rule="test")  # fmt: skip
    assert comes_back("393136976854", phone, ()) == "393389140233"
    assert comes_back("3136976854", phone, ()) == "3389140233"
    assert comes_back("393136976854.0", phone, ()) is None  # digits alone, as a phone is marked
    assert comes_back("3931369768", phone, ()) is None
    assert comes_back("698765432", land, ()) is None
    assert comes_back("4916338506012748", card, ()) == "4539148803436467"
    assert comes_back("4916338506012748", card, ("4539148803436467",)) is None  # condition 7


# --- the property -----------------------------------------------------------------------------------------------------


def _decimal(token: str) -> Decimal:
    return Decimal(token)


_SIGNS = [("", ""), ("", ""), ("-", "-"), ("-", ""), ("", "-")]  # the value's and the fake's, mostly alike


@st.composite
def _numbers(draw: st.DrawFn) -> tuple[str, str]:
    """A value and its fake, numbers of strict data mode: the fake of 4 digits or more (restored and reported by its
    value), the value of any size; each with 0 to 3 decimals, none beginning with 0, the two of other numbers; up to 18
    digits before the point, past what a double holds (condition 5); either negative (condition 3: the token's sign is
    the fake's as written, the value is written with its own)."""
    value_sign, fake_sign = draw(st.sampled_from(_SIGNS))

    def number(low: int, sign: str) -> str:
        size = draw(st.sampled_from(["plain", "plain", "plain", "short", "long"]))
        width = draw(
            st.integers(4, 8)
            if size == "plain"
            else st.integers(low, 3)
            if size == "short" and low < 4
            else st.integers(14, 18)
        )
        whole = str(draw(st.integers(10 ** (width - 1), 10**width - 1)))
        decimals = draw(st.text("0123456789", min_size=0, max_size=3))
        return f"{sign}{whole}.{decimals}" if decimals else f"{sign}{whole}"

    value, fake = number(1, value_sign), number(4, fake_sign)
    if abs(Decimal(value)) == abs(Decimal(fake)):
        fake = f"{fake_sign}{int(abs(Decimal(fake))) + 1}"
    return value, fake


@st.composite
def _digits(draw: st.DrawFn, etype: str) -> tuple[str, str]:
    """A phone's or a card's value and its fake, of one layout: a mobile with its country's code, or a landline whose
    number begins with 0 (lost in a JSON number); a card of 16 digits, or of 19 (past 2^53)."""
    mobile = etype == "PHONE" and draw(st.sampled_from([True, True, True, False]))
    length = draw(st.sampled_from([16, 16, 16, 19])) if etype == "CREDIT_CARD" else 0
    width = length - 1 if length else 9 if mobile else 8
    value, fake = (str(draw(st.integers(0, 10**width - 1))).zfill(width) for _ in range(2))
    if fake == value:  # another number: its last digit moved
        fake = fake[:-1] + str((int(fake[-1]) + 1) % 10)

    def laid_out(d: str) -> str:
        if etype == "PHONE":
            return f"+39 3{d[:2]} {d[2:5]} {d[5:]}" if mobile else f"06 {d[:4]} {d[4:]}"
        d = draw(st.sampled_from("3456")) + d
        return " ".join(d[i : i + 4] for i in range(0, length, 4))

    return laid_out(value), laid_out(fake)


def _edited(draw: st.DrawFn, whole: str) -> str:
    """``whole``, digits, with one of them changed, the zeros it then begins with gone."""
    at = draw(st.integers(0, len(whole) - 1))
    digit = str((int(whole[at]) + draw(st.integers(1, 8))) % 10)
    return (whole[:at] + digit + whole[at + 1 :]).lstrip("0") or "0"


@st.composite
def _written(draw: st.DrawFn, fake: str) -> str:
    """How a model writes an amount's ``fake`` in a call: as it is, with zeros after its decimals, with an exponent,
    with the other sign, cut, or edited."""
    sign, plain_fake = ("-", fake[1:]) if fake.startswith("-") else ("", fake)
    whole, _, decimals = plain_fake.partition(".")
    form = draw(st.sampled_from(["as-is", "as-is", "as-is", "zeros", "exponent", "sign", "cut", "edit"]))
    if form == "zeros":
        return f"{sign}{whole}.{decimals}{'0' * draw(st.integers(1, 2))}"
    if form == "exponent":
        digits = whole + decimals
        return f"{sign}{digits[0]}.{digits[1:] or '0'}e{len(whole) - 1}"
    if form == "sign":
        return plain_fake if sign else f"-{plain_fake}"
    if form == "cut":
        cut = f"{whole}.{decimals[:-1]}" if len(decimals) > 1 else whole if decimals else whole[:-1] or "1"
        return f"{sign}{cut}"
    if form == "edit":
        return f"{sign}{_edited(draw, whole)}" + (f".{decimals}" if decimals else "")
    return fake


def _digits_of(etype: str, written: str) -> list[str]:
    """A phone's or a card's ``written`` as the JSON numbers of its digits: with a phone's country's code and without
    it (its national number), each without the zeros it begins with; none of an empty one."""
    keys = [loose_key(written), *((national_key(written, ()) or "",) if etype == "PHONE" else ())]
    return [key.lstrip("0") or "0" for key in keys if key]


@st.composite
def _written_digits(draw: st.DrawFn, etype: str, fake: str) -> str:
    """How a model writes a phone's or a card's ``fake`` in a call as a number: its digits (a phone's with its
    country's code or its national number, a leading 0 lost), as a float, with a sign, with an exponent, cut, or
    edited."""
    digits = draw(st.sampled_from(_digits_of(etype, fake)))
    form = draw(st.sampled_from(["as-is", "as-is", "as-is", "as-is", "float", "sign", "exponent", "cut", "edit"]))
    if form == "float":
        return f"{digits}.0"
    if form == "sign":
        return f"-{digits}"
    if form == "exponent":
        return f"{digits[0]}.{digits[1:] or '0'}e{len(digits) - 1}"
    if form == "cut":
        return digits[:-1] or "1"
    if form == "edit":
        return _edited(draw, digits)
    return digits


def _fake_numbers_of(etype: str, fake: str) -> set[Decimal]:
    """The numbers ``fake`` reads as, without its sign: an amount's value, a phone's or a card's digits."""
    if etype == "DATA":
        return {abs(Decimal(fake))}
    return {Decimal(digits) for digits in _digits_of(etype, fake)}


def _back_for(etype: str, written: str, value: str, fake: str) -> str | None:
    """What ``written``, a JSON number, comes back as by design section 6's table where every condition but 7 held, for
    a phone's or a card's fake: the value's digits for the fake's (a phone's with its country's code, or its national
    number for the fake's); None where it is no form of the fake that comes back."""
    pairs = [(loose_key(fake), loose_key(value))]
    if etype == "PHONE":
        pairs.append((national_key(fake, ()) or "", national_key(value, ()) or ""))
    return next((back for key, back in pairs if key and written == key), None)


@pytest.mark.usefixtures("put_back")
@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture, HealthCheck.filter_too_much])  # fmt: skip
@given(
    etype=st.sampled_from(["DATA", "DATA", "PHONE", "CREDIT_CARD"]),
    data=st.data(),
    protocol=st.sampled_from(PROTOCOLS),
    stream=st.booleans(),
    restart=st.booleans(),
    later=st.booleans(),
    seventh=st.integers(0, 3).map(lambda n: n == 0),
)
def test_a_number_comes_back_equal_in_value_or_stays_the_fake_reported(
    etype, data, protocol, stream, restart, later, seventh
):
    """For random amounts (either sign, up to 18 digits), phones and cards (16 and 19 digits), forms, protocols, a
    restart that lost the conversation's memory, a later turn, and another value of the conversation whose fake is the
    number the value would come back as (condition 7): the number the agent gets is either equal in value to the value,
    the model having written the fake's number, or what the model wrote; one put back is never another fake's number,
    and is kept to be marked as given back, one that stays never is; and one that stays while it reads as the fake's
    number is reported (Task 11's review, M6)."""
    value, fake = data.draw(_numbers() if etype == "DATA" else _digits(etype))
    token = data.draw(_written(fake) if etype == "DATA" else _written_digits(etype, fake))
    mediator = _mediator()
    entity = _learn(mediator.engine, etype, EntityClass.STRUCT, value, fake)
    shown = {"value": value}
    other: Entity | None = None
    if seventh:  # another value whose fake is the number the value would come back as
        if etype == "DATA":
            back = format(abs(Decimal(value)).normalize(), "f")
        else:
            back = _back_for(etype, token, value, fake) or loose_key(value)
        assume(Decimal(back) not in {abs(Decimal(token)), *_fake_numbers_of(etype, fake)})
        other_value = f"{data.draw(st.integers(100_000, 999_999))}.25"
        assume(other_value not in (value, fake))
        other = _learn(mediator.engine, "DATA", EntityClass.STRUCT, other_value, back)
        shown["other"] = other_value
    if restart:
        vault = mediator.engine.vault
        mediator = _mediator(vault=Vault(ROOT_KEY, entities=vault.entities()))
    doc = json.dumps(shown)
    prepared = _prepare(mediator, protocol, _turns(doc), stream=stream)
    session = prepared.session
    assume(prepared.block_reason is None and session is not None and entity.id in session.entity_ids)  # masked
    assert session is not None
    assume(other is None or other.id in session.entity_ids)
    if later:
        prepared = _prepare(mediator, protocol, [*_turns(doc), ("said", "Found it."), ("user", "Pay it.")], stream=stream)  # fmt: skip
    wire = _answer(mediator, prepared, protocol, stream, f'{{"n":{token}}}')
    raw = _client_args(protocol, stream, wire)
    if _objects(protocol, stream):
        written = repr(json.loads(token) * 1.0) if "." in token or "e" in token else token
        got = json.dumps(json.loads(raw)["n"])
    else:
        written = token
        got = re.fullmatch(r'\{"n":(.*)\}', raw).group(1)  # type: ignore[union-attr]
    ctx = prepared.restored_by
    assert ctx is not None
    event(f"{etype}{' beside another fake' if other is not None else ''}")
    if value.startswith("-") or fake.startswith("-"):
        event("a negative value or fake")
    if len(value.lstrip("-").replace(".", "").replace(" ", "")) > 15:
        event("a value past 15 digits")
    if got != written:
        event(f"put back, {etype}")
        assert other is None, (token, got)  # condition 7
        if etype == "DATA":
            assert Decimal(got) == Decimal(value), (token, got)
            assert Decimal(written) == Decimal(fake)
        else:
            assert got == _back_for(etype, written, value, fake), (token, got)
        assert entity.id in ctx.to_mark, (token, got)  # marked before the answer goes out
    else:
        assert entity.id not in ctx.to_mark, (token, got)
        as_fake = abs(Decimal(written)) in _fake_numbers_of(etype, fake)
        if etype == "DATA":
            as_fake = as_fake and len(fake.lstrip("-").replace(".", "").lstrip("0")) >= 4
        if as_fake:
            event("stays, read as the fake")
            assert _reported(prepared).get("n") in ("ambiguous", "number", "digits"), (token, got)
    assert other is None or other.id not in ctx.to_mark
    assert mediator.engine.vault.get(entity.id) is not None
