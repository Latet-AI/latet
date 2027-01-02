"""The rule "hold" (plan 2's Task 12a; design section 6, review I5 and I8): `leftovers: hold`, opt-in, `report` by
default. Under it a tool call of an agent's answer is held whole and checked before it is passed on; one with a place
where a fake may be left, or whose check failed or could not run, is never passed on: the Claude Code plugin denies the
call, and the gateway ends the answer with the protocol's stop, naming the tool and the reason code, the exchange
marked stopped (its event's reason `leftover`). Text that is not a tool call is never held. Under `report` nothing is
held: the answer goes on as before, the places reported."""

from __future__ import annotations

import asyncio
import copy
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest
from pydantic import ValidationError
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from websockets.exceptions import ConnectionClosed
from websockets.sync.server import serve

from latet import observe
from latet.bridge.api import Bridge, held_input_words
from latet.config import Config, IdentityConfig
from latet.engine.build import build
from latet.engine.loose import national_key
from latet.engine.types import EntityClass
from latet.engine.vault import Vault
from latet.events import STOP_CODES, exchange_event, stop_code
from latet.gateway.app import GatewayConfig, create_app
from latet.gateway.mediate import Mediator
from latet.gateway.outcome import BLOCK_CODES
from latet.gateway.recorder import Recorder
from latet.gateway.routes import Upstream
from latet.protocols import rewrite
from latet.protocols.rewrite import GUARD_ON_LOOP, LeftoverHeld, held_words, unread_words
from latet.protocols.sse import serialize
from latet.runtime import _MEDIATOR_SETTINGS, make_runtime
from latet.storage.exchanges import ExchangeStore

from ..conftest import ROOT_KEY
from .test_conversation_loose import PROTOCOLS, SESSION, _events, _prepared, _request, _sse, _stream, _whole
from .test_exchange_leftovers import LUCA, MARIO, PEOPLE, UPSTREAMS, _answer, _answered, _siem_checked
from .test_unmask_checked import PHONE, _learn, _person

SAID = "Ettore wrote to Zanardi and Brambilla."  # prose with a shared first name: reported, never held
SHOWN = "Ettore wrote to Rossi and Bianchi."
LEFT = json.dumps({"to": "Ettore"})  # a tool call's arguments with the shared first name: held under `hold`
CLEAN = json.dumps({"to": "Zanardi"})


# --- the setting --------------------------------------------------------------------------------------------------------


def test_the_rule_reports_by_default_and_holds_when_asked(tmp_path):
    assert Config().leftovers == "report"
    assert Config(leftovers="hold").leftovers == "hold"
    with pytest.raises(ValidationError):
        Config(leftovers="stop")  # type: ignore[arg-type]
    assert "leftovers" in _MEDIATOR_SETTINGS  # put back as it was when an apply fails midway
    rt = make_runtime(
        Config(identity=IdentityConfig(enabled=False), leftovers="hold"),
        data=tmp_path / "data",
        config_file=tmp_path / "config.yaml",
    )
    try:
        assert rt.mediator.leftovers == "hold"
        rt.apply_config(rt.config.model_copy(update={"leftovers": "report"}), save=False)
        assert rt.mediator.leftovers == "report"
    finally:
        rt.close()


# A word for reading in each language: the Reports reason and the reports page's row cover an answer Latet could
# not read, which the rule hold stops too (Ruling P2-32).
READ = {"en": "read", "it": "legg", "de": "lesen", "fr": "lire", "es": "leer"}


def test_the_words_say_what_hold_does_since_unread_answers_are_held_too():
    """Ruling P2-32: the setting's description, the Reports reason and the reports page's row, in each language, cover
    an answer Latet could not read, which hold stops too: none says that only tool calls are held."""
    described = Config.model_fields["leftovers"].description or ""
    assert "could not read" in described and "never held" not in described
    root = Path(__file__).resolve().parents[2]
    for language, word in READ.items():
        said = json.loads((root / "dashboard" / "src" / "locales" / f"{language}.json").read_text(encoding="utf-8"))
        assert word in said["ee"]["reports"]["reasons"]["leftover"], language
        folder = "" if language == "en" else f"{language}/"
        page = root / "docs" / "src" / "content" / "docs" / f"{folder}enterprise" / "reports.mdx"
        lines = page.read_text(encoding="utf-8").splitlines()
        [row] = [line for line in lines if line.startswith("| `leftover` |") and "`leftovers: hold`" in line]
        assert word in row, language
    assert "It was not run" in held_input_words(["digits"]) and "(digits)" in held_input_words(["digits"])


def test_a_new_stop_code_and_its_words():
    assert "leftover" in STOP_CODES and "leftover-held" in BLOCK_CODES
    assert stop_code({"flags": ["blocked", "error", "leftover"], "block_code": "leftover-held"}) == "leftover"
    # Held on a request Latet signed for AWS: its hold, never its AWS login.
    assert stop_code({"flags": ["blocked", "error"], "block_code": "leftover-held", "signed": "aws-session"}) == (
        "leftover"
    )
    words = held_words("pay", ["ambiguous", "digits"])
    assert words.startswith("Latet") and "pay" in words and "ambiguous, digits" in words
    # A name that is no tool's name (a model may write anything there) is never repeated: no value goes out so.
    assert "Mario" not in held_words("Mario Rossi", ["ambiguous"]) and "a tool" in held_words("", ["ambiguous"])
    assert chr(0x2014) not in words and f" {chr(0x2013)} " not in words  # no long dash, no spaced en dash


# --- the gateway ----------------------------------------------------------------------------------------------------


async def _exchange(
    tmp_path, answer, *, protocol: str, stream: bool, hold: bool = True, prompt: str = PEOPLE
) -> SimpleNamespace:
    """One exchange of ``protocol`` through the real local gateway, recorder and store, its user writing to two people
    whose fakes share a first name, the provider answering ``answer(mediator)``, the rule ``hold`` (else ``report``):
    what the client got (status and bytes), the history's row and the summaries events are made of."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    built = build(Config(ner="off", identity=IdentityConfig(enabled=False)), Vault(ROOT_KEY))
    mediator = Mediator(built.engine, built.verifier)
    mediator.leftovers = "hold" if hold else "report"
    _person(built.engine, *MARIO)
    _person(built.engine, *LUCA)
    store = ExchangeStore(tmp_path / "exchanges.db", ROOT_KEY)
    recorder = Recorder(store, engine=built.engine, history="full")
    summaries: list[dict[str, Any]] = []
    recorder.on_summary, recorder.wanted = summaries.append, lambda: True
    upstream, path, headers, sent, query = _request(protocol, prompt, stream)

    def provider(request: httpx.Request) -> httpx.Response:
        assert "Mario Rossi" not in request.content.decode()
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
        assert recorder.drain(30)
        [row] = store.list()[0]
        return SimpleNamespace(status=response.status_code, wire=response.content, row=row, events=summaries)
    finally:
        mediator.bridge_executor.shutdown(wait=True)
        mediator.executor.shutdown(wait=True)
        mediator.close()
        recorder.close()
        store.close()


def _arguments(protocol: str, events: list[dict[str, Any]]) -> list[str]:
    """What the client got of the tool calls' arguments in a stream, a call at a time."""
    if protocol == "anthropic":
        calls: dict[Any, str] = {}
        for event in events:
            delta = event.get("delta") or {}
            if delta.get("type") == "input_json_delta":
                calls[event["index"]] = calls.get(event["index"], "") + delta["partial_json"]
        return list(calls.values())
    if protocol == "chat":
        chat: dict[Any, str] = {}
        for event in events:
            for choice in event.get("choices") or []:
                for call in (choice.get("delta") or {}).get("tool_calls") or []:
                    got = call.get("function", {}).get("arguments") or ""
                    chat[call["index"]] = chat.get(call["index"], "") + got
        return [args for args in chat.values() if args]
    if protocol == "responses":
        found = [e["delta"] for e in events if e.get("type") == "response.function_call_arguments.delta" and e["delta"]]
        found += [
            e["item"]["arguments"]
            for e in events
            if e.get("type") == "response.output_item.done" and e["item"].get("type") == "function_call"
        ]
        return found
    return [
        json.dumps(part["functionCall"]["args"])
        for event in events
        for candidate in event.get("candidates") or []
        for part in candidate["content"]["parts"]
        if "functionCall" in part
    ]


def _text(protocol: str, events: list[dict[str, Any]]) -> str:
    if protocol == "anthropic":
        return "".join((e.get("delta") or {}).get("text", "") for e in events)
    if protocol == "chat":
        return "".join(
            (choice.get("delta") or {}).get("content") or "" for e in events for choice in e.get("choices") or []
        )
    if protocol == "responses":
        return "".join(e["delta"] for e in events if e.get("type") == "response.output_text.delta")
    return "".join(
        part.get("text", "")
        for e in events
        for candidate in e.get("candidates") or []
        for part in candidate["content"]["parts"]
    )


def _stop_words(protocol: str, event: dict[str, Any]) -> str:
    """The words of the event that ends a stream Latet stopped, in its protocol's shape."""
    if protocol == "anthropic":  # a refusal Claude Code shows in these words and does not send again
        assert event["type"] == "error" and event["error"]["type"] == "invalid_request_error"
        return event["error"]["message"]
    if protocol == "gemini":  # a 400, which Google's clients do not try again as they do a 500
        assert (event["error"]["code"], event["error"]["status"]) == (400, "INVALID_ARGUMENT")
        return event["error"]["message"]
    if protocol == "chat":
        assert (event["error"]["type"], event["error"]["code"]) == ("latet_error", "latet_blocked")
        return event["error"]["message"]
    # Responses: the answer failed, as Codex shows it and does not try again (its error's code `invalid_prompt`).
    assert event["type"] == "response.failed" and event["response"]["status"] == "failed"
    assert event["response"]["error"]["code"] == "invalid_prompt"
    return event["response"]["error"]["message"]


def _held_on_the_exchange(done: SimpleNamespace, places: dict[str, int]) -> None:
    """The exchange of an answer held: marked stopped, its places counted, its event `stopped` for `leftover`."""
    assert done.row["leftovers"] == places
    assert {"blocked", "leftover"} <= set(done.row["flags"])
    [summary] = done.events
    event = exchange_event(summary)
    assert (event["type"], event["stopped"], event["reason"], event["leftovers"]) == ("stopped", 1, "leftover", places)
    assert _siem_checked(event) == event


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_a_streamed_tool_call_with_a_place_ends_the_answer_with_the_protocols_stop(tmp_path, protocol):
    done = await _exchange(tmp_path, _answer(protocol, True, SAID, LEFT), protocol=protocol, stream=True)
    assert done.status == 200
    events = _events(done.wire)
    assert _text(protocol, events) == SHOWN  # the prose before it went on: never held
    assert _arguments(protocol, events) == []  # nothing of the call's arguments
    words = _stop_words(protocol, events[-1])
    assert words == held_words("pay", ["ambiguous"])
    assert "Zanardi" not in words and "Rossi" not in words
    _held_on_the_exchange(done, {"ambiguous": 2})


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_a_whole_answer_with_a_tool_call_with_a_place_is_refused(tmp_path, protocol):
    done = await _exchange(tmp_path, _answer(protocol, False, SAID, LEFT), protocol=protocol, stream=False)
    assert done.status == 400
    said = json.loads(done.wire)
    words = said["error"]["message"]
    assert held_words("pay", ["ambiguous"]) in words and "Rossi" not in done.wire.decode()
    _held_on_the_exchange(done, {"ambiguous": 2})


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
async def test_prose_is_never_held(tmp_path, protocol, stream):
    """An answer whose only place is in its text goes on whole under `hold`, reported."""
    done = await _exchange(tmp_path, _answer(protocol, stream, SAID, CLEAN), protocol=protocol, stream=stream)
    assert done.status == 200
    if stream:
        events = _events(done.wire)
        assert _text(protocol, events) == SHOWN
        assert [json.loads(args) for args in _arguments(protocol, events)][-1] == {"to": "Rossi"}
    assert done.row["leftovers"] == {"ambiguous": 1} and "blocked" not in done.row["flags"]
    assert exchange_event(done.events[0])["type"] == "exchange"


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
async def test_under_report_nothing_is_held(tmp_path, protocol, stream):
    done = await _exchange(
        tmp_path, _answer(protocol, stream, SAID, LEFT), protocol=protocol, stream=stream, hold=False
    )
    assert done.status == 200
    if stream:
        assert [json.loads(args) for args in _arguments(protocol, _events(done.wire))][-1] == {"to": "Ettore"}
    assert done.row["leftovers"] == {"ambiguous": 2} and "blocked" not in done.row["flags"]


def _chat_legacy(kind: str, stream: bool, args: str):
    """A Chat Completions answer that calls `pay` with ``args`` in a shape other than `tool_calls[].function`: the
    legacy `function_call`, or a custom tool's `tool_calls[{"type": "custom"}]` (final review, agent M2)."""
    base = {"id": "chatcmpl-1", "object": "chat.completion.chunk", "model": "gpt-5"}
    if kind == "function_call":
        whole_call: dict[str, Any] = {"function_call": {"name": "pay", "arguments": args}}
        pieces = [{"function_call": {"name": "pay", "arguments": ""}}]
        pieces += [{"function_call": {"arguments": args[:5]}}, {"function_call": {"arguments": args[5:]}}]
    else:
        custom = {"index": 0, "id": "call_1", "type": "custom"}
        whole_call = {"tool_calls": [{"id": "call_1", "type": "custom", "custom": {"name": "pay", "input": args}}]}
        pieces = [{"tool_calls": [{**custom, "custom": {"name": "pay", "input": ""}}]}]
        pieces += [{"tool_calls": [{"index": 0, "custom": {"input": part}}]} for part in (args[:5], args[5:])]

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        if not stream:
            message = {"role": "assistant", "content": None, **whole_call}
            body = {"id": "chatcmpl-1", "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls"}]}
            return "application/json", json.dumps(body).encode()
        chunks = [{**base, "choices": [{"index": 0, "delta": delta}]} for delta in pieces]
        chunks.append({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]})
        return "text/event-stream", _sse([(None, chunk) for chunk in chunks])

    return answer


def _chat_legacy_out(wire: bytes, stream: bool) -> str:
    """What the client got of a legacy or custom Chat call's input."""
    if not stream:
        message = json.loads(wire)["choices"][0]["message"]
        call = message.get("function_call") or (message.get("tool_calls") or [{}])[0].get("custom") or {}
        return call.get("arguments") or call.get("input") or ""
    out = ""
    for event in _events(wire):
        for choice in event.get("choices") or []:
            delta = choice.get("delta") or {}
            out += (delta.get("function_call") or {}).get("arguments") or ""
            out += "".join((c.get("custom") or {}).get("input") or "" for c in delta.get("tool_calls") or [])
    return out


@pytest.mark.parametrize("kind", ["function_call", "custom"])
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
async def test_a_chat_legacy_or_custom_call_is_restored_checked_and_held(tmp_path, kind, stream):
    """Final review, agent M2: Chat's legacy `function_call` and a custom tool's call are restored as the other tool
    calls are, checked, and held under `hold`; under `report` they go on, their places reported."""
    args = LEFT if kind == "function_call" else "to Ettore"
    held = await _exchange(tmp_path / "hold", _chat_legacy(kind, stream, args), protocol="chat", stream=stream)
    assert "Ettore" not in _chat_legacy_out(held.wire, stream) if held.status == 200 else held.status == 400
    assert held.row["block_reason"] == "leftover-held" and held.row["leftovers"] == {"ambiguous": 1}
    reported = await _exchange(
        tmp_path / "report", _chat_legacy(kind, stream, args), protocol="chat", stream=stream, hold=False
    )
    assert reported.status == 200 and "Ettore" in _chat_legacy_out(reported.wire, stream)
    assert reported.row["leftovers"] == {"ambiguous": 1} and "blocked" not in reported.row["flags"]
    clean = CLEAN if kind == "function_call" else "to Zanardi"
    passed = await _exchange(tmp_path / "clean", _chat_legacy(kind, stream, clean), protocol="chat", stream=stream)
    assert passed.status == 200 and "Rossi" in _chat_legacy_out(passed.wire, stream)
    assert "blocked" not in passed.row["flags"]


@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
async def test_a_check_that_fails_refuses_under_hold(tmp_path, monkeypatch, stream):
    """Fail closed: a tool call whose check failed is `not-checked`, and under `hold` it is never passed on."""

    def failing(*args: Any, **kwargs: Any) -> Any:
        raise ValueError("the guard failed")

    monkeypatch.setattr(rewrite, "conversation_leftovers", failing)
    done = await _exchange(tmp_path, _answer("chat", stream, "ok", CLEAN), protocol="chat", stream=stream)
    words = held_words("pay", ["not-checked"])
    if stream:
        events = _events(done.wire)
        assert _arguments("chat", events) == [] and _stop_words("chat", events[-1]) == words
    else:
        assert done.status == 400 and words in json.loads(done.wire)["error"]["message"]
    assert done.row["leftovers"] == {"not-checked": 2} and "blocked" in done.row["flags"]


def _in_two(args: str):
    """An Anthropic stream that says ``SAID`` and calls ``pay`` with ``args``, each in two pieces: one chunk small
    enough to be restored on the event loop."""

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", _sse(_stream("anthropic", SAID, args, at=5))

    return answer


async def test_a_long_tool_call_is_checked_off_the_loop_before_it_goes(tmp_path, monkeypatch):
    """A call too long to check on the event loop is checked on the engine's thread; what its stream held of it waits
    for that check: held, or sent whole once found clean. Text of the same chunk before it goes on."""
    off_loop: list[bool] = []
    run_pending = rewrite.Guard.run_pending

    def counted(self: rewrite.Guard) -> None:
        off_loop.append(any(block.tool for block, _, _ in self.pending))
        run_pending(self)

    monkeypatch.setattr(rewrite.Guard, "run_pending", counted)
    pad = "x" * (GUARD_ON_LOOP + 1024)
    left = json.dumps({"pad": pad, "to": "Ettore"})
    done = await _exchange(tmp_path / "a", _in_two(left), protocol="anthropic", stream=True)
    events = _events(done.wire)
    assert _text("anthropic", events) == SHOWN and _arguments("anthropic", events) == []
    assert _stop_words("anthropic", events[-1]) == held_words("pay", ["ambiguous"])
    clean = json.dumps({"pad": pad, "to": "Zanardi"})
    done = await _exchange(tmp_path / "b", _in_two(clean), protocol="anthropic", stream=True)
    events = _events(done.wire)
    assert [json.loads(args) for args in _arguments("anthropic", events)] == [{"pad": pad, "to": "Rossi"}]
    assert events[-1]["type"] == "message_stop" and "blocked" not in done.row["flags"]
    assert off_loop == [True, True]  # each call checked on the engine's thread, none on the loop


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_stream_restored_where_nothing_awaits_stops_the_same(protocol):
    """``feed`` and ``end`` (no event loop): the same stop, at the same call."""
    built = build(Config(ner="off", identity=IdentityConfig(enabled=False)), Vault(ROOT_KEY))
    mediator = Mediator(built.engine, built.verifier)
    mediator.leftovers = "hold"
    _person(built.engine, *MARIO)
    _person(built.engine, *LUCA)
    try:
        prepared = _prepared(mediator, protocol, PEOPLE, True)
        transform = mediator.response_transform(prepared, "text/event-stream", None)
        assert transform is not None
        wire = b"".join(transform.feed(serialize(kind, json.dumps(e))) for kind, e in _stream(protocol, SAID, LEFT))
        events = _events(wire + transform.end())
        assert _text(protocol, events) == SHOWN and _arguments(protocol, events) == []
        assert _stop_words(protocol, events[-1]) == held_words("pay", ["ambiguous"])
    finally:
        mediator.close()


def _two_calls(mediator: Mediator) -> tuple[str, bytes]:
    """An Anthropic stream with two tool calls: the first clean, the second with a place."""
    events: list[tuple[str | None, dict[str, Any]]] = [
        ("message_start", {"type": "message_start", "message": {"id": "msg_1", "role": "assistant", "content": []}}),
    ]
    for index, (name, args) in enumerate((("list", CLEAN), ("pay", LEFT))):
        block = {"type": "tool_use", "id": f"toolu_{index}", "name": name, "input": {}}
        events += [
            ("content_block_start", {"type": "content_block_start", "index": index, "content_block": block}),
            ("content_block_delta", {"type": "content_block_delta", "index": index,
                                     "delta": {"type": "input_json_delta", "partial_json": args}}),
            ("content_block_stop", {"type": "content_block_stop", "index": index}),
        ]  # fmt: skip
    events += [
        ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "tool_use"}}),
        ("message_stop", {"type": "message_stop"}),
    ]
    return "text/event-stream", _sse(events)


async def test_a_call_already_passed_on_stays_passed_and_the_answer_ends_at_the_held_one(tmp_path):
    """What happens to the calls of the same answer already passed on (review I8): they reached the client whole, and
    the answer ends with the stop before its end, so an agent that reads the stop as a failed answer runs none."""
    done = await _exchange(tmp_path, _two_calls, protocol="anthropic", stream=True)
    events = _events(done.wire)
    assert [json.loads(args) for args in _arguments("anthropic", events)] == [{"to": "Rossi"}]
    assert _stop_words("anthropic", events[-1]) == held_words("pay", ["ambiguous"])
    assert not any(e["type"] in ("message_delta", "message_stop") for e in events)


def _custom_tool(mediator: Mediator) -> tuple[str, bytes]:
    """A Responses stream of a custom tool (Codex's `apply_patch`), its input streamed as text."""
    item = {"type": "custom_tool_call", "id": "ct_1", "call_id": "call_1", "name": "apply_patch", "input": ""}
    pieces = ["*** Add File: to.txt\n+", "Ettore", "\n*** End Patch"]
    events: list[tuple[str | None, dict[str, Any]]] = [
        ("response.created", {"type": "response.created", "response": {"id": "resp_1", "output": []}}),
        ("response.output_item.added", {"type": "response.output_item.added", "output_index": 0, "item": item}),
        *(("response.custom_tool_call_input.delta", {"type": "response.custom_tool_call_input.delta",
                                                     "item_id": "ct_1", "output_index": 0, "delta": p}) for p in pieces),
        ("response.custom_tool_call_input.done", {"type": "response.custom_tool_call_input.done", "item_id": "ct_1",
                                                  "output_index": 0, "input": "".join(pieces)}),
        ("response.output_item.done", {"type": "response.output_item.done", "output_index": 0,
                                       "item": {**item, "input": "".join(pieces)}}),
        ("response.completed", {"type": "response.completed", "response": {"id": "resp_1", "output": []}}),
    ]  # fmt: skip
    return "text/event-stream", _sse(events)


@pytest.mark.parametrize("hold", [True, False], ids=["hold", "report"])
async def test_a_custom_tools_input_streamed_as_text_is_held_whole(tmp_path, hold):
    """A tool's input streamed as text (a Responses custom tool) is held until its end under `hold`, as arguments
    written as JSON always are: none of it goes out before its check."""
    done = await _exchange(tmp_path, _custom_tool, protocol="responses", stream=True, hold=hold)
    events = _events(done.wire)
    deltas = [e["delta"] for e in events if e.get("type") == "response.custom_tool_call_input.delta"]
    if hold:
        assert "".join(deltas) == "" and _stop_words("responses", events[-1]) == held_words(
            "apply_patch", ["ambiguous"]
        )
    else:
        assert "".join(deltas) == "*** Add File: to.txt\n+Ettore\n*** End Patch"
        assert events[-1]["type"] == "response.completed"


# --- an answer that cannot be read (Ruling P2-29) --------------------------------------------------------------------


def _unreadable(kind: str, body: bytes):
    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return kind, body

    return answer


def _held_unread(done: SimpleNamespace) -> None:
    """An answer Latet could not read, refused under `hold`: recorded stopped for `leftover`, `not-checked`."""
    assert done.row["block_reason"] == "leftover-held" and {"blocked", "leftover", "error"} <= set(done.row["flags"])
    assert done.row["leftovers"] == {"not-checked": 1}
    event = exchange_event(done.events[0])
    assert (event["type"], event["reason"], event["leftovers"]) == ("stopped", "leftover", {"not-checked": 1})


@pytest.mark.parametrize(
    ("kind", "body"),
    [("application/json", b'{"choices": [ {"message": '), ("text/plain", b"pay Ettore"), ("application/json", b"[1]")],
    ids=["json-that-does-not-parse", "a-content-type-latet-does-not-read", "json-that-is-no-answer"],
)
async def test_an_answer_that_cannot_be_read_is_refused_under_hold(tmp_path, kind, body):
    """Ruling P2-29: under `hold`, an answer of a request with a fake that Latet cannot read is refused before any of
    it goes on (400 and the words); under `report` it goes on as it came, `not-checked` (as before)."""
    done = await _exchange(tmp_path / "hold", _unreadable(kind, body), protocol="chat", stream=False)
    assert done.status == 400 and body not in done.wire
    assert json.loads(done.wire)["error"]["message"] == unread_words()
    _held_unread(done)
    reported = await _exchange(tmp_path / "report", _unreadable(kind, body), protocol="chat", stream=False, hold=False)
    assert reported.status == 200 and reported.wire == body
    assert reported.row["leftovers"] == {"not-checked": 1} and "blocked" not in reported.row["flags"]


@pytest.mark.parametrize("kind", ["", "text/plain"], ids=["no-content-type", "a-content-type-latet-does-not-read"])
@pytest.mark.parametrize("hold", [True, False], ids=["hold", "report"])
async def test_an_empty_answer_of_a_type_latet_does_not_read_is_passed_unflagged(tmp_path, kind, hold):
    """Final review, agent M4: an empty 2xx answer holds nothing to check: passed on, neither flagged nor refused."""
    done = await _exchange(tmp_path, _unreadable(kind, b""), protocol="chat", stream=False, hold=hold)
    assert done.status == 200 and done.wire == b""
    assert done.row["leftovers"] == {} and "blocked" not in done.row["flags"]


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_a_stream_ending_in_bytes_that_do_not_parse_ends_with_the_stop_under_hold(tmp_path, protocol):
    """Ruling P2-29: the bytes a stream leaves unended are dropped, and the stream ends with its protocol's stop; what
    came before goes on. Under `report` they go on as they came."""
    events = _stream(protocol, SAID, CLEAN, at=5)
    tail = b'data: {"never": "ended'
    sent = b"".join(serialize(kind, json.dumps(event)) for kind, event in events) + tail

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", sent

    done = await _exchange(tmp_path / "hold", answer, protocol=protocol, stream=True)
    assert done.status == 200 and tail not in done.wire
    got = _events(done.wire)
    assert _text(protocol, got) == SHOWN and _stop_words(protocol, got[-1]) == unread_words()
    assert done.row["block_reason"] == "leftover-held" and "not-checked" in done.row["leftovers"]
    reported = await _exchange(tmp_path / "report", answer, protocol=protocol, stream=True, hold=False)
    assert reported.wire.endswith(tail) and "blocked" not in reported.row["flags"]


# --- a Responses call ended otherwise than by its `.done` (fix round 1, Important 1) ----------------------------------


def _responses_shape(shape: str, args: str) -> list[dict[str, Any]]:
    """A Responses answer that calls `pay` with ``args``, its call ended otherwise than by its own `.done` event:
    `item-done` (a function call's `output_item.done` and no `function_call_arguments.done`), `custom-item-done` (a custom
    tool's `output_item.done` and no `custom_tool_call_input.done`), `completed-only` (the call given only in
    `response.completed`), `completed-open` (its arguments' deltas, then `response.completed` with no end of either);
    and given whole in one event (final review, agent I1): `done-only` and `custom-done-only` (no delta, the input in
    its own `.done`), `added-whole` (the input in the item's `output_item.added`)."""
    created = {"type": "response.created", "response": {"id": "resp_1", "output": []}}
    if shape in ("done-only", "custom-done-only", "added-whole"):
        custom = shape == "custom-done-only"
        key, kind = ("input", "custom_tool_call_input") if custom else ("arguments", "function_call_arguments")
        item_id = "ct_1" if custom else "fc_1"
        item = {"type": "custom_tool_call" if custom else "function_call", "id": item_id, "call_id": "call_1"}
        item = {**item, "name": "pay", key: ""}
        whole = {**item, key: args}
        if shape == "added-whole":
            return [
                created,
                {"type": "response.output_item.added", "output_index": 0, "item": whole},
                {"type": "response.output_item.done", "output_index": 0, "item": whole},
                {"type": "response.completed", "response": {"id": "resp_1", "output": []}},
            ]
        return [
            created,
            {"type": "response.output_item.added", "output_index": 0, "item": item},
            {"type": f"response.{kind}.done", "item_id": item_id, "output_index": 0, key: args},
            {"type": "response.output_item.done", "output_index": 0, "item": whole},
            {"type": "response.completed", "response": {"id": "resp_1", "output": []}},
        ]
    if shape == "completed-only":
        call = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "pay", "arguments": args}
        return [created, {"type": "response.completed", "response": {"id": "resp_1", "output": [call]}}]
    if shape == "completed-no-id":  # Ruling P2-33: items with no id, one ended before, the call given only at the end
        said = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "ok"}]}
        call = {"type": "function_call", "call_id": "call_1", "name": "pay", "arguments": args}
        return [
            created,
            {"type": "response.output_item.added", "output_index": 0, "item": {**said, "content": []}},
            {"type": "response.output_item.done", "output_index": 0, "item": said},
            {"type": "response.completed", "response": {"id": "resp_1", "output": [said, call]}},
        ]
    if shape == "custom-item-done":
        item = {"type": "custom_tool_call", "id": "ct_1", "call_id": "call_1", "name": "pay", "input": ""}
        return [
            created,
            {"type": "response.output_item.added", "output_index": 0, "item": item},
            {"type": "response.custom_tool_call_input.delta", "item_id": "ct_1", "output_index": 0, "delta": args},
            {"type": "response.output_item.done", "output_index": 0, "item": {**item, "input": args}},
            {"type": "response.completed", "response": {"id": "resp_1", "output": []}},
        ]
    call = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "pay", "arguments": ""}
    events = [
        created,
        {"type": "response.output_item.added", "output_index": 0, "item": call},
        {"type": "response.function_call_arguments.delta", "item_id": "fc_1", "output_index": 0, "delta": args},
    ]
    if shape == "item-done":
        events.append({"type": "response.output_item.done", "output_index": 0, "item": {**call, "arguments": args}})
    return [*events, {"type": "response.completed", "response": {"id": "resp_1", "output": []}}]


SHAPES = [
    "item-done",
    "custom-item-done",
    "completed-only",
    "completed-open",
    "completed-no-id",
    "done-only",
    "custom-done-only",
    "added-whole",
]


def _given(shape: str, args: str):
    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", _sse([(e["type"], e) for e in _responses_shape(shape, args)])

    return answer


def _calls_out(events: list[dict[str, Any]]) -> list[Any]:
    """What reached the client of the call's input, wherever a Responses stream carries it."""
    found: list[Any] = []
    for event in events:
        if event.get("type") in ("response.function_call_arguments.delta", "response.custom_tool_call_input.delta"):
            found += [event["delta"]] if event["delta"] else []
        if event.get("type") in ("response.function_call_arguments.done", "response.custom_tool_call_input.done"):
            found += [event[key] for key in ("arguments", "input") if event.get(key)]
        item = event.get("item") or {}
        found += [item[key] for key in ("arguments", "input") if item.get(key)]
        for given in (event.get("response") or {}).get("output") or []:
            found += [given[key] for key in ("arguments", "input") if given.get(key)]
    return found


@pytest.mark.parametrize("shape", SHAPES)
async def test_a_responses_call_ended_otherwise_is_checked_before_it_goes(tmp_path, shape):
    """Fix round 1, Important 1: under `hold`, a call whose provider ends it with its item's end, or with the response's
    end, or gives it only there, is checked before any of its input goes out: held, the hold's stop and `leftover-held`;
    found clean, it goes on restored."""
    args = LEFT if not shape.startswith("custom") else "to Ettore"
    done = await _exchange(tmp_path / "held", _given(shape, args), protocol="responses", stream=True)
    got = _events(done.wire)
    assert _calls_out(got) == [] and got[-1]["type"] == "response.failed"
    assert _stop_words("responses", got[-1]) == held_words("pay", ["ambiguous"])
    assert done.row["block_reason"] == "leftover-held" and done.row["leftovers"] == {"ambiguous": 1}
    clean = CLEAN if not shape.startswith("custom") else "to Zanardi"
    done = await _exchange(tmp_path / "clean", _given(shape, clean), protocol="responses", stream=True)
    got = _events(done.wire)
    assert got[-1]["type"] == "response.completed" and "blocked" not in done.row["flags"]
    assert any("Rossi" in str(given) for given in _calls_out(got)), _calls_out(got)


def _partial_then_whole(args: str) -> list[dict[str, Any]]:
    """A call whose `output_item.added` carries a part of its input, and whose `.done` then gives it whole, no delta
    between (re-review P2-42)."""
    created = {"type": "response.created", "response": {"id": "resp_1", "output": []}}
    call = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "pay", "arguments": '{"to"'}
    return [
        created,
        {"type": "response.output_item.added", "output_index": 0, "item": call},
        {"type": "response.function_call_arguments.done", "item_id": "fc_1", "output_index": 0, "arguments": args},
        {"type": "response.output_item.done", "output_index": 0, "item": {**call, "arguments": args}},
        {"type": "response.completed", "response": {"id": "resp_1", "output": []}},
    ]


def _two_done_without_ids(args: str) -> list[dict[str, Any]]:
    """Two calls whose inputs come each in a `.done` with no item id, no delta (re-review P2-42): the first clean."""
    created = {"type": "response.created", "response": {"id": "resp_1", "output": []}}
    done = {"type": "response.function_call_arguments.done", "output_index": 0}
    return [
        created,
        {**done, "arguments": CLEAN},
        {**done, "output_index": 1, "arguments": args},
        {"type": "response.completed", "response": {"id": "resp_1", "output": []}},
    ]


@pytest.mark.parametrize("shape", [_partial_then_whole, _two_done_without_ids], ids=["partial-then-whole", "no-ids"])
async def test_a_call_whole_after_a_part_or_without_an_id_is_checked_by_its_input(tmp_path, shape):
    """Re-review P2-42: a call checked on a part of its input is checked again when its whole comes, and a `.done`
    with no item id is checked each time, never taken as seen: under `hold` the call that writes a place is held
    before its input goes out."""

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", _sse([(e["type"], e) for e in shape(LEFT)])

    done = await _exchange(tmp_path, answer, protocol="responses", stream=True)
    got = _events(done.wire)
    assert not any("Ettore" in str(given) for given in _calls_out(got)), _calls_out(got)
    assert got[-1]["type"] == "response.failed" and done.row["block_reason"] == "leftover-held"


@pytest.mark.parametrize(
    "shape", ["custom-item-done", "completed-only", "completed-no-id", "done-only", "custom-done-only", "added-whole"]
)
async def test_under_report_each_shape_of_a_call_is_reported_once(tmp_path, shape):
    """Under `report` every shape goes on restored, its call's place reported once: a call given whole in one event is
    checked there and not again at its item's end (final review, agent I1), and a call given only in the response's
    end is checked there as under `hold` (final review, agent M3)."""
    args = LEFT if not shape.startswith("custom") else "to Ettore"
    done = await _exchange(tmp_path, _given(shape, args), protocol="responses", stream=True, hold=False)
    got = _events(done.wire)
    assert got[-1]["type"] == "response.completed" and "blocked" not in done.row["flags"]
    assert done.row["leftovers"] == {"ambiguous": 1}


@pytest.mark.parametrize("shape", ["item-done", "completed-only", "completed-no-id", "done-only", "added-whole"])
def test_a_websocket_call_ended_otherwise_is_held(tmp_path, shape):
    got, closed, row, _ = _ws_turn(tmp_path, _Provider(LEFT, frames=_responses_shape(shape, LEFT)), True)
    assert _calls_out(got) == [] and got[-1]["type"] == "response.failed" and closed
    assert got[-1]["response"]["error"]["message"] == held_words("pay", ["ambiguous"])
    assert row["block_reason"] == "leftover-held" and row["leftovers"] == {"ambiguous": 1}


# --- an event or a frame that does not parse (Ruling P2-31) -----------------------------------------------------------


def _with_a_bad_event(protocol: str):
    """A stream of ``protocol`` saying ``SAID``, with an event that does not parse after its first events."""
    events = [serialize(kind, json.dumps(event)) for kind, event in _stream(protocol, SAID, CLEAN, at=5)]
    sent = b"".join(events[:2]) + b'data: {"cut": \n\n' + b"".join(events[2:])

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", sent

    return answer


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_an_event_that_does_not_parse_is_flagged_or_stops_the_answer(tmp_path, protocol):
    """Ruling P2-31: under `report` it goes on as it came and the exchange is `not-checked`; under `hold` the answer
    stops there with the protocol's stop, `leftover-held`. A request with no fake is as before."""
    bad = b'data: {"cut": \n\n'
    reported = await _exchange(tmp_path / "report", _with_a_bad_event(protocol), protocol=protocol, stream=True,
                               hold=False)  # fmt: skip
    assert bad in reported.wire and reported.row["leftovers"].get("not-checked") == 1
    assert "blocked" not in reported.row["flags"]
    held = await _exchange(tmp_path / "hold", _with_a_bad_event(protocol), protocol=protocol, stream=True)
    assert bad not in held.wire and _stop_words(protocol, _events(held.wire)[-1]) == unread_words()
    assert held.row["block_reason"] == "leftover-held" and held.row["leftovers"].get("not-checked") == 1
    none = await _exchange(tmp_path / "none", _with_a_bad_event(protocol), protocol=protocol, stream=True,
                           prompt="Write the plan.")  # fmt: skip
    assert bad in none.wire and "blocked" not in none.row["flags"] and not none.row["leftovers"]


@pytest.mark.parametrize("hold", [True, False], ids=["hold", "report"])
def test_a_frame_that_does_not_parse_is_flagged_or_stops_the_turn(tmp_path, hold):
    frames: list[Any] = [*_responses_shape("completed-only", CLEAN)]
    frames.insert(1, '{"type": "response.output_text.delta", "delta": ')
    got, closed, row, _ = _ws_turn(tmp_path, _Provider(CLEAN, frames=frames), hold)
    if hold:
        assert [event["type"] for event in got] == ["response.created", "response.failed"] and closed
        assert got[-1]["response"]["error"]["message"] == unread_words()
        assert row["block_reason"] == "leftover-held" and row["leftovers"].get("not-checked") == 1
    else:
        assert got[-1]["type"] == "response.completed" and row["leftovers"].get("not-checked") == 1
        assert "blocked" not in row["flags"]


def _message_only_at_the_end(named: bool = True) -> list[dict[str, Any]]:
    """A Responses answer whose message, with an id (without one: ``named`` false), is given only in
    `response.completed` (re-review P2-44): its text names a first name two people's fakes share."""
    said: dict[str, Any] = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": SAID}]}
    if named:
        said["id"] = "msg_1"
    created = {"type": "response.created", "response": {"id": "resp_1", "output": []}}
    return [created, {"type": "response.completed", "response": {"id": "resp_1", "output": [said]}}]


@pytest.mark.parametrize("hold", [True, False], ids=["hold", "report"])
async def test_a_message_given_only_at_the_end_is_checked(tmp_path, hold):
    """Re-review P2-44: a message item given only in the response's end is checked there, under either rule, its place
    reported (prose, never held), over SSE as over the WebSocket."""

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", _sse([(e["type"], e) for e in _message_only_at_the_end()])

    done = await _exchange(tmp_path / "sse", answer, protocol="responses", stream=True, hold=hold)
    assert _events(done.wire)[-1]["type"] == "response.completed" and "blocked" not in done.row["flags"]
    assert done.row["leftovers"] == {"ambiguous": 1}
    got, _, row, _ = _ws_turn(tmp_path / "ws", _Provider(CLEAN, frames=_message_only_at_the_end()), hold)
    assert got[-1]["type"] == "response.completed" and "blocked" not in row["flags"]
    assert row["leftovers"] == {"ambiguous": 1}


def _no_id(frames: list[dict[str, Any]], how: str) -> list[dict[str, Any]]:
    """``frames``, whose items give no id, as a provider writes that: `absent`, as they are, or `empty`, an empty text
    for each item's id and each event's ``item_id`` (vLLM 0.10's Responses stream)."""
    if how == "absent":
        return frames
    out = copy.deepcopy(frames)
    for event in out:
        if event["type"].startswith(("response.output_text", "response.function_call_arguments")):
            event["item_id"] = ""
        items = [event["item"]] if "item" in event else (event.get("response") or {}).get("output") or []
        for item in items:
            item["id"] = ""
    return out


NO_ID = pytest.mark.parametrize("how", ["absent", "empty"])


@NO_ID
@pytest.mark.parametrize("hold", [True, False], ids=["hold", "report"])
async def test_a_message_with_no_id_given_only_at_the_end_is_checked(tmp_path, hold, how):
    """Task 15's parked finding: a message with no id, given only in the response's end, was counted as one seen
    before, never checked. It is checked there as any item never seen, under either rule, its place reported (prose,
    never held), over SSE as over the WebSocket."""

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", _sse([(e["type"], e) for e in _no_id(_message_only_at_the_end(named=False), how)])

    done = await _exchange(tmp_path / "sse", answer, protocol="responses", stream=True, hold=hold)
    assert _events(done.wire)[-1]["type"] == "response.completed" and "blocked" not in done.row["flags"]
    assert done.row["leftovers"] == {"ambiguous": 1}
    got, _, row, _ = _ws_turn(
        tmp_path / "ws", _Provider(CLEAN, frames=_no_id(_message_only_at_the_end(named=False), how)), hold
    )
    assert got[-1]["type"] == "response.completed" and "blocked" not in row["flags"]
    assert row["leftovers"] == {"ambiguous": 1}


def _message_with_no_id_ended_then_completed() -> list[dict[str, Any]]:
    """A Responses answer whose message with no id ends whole in its `output_item.done`, then is given again, the same,
    in `response.completed`."""
    said = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": SAID}]}
    created = {"type": "response.created", "response": {"id": "resp_1", "output": []}}
    ended = {"type": "response.output_item.done", "output_index": 0, "item": said}
    return [created, ended, {"type": "response.completed", "response": {"id": "resp_1", "output": [said]}}]


@NO_ID
@pytest.mark.parametrize("hold", [True, False], ids=["hold", "report"])
async def test_a_message_with_no_id_ended_before_the_end_is_counted_once(tmp_path, hold, how):
    """A message with no id checked as its item ended is not checked again where the response's end gives it the same:
    its place counted once."""

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", _sse(
            [(e["type"], e) for e in _no_id(_message_with_no_id_ended_then_completed(), how)]
        )

    done = await _exchange(tmp_path, answer, protocol="responses", stream=True, hold=hold)
    assert _events(done.wire)[-1]["type"] == "response.completed" and "blocked" not in done.row["flags"]
    assert done.row["leftovers"] == {"ambiguous": 1}


def _after_a_streamed_message(second: dict[str, Any], *, ended: bool = True) -> list[dict[str, Any]]:
    """A Responses answer of items with no id: a message streamed by deltas at 0 (``ended``: its item's end given too),
    then ``second`` given whole in its own `output_item.done` at 1, then both in `response.completed`."""
    first = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "ok"}]}
    created = {"type": "response.created", "response": {"id": "resp_1", "output": []}}
    streamed = [
        {"type": "response.output_item.added", "output_index": 0, "item": {**first, "content": []}},
        {"type": "response.output_text.delta", "output_index": 0, "content_index": 0, "delta": "ok"},
        {"type": "response.output_text.done", "output_index": 0, "content_index": 0, "text": "ok"},
    ]
    if ended:
        streamed.append({"type": "response.output_item.done", "output_index": 0, "item": first})
    empty = {**second, "content": []} if second["type"] == "message" else {**second, "arguments": ""}
    return [
        created,
        *streamed,
        {"type": "response.output_item.added", "output_index": 1, "item": empty},
        {"type": "response.output_item.done", "output_index": 1, "item": second},
        {"type": "response.completed", "response": {"id": "resp_1", "output": [first, second]}},
    ]


_SAID_ITEM = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": SAID}]}
_CALL_ITEM = {"type": "function_call", "call_id": "call_1", "name": "pay", "arguments": LEFT}


@pytest.mark.parametrize("second", ["message", "call"])
@NO_ID
@pytest.mark.parametrize("hold", [True, False], ids=["hold", "report"])
async def test_an_item_with_no_id_after_a_streamed_one_with_none_is_checked(tmp_path, hold, how, second):
    """Review Important 1 of 0.18.1's Tasks 1-3: an item with no id given whole after another with none streamed by
    deltas was taken for that one, never checked: a call with a place reached the agent before the turn failed, and
    its places were never reported. Items with no id are known by their place in the output: each is checked once,
    a call held before any of it goes out, over SSE as over the WebSocket."""
    frames = _no_id(_after_a_streamed_message(_SAID_ITEM if second == "message" else _CALL_ITEM), how)

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", _sse([(e["type"], e) for e in frames])

    done = await _exchange(tmp_path / "sse", answer, protocol="responses", stream=True, hold=hold)
    sse_got = _events(done.wire)
    ws_got, _, ws_row, _ = _ws_turn(tmp_path / "ws", _Provider(CLEAN, frames=frames), hold)
    for got, row in ((sse_got, done.row), (ws_got, ws_row)):
        assert row["leftovers"] == {"ambiguous": 1}
        if hold and second == "call":
            assert not any("Ettore" in str(given) for given in _calls_out(got)), _calls_out(got)
            assert got[-1]["type"] == "response.failed" and row["block_reason"] == "leftover-held"
        else:
            assert got[-1]["type"] == "response.completed" and "blocked" not in row["flags"]


@pytest.mark.parametrize("second", ["message", "call"])
@NO_ID
@pytest.mark.parametrize("hold", [True, False], ids=["hold", "report"])
async def test_another_item_with_no_id_at_a_place_seen_at_the_end_is_checked(tmp_path, hold, how, second):
    """Re-review Important 1 of 0.18.1's Tasks 1-3: an item with no id that the response's end gives at a place where
    another was seen (a provider that does not lay its output out as OpenAI does) is not that one: checked there, by
    what it says, never skipped by its place alone; a call held before any of it goes out, over SSE as over the
    WebSocket."""
    first = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "ok"}]}
    other = _SAID_ITEM if second == "message" else _CALL_ITEM
    frames = [
        {"type": "response.created", "response": {"id": "resp_1", "output": []}},
        {"type": "response.output_item.added", "output_index": 0, "item": {**first, "content": []}},
        {"type": "response.output_text.delta", "output_index": 0, "content_index": 0, "delta": "ok"},
        {"type": "response.output_text.done", "output_index": 0, "content_index": 0, "text": "ok"},
        {"type": "response.output_item.done", "output_index": 0, "item": first},
        {"type": "response.completed", "response": {"id": "resp_1", "output": [other]}},
    ]

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", _sse([(e["type"], e) for e in _no_id(frames, how)])

    done = await _exchange(tmp_path / "sse", answer, protocol="responses", stream=True, hold=hold)
    ws_got, _, ws_row, _ = _ws_turn(tmp_path / "ws", _Provider(CLEAN, frames=_no_id(frames, how)), hold)
    for got, row in ((_events(done.wire), done.row), (ws_got, ws_row)):
        assert row["leftovers"] == {"ambiguous": 1}
        if hold and second == "call":
            assert not any("Ettore" in str(given) for given in _calls_out(got)), _calls_out(got)
            assert got[-1]["type"] == "response.failed" and row["block_reason"] == "leftover-held"
        else:
            assert got[-1]["type"] == "response.completed" and "blocked" not in row["flags"]


@NO_ID
@pytest.mark.parametrize("hold", [True, False], ids=["hold", "report"])
async def test_a_message_with_no_id_streamed_then_given_at_the_end_is_counted_once(tmp_path, hold, how):
    """Review Minor 2: a message with no id streamed by deltas, its item's end not given, then given again in
    `response.completed`, is known there by its place: checked once, its place counted once."""
    said = [
        {"type": "response.created", "response": {"id": "resp_1", "output": []}},
        {"type": "response.output_text.delta", "output_index": 0, "content_index": 0, "delta": SAID},
        {"type": "response.output_text.done", "output_index": 0, "content_index": 0, "text": SAID},
        {"type": "response.completed", "response": {"id": "resp_1", "output": [_SAID_ITEM]}},
    ]

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", _sse([(e["type"], e) for e in _no_id(said, how)])

    done = await _exchange(tmp_path, answer, protocol="responses", stream=True, hold=hold)
    assert _events(done.wire)[-1]["type"] == "response.completed" and "blocked" not in done.row["flags"]
    assert done.row["leftovers"] == {"ambiguous": 1}


@NO_ID
@pytest.mark.parametrize("hold", [True, False], ids=["hold", "report"])
async def test_an_item_with_neither_id_nor_place_is_checked_and_unread_under_hold(tmp_path, hold, how):
    """An item that gives neither an id nor its place cannot be told from another: checked wherever it is met, never
    taken as seen, and under `hold` read as unread, the answer stopped before it goes."""
    said = [
        {"type": "response.created", "response": {"id": "resp_1", "output": []}},
        {"type": "response.output_item.done", "item": _SAID_ITEM},
        {"type": "response.completed", "response": {"id": "resp_1", "output": []}},
    ]

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", _sse([(e["type"], e) for e in _no_id(said, how)])

    done = await _exchange(tmp_path, answer, protocol="responses", stream=True, hold=hold)
    got = _events(done.wire)
    if hold:
        assert got[-1]["type"] == "response.failed" and got[-1]["response"]["error"]["message"] == unread_words()
        assert not any(SAID in str(event) or "Mario" in str(event) for event in got)
        assert done.row["block_reason"] == "leftover-held" and done.row["leftovers"].get("not-checked") == 1
    else:
        assert got[-1]["type"] == "response.completed" and done.row["leftovers"] == {"ambiguous": 1}


def _whole_calls_input(event: str) -> list[dict[str, Any]]:
    """The call of ``_CALL_ITEM`` at the place 0, its input first whole in ``event``."""
    empty = {**_CALL_ITEM, "arguments": ""}
    done = {"type": "response.output_item.done", "output_index": 0, "item": _CALL_ITEM}
    if event == "item-done":
        return [{"type": "response.output_item.added", "output_index": 0, "item": empty}, done]
    if event == "item-added":
        return [{"type": "response.output_item.added", "output_index": 0, "item": _CALL_ITEM}, done]
    return [
        {"type": "response.output_item.added", "output_index": 0, "item": empty},
        {"type": "response.function_call_arguments.done", "output_index": 0, "arguments": LEFT},
        done,
    ]


@NO_ID
@pytest.mark.parametrize("event", ["item-done", "item-added", "arguments-done"])
@pytest.mark.parametrize("hold", [True, False], ids=["hold", "report"])
async def test_a_call_with_no_id_at_a_place_given_twice_is_checked_where_it_is_met(tmp_path, hold, event, how):
    """A provider that gives no id and the same place to two items (``output_index`` 0 for each): the second, a call
    given whole, is not the message streamed there before: checked by what it says where it is met, held before any of
    it goes out, and reported though the response's end gives no item."""
    first = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "ok"}]}
    frames = [
        {"type": "response.created", "response": {"id": "resp_1", "output": []}},
        {"type": "response.output_item.added", "output_index": 0, "item": {**first, "content": []}},
        {"type": "response.output_text.delta", "output_index": 0, "content_index": 0, "delta": "ok"},
        {"type": "response.output_text.done", "output_index": 0, "content_index": 0, "text": "ok"},
        {"type": "response.output_item.done", "output_index": 0, "item": first},
        *_whole_calls_input(event),
        {"type": "response.completed", "response": {"id": "resp_1", "output": []}},
    ]

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", _sse([(e["type"], e) for e in _no_id(frames, how)])

    done = await _exchange(tmp_path, answer, protocol="responses", stream=True, hold=hold)
    got = _events(done.wire)
    assert done.row["leftovers"] == {"ambiguous": 1}
    if hold:
        assert not any("Ettore" in str(given) for given in _calls_out(got)), _calls_out(got)
        assert got[-1]["type"] == "response.failed" and done.row["block_reason"] == "leftover-held"
    else:
        assert got[-1]["type"] == "response.completed" and "blocked" not in done.row["flags"]


@NO_ID
@pytest.mark.parametrize("kind", ["message", "call"])
async def test_an_item_with_no_id_streamed_ended_and_given_again_is_counted_once(tmp_path, kind, how):
    """An item with no id streamed by deltas, then given whole by its own end and by the response's, says the same each
    time: checked as its deltas end, its place counted once."""
    if kind == "message":
        item, key, at = _SAID_ITEM, "text", {"output_index": 0, "content_index": 0}
        event, said, pieces = "response.output_text", SAID, [SAID[:9], SAID[9:]]
    else:
        item, key, at = _CALL_ITEM, "arguments", {"output_index": 0}
        event, said, pieces = "response.function_call_arguments", LEFT, [LEFT[:5], LEFT[5:]]
    empty = {**item, "content": []} if kind == "message" else {**item, "arguments": ""}
    frames = [
        {"type": "response.created", "response": {"id": "resp_1", "output": []}},
        {"type": "response.output_item.added", "output_index": 0, "item": empty},
        *({"type": f"{event}.delta", **at, "delta": piece} for piece in pieces),
        {"type": f"{event}.done", **at, key: said},
        {"type": "response.output_item.done", "output_index": 0, "item": item},
        {"type": "response.completed", "response": {"id": "resp_1", "output": [item]}},
    ]

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", _sse([(e["type"], e) for e in _no_id(frames, how)])

    done = await _exchange(tmp_path, answer, protocol="responses", stream=True, hold=False)
    assert _events(done.wire)[-1]["type"] == "response.completed" and "blocked" not in done.row["flags"]
    assert done.row["leftovers"] == {"ambiguous": 1}


def _streamed_as_vllm_does(texts: list[str]) -> list[dict[str, Any]]:
    """``texts``, a message each, as vLLM 0.10.1 streams them: every id an empty text, and each message ended at the
    place after the one its deltas were given at; `response.completed` gives no item."""
    frames: list[dict[str, Any]] = [{"type": "response.created", "response": {"id": "resp_1", "output": []}}]
    for place, text in enumerate(texts, start=1):
        item = {"type": "message", "id": "", "role": "assistant", "content": []}
        at, after = {"output_index": place}, {"output_index": place + 1}
        part = {"item_id": "", "content_index": 0}
        cut = text.rindex(" ") + 1
        frames += [
            {"type": "response.output_item.added", **at, "item": item},
            {"type": "response.output_text.delta", **at, **part, "delta": text[:cut]},
            {"type": "response.output_text.delta", **at, **part, "delta": text[cut:]},
            {"type": "response.output_text.done", **after, **part, "text": text},
            {"type": "response.output_item.done", **after,
             "item": {**item, "content": [{"type": "output_text", "text": text}]}},
        ]  # fmt: skip
    return [*frames, {"type": "response.completed", "response": {"id": "resp_1", "output": []}}]


@pytest.mark.parametrize("hold", [True, False], ids=["hold", "report"])
async def test_messages_with_no_id_ended_at_the_next_place_are_restored_in_place_and_counted_once(tmp_path, hold):
    """A provider that gives no id may end an item at another place than its deltas' (vLLM 0.10.1, the next one): the
    end is known there by what it says. The text its deltas held back goes out with them, before the next message, and
    a place is counted once."""
    frames = _streamed_as_vllm_does(["Dear Zanardi", "Ettore wrote to Brambilla"])

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", _sse([(e["type"], e) for e in frames])

    done = await _exchange(tmp_path, answer, protocol="responses", stream=True, hold=hold)
    got = _events(done.wire)
    assert [event["type"] for event in got] == [event["type"] for event in frames]
    given = {1: "", 2: ""}
    for event in got:
        if event["type"] == "response.output_text.delta":
            given[event["output_index"]] += event["delta"]
    assert given == {1: "Dear Rossi", 2: "Ettore wrote to Bianchi"}
    assert done.row["leftovers"] == {"ambiguous": 1} and "blocked" not in done.row["flags"]


def _ends_otherwise(kind: str, event: str, named: bool) -> list[dict[str, Any]]:
    """A call whose deltas are clean and whose whole input, given after them by ``event``, is another one with a
    place: its own `.done`, its item's end with no `.done`, or the response's end after both."""
    custom = kind == "custom"
    key, name = ("input", "custom_tool_call_input") if custom else ("arguments", "function_call_arguments")
    clean, left = ("to Zanardi", "to Ettore") if custom else (CLEAN, LEFT)
    item = {"type": "custom_tool_call" if custom else "function_call", "call_id": "call_1", "name": "pay", key: ""}
    at: dict[str, Any] = {"output_index": 0}
    if named:
        item, at = {**item, "id": "call_item"}, {**at, "item_id": "call_item"}
    frames: list[dict[str, Any]] = [
        {"type": "response.created", "response": {"id": "resp_1", "output": []}},
        {"type": "response.output_item.added", "output_index": 0, "item": item},
        {"type": f"response.{name}.delta", **at, "delta": clean[:4]},
        {"type": f"response.{name}.delta", **at, "delta": clean[4:]},
    ]
    if event != "item-done":
        frames.append({"type": f"response.{name}.done", **at, key: left if event == "input-done" else clean})
    last = {**item, key: clean if event == "completed" else left}
    frames.append({"type": "response.output_item.done", "output_index": 0, "item": last})
    output = [{**item, key: left}] if event == "completed" else []
    return [*frames, {"type": "response.completed", "response": {"id": "resp_1", "output": output}}]


@pytest.mark.parametrize("named", [True, False], ids=["id", "no-id"])
@pytest.mark.parametrize("event", ["input-done", "item-done", "completed"])
@pytest.mark.parametrize("kind", ["custom", "function"])
@pytest.mark.parametrize("hold", [True, False], ids=["hold", "report"])
async def test_a_call_whose_end_says_other_than_its_deltas_is_checked_by_its_end(tmp_path, hold, kind, event, named):
    """An input given whole after its deltas, and not what they said, was passed on unchecked, as the deltas had been:
    it is checked where it is met, with an id or with none; held, it never reaches the agent."""
    if not hold and event == "item-done" and kind == "function":
        pytest.skip("arguments never ended by their own event end the answer under `report`")

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", _sse([(e["type"], e) for e in _ends_otherwise(kind, event, named)])

    done = await _exchange(tmp_path, answer, protocol="responses", stream=True, hold=hold)
    got = _events(done.wire)
    assert done.row["leftovers"] == {"ambiguous": 1}
    if hold:
        assert not any("Ettore" in str(given) for given in _calls_out(got)), _calls_out(got)
        assert got[-1]["type"] == "response.failed" and done.row["block_reason"] == "leftover-held"
    else:
        assert got[-1]["type"] == "response.completed" and "blocked" not in done.row["flags"]


@pytest.mark.parametrize("named", [True, False], ids=["id", "no-id"])
@pytest.mark.parametrize("kind", ["custom", "function"])
async def test_a_call_added_whole_after_its_deltas_is_held_before_it_goes(tmp_path, kind, named):
    """A call's item added, its input whole, while its deltas are still open: what they say is not checked yet, and the
    item is, before it goes out: held, none of it reaches the agent, over SSE as over the WebSocket."""
    custom = kind == "custom"
    key, name = ("input", "custom_tool_call_input") if custom else ("arguments", "function_call_arguments")
    left = "to Ettore" if custom else LEFT
    item = {"type": "custom_tool_call" if custom else "function_call", "call_id": "call_1", "name": "pay", key: left}
    at: dict[str, Any] = {"output_index": 0}
    if named:
        item, at = {**item, "id": "call_item"}, {**at, "item_id": "call_item"}
    frames = [
        {"type": "response.created", "response": {"id": "resp_1", "output": []}},
        {"type": f"response.{name}.delta", **at, "delta": left},
        {"type": "response.output_item.added", "output_index": 0, "item": item},
        {"type": f"response.{name}.done", **at, key: left},
        {"type": "response.output_item.done", "output_index": 0, "item": item},
        {"type": "response.completed", "response": {"id": "resp_1", "output": []}},
    ]

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", _sse([(e["type"], e) for e in frames])

    done = await _exchange(tmp_path / "sse", answer, protocol="responses", stream=True)
    ws_got, _, ws_row, _ = _ws_turn(tmp_path / "ws", _Provider(CLEAN, frames=frames), True)
    for got, row in ((_events(done.wire), done.row), (ws_got, ws_row)):
        assert not any("Ettore" in str(given) for given in _calls_out(got)), _calls_out(got)
        assert got[-1]["type"] == "response.failed" and row["block_reason"] == "leftover-held"


@pytest.mark.parametrize("hold", [True, False], ids=["hold", "report"])
async def test_a_call_with_no_id_ended_empty_ends_no_other_call(tmp_path, hold):
    """A call with no id that ends with no arguments, while the one of the place before has given none yet, ends
    itself alone: the other goes on, and the answer with it."""
    first = {"type": "function_call", "call_id": "call_1", "name": "pay", "arguments": ""}
    second = {"type": "function_call", "call_id": "call_2", "name": "list", "arguments": ""}
    kind = "response.function_call_arguments"
    frames = [
        {"type": "response.created", "response": {"id": "resp_1", "output": []}},
        {"type": "response.output_item.added", "output_index": 0, "item": first},
        {"type": f"{kind}.delta", "output_index": 0, "delta": ""},
        {"type": "response.output_item.added", "output_index": 1, "item": second},
        {"type": f"{kind}.done", "output_index": 1, "arguments": ""},
        {"type": f"{kind}.delta", "output_index": 0, "delta": CLEAN},
        {"type": f"{kind}.done", "output_index": 0, "arguments": CLEAN},
        {"type": "response.output_item.done", "output_index": 0, "item": {**first, "arguments": CLEAN}},
        {"type": "response.completed", "response": {"id": "resp_1", "output": []}},
    ]

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", _sse([(e["type"], e) for e in frames])

    done = await _exchange(tmp_path, answer, protocol="responses", stream=True, hold=hold)
    got = _events(done.wire)
    assert got[-1]["type"] == "response.completed" and "blocked" not in done.row["flags"]
    assert json.loads(_calls_out(got)[-1]) == {"to": "Rossi"}


@pytest.mark.parametrize("named", [True, False], ids=["id", "no-id"])
async def test_a_text_whose_end_says_other_than_its_deltas_is_reported(tmp_path, named):
    """A message's text that its own end gives otherwise than its deltas is checked there: its place reported once."""
    at: dict[str, Any] = {"output_index": 0, "content_index": 0}
    item = dict(_SAID_ITEM)
    if named:
        at, item = {**at, "item_id": "msg_1"}, {**item, "id": "msg_1"}
    frames = [
        {"type": "response.created", "response": {"id": "resp_1", "output": []}},
        {"type": "response.output_item.added", "output_index": 0, "item": {**item, "content": []}},
        {"type": "response.output_text.delta", **at, "delta": "ok"},
        {"type": "response.output_text.done", **at, "text": SAID},
        {"type": "response.output_item.done", "output_index": 0, "item": item},
        {"type": "response.completed", "response": {"id": "resp_1", "output": [item]}},
    ]

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", _sse([(e["type"], e) for e in frames])

    done = await _exchange(tmp_path, answer, protocol="responses", stream=True, hold=False)
    assert _events(done.wire)[-1]["type"] == "response.completed"
    assert done.row["leftovers"] == {"ambiguous": 1}


@NO_ID
async def test_a_message_with_no_id_and_an_empty_part_is_counted_once(tmp_path, how):
    """A part with no text, which no delta gives, makes a message streamed by deltas no other message."""
    item = {**_SAID_ITEM, "content": [{"type": "output_text", "text": SAID}, {"type": "output_text", "text": ""}]}
    at = {"output_index": 0, "content_index": 0}
    frames = [
        {"type": "response.created", "response": {"id": "resp_1", "output": []}},
        {"type": "response.output_item.added", "output_index": 0, "item": {**item, "content": []}},
        {"type": "response.output_text.delta", **at, "delta": SAID},
        {"type": "response.output_text.done", **at, "text": SAID},
        {"type": "response.output_item.done", "output_index": 0, "item": item},
        {"type": "response.completed", "response": {"id": "resp_1", "output": [item]}},
    ]

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        return "text/event-stream", _sse([(e["type"], e) for e in _no_id(frames, how)])

    done = await _exchange(tmp_path, answer, protocol="responses", stream=True, hold=False)
    assert _events(done.wire)[-1]["type"] == "response.completed"
    assert done.row["leftovers"] == {"ambiguous": 1}


def test_a_websocket_turn_that_failed_carries_nothing_into_the_next(tmp_path):
    """Review Minor 4: a turn ending in `response.failed` ends its stream as any turn's end does, so that what it saw
    is not carried into the next turn on the same restores: a message with no id given only at that turn's end, at a
    place the failed turn saw an item at, is checked there."""
    created = {"type": "response.created", "response": {"id": "resp_1", "output": []}}
    first = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "ok"}]}
    failed = {"type": "response.failed", "response": {"id": "resp_1", "status": "failed", "error": {"code": "x"}}}
    each = [
        [created, {"type": "response.completed", "response": {"id": "resp_1", "output": []}}],
        [created, {"type": "response.output_item.done", "output_index": 0, "item": first}, failed],
        _message_only_at_the_end(named=False),
    ]
    got, _, rows, _ = _ws_turns(tmp_path, _Provider(CLEAN, each=each), False, turns=3)
    assert [turn[-1]["type"] for turn in got] == ["response.completed", "response.failed", "response.completed"]
    assert rows[2]["leftovers"] == {"ambiguous": 1}


@pytest.mark.parametrize("hold", [True, False], ids=["hold", "report"])
def test_a_websocket_turn_that_failed_in_a_calls_arguments_is_not_reported_clean(tmp_path, monkeypatch, hold):
    """A turn failed while a call's arguments were still open: none of them went out under either rule, as arguments in
    JSON are held whole until their end; never checked, cut short, they make the turn `not-checked` under `report`.
    What was kept of them is no longer counted in the connection's buffer."""
    streams: list[rewrite.ResponsesStream] = []
    made = rewrite.ResponsesStream.__init__

    def kept(self, ctx):
        made(self, ctx)
        streams.append(self)

    monkeypatch.setattr(rewrite.ResponsesStream, "__init__", kept)
    closed_at: list[int] = []
    close = rewrite.ResponsesStream.close

    def closing(self):
        close(self)
        closed_at.append(self.budget.held)

    monkeypatch.setattr(rewrite.ResponsesStream, "close", closing)
    call = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "pay", "arguments": ""}
    frames = [
        {"type": "response.created", "response": {"id": "resp_1", "output": []}},
        {"type": "response.output_item.added", "output_index": 0, "item": call},
        {"type": "response.function_call_arguments.delta", "item_id": "fc_1", "output_index": 0, "delta": LEFT[:-2]},
        {"type": "response.failed", "response": {"id": "resp_1", "status": "failed", "error": {"code": "x"}}},
    ]
    [got], _, [row], _ = _ws_turns(tmp_path, _Provider(CLEAN, each=[frames]), hold, stopped=False)
    assert got[-1]["type"] == "response.failed" and "blocked" not in row["flags"]
    assert _calls_out(got) == []
    assert len(streams) == 1 and closed_at and closed_at[0] == 0
    if not hold:
        assert row["leftovers"] == {"not-checked": 1}


@pytest.mark.parametrize("hold", [True, False], ids=["hold", "report"])
def test_a_binary_frame_is_flagged_or_stops_the_turn(tmp_path, hold):
    """Final review, agent M1: a binary frame from the provider is read no more than a text frame that does not parse
    (Ruling P2-31): under `report` it goes on as it came and the turn is `not-checked`; under `hold` the turn stops
    there, nothing of the frame passed on."""
    frames: list[Any] = [*_responses_shape("completed-only", CLEAN)]
    frames.insert(1, b"\x00\x01binary")
    got, closed, row, _ = _ws_turn(tmp_path, _Provider(CLEAN, frames=frames), hold)
    if hold:
        assert [event["type"] for event in got] == ["response.created", "response.failed"] and closed
        assert got[-1]["response"]["error"]["message"] == unread_words()
        assert row["block_reason"] == "leftover-held" and row["leftovers"].get("not-checked") == 1
    else:
        assert {"type": "binary", "bytes": b"\x00\x01binary"} in got and got[-1]["type"] == "response.completed"
        assert row["leftovers"].get("not-checked") == 1 and "blocked" not in row["flags"]


# --- Codex's WebSocket ------------------------------------------------------------------------------------------------


class _Provider:
    """A Responses provider over a WebSocket that answers each turn with a function call writing ``args``, then waits
    for the next turn. ``last``: a custom tool's input streamed instead, which only the turn's last frame
    (`response.completed`) ends."""

    def __init__(
        self, args: str, last: bool = False, frames: list[Any] | None = None, each: list[list[Any]] | None = None
    ) -> None:
        self.args = args
        self.last = last
        self.frames = frames  # sent as they are instead (a text as it is, anything else as JSON)
        self.each = each  # the frames of each turn in turn, instead
        self.turns: list[dict[str, Any]] = []
        self.server = serve(self.answer, "127.0.0.1", 0, close_timeout=2)
        self.port = self.server.socket.getsockname()[1]
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()

    def answer(self, connection) -> None:
        try:
            while True:
                self.turns.append(json.loads(connection.recv(timeout=10)))
                frames = self.each[len(self.turns) - 1] if self.each is not None else self.frames
                if frames is not None:
                    for frame in frames:
                        connection.send(frame if isinstance(frame, (str, bytes)) else json.dumps(frame))
                    continue
                if self.last:
                    item = {"type": "custom_tool_call", "id": "ct_1", "call_id": "call_1", "name": "pay", "input": ""}
                    for event in (
                        {"type": "response.created", "response": {"id": "resp_1"}},
                        {"type": "response.output_item.added", "output_index": 0, "item": item},
                        {"type": "response.custom_tool_call_input.delta", "item_id": "ct_1", "output_index": 0,
                         "delta": self.args},
                        {"type": "response.completed", "response": {"id": "resp_1", "status": "completed"}},
                    ):  # fmt: skip
                        connection.send(json.dumps(event))
                    continue
                call = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "pay", "arguments": ""}
                for event in (
                    {"type": "response.created", "response": {"id": "resp_1"}},
                    {"type": "response.output_item.added", "output_index": 0, "item": call},
                    {"type": "response.function_call_arguments.delta", "item_id": "fc_1", "output_index": 0,
                     "delta": self.args},
                    {"type": "response.function_call_arguments.done", "item_id": "fc_1", "output_index": 0,
                     "arguments": self.args},
                    {"type": "response.output_item.done", "output_index": 0, "item": {**call, "arguments": self.args}},
                    {"type": "response.completed", "response": {"id": "resp_1", "status": "completed"}},
                ):  # fmt: skip
                    connection.send(json.dumps(event))
        except (ConnectionClosed, TimeoutError):
            pass

    def close(self) -> None:
        self.server.shutdown()
        self.thread.join(timeout=5)


@pytest.mark.parametrize("hold", [True, False], ids=["hold", "report"])
def test_a_websocket_turns_tool_call_with_a_place_ends_with_an_error_frame(tmp_path, hold):
    got, closed, row, provider = _ws_turn(tmp_path, _Provider(LEFT), hold)
    assert "Ettore" not in provider.turns[0]["input"] or "Mario" not in json.dumps(provider.turns[0])
    kinds = [event["type"] for event in got]
    if hold:
        assert kinds == ["response.created", "response.output_item.added", "response.failed"]
        assert got[-1]["response"]["id"] == "resp_1" and got[-1]["response"]["error"]["code"] == "invalid_prompt"
        assert got[-1]["response"]["error"]["message"] == held_words("pay", ["ambiguous"])
        assert not any(event.get("delta") for event in got)
        assert closed
        assert row["leftovers"] == {"ambiguous": 1} and {"blocked", "leftover"} <= set(row["flags"])
        assert row["block_reason"] == "leftover-held"
    else:
        assert kinds[-1] == "response.completed"
        assert row["leftovers"] == {"ambiguous": 1} and "blocked" not in row["flags"]


def test_a_call_held_at_the_turns_last_frame_is_recorded_stopped(tmp_path):
    """Ruling P2-30: a custom tool's input that only the turn's last frame ends (`response.completed`) is held there,
    and its turn, sealed as that frame came, is recorded stopped all the same (``leftover-held``), its places counted."""
    got, closed, row, _ = _ws_turn(tmp_path, _Provider("Ettore", last=True), True)
    assert [event["type"] for event in got] == ["response.created", "response.output_item.added", "response.failed"]
    assert got[-1]["response"]["error"]["message"] == held_words("pay", ["ambiguous"]) and closed
    assert row["block_reason"] == "leftover-held" and {"blocked", "leftover", "error"} <= set(row["flags"])
    assert row["leftovers"] == {"ambiguous": 1}


def test_a_call_held_at_the_turns_last_frame_is_counted_once(tmp_path, monkeypatch):
    """Task 15's parked finding (from P2-30): the turn held at its last frame was frozen twice, as it was sealed and
    again as it was held, so the exchanges metric counted it twice and the engine's restores were asked twice. It is
    counted once, stopped, and its conversation's restores are read once."""
    heard: list[tuple[str, tuple[Any, ...]]] = []

    class Metrics:
        def masked(self, found):
            heard.append(("masked", (found,)))

        def exchange(self, agent, stopped):
            heard.append(("exchange", (agent, stopped)))

        def stop(self, agent):
            heard.append(("stop", (agent,)))

        def waiting(self, delta):
            heard.append(("waiting", (delta,)))

        def apps(self, operation, texts, values):
            heard.append(("apps", (operation, texts, values)))

    snapshots: list[bool] = []
    real_snapshot = Recorder._snapshot

    def counted_snapshot(self, read):
        snapshots.append(True)
        return real_snapshot(self, read)

    monkeypatch.setattr(Recorder, "_snapshot", counted_snapshot)
    metrics = Metrics()
    unlisten = observe.listen(metrics)
    try:
        got, _, row, _ = _ws_turn(tmp_path, _Provider("Ettore", last=True), True)
    finally:
        unlisten()
    assert got[-1]["type"] == "response.failed" and row["block_reason"] == "leftover-held"
    told = [(name, args[1:]) for name, args in heard if name in ("exchange", "stop")]
    assert told == [("exchange", (False,)), ("stop", ())]
    assert len(snapshots) == 1


def _ws_turn(tmp_path, provider: _Provider, hold: bool) -> tuple[list[dict[str, Any]], list[int], Any, _Provider]:
    """One turn of a WebSocket through the real gateway, recorder and store, to ``provider``: what the client got,
    whether the socket closed, the history's row."""
    got, closed, rows, provider = _ws_turns(tmp_path, provider, hold)
    return got[0], closed, rows[0], provider


def _ws_turns(
    tmp_path, provider: _Provider, hold: bool, turns: int = 1, *, stopped: bool | None = None
) -> tuple[list[list[dict[str, Any]]], list[int], list[Any], _Provider]:
    """``turns`` turns of one WebSocket through the real gateway, recorder and store, to ``provider``: what the client
    got in each, whether the socket closed (waited for where the last turn is ``stopped``, by default under ``hold``),
    the history's rows in the turns' order."""
    built = build(Config(ner="off", identity=IdentityConfig(enabled=False)), Vault(ROOT_KEY))
    mediator = Mediator(built.engine, built.verifier)
    mediator.leftovers = "hold" if hold else "report"
    _person(built.engine, *MARIO)
    _person(built.engine, *LUCA)
    store = ExchangeStore(tmp_path / "exchanges.db", ROOT_KEY)
    recorder = Recorder(store, engine=built.engine, history="full")
    app = create_app(
        GatewayConfig(
            mediator=mediator,
            recorder=recorder,
            upstreams=[Upstream("relay", "/relay", f"http://127.0.0.1:{provider.port}")],
        )
    )
    each: list[list[dict[str, Any]]] = []
    closed: list[int] = []
    try:
        with (
            TestClient(app, base_url="http://127.0.0.1:5283") as client,
            client.websocket_connect("/relay/v1/responses", headers={"host": "127.0.0.1:5283"}) as socket,
        ):
            try:
                for _ in range(turns):
                    each.append([])
                    _ws_answer(socket, each[-1])
                if hold if stopped is None else stopped:
                    socket.receive_json()  # the socket closes after the stop
            except Exception as exc:  # the close
                closed.append(getattr(exc, "code", 0))
        assert recorder.drain(30)
        rows = list(reversed(store.list()[0]))  # newest first there
    finally:
        provider.close()
        mediator.executor.shutdown(wait=True)
        mediator.bridge_executor.shutdown(wait=True)
        mediator.close()
        recorder.close()
        store.close()
    return each, closed, rows, provider


def _ws_answer(socket, got: list[dict[str, Any]]) -> None:
    """One turn asked on ``socket``: what the client got, up to the turn's end, put in ``got``."""
    socket.send_json({"type": "response.create", "model": "gpt-4o", "input": PEOPLE})
    for _ in range(20):
        message = socket.receive()
        if message["type"] == "websocket.close":
            raise WebSocketDisconnect(message.get("code", 1000))
        if message.get("text") is None:  # a binary frame, passed on as it came
            got.append({"type": "binary", "bytes": message.get("bytes")})
            continue
        text = message["text"]
        try:
            event = json.loads(text)
        except ValueError:  # a frame that is no JSON, passed on as it came
            event = {"type": "not-json", "text": text}
        got.append(event)
        if event.get("type") in ("response.completed", "response.failed", "error"):
            return


# --- a held call's values are not marked (0.19.0's Task 4, fix round 1) ----------------------------------------------


def _marking(marks: Any) -> Mediator:
    """A mediator under the rule "hold" whose vault writes its marks to ``marks``, a value of each kind of the answers
    below learnt: the two people whose fakes share a first name, and two strict values (``test_marked_answers``)."""
    from .test_marked_answers import _mediator

    mediator = _mediator(marks)
    mediator.leftovers = "hold"
    _person(mediator.engine, *MARIO)
    _person(mediator.engine, *LUCA)
    return mediator


def _held_and_given() -> tuple[str, str, str]:
    """A text that puts back one strict value and a call held for its shared first name that puts back the other: the
    text, the call's arguments, and the request's words (the people, the invoices' tool output)."""
    from .test_marked_answers import CODE_FAKE, OTHER_FAKE, TEXT

    return f"Invoice {OTHER_FAKE} is paid.", json.dumps({"to": "Ettore", "invoice": CODE_FAKE}), f"{PEOPLE} {TEXT}"


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("where", ["on the loop", "off the loop"])
async def test_a_held_calls_values_are_not_marked_in_a_stream(protocol, where):
    """The values a tool call held puts back are never marked as given back, as none of them goes out; a value the
    answer's text put back before it went out marked before its event, as always. The call checked on the event loop
    or, too long for it, on the engine's thread."""
    from .test_marked_answers import CODE, OTHER, _closed, _id, _Marks, _prepared, _streamed

    marks = _Marks()
    mediator = _marking(marks)
    try:
        said, args, asked = _held_and_given()
        if where == "off the loop":
            args = json.dumps({"pad": "x" * (GUARD_ON_LOOP + 1024), **json.loads(args)})
        prepared = await _prepared(mediator, protocol, True, asked)
        pieces = await _streamed(mediator, prepared, _stream(protocol, said, args), marks)
        wire = b"".join(piece for piece, _ in pieces)
        assert _stop_words(protocol, _events(wire)[-1]) == held_words("pay", ["ambiguous"])
        assert CODE.encode() not in wire
        other = _id(mediator, OTHER)
        holding = [seen for piece, seen in pieces if OTHER.encode() in piece]
        assert holding and all(other in seen for seen in holding)
        assert marks.marked() == {other}
    finally:
        _closed(mediator)


async def test_a_held_input_ended_by_the_streams_end_is_not_marked():
    """A custom tool's input streamed as text that only the stream's end ends (its rewriter holds it until then) and
    that is held there: the value it puts back is not marked; the text before it went out marked."""
    from .test_marked_answers import CODE, CODE_FAKE, OTHER, _closed, _id, _Marks, _prepared, _streamed

    marks = _Marks()
    mediator = _marking(marks)
    try:
        said, _, asked = _held_and_given()
        message = {"type": "message", "id": "msg_1", "role": "assistant", "content": []}
        text = {"item_id": "msg_1", "output_index": 0, "content_index": 0}
        item = {"type": "custom_tool_call", "id": "ct_1", "call_id": "call_1", "name": "pay", "input": ""}
        events: list[tuple[str | None, dict[str, Any]]] = [
            ("response.created", {"type": "response.created", "response": {"id": "resp_1", "output": []}}),
            ("response.output_item.added", {"type": "response.output_item.added", "output_index": 0, "item": message}),
            ("response.output_text.delta", {"type": "response.output_text.delta", **text, "delta": said}),
            ("response.output_text.done", {"type": "response.output_text.done", **text, "text": said}),
            ("response.output_item.done", {"type": "response.output_item.done", "output_index": 0,
                                           "item": {**message, "content": [{"type": "output_text", "text": said}]}}),
            ("response.output_item.added", {"type": "response.output_item.added", "output_index": 1, "item": item}),
            ("response.custom_tool_call_input.delta", {"type": "response.custom_tool_call_input.delta",
                                                       "item_id": "ct_1", "output_index": 1,
                                                       "delta": f"Ettore {CODE_FAKE}"}),
        ]  # fmt: skip
        prepared = await _prepared(mediator, "responses", True, asked)
        pieces = await _streamed(mediator, prepared, events, marks)
        wire = b"".join(piece for piece, _ in pieces)
        assert _stop_words("responses", _events(wire)[-1]) == held_words("pay", ["ambiguous"])
        assert CODE.encode() not in wire
        other = _id(mediator, OTHER)
        holding = [seen for piece, seen in pieces if OTHER.encode() in piece]
        assert holding and all(other in seen for seen in holding)
        assert marks.marked() == {other}
    finally:
        _closed(mediator)


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_a_whole_answer_held_marks_nothing(protocol):
    """A whole answer with a call held is refused whole: none of its values is marked, its text's neither."""
    from .test_marked_answers import _closed, _Marks, _prepared, _whole_answer

    marks = _Marks()
    mediator = _marking(marks)
    try:
        said, args, asked = _held_and_given()
        prepared = await _prepared(mediator, protocol, False, asked)
        with pytest.raises(LeftoverHeld):
            await _whole_answer(mediator, prepared, _whole(protocol, said, args))
        assert marks.writes == []
    finally:
        _closed(mediator)


async def _ws_held(
    mediator: Mediator, events: list[dict[str, Any]], marks: Any
) -> tuple[list[tuple[str, set[str]]], Any]:
    """A Codex WebSocket turn asked with the people and the invoices (``_held_and_given``), answered with ``events``:
    each frame as it went to the client, with what the store had marked then, and the stop that held the turn."""
    from latet.gateway.response_transforms import WSResponseRewriter

    from .test_marked_answers import _input

    session = mediator.engine.session("ws:held")
    frame = json.dumps({"type": "response.create", "model": "gpt-5", "input": _input(_held_and_given()[2])})
    _, prepared = await asyncio.to_thread(mediator.mask_ws_frame, frame, session, UPSTREAMS["responses"])
    assert prepared is not None and prepared.block_reason is None
    rewriter = WSResponseRewriter(mediator, session)
    rewriter.observe(prepared)
    sent: list[tuple[str, set[str]]] = []
    for event in events:
        try:
            sent += [(text, marks.marked()) for text in await rewriter.restored(json.dumps(event))]
        except LeftoverHeld as error:
            return sent, error
    return sent, None


async def test_a_websocket_turns_held_call_is_not_marked():
    """A Codex WebSocket turn whose call is held: the frame that ends it never goes, the values it puts back are not
    marked; the frames of its text went out marked."""
    from .test_marked_answers import CODE, OTHER, _closed, _id, _Marks

    marks = _Marks()
    mediator = _marking(marks)
    try:
        said, args, _ = _held_and_given()
        sent, held = await _ws_held(mediator, [event for _, event in _stream("responses", said, args)], marks)
        assert held is not None and held.tool == "pay"
        assert not any(CODE in text for text, _ in sent)
        other = _id(mediator, OTHER)
        holding = [seen for text, seen in sent if OTHER in text]
        assert holding and all(other in seen for seen in holding)
        assert marks.marked() == {other}
    finally:
        _closed(mediator)


def _text_input_in_two(protocol: str, ended: str) -> list[tuple[str | None, dict[str, Any]]]:
    """An answer of ``protocol`` whose text puts back one strict value (``_held_and_given``), then calls `pay` with an
    input written as text (a Responses custom tool's, a Gemini argument streamed) in two pieces: the other value's fake
    whole in the first, the shared first name that holds the call in the second. ``ended``: by the input's own end, or
    by the stream's end (on a WebSocket, the turn's last frame)."""
    from .test_marked_answers import CODE_FAKE

    said = _held_and_given()[0]
    pieces = [f"{CODE_FAKE} is the invoice; pay it to ", "Ettore"]
    if protocol == "gemini":

        def call(*parts: dict[str, Any], more: bool = True, **named: Any) -> dict[str, Any]:
            body = {
                **named,
                **({"partialArgs": list(parts)} if parts else {}),
                **({"willContinue": True} if more else {}),
            }
            return {"candidates": [{"index": 0, "content": {"role": "model", "parts": [{"functionCall": body}]}}]}

        events: list[tuple[str | None, dict[str, Any]]] = [
            (None, {"candidates": [{"index": 0, "content": {"role": "model", "parts": [{"text": said}]}}]}),
            (None, call(name="pay")),
            *((None, call({"jsonPath": "$.note", "stringValue": piece, "willContinue": True})) for piece in pieces),
        ]
        return events + ([(None, call(more=False))] if ended == "by its own end" else [])
    message = {"type": "message", "id": "msg_1", "role": "assistant", "content": []}
    text = {"item_id": "msg_1", "output_index": 0, "content_index": 0}
    item = {"type": "custom_tool_call", "id": "ct_1", "call_id": "call_1", "name": "pay", "input": ""}
    whole = "".join(pieces)
    events = [
        ("response.created", {"type": "response.created", "response": {"id": "resp_1", "output": []}}),
        ("response.output_item.added", {"type": "response.output_item.added", "output_index": 0, "item": message}),
        ("response.output_text.delta", {"type": "response.output_text.delta", **text, "delta": said}),
        ("response.output_text.done", {"type": "response.output_text.done", **text, "text": said}),
        ("response.output_item.done", {"type": "response.output_item.done", "output_index": 0,
                                       "item": {**message, "content": [{"type": "output_text", "text": said}]}}),
        ("response.output_item.added", {"type": "response.output_item.added", "output_index": 1, "item": item}),
        *(("response.custom_tool_call_input.delta", {"type": "response.custom_tool_call_input.delta",
                                                     "item_id": "ct_1", "output_index": 1, "delta": piece})
          for piece in pieces),
    ]  # fmt: skip
    if ended == "by its own end":
        events += [
            ("response.custom_tool_call_input.done", {"type": "response.custom_tool_call_input.done", "item_id": "ct_1",
                                                      "output_index": 1, "input": whole}),
            ("response.output_item.done", {"type": "response.output_item.done", "output_index": 1,
                                           "item": {**item, "input": whole}}),
        ]  # fmt: skip
    if ended != "by the stream's end":  # a turn's last frame ends what is still open
        events.append(
            ("response.completed", {"type": "response.completed", "response": {"id": "resp_1", "output": []}})
        )
    return events


@pytest.mark.parametrize("protocol", ["responses", "gemini"])
@pytest.mark.parametrize("ended", ["by its own end", "by the stream's end"])
async def test_a_held_text_input_is_not_marked_for_a_fake_before_its_last_piece(protocol, ended):
    """A tool's input written as text, held, whose value's fake is whole in a piece before its last: the value is not
    marked when that piece is restored (nothing of the input goes out then), nor when the input is held; the text's
    value went out marked before its event (task 4's re-review, finding 3)."""
    from .test_marked_answers import CODE, OTHER, _closed, _id, _Marks, _prepared, _streamed

    marks = _Marks()
    mediator = _marking(marks)
    try:
        prepared = await _prepared(mediator, protocol, True, _held_and_given()[2])
        pieces = await _streamed(mediator, prepared, _text_input_in_two(protocol, ended), marks)
        wire = b"".join(piece for piece, _ in pieces)
        assert _stop_words(protocol, _events(wire)[-1]) == held_words("pay", ["ambiguous"])
        assert CODE.encode() not in wire
        other = _id(mediator, OTHER)
        holding = [seen for piece, seen in pieces if OTHER.encode() in piece]
        assert holding and all(other in seen for seen in holding)
        assert marks.marked() == {other}
    finally:
        _closed(mediator)


@pytest.mark.parametrize("protocol", ["responses", "gemini"])
async def test_a_text_input_not_held_is_marked_before_its_first_piece_leaves(protocol):
    """Under `report` nothing is held: the same input goes out a piece at a time, and the value whole in its first
    piece is marked before that piece leaves (Review Focus 3, P1), not at the input's end."""
    from .test_marked_answers import CODE, _closed, _id, _Marks, _prepared, _streamed

    marks = _Marks()
    mediator = _marking(marks)
    mediator.leftovers = "report"
    try:
        prepared = await _prepared(mediator, protocol, True, _held_and_given()[2])
        events = _text_input_in_two(protocol, "by its own end")
        pieces = await _streamed(mediator, prepared, events, marks)
        first = next(i for i, (piece, _) in enumerate(pieces) if CODE.encode() in piece)
        ending = "response.custom_tool_call_input.done"  # Gemini's: the call's last event
        end = next((i for i, (_, event) in enumerate(events) if event.get("type") == ending), len(events) - 1)
        assert first < end  # before the input's end (a Responses stream holds one delta back: the next)
        assert _id(mediator, CODE) in pieces[first][1]
    finally:
        _closed(mediator)


@pytest.mark.parametrize("ended", ["by its own end", "by the turn's last frame"])
async def test_a_websocket_turns_held_text_input_is_not_marked(ended):
    """The same over a Codex WebSocket: a custom tool's input in two frames, the fake whole in the first, held at its
    end or at the turn's last frame; its value never marked, the text's marked before its frame went."""
    from .test_marked_answers import CODE, OTHER, _closed, _id, _Marks

    marks = _Marks()
    mediator = _marking(marks)
    try:
        events = [event for _, event in _text_input_in_two("responses", ended)]
        sent, held = await _ws_held(mediator, events, marks)
        assert held is not None and held.tool == "pay"
        assert not any(CODE in text for text, _ in sent)
        other = _id(mediator, OTHER)
        holding = [seen for text, seen in sent if OTHER in text]
        assert holding and all(other in seen for seen in holding)
        assert marks.marked() == {other}
    finally:
        _closed(mediator)


# --- the Claude Code plugin -----------------------------------------------------------------------------------------


def _plugin(tmp_path, hold: bool) -> tuple[Bridge, Mediator, ExchangeStore, Recorder, str]:
    """The plugin's bridge, a conversation shown a phone whose fake, regrouped, is another value's fake too (another
    customer's number kept with the same digits): what a model writes regrouped may be either, and is left as written.
    The fake as a model writes it regrouped."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    built = build(Config(ner="off", identity=IdentityConfig(enabled=False)), Vault(ROOT_KEY))
    mediator = Mediator(built.engine, built.verifier)
    mediator.leftovers = "hold" if hold else "report"
    store = ExchangeStore(tmp_path / "exchanges.db", ROOT_KEY)
    recorder = Recorder(store, engine=built.engine, history="full")
    bridge = Bridge(mediator, "token", recorder)
    bridge._mask({"session": SESSION, "items": [{"text": f"Call {PHONE} tomorrow.", "kind": "user_text"}]})
    phone = built.engine.vault.by_original(PHONE)
    assert phone is not None
    national = national_key(phone.surrogate, built.engine.vault.phone_regions)
    assert national is not None
    _learn(built.engine, "PHONE", EntityClass.PII, national, "+39 320 0000001")
    regrouped = f"{national[:3]}-{national[3:6]}-{national[6:]}"
    return bridge, mediator, store, recorder, regrouped


@pytest.mark.parametrize("hold", [True, False], ids=["hold", "report"])
def test_plugin_hold_denies_a_leftover(tmp_path, hold):
    """Review Focus 5: a tool input that writes a regrouped phone. Under `hold` the daemon tells the hook to deny the
    call (``held``: the reason codes), restores nothing in it, and records it stopped; under `report` it passes,
    restored as before, and is reported."""
    bridge, mediator, store, recorder, regrouped = _plugin(tmp_path, hold)
    summaries: list[dict[str, Any]] = []
    recorder.on_summary, recorder.wanted = summaries.append, lambda: True
    try:
        given = [json.dumps({"command": f"call {regrouped}"}), "clean"]
        answer = _answered(bridge, {"session": SESSION, "items": given, "json": True, "model": True})
        assert answer["leftovers"] == {"ambiguous": 1}
        assert recorder.drain(30)
        [row] = store.list()[0]
        [summary] = summaries
        event = exchange_event(summary, "u_emilycarte", "person")
        if hold:
            assert answer["held"] == ["ambiguous"] and answer["items"] == given and answer["restored"] == 0
            assert {"blocked", "leftover"} <= set(row["flags"])
            assert (event["type"], event["stopped"], event["reason"]) == ("stopped", 1, "leftover")
            # Its words (the full history's) are the plugin's: a call not run, never an answer's rest (P2-32).
            words = ((store.detail(row["id"]) or {}).get("sensitive") or {}).get("block_reason")
            assert words == held_input_words(["ambiguous"]) and "rest of the answer" not in str(words)
        else:
            assert "held" not in answer
            assert "blocked" not in row["flags"] and "leftover" in row["flags"]
            assert (event["type"], event["outcome"], event["stopped"]) == ("leftover", "tool-input", 0)
        assert _siem_checked(event) == event
        # What the model shows on screen is never held: counted, not denied.
        shown = _answered(bridge, {"session": SESSION, "items": [f"call {regrouped}"]})
        assert "held" not in shown and shown["leftovers"] == {"ambiguous": 1}
    finally:
        mediator.bridge_executor.shutdown(wait=True)
        mediator.executor.shutdown(wait=True)
        mediator.close()
        recorder.close()
        store.close()


def test_the_plugins_tool_input_whose_check_fails_is_held(tmp_path, monkeypatch):
    bridge, mediator, store, recorder, _ = _plugin(tmp_path, True)

    def failing(*args: Any, **kwargs: Any) -> Any:
        raise ValueError("the guard failed")

    monkeypatch.setattr(rewrite, "conversation_leftovers", failing)
    try:
        answer = _answered(bridge, {"session": SESSION, "items": ["ls"], "model": True})
        assert answer["held"] == ["not-checked"] and answer["items"] == ["ls"]
        mediator.leftovers = "report"
        reported = _answered(bridge, {"session": SESSION, "items": ["ls"], "model": True})
        assert "held" not in reported and reported["leftovers"] == {"not-checked": 1}
    finally:
        mediator.bridge_executor.shutdown(wait=True)
        mediator.executor.shutdown(wait=True)
        mediator.close()
        recorder.close()
        store.close()


def test_the_errors_words_are_the_stops(tmp_path):
    error = LeftoverHeld("pay", ["ambiguous"])
    assert str(error) == held_words("pay", ["ambiguous"]) and isinstance(error, Exception)
    assert cast(Any, error).tool == "pay"
