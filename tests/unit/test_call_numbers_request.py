"""Numbers of a model's calls, the request side (0.19.0's Task 10; design section 6, "Request side, built first"):
every number of a tool call the model wrote, at every depth (arrays, `metadata` and the top level included), is read by
the last step of masking as its plain value, from its token or from Python's float (`4500`, `4500.0` and `4.5e3` are
one; `393389140233.0` is a phone's digits), for the vault's amounts, the conversation's integers of 4 digits, and the
digits of phones and cards in every project (section 4's table). A number put back in an earlier answer and sent back
by the client in whatever layout leaves as its fake, written in its token's place as a plain number; the rest of the
document keeps its bytes, and a model's own `"limit": 2000` is never hidden but where the conversation was shown an
integer 2000 given back."""

from __future__ import annotations

import json
from typing import Any

import pytest

from latet.engine.json_numbers import from_float, plain
from latet.engine.masker import MaskReport
from latet.engine.types import EntityClass, SlotKind
from latet.gateway import mediate
from latet.gateway.mediate import Mediator
from latet.gateway.prepared import Prepared
from latet.gateway.routes import Upstream
from latet.protocols.base import BodyScan, map_json_values, plain_number

from .test_conversation_loose import ANTHROPIC, BEARER, GEMINI, GPT, OPENAI, PROTOCOLS, _whole_answer
from .test_given_back import AMOUNT, AMOUNT_FAKE, CODE, CODE_FAKE, DOC, Turn, _body, _given, _mediator
from .test_unmask_checked import PHONE, _learn

PHONE_FAKE = "+39 348 8641092"
PHONE_DIGITS, PHONE_FAKE_DIGITS = "393475551234", "393488641092"  # with the country's code
NATIONAL, NATIONAL_FAKE = "3475551234", "3488641092"
PLACE = "@@number@@"  # where a test writes a number's token by hand in a request's body


# --- the reading of a number ---------------------------------------------------------------------------------------


def _digits(zero: int, digits: str) -> str:
    """``digits`` in the script whose zero is ``zero`` (`0x0660`, the Arabic-Indic digits)."""
    return "".join(chr(zero + int(d)) for d in digits)


@pytest.mark.parametrize(
    ("token", "value"),
    [
        ("4500", "4500"),
        ("4500.0", "4500"),
        ("4500.00", "4500"),
        ("2145.10", "2145.1"),
        ("-2145.1", "-2145.1"),
        ("0.5", "0.5"),
        ("0", "0"),
    ],
)
def test_a_plain_tokens_value(token, value):
    assert plain(token) == value


@pytest.mark.parametrize(
    "token",
    [
        "4.5e3",
        "4500.",
        ".5",
        "04500",
        "+4500",
        "4,500.00",
        "4 500",
        " 4500",
        "4500 ",
        "NaN",
        "Infinity",
        "-Infinity",
        "",
        "-",
        _digits(0x0660, "4500"),  # Arabic-Indic digits: a value of another script is no plain token
        _digits(0xFF10, "4500"),  # full-width digits
        "4" + _digits(0x0660, "500"),
    ],
)
def test_a_token_that_is_not_plain(token):
    assert plain(token) is None


def test_4500_4500_0_and_4_5e3_are_one():
    """Read from its token or from Python's float, the exponent applied and the zeros that end its decimals gone."""
    assert from_float(4.5e3) == "4500.0" and from_float(4500.0) == "4500.0"
    assert {plain("4500"), plain("4500.0"), plain(from_float(4.5e3)), plain(from_float(float("4.5E+3")))} == {"4500"}
    assert from_float(1e20) == "100000000000000000000"
    assert from_float(1.5e-07) == "0.00000015"
    assert plain(from_float(float("nan"))) is None and plain(from_float(float("inf"))) is None


def test_393389140233_0_is_the_phone():
    """An integral float reads as digits too: a phone's number sent back as a float is its digits."""
    assert plain(from_float(393389140233.0)) == "393389140233"
    assert plain(from_float(3.93389140233e11)) == "393389140233"


# --- a request of each protocol whose call holds a number written by hand -------------------------------------------


def _route(protocol: str) -> tuple[Upstream, str, dict[str, str]]:
    if protocol == "anthropic":
        return ANTHROPIC, "/anthropic/v1/messages", {"x-api-key": "sk-ant-api-test"}
    if protocol == "gemini":
        return GEMINI, "/gemini/v1beta/models/gemini-3-pro:generateContent", {"x-goog-api-key": "AIzaSyFAKE"}
    path = "/openai/v1/chat/completions" if protocol == "chat" else "/openai/v1/responses"
    return OPENAI, path, BEARER


def _key(session: str) -> str:
    """The conversation a request of ``_send`` names (its `session-id` header)."""
    return f"session-id:{session}"


def _send(mediator: Mediator, protocol: str, turns: list[Turn], token: str = "", session: str = "calls") -> Prepared:
    """A request of ``protocol`` holding ``turns``, ``PLACE`` (a string in a call's arguments) written as ``token``, as
    the client wrote it: in an object's body (Anthropic's, Gemini's) as JSON, in the arguments' text (chat completions,
    Responses) as the arguments' JSON within it. Its conversation is ``_key(session)``."""
    raw = json.dumps(_body(protocol, turns))
    if token:
        quoted = json.dumps(PLACE)
        if protocol in ("anthropic", "gemini"):
            raw = raw.replace(quoted, token)
        else:  # inside the arguments' text, itself a string of the body
            raw = raw.replace(json.dumps(quoted)[1:-1], json.dumps(token)[1:-1])
    route, path, headers = _route(protocol)
    prepared = mediator.prepare(route, "POST", path, {**headers, "session-id": session}, raw.encode())
    assert prepared.block_reason is None, prepared.block_reason
    return prepared


def _calls(protocol: str, prepared: Prepared) -> list[Any]:
    """The arguments of each tool call of a request as it left, read as JSON."""
    body = json.loads(prepared.body)
    if protocol == "anthropic":
        blocks = [b for m in body["messages"] if isinstance(m["content"], list) for b in m["content"]]
        return [b["input"] for b in blocks if b.get("type") == "tool_use"]
    if protocol == "chat":
        calls = [c for m in body["messages"] for c in m.get("tool_calls") or ()]
        return [json.loads(c["function"]["arguments"]) for c in calls]
    if protocol == "responses":
        return [json.loads(i["arguments"]) for i in body["input"] if i.get("type") == "function_call"]
    parts = [p for c in body["contents"] for p in c["parts"]]
    return [p["functionCall"]["args"] for p in parts if "functionCall" in p]


def _raw_arguments(protocol: str, prepared: Prepared) -> list[str]:
    """The arguments' texts of a request's calls as they left (chat completions, Responses)."""
    body = json.loads(prepared.body)
    if protocol == "chat":
        return [c["function"]["arguments"] for m in body["messages"] for c in m.get("tool_calls") or ()]
    return [i["arguments"] for i in body["input"] if i.get("type") == "function_call"]


def _masked(mediator: Mediator, text: str, session: str = "calls", **options: Any) -> str:
    engine = mediator.engine
    return mediator.mask_value(
        text, SlotKind.TOOL_INPUT, engine.session(session), MaskReport(), from_model=True, json_mode=True, **options
    ).text


def _shown(mediator: Mediator, *values: tuple[str, str], sessions: tuple[str, ...] = ("calls", _key("calls"))) -> None:
    """``values`` given back before (marked) and shown to the conversations of ``sessions``."""
    learnt = _given(mediator, *values)
    for session in sessions:
        mediator.engine.show(mediator.engine.session(session), [e.id for e in learnt])


# --- a number put back, sent back in each layout, on each protocol --------------------------------------------------


LAYOUTS = {
    "python": "4500.0",  # an integral float, as Python's json writes it
    "javascript": "4500",  # as JavaScript's JSON.stringify and Go's encoding/json write it
    "as given back": "4500.00",
    "exponent": "4.5e3",
    "exponent signed": "4.5E+3",
    "exponent of the whole": "45e2",
    "string": json.dumps(AMOUNT),
}


def _put_back(mediator: Mediator, protocol: str) -> None:
    """The earlier turn: a tool's result shows the amount (as its fake), the model calls `pay` with the fake, and the
    answer puts the amount back, marked as the gateway marks it."""
    amount = _learn(mediator.engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE)
    asked: list[Turn] = [("user", "Pay the invoice."), ("call", ("invoice", "{}")), ("result", DOC)]
    first = _send(mediator, protocol, asked)
    assert AMOUNT not in first.body.decode() and AMOUNT_FAKE in first.body.decode()
    _, args = _whole_answer(mediator, first, protocol, "Paying.", json.dumps({"amount": AMOUNT_FAKE}))
    assert args == {"amount": AMOUNT}
    assert mediator.engine.vault.mark([amount.id]) == [amount.id]


@pytest.mark.parametrize("layout", list(LAYOUTS))
@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_number_put_back_leaves_as_its_fake_on_each_protocol(protocol, layout):
    mediator = _mediator()
    _put_back(mediator, protocol)
    turns: list[Turn] = [
        ("user", "Pay the invoice."),
        ("call", ("invoice", "{}")),
        ("result", DOC),
        ("call", ("pay", json.dumps({"amount": PLACE, "invoice": CODE}))),
        ("result", "Paid."),
        ("user", "Thanks."),
    ]
    sent = _send(mediator, protocol, turns, LAYOUTS[layout])
    assert "4500" not in sent.body.decode()
    fake = AMOUNT_FAKE if layout == "string" else float(AMOUNT_FAKE)
    assert _calls(protocol, sent)[1]["amount"] == fake


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_every_number_at_every_depth(protocol):
    """Arrays, a wrapper's keys (`metadata`, `output`), an object in an array in an array: each number is read."""
    mediator = _mediator()
    _shown(mediator, (AMOUNT, AMOUNT_FAKE))
    args = {
        "amount": PLACE,
        "metadata": {"amount": 4500.0},
        "output": 4500,
        "rows": [[4500.0, 7], {"total": 4.5e3}],
        "isError": 4500,
    }
    sent = _send(mediator, protocol, [("user", "Go."), ("call", ("pay", json.dumps(args))), ("result", "ok")], "4500")
    assert "4500" not in sent.body.decode()
    fake = float(AMOUNT_FAKE)
    assert _calls(protocol, sent)[0] == {
        "amount": fake,
        "metadata": {"amount": fake},
        "output": fake,
        "rows": [[fake, 7], {"total": fake}],
        "isError": fake,
    }


@pytest.mark.parametrize("document", ["4500.0", "[4500, 1]", '[{"metadata": [4.5e3]}]'])
def test_a_documents_top_level_numbers(document):
    mediator = _mediator()
    _shown(mediator, (AMOUNT, AMOUNT_FAKE))
    assert _masked(mediator, document) == document.replace("4500.0", AMOUNT_FAKE).replace("4500", AMOUNT_FAKE).replace(
        "4.5e3", AMOUNT_FAKE
    )


@pytest.mark.parametrize("token", ["4500", "4500.0", "4500.00", "4.5e3", "4.5E+3", "45e2", "4500.000"])
def test_each_layout_of_4500_is_one(token):
    """The conversation's amount 4500.00 (an integer once its zeros are gone: read for the conversation's), and the
    vault's 1234.50 (an amount, read in any conversation), in each layout."""
    mediator = _mediator()
    _shown(mediator, (AMOUNT, AMOUNT_FAKE))
    _given(mediator, ("1234.50", "8812.40"))
    assert json.loads(_masked(mediator, f'{{"amount": {token}}}')) == {"amount": float(AMOUNT_FAKE)}
    for other in ("1234.5", "1234.50", "1.2345e3", "12345e-1"):
        assert json.loads(_masked(mediator, f'{{"a": {other}}}', session="other")) == {"a": 8812.4}


def test_the_conversations_integers_alone():
    """An amount whose plain value is an integer of 4 digits, written as an integer (`4500`), is read for the
    conversation's entries alone: another conversation's call keeps its 4500 (`2000.00` once given back does not hide
    the plain `2000` of others). Written with a point or an exponent (`4500.0`, `4.5e3`, `4500.00`) it is an amount by
    its token, the vault's, hidden in any conversation (Task 11's review 1: ``plain_number`` keeps the point)."""
    mediator = _mediator()
    _shown(mediator, (AMOUNT, AMOUNT_FAKE), sessions=("mine",))
    document = '{"amount": 4500}'
    assert _masked(mediator, document, session="other") == document
    for token in ("4500.0", "4.5e3", "4500.00"):
        hidden = json.loads(_masked(mediator, f'{{"amount": {token}}}', session="other"))
        assert hidden == {"amount": float(AMOUNT_FAKE)}


@pytest.mark.parametrize(
    ("token", "reading"),
    [
        ("4500", "4500"),
        ("-4500", "-4500"),
        ("4500.0", "4500.0"),
        ("4500.00", "4500.0"),
        ("4.5e3", "4500.0"),
        ("45E2", "4500.0"),
        ("-4500.0", "-4500.0"),
        ("4500.05", "4500.05"),
        ("1e+22", "10000000000000000000000.0"),
        ("4_500", None),
        (" 4500 ", None),
        ("+4500", None),
        ("".join(chr(0x0660 + int(d)) for d in "4500"), None),  # Arabic-Indic digits
        ("NaN", None),
        ("1e999", None),
    ],
)
def test_plain_number_reads_a_json_token_alone_and_keeps_its_point(token, reading):
    """``plain_number`` reads a JSON number's token alone (Task 10's review minor 3: Python's float took `4_500`,
    blanks, `+` and digits of other scripts), and one written with a point or an exponent keeps a point: an amount by
    its token (Task 11's review 1)."""
    assert plain_number(token) == reading


def test_a_models_own_limit_of_2000_is_never_hidden():
    """A model's own `"limit": 2000` stays, the vault's `2000.00` given back and another conversation's integer 2000
    given back notwithstanding; once a conversation was shown an integer 2000 given back, it is that integer there.
    Written with a point or an exponent (`2000.0`, `2e3`, `2000.00`) it is an amount by its token, the vault's: the
    `2000.00` given back hides it in any conversation, as it does in a model's text (Task 11's review 1)."""
    mediator = _mediator()
    engine = mediator.engine
    amount, integer = _given(mediator, ("2000.00", "7391.52"), ("2000", "7319"))
    engine.show(engine.session("other"), [amount.id, integer.id])
    document = '{"limit": 2000, "page": 1}'
    assert _masked(mediator, document, session="mine") == document
    for token in ("2000.0", "2e3", "2000.00"):
        hidden = json.loads(_masked(mediator, f'{{"limit": {token}, "page": 1}}', session="mine"))
        assert hidden == {"limit": 7391.52, "page": 1}
    engine.show(engine.session("shown"), [integer.id])
    assert json.loads(_masked(mediator, document, session="shown")) == {"limit": 7319, "page": 1}


@pytest.mark.parametrize("protocol", ["anthropic", "gemini"])
def test_a_models_own_limit_of_2000_is_never_hidden_in_an_objects_call(protocol):
    mediator = _mediator()
    engine = mediator.engine
    amount, integer = _given(mediator, ("2000.00", "7391.52"), ("2000", "7319"))
    engine.show(engine.session("other"), [amount.id, integer.id])
    turns: list[Turn] = [("user", "Go."), ("call", ("list", json.dumps({"limit": PLACE}))), ("result", "ok")]
    for token, limit in (("2000", 2000), ("2000.0", 7391.52), ("2e3", 7391.52)):  # a point: the vault's amount
        assert _calls(protocol, _send(mediator, protocol, turns, token, session="mine"))[0] == {"limit": limit}


def test_the_rest_of_the_document_keeps_its_bytes():
    """Only the hidden number's token changes, written as a plain number; the other numbers are as written, the blanks
    and the order too. A document the step hides nothing in is the client's, byte for byte."""
    mediator = _mediator()
    _shown(mediator, (AMOUNT, AMOUNT_FAKE))
    document = (
        '{ "amount" : 4500.00,\n  "limit": 2000, "rate": 1.50, "big": 1E2, "tiny": 1e-7,'
        ' "list": [ 1.0, 2, -0.0 ], "note": "keep", "flag": true, "none": null }'
    )
    assert _masked(mediator, document) == document.replace("4500.00", AMOUNT_FAKE)
    untouched = document.replace("4500.00", "4501.00")
    assert _masked(mediator, untouched) == untouched
    for protocol in ("chat", "responses"):
        turns: list[Turn] = [("user", "Go."), ("call", ("pay", json.dumps(PLACE))), ("result", "ok")]
        sent = _send(mediator, protocol, turns, document)
        assert _raw_arguments(protocol, sent) == [document.replace("4500.00", AMOUNT_FAKE)]
    # A code of the document hidden too: each written in its token's place, the rest as it came (an escape too).
    _shown(mediator, (CODE, CODE_FAKE))
    both = document.replace('"keep"', f'"{CODE}", "caf\\u00e9": "\\u00e8"')
    assert _masked(mediator, both) == both.replace("4500.00", AMOUNT_FAKE).replace(CODE, CODE_FAKE)


@pytest.mark.parametrize("protocol", ["anthropic", "gemini"])
def test_an_objects_other_numbers_keep_their_values(protocol):
    mediator = _mediator()
    _shown(mediator, (AMOUNT, AMOUNT_FAKE))
    args = {"amount": PLACE, "count": 3, "rate": 1.5, "big": 10**20, "list": [1.0, 2]}
    sent = _send(mediator, protocol, [("user", "Go."), ("call", ("pay", json.dumps(args))), ("result", "ok")], "4500.0")
    found = _calls(protocol, sent)[0]
    assert found == {"amount": float(AMOUNT_FAKE), "count": 3, "rate": 1.5, "big": 10**20, "list": [1.0, 2]}
    assert isinstance(found["count"], int) and isinstance(found["big"], int) and isinstance(found["list"][0], float)


def test_in_place_puts_a_number_in_its_tokens_place():
    """``map_json_values``'s ``in_place``: a document keeps the rest of its bytes, each value or key that changed written
    in its token's place (a number as a JSON number where it is one, else as a string), escapes and blanks as they came;
    one that gives a key twice is written anew, compactly, as any document is."""
    document = '{"a": 4500.00, "b": "x\\u00e9",\n "c": [1e2, 4500, "4500"], "d": {"e": -0.0}}'

    def numbers(text: str, _path: str, number: bool) -> str:
        return "9974.76" if number and float(text) == 4500 else text

    assert map_json_values(document, numbers, True, in_place=True) == (
        '{"a": 9974.76, "b": "x\\u00e9",\n "c": [1e2, 9974.76, "4500"], "d": {"e": -0.0}}'
    )
    assert (
        map_json_values(document, numbers, True)
        == '{"a":9974.76,"b":"x\u00e9","c":[100.0,9974.76,"4500"],"d":{"e":-0.0}}'
    )

    def both(text: str, path: str, number: bool) -> str:
        return numbers(text, path, number) if number else text.upper()

    def keys(key: str, _path: str, _others: str) -> str:
        return "A" if key == "a" else key

    assert map_json_values(document, both, True, keys, in_place=True) == (
        '{"A": 9974.76, "b": "X\u00c9",\n "c": [1e2, 9974.76, "4500"], "d": {"e": -0.0}}'
    )
    assert map_json_values(document, both, False, in_place=True) == (
        '{"a": 4500.00, "b": "X\u00c9",\n "c": [1e2, 4500, "4500"], "d": {"e": -0.0}}'
    )
    assert map_json_values(document, lambda t, _p, n: "a word" if n else t, True, in_place=True) == (
        '{"a": "a word", "b": "x\\u00e9",\n "c": ["a word", "a word", "4500"], "d": {"e": "a word"}}'
    )
    repeated = '{"a": 4500, "a": 4500}'
    assert map_json_values(repeated, numbers, True, in_place=True) == '{"a":9974.76}'
    assert map_json_values(document, lambda t, _p, _n: t, True, in_place=True) is document


# --- phones and cards, in every project ----------------------------------------------------------------------------


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_phones_mark_is_read_in_every_project(protocol):
    """A phone given back as digits is read as a JSON number of a model's call where the step's other kinds are not
    (a project without strict data mode): its digits with its country's code, as an integral float, its national
    number, under a wrapper's key and in arrays."""
    mediator = _mediator(profile="balanced")
    phone = _learn(mediator.engine, "PHONE", EntityClass.PII, PHONE, PHONE_FAKE)
    mediator.engine.vault.mark([phone.id])
    assert not mediator.engine.last_step.step_open(mediator.engine.session("calls"))
    args = {"to": PLACE, "metadata": {"to": float(PHONE_DIGITS)}, "list": [[int(NATIONAL)]], "count": 2}
    turns: list[Turn] = [("user", "Text her."), ("call", ("sms", json.dumps(args))), ("result", "sent")]
    sent = _send(mediator, protocol, turns, f"{PHONE_DIGITS}.0")
    assert PHONE_DIGITS not in sent.body.decode() and NATIONAL not in sent.body.decode()
    assert _calls(protocol, sent)[0] == {
        "to": int(PHONE_FAKE_DIGITS),
        "metadata": {"to": int(PHONE_FAKE_DIGITS)},
        "list": [[int(NATIONAL_FAKE)]],
        "count": 2,
    }


def test_a_phones_mark_at_a_documents_top_level():
    mediator = _mediator(profile="balanced")
    phone = _learn(mediator.engine, "PHONE", EntityClass.PII, PHONE, PHONE_FAKE)
    mediator.engine.vault.mark([phone.id])
    assert _masked(mediator, PHONE_DIGITS) == PHONE_FAKE_DIGITS
    assert _masked(mediator, f"[{PHONE_DIGITS}.0, 1]") == f"[{PHONE_FAKE_DIGITS}.0, 1]"  # its point kept


def test_a_phone_not_marked_and_strict_data_mode_off_leave_the_call_as_it_is():
    """No mark in the vault: the call's numbers are not even read, and its bytes are the client's."""
    mediator = _mediator(profile="balanced")
    _learn(mediator.engine, "PHONE", EntityClass.PII, PHONE, PHONE_FAKE)
    document = f'{{"to": {PHONE_DIGITS}.0 }}'
    assert _masked(mediator, document) == document


# --- what is kept, and what the person typed -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "fake", "document", "hidden"),
    [
        (AMOUNT, AMOUNT_FAKE, '{"amount": 4.5e3}', '{"amount": 9974.76}'),
        ("1.234,50", "8.812,40", '{"amount": 1234.5}', '{"amount": 8812.40}'),  # its fake as a text would break it
    ],
)
def test_a_call_kept_as_it_left_is_read_for_its_numbers_once_marked(value, fake, document, hidden):
    """A model's call masked before its amount was given back is kept as it left (``given``); once the amount is
    marked, the same call is read again value by value, its number too, written as a plain number."""
    mediator = _mediator()
    amount = _learn(mediator.engine, "DATA", EntityClass.STRUCT, value, fake)
    _given(mediator, ("BKR-4410-2981", "QTP-9921-0047"))  # a mark of another value: the step reads
    mediator.engine.show(mediator.engine.session("calls"), [amount.id])
    assert _masked(mediator, document) == document
    assert mediator.engine.vault.mark([amount.id]) == [amount.id]
    assert _masked(mediator, document) == hidden


def test_a_kept_reading_of_a_document_without_its_numbers_is_never_reused_for_a_call():
    """The same document read first where its numbers are no call's (a tool's result, read and kept with nothing
    written), then as the model's call in the same conversation: its number is hidden there."""
    mediator = _mediator(profile="balanced")
    engine = mediator.engine
    _shown(mediator, (AMOUNT, AMOUNT_FAKE), ("BKR-4410-2981", "QTP-9921-0047"), sessions=("calls",))
    session = engine.session("calls")
    assert engine.last_step.step_open(session)
    document = '{"amount": 4500.0, "ref": "BKR-4410-2981"}'
    result = mediator.mask_value(document, SlotKind.TOOL_RESULT, session, MaskReport(), json_mode=True).text
    assert json.loads(result) == {"amount": 4500.0, "ref": "QTP-9921-0047"}
    assert json.loads(_masked(mediator, document)) == {"amount": float(AMOUNT_FAKE), "ref": "QTP-9921-0047"}


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_an_amount_the_person_typed_stays_in_the_calls_after_it(protocol):
    """`Yes, pay 4500.00`: the model's call after the person's text keeps the amount as a number too; a call before it
    is hidden."""
    mediator = _mediator()
    _shown(mediator, (AMOUNT, AMOUNT_FAKE), sessions=(_key("typed"),))
    before = json.dumps({"amount": 4500.0, "draft": True})
    turns: list[Turn] = [
        ("user", "Check the invoice."),
        ("call", ("draft", before)),
        ("result", "drafted"),
        ("user", f"Yes, pay {AMOUNT}."),
        ("call", ("pay", json.dumps({"amount": PLACE}))),
        ("result", "paid"),
    ]
    sent = _send(mediator, protocol, turns, "4500.0", session="typed")
    calls = _calls(protocol, sent)
    assert calls[0] == {"amount": float(AMOUNT_FAKE), "draft": True}
    assert calls[1] == {"amount": 4500.0}


def test_a_websocket_turns_call_numbers():
    """A Codex WebSocket turn: a function call's arguments and a shell call's action are read as the HTTP request's."""
    mediator = _mediator()
    _shown(mediator, (AMOUNT, AMOUNT_FAKE), sessions=("ws:numbers",))
    items = [
        {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Go."}]},
        {"type": "function_call", "call_id": "call_1", "name": "pay", "arguments": '{"amount": 4500.0}'},
        {"type": "function_call_output", "call_id": "call_1", "output": "ok"},
        {
            "type": "local_shell_call",
            "call_id": "call_2",
            "action": {"type": "exec", "command": ["ls"], "timeout_ms": 4500},
        },
        {"type": "local_shell_call_output", "call_id": "call_2", "output": "ok"},
    ]
    frame = json.dumps({"type": "response.create", "model": GPT, "input": items})
    sent, prepared = mediator.mask_ws_frame(frame, mediator.engine.session("ws:numbers"), OPENAI)
    assert prepared is not None and prepared.block_reason is None
    out = json.loads(sent)["input"]
    assert out[1]["arguments"] == f'{{"amount": {AMOUNT_FAKE}}}'
    assert out[3]["action"] == {"type": "exec", "command": ["ls"], "timeout_ms": float(AMOUNT_FAKE)}


def test_a_gemini_streamed_numbers_value_sent_back():
    """Vertex's streamed arguments (`partialArgs`), sent back as they came: a piece's `numberValue` is read as a call's
    number."""
    mediator = _mediator()
    _shown(mediator, (AMOUNT, AMOUNT_FAKE))
    pieces = [{"jsonPath": "$.amount", "numberValue": 4500.0}, {"jsonPath": "$.count", "numberValue": 2}]
    contents = [
        {"role": "user", "parts": [{"text": "Go."}]},
        {"role": "model", "parts": [{"functionCall": {"name": "pay", "partialArgs": pieces}}]},
        {"role": "user", "parts": [{"functionResponse": {"name": "pay", "response": {"ok": True}}}]},
    ]
    route, path, headers = _route("gemini")
    raw = json.dumps({"contents": contents}).encode()
    sent = mediator.prepare(route, "POST", path, {**headers, "session-id": "calls"}, raw)
    assert sent.block_reason is None and "4500" not in sent.body.decode()
    out = json.loads(sent.body)["contents"][1]["parts"][0]["functionCall"]["partialArgs"]
    assert out == [
        {"jsonPath": "$.amount", "numberValue": float(AMOUNT_FAKE)},
        {"jsonPath": "$.count", "numberValue": 2},
    ]


def test_a_scans_numbers_and_where_they_stand():
    """Each protocol's call objects give their numbers (never a bool), each after the slots read before it; the tools'
    slots read first move them (``BodyScan.first``), a WebSocket turn's inner response too (``scan_turn``)."""
    from latet.protocols import anthropic, openai_responses

    body = {
        "tools": [{"name": "pay", "description": "Pays an invoice.", "input_schema": {"type": "object"}}],
        "messages": [
            {"role": "user", "content": "Pay it."},
            {
                "role": "assistant",
                "content": [
                    {"type": "tool_use", "id": "t1", "name": "pay", "input": {"a": 1, "b": [2.5, True], "c": "x"}}
                ],
            },
        ],
    }
    scan = anthropic.scan_request(body)
    tools = BodyScan()
    from latet.protocols.base import definitions

    definitions(body["tools"], tools)
    scan.first(tools)
    assert [(n.path, n.get()) for n in scan.numbers] == [("a", 1), ("b[]", 2.5)]
    at = next(i for i, s in enumerate(scan.slots) if s.get() == "x")
    assert {n.at for n in scan.numbers} == {at + 1}
    frame = {
        "type": "response.create",
        "input": [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": "a"}]}],
        "response": {
            "input": [
                {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "b"}]},
                {"type": "local_shell_call", "call_id": "c", "action": {"type": "exec", "timeout_ms": 10}},
            ]
        },
    }
    turn = openai_responses.scan_turn(frame)
    [number] = turn.numbers
    assert number.get() == 10 and number.at == len(turn.slots)


def test_an_image_read_before_a_call_keeps_the_calls_number_after_the_persons_text():
    """An image's text is put among the slots where the image stands: a call's number after it stands after the
    person's text after the image still, which typed its amount (``NumberRef.at`` moved with it)."""
    from latet.vision.masking import ImageMasking

    from ..fake_ocr import FakeOcr

    mediator = _mediator()
    reader = FakeOcr()
    mediator.vision = ImageMasking(reader)
    mediator.ocr = True
    _shown(mediator, (AMOUNT, AMOUNT_FAKE), sessions=(_key("typed"),))
    image = {"type": "base64", "media_type": "image/png", "data": reader.screenshot(["Receipt"])}
    turns: list[Turn] = [("user", f"Pay {AMOUNT}."), ("call", ("pay", '{"amount": 4500.0}')), ("result", "paid")]
    body = _body("anthropic", turns)
    body["messages"][0]["content"] = [{"type": "image", "source": image}, {"type": "text", "text": f"Pay {AMOUNT}."}]
    route, path, headers = _route("anthropic")
    sent = mediator.prepare(route, "POST", path, {**headers, "session-id": "typed"}, json.dumps(body).encode())
    assert sent.block_reason is None, sent.block_reason
    assert _calls("anthropic", sent) == [{"amount": 4500.0}]


def test_a_streamed_pieces_values_read_as_before():
    """A piece's `stringValue` that is no text is still said unreadable, a `numberValue` that is no number is no call's
    number (and reads nothing else)."""
    from latet.protocols import gemini

    pieces = [{"jsonPath": "$.n", "numberValue": "x"}, {"jsonPath": "$.a", "stringValue": 5}]
    body = {"contents": [{"role": "model", "parts": [{"functionCall": {"name": "f", "partialArgs": pieces}}]}]}
    scan = gemini.scan_request(body)
    assert scan.numbers == [] and scan.unreadable == ["a tool call's input that is not text"]


def test_a_calls_reading_kept_with_the_gate_shut_is_read_again_once_it_opens():
    """The vault's amount `1234.50` is read in a call where the step's gate is open alone; the call read (and kept, with
    nothing written) while it was shut is read again once the conversation is shown a strict value."""
    mediator = _mediator(profile="balanced")
    engine = mediator.engine
    _given(mediator, ("1234.50", "8812.40"))
    session = engine.session("gate")
    assert not engine.last_step.step_open(session) and engine.last_step.step_reads(session)
    document = '{"amount": 1234.5, "rows": [{"total": 1.2345e3}]}'
    assert _masked(mediator, document, session="gate") == document
    code = _learn(engine, "DATA", EntityClass.STRUCT, "BKR-4410-2981", "QTP-9921-0047")
    engine.show(session, [code.id])
    assert engine.last_step.step_open(session)
    assert _masked(mediator, document, session="gate") == '{"amount": 8812.40, "rows": [{"total": 8812.40}]}'


def _parsed(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Each JSON document the mediator parses from now on (``map_json_values``), by its text."""
    seen: list[str] = []
    real = mediate.map_json_values

    def counted(raw: str, *args: Any, **options: Any) -> str:
        seen.append(raw)
        return real(raw, *args, **options)

    monkeypatch.setattr(mediate, "map_json_values", counted)
    return seen


USUAL = '{"file_path": "src/pkg/module_7.py", "offset": 127, "limit": 2000, "replace_all": false, "timeout": 120000}'


def test_a_kept_call_read_again_with_the_same_key_is_not_parsed(monkeypatch):
    """Strict data mode off and a phone given back as digits (the step reads, its gate shut): a model's call kept as it
    left, read once with nothing written, is not parsed again on the next request (a keyed hash of its text and a
    lookup, as a text kept whole)."""
    mediator = _mediator(profile="balanced")
    phone = _learn(mediator.engine, "PHONE", EntityClass.PII, PHONE, PHONE_FAKE)
    mediator.engine.vault.mark([phone.id])
    session = mediator.engine.session("calls")
    assert mediator.engine.last_step.step_reads(session) and not mediator.engine.last_step.step_open(session)
    assert _masked(mediator, USUAL) == USUAL  # new
    assert _masked(mediator, USUAL) == USUAL  # kept: read value by value, nothing written
    seen = _parsed(monkeypatch)
    for _ in range(3):
        assert _masked(mediator, USUAL) == USUAL
    assert seen == []


@pytest.mark.parametrize("change", ["a new mark", "the conversation shown an entry", "the gate opening"])
def test_a_kept_call_is_read_again_once_its_key_moves(monkeypatch, change):
    """The same call, kept and read with nothing written (then not parsed again), is read again once what decides the
    step's answer moved: a value given back since (a new mark), the conversation shown an integer given back, the
    step's gate opened (a strict value shown to the conversation)."""
    mediator = _mediator(profile="balanced" if change == "the gate opening" else "max")
    engine = mediator.engine
    session = engine.session("calls")
    if change == "a new mark":
        entry = _learn(engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE)
        _given(mediator, ("BKR-4410-2981", "QTP-9921-0047"))  # a mark of another value: the step reads
        engine.show(session, [entry.id])
        document, hidden = '{"amount": 4.5e3, "page": 1}', '{"amount": 9974.76, "page": 1}'
    elif change == "the conversation shown an entry":
        (entry,) = _given(mediator, ("2000", "7319"))
        document, hidden = '{"limit": 2000, "page": 1}', '{"limit": 7319, "page": 1}'
    else:
        _given(mediator, ("1234.50", "8812.40"))
        entry = _learn(engine, "DATA", EntityClass.STRUCT, "BKR-4410-2981", "QTP-9921-0047")  # a strict value
        document, hidden = '{"amount": 1234.5, "page": 1}', '{"amount": 8812.40, "page": 1}'
        assert not engine.last_step.step_open(session)
    for _ in range(2):  # new, then kept: read, nothing written
        assert _masked(mediator, document) == document
    seen = _parsed(monkeypatch)
    assert _masked(mediator, document) == document
    assert seen == []  # the same key: not parsed
    if change == "a new mark":
        assert engine.vault.mark([entry.id]) == [entry.id]
    else:  # an integer given back, or a strict value (the gate opens): shown to the conversation
        engine.show(session, [entry.id])
    assert engine.last_step.step_open(session)
    assert _masked(mediator, document) == hidden
    assert seen
