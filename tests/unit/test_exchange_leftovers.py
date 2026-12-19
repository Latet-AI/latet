"""The report on the exchange (plan 2's Task 10b; design section 6, revision items 17 and 18): what the guard found in
each block of a conversation's answer (``Prepared.checked``) goes on the exchange: counts by reason in its summary
(``leftovers``) and its flag (``leftover``), the same counts on its event, and each place in its detail as offsets in the
text as written (``response.leftovers``, a tool call's ``leftovers``), mapped onto the text restored as the dashboard
shows it, a forget since or not. A block that could not be checked is reported `not-checked`, never clean. The plugin's
``rehydrate`` answers the counts and records an observation for a tool input with a place. No value, fake or text
reaches a log line."""

from __future__ import annotations

import asyncio
import json
import logging
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest

from latet.api.rest import _stats_of, restore_detail
from latet.bridge.api import Bridge
from latet.config import Config, IdentityConfig
from latet.engine import json_numbers
from latet.engine.build import build
from latet.engine.guard import Place
from latet.engine.types import EntityClass
from latet.engine.vault import Vault
from latet.events import exchange_event
from latet.gateway.app import GatewayConfig, create_app
from latet.gateway.mediate import Mediator
from latet.gateway.recorder import Recorder, placed
from latet.protocols.rewrite import Checked, leftover_counts
from latet.storage.exchanges import ExchangeStore

from ..conftest import ROOT_KEY
from .test_conversation_loose import (
    AMOUNT,
    AMOUNT_FAKE,
    ANTHROPIC,
    GEMINI,
    OPENAI,
    PROTOCOLS,
    SESSION,
    _invoice,
    _read_stream,
    _read_whole,
    _request,
    _sse,
    _stream,
    _whole,
)
from .test_unmask_checked import _learn, _person

# Two people whose fakes share a first name: a conversation leaves it as the model wrote it, and reports it.
MARIO, LUCA = ("Mario Rossi", "Ettore Zanardi"), ("Luca Bianchi", "Ettore Brambilla")
PEOPLE = "Write to Mario Rossi and Luca Bianchi."
UPSTREAMS = {"anthropic": ANTHROPIC, "chat": OPENAI, "responses": OPENAI, "gemini": GEMINI}


def _siem_checked(event: dict[str, Any]) -> dict[str, Any]:
    """``event`` as the SIEM's schema checks it, the Enterprise Edition's; as it is in a Community run (--without-ee),
    where there is no SIEM and nothing to check it against."""
    try:
        from latet.ee.events.schema import checked
    except ImportError:
        return event
    return checked(event)


def _siem_requests() -> frozenset[str]:
    """The SIEM's kinds of request events, the Enterprise Edition's; none in a Community run (--without-ee)."""
    try:
        from latet.ee.events.store import REQUESTS
    except ImportError:
        return frozenset()
    return frozenset(REQUESTS)


async def _exchange(
    tmp_path,
    answer,
    *,
    prompt: str = PEOPLE,
    body: bytes | None = None,
    protocol: str = "chat",
    stream: bool = False,
    profile: str = "balanced",
    history: str = "full",
    undecided: bool = False,
) -> SimpleNamespace:
    """One exchange of ``protocol`` through the real local gateway, recorder and store, its user saying ``prompt`` (or
    sending ``body``), the provider answering ``answer(mediator)`` (its content type and bytes): what the client got,
    the history's row and detail, the vault, and the summaries the edition's events are made of. ``undecided``: the
    conversation's last judgment could not decide."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    built = build(
        Config(profile=cast(Any, profile), ner="off", identity=IdentityConfig(enabled=False)), Vault(ROOT_KEY)
    )
    mediator = Mediator(built.engine, built.verifier)
    _person(built.engine, *MARIO)
    _person(built.engine, *LUCA)
    _learn(built.engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE)
    store = ExchangeStore(tmp_path / "exchanges.db", ROOT_KEY)
    recorder = Recorder(store, engine=built.engine, history=history)
    summaries: list[dict[str, Any]] = []
    recorder.on_summary, recorder.wanted = summaries.append, lambda: True
    if undecided:
        judge = built.engine.judge_loose

        def judged(session):
            judge(session)
            session.loose_undecided = True

        built.engine.judge_loose = judged  # type: ignore[method-assign]
    upstream, path, headers, sent, query = _request(protocol, prompt, stream)
    sent = body if body is not None else sent

    def provider(request: httpx.Request) -> httpx.Response:
        assert "Mario Rossi" not in request.content.decode() and AMOUNT not in request.content.decode()
        kind, out = answer(mediator)
        return httpx.Response(200, headers={"content-type": kind}, stream=httpx.ByteStream(out))

    try:
        app = create_app(
            GatewayConfig(
                mediator=mediator,
                recorder=recorder,
                fixed_routes=[upstream],
                client=lambda: httpx.AsyncClient(transport=httpx.MockTransport(provider), trust_env=False),
            )
        )
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:5283") as client,
        ):
            url = f"{path}?{query}" if query else path
            response = await asyncio.wait_for(
                client.post(url, headers={**headers, "content-type": "application/json"}, content=sent), 30
            )
            assert response.status_code == 200, response.text
        assert recorder.drain(30)
        rows = store.list()[0]
        assert len(rows) == (0 if history == "off" else 1)
        detail = store.detail(rows[0]["id"]) if rows else None
        row = rows[0] if rows else None
        return SimpleNamespace(
            wire=response.content, row=row, detail=detail, vault=built.engine.vault, events=summaries
        )
    finally:
        mediator.bridge_executor.shutdown(wait=True)
        mediator.executor.shutdown(wait=True)
        mediator.close()
        recorder.close()
        store.close()


def _answer(protocol: str, stream: bool, said: str, args: str):
    def answer(mediator: Mediator) -> tuple[str, bytes]:
        if stream:
            return "text/event-stream", _sse(_stream(protocol, said, args))
        return "application/json", json.dumps(_whole(protocol, said, args)).encode()

    return answer


def _client_got(protocol: str, stream: bool, wire: bytes) -> tuple[str, Any]:
    from .test_conversation_loose import _events

    return _read_stream(protocol, _events(wire)) if stream else _read_whole(protocol, json.loads(wire))


# --- on the exchange, never silent ------------------------------------------------------------------------------------


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
async def test_shared_first_name_is_reported(tmp_path, protocol, stream):
    """A first name two people's fakes share is left as the model wrote it, in prose and in a tool call's arguments,
    and reported on the exchange: its summary counts it by reason and flags it, its event carries the counts (and passes
    the schema's check), and its detail places it in the text as written and in the text restored."""
    said, args = "Ettore wrote to Zanardi and Brambilla.", json.dumps({"to": "Ettore"})
    done = await _exchange(tmp_path, _answer(protocol, stream, said, args), protocol=protocol, stream=stream)
    text, called = _client_got(protocol, stream, done.wire)
    assert text == "Ettore wrote to Rossi and Bianchi." and called == {"to": "Ettore"}

    row, response = done.row, done.detail["response"]
    assert row["leftovers"] == {"ambiguous": 2} and "leftover" in row["flags"]
    [place] = response["leftovers"]
    assert place == {"type": "PERSON", "class": "NER", "masked_start": 0, "masked_end": 6, "reason": "ambiguous"}
    assert response["text"][place["masked_start"] : place["masked_end"]] == "Ettore"
    [call] = response["tool_calls"]
    [in_call] = call["leftovers"]
    assert (in_call["reason"], in_call["type"]) == ("ambiguous", "PERSON")
    assert call["args"][in_call["masked_start"] : in_call["masked_end"]] == "Ettore"

    shown = restore_detail(done.detail, done.vault)["response"]
    [place] = shown["leftovers"]
    assert shown["text_restored"][place["start"] : place["end"]] == "Ettore"
    [call] = shown["tool_calls"]
    [in_call] = call["leftovers"]
    assert call["args_restored"][in_call["start"] : in_call["end"]] == "Ettore"

    [summary] = done.events
    assert summary["leftovers"] == {"ambiguous": 2} and "leftover" in summary["flags"]
    event = exchange_event(summary)
    assert event["leftovers"] == {"ambiguous": 2} and event["v"] == 1
    assert _siem_checked(event) == event


async def test_a_data_number_as_a_json_number_in_a_tool_calls_arguments_reaches_the_exchange(tmp_path, monkeypatch):
    """Ruling P2-20 end to end (10a's minor M1), with the switch off (``NUMBERS_PUT_BACK``, as 0.18.0; the next test
    has it on): in a tool call's arguments only strings are restored; a `DATA` number of the request written there as a
    JSON number is left as written and reported (`ambiguous`), at its place in the arguments as written."""
    monkeypatch.setattr(json_numbers, "NUMBERS_PUT_BACK", False)
    args = json.dumps({"amount": float(AMOUNT_FAKE)})
    done = await _exchange(
        tmp_path, _answer("chat", True, "ok", args), body=_invoice(cast(Any, None), True), stream=True, profile="max"
    )
    assert _client_got("chat", True, done.wire)[1] == {"amount": float(AMOUNT_FAKE)}  # as the model wrote it
    assert done.row["leftovers"] == {"ambiguous": 1} and "leftover" in done.row["flags"]
    [call] = done.detail["response"]["tool_calls"]
    [place] = call["leftovers"]
    assert (place["type"], place["class"], place["reason"]) == ("DATA", "STRUCT", "ambiguous")
    assert call["args"][place["masked_start"] : place["masked_end"]] == AMOUNT_FAKE
    assert done.events[0]["leftovers"] == {"ambiguous": 1}


@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
async def test_a_data_number_put_back_as_a_json_number_reaches_the_exchange_restored(tmp_path, monkeypatch, stream):
    """0.19.0's Task 11 (design section 6), its switch on: the same JSON number comes back as its value, written with
    the model's decimals; the exchange counts it restored and reports nothing, its record restores the arguments to
    what the client got, and the value is marked as given back before the answer went out. A number that stays (a
    sign the fake does not have) reaches the exchange as before, `ambiguous` at its place in the arguments as written."""
    monkeypatch.setattr(json_numbers, "NUMBERS_PUT_BACK", True)
    args = json.dumps({"amount": float(AMOUNT_FAKE), "back": -float(AMOUNT_FAKE)})
    done = await _exchange(
        tmp_path, _answer("chat", stream, "ok", args), body=_invoice(cast(Any, None), stream), stream=stream,
        profile="max",
    )  # fmt: skip
    got = _client_got("chat", stream, done.wire)[1]
    assert got == {"amount": float(AMOUNT), "back": -float(AMOUNT_FAKE)}
    assert done.row["leftovers"] == {"ambiguous": 1} and done.row["restored"] == 1
    [call] = done.detail["response"]["tool_calls"]
    [place] = call["leftovers"]
    assert (place["type"], place["class"], place["reason"]) == ("DATA", "STRUCT", "ambiguous")
    assert call["args"][place["masked_start"] : place["masked_end"]] == AMOUNT_FAKE  # the one after the `-`
    [shown] = restore_detail(json.loads(json.dumps(done.detail)), done.vault)["response"]["tool_calls"]
    assert json.loads(shown["args_restored"]) == got
    [span] = shown["spans"]
    assert shown["args_restored"][span["start"] : span["end"]] == AMOUNT  # `9974.76`: the model's two decimals
    amount = done.vault.by_original(AMOUNT)
    assert amount is not None and done.vault.is_marked(amount.id)


async def test_the_places_are_offsets_in_the_text_as_written_mapped_onto_the_text_restored_after_a_forget(tmp_path):
    """A place after a value put back moves with it in the text restored; once that value is forgotten its fake stays,
    and the same place maps onto the text as it is shown then: the offsets kept never need the value."""
    said = "Zanardi said: Ettore will pay."
    done = await _exchange(tmp_path, _answer("chat", False, said, "{}"))
    [place] = done.detail["response"]["leftovers"]
    at = said.index("Ettore")
    assert (place["masked_start"], place["masked_end"]) == (at, at + 6)

    shown = restore_detail(json.loads(json.dumps(done.detail)), done.vault)["response"]
    assert shown["text_restored"] == "Rossi said: Ettore will pay."
    [mapped] = shown["leftovers"]
    assert shown["text_restored"][mapped["start"] : mapped["end"]] == "Ettore" and mapped["start"] == at - 2

    mario = done.vault.by_original(MARIO[0])
    assert mario is not None and done.vault.forget(mario.id) is not None
    shown = restore_detail(json.loads(json.dumps(done.detail)), done.vault)["response"]
    assert shown["text_restored"] == said  # forgotten: its fake stays
    [mapped] = shown["leftovers"]
    assert (mapped["start"], mapped["end"]) == (at, at + 6) and shown["text_restored"][at : at + 6] == "Ettore"


async def test_a_block_that_could_not_be_checked_is_reported_so_never_clean(tmp_path):
    """The conversation's last judgment could not decide: each block is `not-checked`, counted and flagged, its place
    the whole block, even where the text holds nothing else."""
    said = "Nothing to see here."
    done = await _exchange(tmp_path, _answer("chat", True, said, "{}"), stream=True, undecided=True)
    assert done.row["leftovers"] == {"not-checked": 2} and "leftover" in done.row["flags"]
    [place] = done.detail["response"]["leftovers"]
    assert (place["reason"], place["masked_start"], place["masked_end"]) == ("not-checked", 0, len(said))
    assert done.events[0]["leftovers"] == {"not-checked": 2}


async def test_a_clean_answer_has_no_leftover(tmp_path):
    done = await _exchange(tmp_path, _answer("chat", False, "Zanardi is paid.", '{"to":"Zanardi"}'))
    assert done.row["leftovers"] == {} and "leftover" not in done.row["flags"]
    # Kept where there is one: a record with none is as an older one, and the detail answers an empty list.
    assert "leftovers" not in done.detail["response"] and "leftovers" not in done.detail["response"]["tool_calls"][0]
    shown = restore_detail(done.detail, done.vault)["response"]
    assert shown["leftovers"] == [] and shown["tool_calls"][0]["leftovers"] == []
    assert done.events[0]["leftovers"] == {} and exchange_event(done.events[0])["leftovers"] == {}


async def test_a_history_that_keeps_no_text_keeps_the_counts_and_the_flag(tmp_path):
    done = await _exchange(tmp_path, _answer("chat", False, "Ettore wrote.", "{}"), history="metadata")
    assert done.row["leftovers"] == {"ambiguous": 1} and "leftover" in done.row["flags"]
    assert done.detail.get("response") is None
    assert done.events[0]["leftovers"] == {"ambiguous": 1}


async def test_with_the_history_off_the_event_still_carries_the_counts(tmp_path):
    done = await _exchange(tmp_path, _answer("chat", False, "Ettore wrote.", "{}"), history="off")
    assert done.row is None  # nothing kept
    [summary] = done.events
    assert summary["leftovers"] == {"ambiguous": 1} and "leftover" in summary["flags"]


# --- an answer passed on unread (Ruling P2-26) ------------------------------------------------------------------------


def _unread(prompt: str, content_type: str, body: bytes) -> dict[str, int]:
    """A chat completion whose user says ``prompt``, its answer ``body`` of ``content_type`` passed through Latet's
    response transform (or passed on with none): what the exchange is told of its blocks."""
    built = build(Config(ner="off", identity=IdentityConfig(enabled=False)), Vault(ROOT_KEY))
    mediator = Mediator(built.engine, built.verifier)
    _person(built.engine, *MARIO)
    _person(built.engine, *LUCA)
    try:
        upstream, path, headers, sent, _ = _request("chat", prompt, "event-stream" in content_type)
        prepared = mediator.prepare(upstream, "POST", path, headers, sent)
        assert prepared.block_reason is None
        transform = mediator.response_transform(prepared, content_type, None)
        if transform is not None:
            assert body.rstrip(b"\n").endswith(transform.feed(body) + transform.end())  # passed on as it came
        elif body:
            prepared.passed_unread()  # as the gateway passes its bytes on (``Forwarder``)
        return leftover_counts(prepared.checked)
    finally:
        mediator.close()


UNREAD = [
    ("application/json", b'{"choices": [{"message": {"content": "Ettore Zanardi"'),  # does not parse
    ("application/json", b'["Ettore Zanardi"]'),  # parses, and is no answer Latet reads
    ("text/plain", b"Ettore Zanardi is paid."),  # neither events nor JSON
    ("text/event-stream", b'data: {"choices":[{"index":0,"delta":{"content":"Ettore Zanardi"}}]}'),  # never ended
]


@pytest.mark.parametrize(("content_type", "body"), UNREAD, ids=["not-json", "not-an-answer", "plain-text", "unended"])
def test_an_answer_passed_on_unread_is_not_checked_never_clean(content_type, body):
    """Ruling P2-26: the request carried a fake, and the answer, or a part of it, goes to the client as it came,
    unread (an answer that does not parse, one Latet does not read, a content type it does not read, the last event of a
    stream that never ended it): one block `not-checked` goes on the request, placed nowhere."""
    assert _unread(PEOPLE, content_type, body) == {"not-checked": 1}


@pytest.mark.parametrize(("content_type", "body"), UNREAD, ids=["not-json", "not-an-answer", "plain-text", "unended"])
def test_an_answer_passed_on_unread_for_a_request_with_no_fake_adds_nothing(content_type, body):
    assert _unread("Write to the team, please.", content_type, body) == {}


def test_an_unread_answer_is_counted_and_flagged_on_the_exchange_never_placed():
    blocks = [Checked(False, [Place("", "", 0, 0, "not-checked")])]
    assert leftover_counts(blocks) == {"not-checked": 1}
    assert placed([(b.tool, b.written, tuple(b.as_written())) for b in blocks], "Ettore", []) == ([], [])


# --- where each block is in the texts the history keeps ---------------------------------------------------------------


def _block(tool: bool, written: str, *places: tuple[int, int, str]) -> Checked:
    return Checked(tool, [Place("PERSON", "NER", a, b, reason) for a, b, reason in places], written=written)  # type: ignore[arg-type]


def test_each_block_is_placed_in_the_recorded_text_it_is_part_of():
    """Text blocks are found in the answer's text in order (a later block after an earlier one); tool blocks in the
    tool call whose arguments they are; a block found in no text the history keeps (a Gemini argument streamed alone,
    a shell call's action) is counted on the exchange and placed nowhere."""
    text = "Ettore said hi. Ettore again."
    tools = ['{"to":"Ettore"}', '{"cmd":"ls"}']
    blocks = [
        _block(False, "Ettore said hi. ", (0, 6, "ambiguous")),
        _block(True, '{"to":"Ettore"}', (7, 13, "ambiguous")),
        _block(False, "Ettore again.", (0, 6, "name-part")),
        _block(True, "Ettore", (0, 6, "ambiguous")),  # a streamed argument alone: in no text kept
        _block(True, '{"cmd":"ls"}'),
    ]
    in_text, in_tools = placed([(b.tool, b.written, tuple(b.as_written())) for b in blocks], text, tools)
    assert [(p["masked_start"], p["reason"]) for p in in_text] == [(0, "ambiguous"), (16, "name-part")]
    assert [[(p["masked_start"], p["masked_end"]) for p in call] for call in in_tools] == [[(7, 13)], []]
    assert all(text[p["masked_start"] : p["masked_end"]] == "Ettore" for p in in_text)


def test_a_place_never_reaches_past_its_block():
    blocks = [(False, "abc", (Place("", "", 0, 99, "not-checked"),))]
    [place], _ = placed(blocks, "xx abc yy", [])
    assert (place["masked_start"], place["masked_end"]) == (3, 6)


# --- the plugin's bridge ----------------------------------------------------------------------------------------------


def _bridge(tmp_path, history: str = "full") -> tuple[Bridge, Mediator, ExchangeStore, Recorder]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    built = build(Config(profile=cast(Any, "max"), ner="off", identity=IdentityConfig(enabled=False)), Vault(ROOT_KEY))
    mediator = Mediator(built.engine, built.verifier)
    _person(built.engine, *MARIO)
    _person(built.engine, *LUCA)
    store = ExchangeStore(tmp_path / "exchanges.db", ROOT_KEY)
    recorder = Recorder(store, engine=built.engine, history=history)
    bridge = Bridge(mediator, "token", recorder)
    bridge._mask({"session": SESSION, "items": [{"text": PEOPLE, "kind": "user_text"}]})
    return bridge, mediator, store, recorder


def _answered(bridge: Bridge, data: dict[str, Any]) -> dict[str, Any]:
    """What the plugin gets from ``rehydrate``."""
    return json.loads(bytes(bridge._rehydrated(data).body))


def test_the_plugins_rehydrate_answers_the_counts_and_records_a_tool_input_with_a_place(tmp_path):
    bridge, mediator, store, recorder = _bridge(tmp_path)
    try:
        # The model's text on screen: counted in the answer, never an observation.
        answer = _answered(bridge, {"session": SESSION, "items": ["Ettore wrote."]})
        assert answer["items"] == ["Ettore wrote."] and answer["leftovers"] == {"ambiguous": 1}
        clean = _answered(bridge, {"session": SESSION, "items": ["Zanardi"], "model": True})
        assert clean == {"items": ["Rossi"], "restored": 1, "leftovers": {}}
        assert recorder.drain(30) and store.list()[0] == []

        # A tool call's input with a place: counted, and recorded as the model's call, its place in its input.
        given = ['{"to":"Ettore","cc":"Zanardi"}', "clean"]
        answer = _answered(bridge, {"session": SESSION, "items": given, "json": True, "model": True})
        assert answer["leftovers"] == {"ambiguous": 1}
        assert recorder.drain(30)
        [row] = store.list()[0]
        assert row["path"] == "/plugin/tool-input" and row["leftovers"] == {"ambiguous": 1}
        assert "leftover" in row["flags"] and "blocked" not in row["flags"]
        detail = store.detail(row["id"])
        assert detail is not None
        [call] = detail["response"]["tool_calls"]
        assert call["args"] == given[0]
        [place] = call["leftovers"]
        assert call["args"][place["masked_start"] : place["masked_end"]] == "Ettore"
        shown = restore_detail(detail, mediator.engine.vault)["response"]["tool_calls"][0]
        assert shown["args_restored"][shown["leftovers"][0]["start"] : shown["leftovers"][0]["end"]] == "Ettore"
    finally:
        mediator.bridge_executor.shutdown(wait=True)
        mediator.executor.shutdown(wait=True)
        mediator.close()
        recorder.close()
        store.close()


def test_a_plugins_tool_input_with_a_place_is_no_request_and_no_verified_exchange(tmp_path):
    """Review 1's I1: the observation of a tool input with a place is not a request. Its event is a `leftover` event,
    not an `exchange` (Reports count `exchange`, `stopped` and `apps` as requests), carrying the counts to the SIEM;
    its history row is no verified exchange and the dashboard's counts of exchanges leave it out."""
    bridge, mediator, store, recorder = _bridge(tmp_path)
    summaries: list[dict[str, Any]] = []
    recorder.on_summary, recorder.wanted = summaries.append, lambda: True
    try:
        _answered(bridge, {"session": SESSION, "items": ['{"to":"Ettore"}'], "json": True, "model": True})
        assert recorder.drain(30)
        [summary] = summaries
        assert summary["tool_input"] is True and summary["leftovers"] == {"ambiguous": 1}
        event = exchange_event(summary, "u_emilycarte", "person")
        assert (event["type"], event["outcome"], event["leftovers"]) == ("leftover", "tool-input", {"ambiguous": 1})
        assert (event["masked"], event["stopped"], event["agent"]) == ({}, 0, "claude-code")
        assert _siem_checked(event) == event and "leftover" not in _siem_requests()
        [row] = store.list()[0]
        assert row["verified"] is False and "leftover" in row["flags"]
        assert _stats_of([[row]])["by_day"] == [] and _stats_of([[row]])["by_agent"] == {}
    finally:
        mediator.bridge_executor.shutdown(wait=True)
        mediator.executor.shutdown(wait=True)
        mediator.close()
        recorder.close()
        store.close()


def test_the_plugins_tool_input_not_checked_is_recorded_too(tmp_path):
    bridge, mediator, store, recorder = _bridge(tmp_path)
    try:
        judge = mediator.engine.judge_loose

        def judged(found):
            judge(found)
            found.loose_undecided = True

        mediator.engine.judge_loose = judged  # type: ignore[method-assign]
        answer = _answered(bridge, {"session": SESSION, "items": ["clean"], "model": True})
        assert answer["leftovers"] == {"not-checked": 1}
        assert recorder.drain(30)
        [row] = store.list()[0]
        assert row["leftovers"] == {"not-checked": 1} and "leftover" in row["flags"]
    finally:
        mediator.bridge_executor.shutdown(wait=True)
        mediator.executor.shutdown(wait=True)
        mediator.close()
        recorder.close()
        store.close()


# --- nothing in clear ----------------------------------------------------------------------------------------------


async def test_a_whole_exchange_logs_no_value_fake_or_text(tmp_path, caplog, monkeypatch):
    """Every log line of an exchange with places (the gateway's, the recorder's, the guard's error when it fails on a
    block, the plugin's) holds positions, types, reasons and counts at most: never a value, a fake or the text."""
    from latet.protocols import rewrite

    caplog.set_level(logging.DEBUG)
    said = "Ettore wrote to Zanardi and Brambilla about the plan."
    await _exchange(
        tmp_path / "a",
        _answer("anthropic", True, said, json.dumps({"to": "Ettore"})),
        protocol="anthropic",
        stream=True,
    )

    def failing(*args: Any, **kwargs: Any) -> Any:
        raise ValueError(f"cannot read {args[0]!r}")  # its words quote the text: never logged

    monkeypatch.setattr(rewrite, "conversation_leftovers", failing)
    failed = await _exchange(tmp_path / "b", _answer("chat", False, said, "{}"))
    assert failed.row["leftovers"] == {"not-checked": 2}
    monkeypatch.undo()
    bridge, mediator, store, recorder = _bridge(tmp_path / "c")
    try:
        bridge._rehydrated({"session": SESSION, "items": ['{"to":"Ettore"}'], "json": True, "model": True})
        assert recorder.drain(30)
    finally:
        mediator.bridge_executor.shutdown(wait=True)
        mediator.executor.shutdown(wait=True)
        mediator.close()
        recorder.close()
        store.close()
    logged = caplog.text
    assert "could not be checked for fakes left: ValueError" in logged
    for secret in (*MARIO, *LUCA, "Mario", "Rossi", "Luca", "Bianchi", "Ettore", "Zanardi", "Brambilla", "the plan"):
        assert secret not in logged, secret
