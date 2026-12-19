"""Loose restore in conversations, wired (plan 2's Task 9b; design revision items 11, 15, 16 and 18): a fake the model
regrouped comes back in the model's layout in every protocol's answer, streamed as whole, in prose and in a tool call's
arguments, once its request judged it (``Engine.judge_loose``, off the event loop, in the thread that masks); a `DATA`
number of the request's own (``Prepared.current``) comes back by its value in a tool call's arguments, and one whose
value would be no JSON number there is left as written and kept for the report; the recorder reads the answer by what
it was restored with, so that the history's restored text is what the client got; the plugin's bridge restores the
same."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from latet.api.rest import restore_detail
from latet.bridge.api import Bridge
from latet.config import Config, IdentityConfig
from latet.engine import json_numbers
from latet.engine.build import build
from latet.engine.rehydrate import Restored
from latet.engine.stored import on_a_loop
from latet.engine.types import EntityClass, SlotKind
from latet.engine.vault import Vault
from latet.gateway.app import GatewayConfig, create_app
from latet.gateway.mediate import Mediator, Prepared, WSResponseRewriter
from latet.gateway.recorder import Recorder, reconstruct
from latet.gateway.routes import Upstream
from latet.protocols.sse import serialize
from latet.storage.exchanges import ExchangeStore

from ..conftest import ROOT_KEY
from .test_unmask_checked import IBAN, _learn

OPENAI = Upstream("openai", "/openai", "http://127.0.0.1:1")
ANTHROPIC = Upstream("anthropic", "/anthropic", "http://127.0.0.1:1")
GEMINI = Upstream("gemini", "/gemini", "http://127.0.0.1:1", refuses_unread=True)
BEARER = {"authorization": "Bearer sk-test"}
GPT, CLAUDE = "gpt-4.1-mini", "claude-sonnet-4-5"
CALL_ID, TOOL_ID = "call_Q7mZ2rT9xK4vB1nWcD8eF3hJ", "toolu_01QmZ2rT9xK4vB1nWcD8eF3h"
COMPACT = IBAN.replace(" ", "")  # the IBAN as a model regroups it: its fake written so is what comes back so
PROMPT = f"Pay the invoice to {IBAN}, please."
PROTOCOLS = ["anthropic", "chat", "responses", "gemini"]
AMOUNT, AMOUNT_FAKE = "4500.00", "9974.76"


def _mediator(profile: str = "balanced") -> Mediator:
    built = build(Config(profile=profile, ner="off", identity=IdentityConfig(enabled=False)), Vault(ROOT_KEY))
    return Mediator(built.engine, built.verifier)


def _fake(mediator: Mediator, value: str) -> str:
    entity = mediator.engine.vault.by_original(value)
    assert entity is not None
    return entity.surrogate


# --- a request of each protocol, its answer, and what the client read of it ---------------------------------------


def _request(protocol: str, text: str, stream: bool) -> tuple[Upstream, str, dict[str, str], bytes, str]:
    """A request of ``protocol`` whose user says ``text``: its route, path, headers, body and query."""
    if protocol == "anthropic":
        body = {"model": CLAUDE, "max_tokens": 10, "messages": [{"role": "user", "content": text}], "stream": stream}
        return ANTHROPIC, "/anthropic/v1/messages", {"x-api-key": "sk-ant-api-test"}, json.dumps(body).encode(), ""
    if protocol == "chat":
        body = {"model": GPT, "messages": [{"role": "user", "content": text}], "stream": stream}
        return OPENAI, "/openai/v1/chat/completions", BEARER, json.dumps(body).encode(), ""
    if protocol == "responses":
        body = {"model": GPT, "input": text, "stream": stream}
        return OPENAI, "/openai/v1/responses", BEARER, json.dumps(body).encode(), ""
    call = "streamGenerateContent" if stream else "generateContent"
    body = {"contents": [{"role": "user", "parts": [{"text": text}]}]}
    path = f"/gemini/v1beta/models/gemini-3-pro:{call}"
    return GEMINI, path, {"x-goog-api-key": "AIzaSyFAKE"}, json.dumps(body).encode(), "alt=sse" if stream else ""


def _prepared(mediator: Mediator, protocol: str, text: str = PROMPT, stream: bool = False) -> Prepared:
    upstream, path, headers, body, query = _request(protocol, text, stream)
    prepared = mediator.prepare(upstream, "POST", path, headers, body, query=query)
    assert prepared.block_reason is None, prepared.block_reason
    return prepared


def _pieces(text: str, at: int | None) -> list[str]:
    """``text`` as a stream gives it: in two at ``at``, else a character at a time."""
    return [text[:at], text[at:]] if at is not None else list(text)


def _stream(protocol: str, said: str, args: str, at: int | None = None) -> list[tuple[str | None, dict[str, Any]]]:
    """The events of a streamed answer of ``protocol`` that says ``said`` and calls ``pay`` with ``args``."""
    if protocol == "anthropic":
        return [
            ("message_start", {"type": "message_start", "message": {"id": "msg_1", "role": "assistant", "content": []}}),
            ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}),
            *(("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": p}}) for p in _pieces(said, at)),
            ("content_block_stop", {"type": "content_block_stop", "index": 0}),
            ("content_block_start", {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": TOOL_ID, "name": "pay", "input": {}}}),
            *(("content_block_delta", {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": p}}) for p in _pieces(args, at)),
            ("content_block_stop", {"type": "content_block_stop", "index": 1}),
            ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "tool_use"}}),
            ("message_stop", {"type": "message_stop"}),
        ]  # fmt: skip
    if protocol == "chat":
        base = {"id": "chatcmpl-1", "object": "chat.completion.chunk", "model": GPT}
        call = {"index": 0, "id": CALL_ID, "type": "function", "function": {"name": "pay", "arguments": ""}}
        return [
            *((None, {**base, "choices": [{"index": 0, "delta": {"content": p}}]}) for p in _pieces(said, at)),
            (None, {**base, "choices": [{"index": 0, "delta": {"tool_calls": [call]}}]}),
            *((None, {**base, "choices": [{"index": 0, "delta": {"tool_calls": [{"index": 0, "function": {"arguments": p}}]}}]}) for p in _pieces(args, at)),
            (None, {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]}),
        ]  # fmt: skip
    if protocol == "responses":
        message = {
            "type": "message",
            "id": "msg_1",
            "role": "assistant",
            "content": [{"type": "output_text", "text": said}],
        }
        call = {"type": "function_call", "id": "fc_1", "call_id": CALL_ID, "name": "pay", "arguments": args}
        text = {"item_id": "msg_1", "output_index": 0, "content_index": 0}
        return [
            ("response.created", {"type": "response.created", "response": {"id": "resp_1", "output": []}}),
            ("response.output_item.added", {"type": "response.output_item.added", "output_index": 0, "item": {**message, "content": []}}),
            *(("response.output_text.delta", {"type": "response.output_text.delta", **text, "delta": p}) for p in _pieces(said, at)),
            ("response.output_text.done", {"type": "response.output_text.done", **text, "text": said}),
            ("response.output_item.done", {"type": "response.output_item.done", "output_index": 0, "item": message}),
            ("response.output_item.added", {"type": "response.output_item.added", "output_index": 1, "item": {**call, "arguments": ""}}),
            *(("response.function_call_arguments.delta", {"type": "response.function_call_arguments.delta", "item_id": "fc_1", "output_index": 1, "delta": p}) for p in _pieces(args, at)),
            ("response.function_call_arguments.done", {"type": "response.function_call_arguments.done", "item_id": "fc_1", "output_index": 1, "arguments": args}),
            ("response.output_item.done", {"type": "response.output_item.done", "output_index": 1, "item": call}),
            ("response.completed", {"type": "response.completed", "response": {"id": "resp_1", "output": [message, call]}}),
        ]  # fmt: skip
    return [
        *((None, {"candidates": [{"index": 0, "content": {"role": "model", "parts": [{"text": p}]}}]}) for p in _pieces(said, at) if p),
        (None, {"candidates": [{"index": 0, "content": {"role": "model", "parts": [{"functionCall": {"name": "pay", "args": json.loads(args)}}]}, "finishReason": "STOP"}]}),
    ]  # fmt: skip


def _whole(protocol: str, said: str, args: str) -> dict[str, Any]:
    """A whole answer of ``protocol`` that says ``said`` and calls ``pay`` with ``args``."""
    if protocol == "anthropic":
        content = [
            {"type": "text", "text": said},
            {"type": "tool_use", "id": TOOL_ID, "name": "pay", "input": json.loads(args)},
        ]
        return {"id": "msg_1", "type": "message", "role": "assistant", "content": content}  # fmt: skip
    if protocol == "chat":
        call = {"id": CALL_ID, "type": "function", "function": {"name": "pay", "arguments": args}}
        message = {"role": "assistant", "content": said, "tool_calls": [call]}
        return {"id": "chatcmpl-1", "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls"}]}
    if protocol == "responses":
        message = {
            "type": "message",
            "id": "msg_1",
            "role": "assistant",
            "content": [{"type": "output_text", "text": said}],
        }
        call = {"type": "function_call", "id": "fc_1", "call_id": CALL_ID, "name": "pay", "arguments": args}
        return {"id": "resp_1", "output": [message, call]}  # fmt: skip
    parts = [{"text": said}, {"functionCall": {"name": "pay", "args": json.loads(args)}}]
    return {"candidates": [{"index": 0, "content": {"role": "model", "parts": parts}, "finishReason": "STOP"}]}


def _events(wire: bytes) -> list[dict[str, Any]]:
    """The events of a stream as the client reads them."""
    found = []
    for block in wire.decode().replace("\r\n", "\n").split("\n\n"):
        data = "\n".join(line[6:] for line in block.split("\n") if line.startswith("data: "))
        if data and data != "[DONE]":
            found.append(json.loads(data))
    return found


def _read_stream(protocol: str, events: list[dict[str, Any]]) -> tuple[str, Any]:
    """What the client read of a streamed answer: its text, and its tool call's arguments (decoded)."""
    said, args = "", ""
    if protocol == "anthropic":
        for event in events:
            delta = event.get("delta") or {}
            said += delta.get("text", "") if event.get("index") == 0 else ""
            args += delta.get("partial_json", "") if event.get("index") == 1 else ""
        return said, json.loads(args)
    if protocol == "chat":
        for event in events:
            for choice in event.get("choices") or []:
                delta = choice.get("delta") or {}
                said += delta.get("content") or ""
                args += "".join(call["function"].get("arguments", "") for call in delta.get("tool_calls") or [])
        return said, json.loads(args)
    if protocol == "responses":
        said = "".join(e["delta"] for e in events if e["type"] == "response.output_text.delta")
        args = "".join(e["delta"] for e in events if e["type"] == "response.function_call_arguments.delta")
        [done] = [e for e in events if e["type"] == "response.output_text.done"]
        [completed] = [e for e in events if e["type"] == "response.completed"]
        assert done["text"] == said  # the event that ends the text says what its deltas said
        assert completed["response"]["output"][1]["arguments"] == args
        return said, json.loads(args)
    called = None
    for event in events:
        for candidate in event.get("candidates") or []:
            for part in candidate["content"]["parts"]:
                said += part.get("text", "")
                called = part["functionCall"]["args"] if "functionCall" in part else called
    return said, called


def _read_whole(protocol: str, body: dict[str, Any]) -> tuple[str, Any]:
    if protocol == "anthropic":
        return body["content"][0]["text"], body["content"][1]["input"]
    if protocol == "chat":
        message = body["choices"][0]["message"]
        return message["content"], json.loads(message["tool_calls"][0]["function"]["arguments"])
    if protocol == "responses":
        return body["output"][0]["content"][0]["text"], json.loads(body["output"][1]["arguments"])
    parts = body["candidates"][0]["content"]["parts"]
    return parts[0]["text"], parts[1]["functionCall"]["args"]


def _streamed_answer(
    mediator: Mediator, prepared: Prepared, protocol: str, said: str, args: str, at: int | None = None
):
    transform = mediator.response_transform(prepared, "text/event-stream", None)
    assert transform is not None
    wire = b"".join(
        transform.feed(serialize(kind, json.dumps(event))) for kind, event in _stream(protocol, said, args, at)
    )
    return _read_stream(protocol, _events(wire + transform.end()))


def _whole_answer(mediator: Mediator, prepared: Prepared, protocol: str, said: str, args: str):
    transform = mediator.response_transform(prepared, "application/json", None)
    assert transform is not None
    out = transform.feed(json.dumps(_whole(protocol, said, args)).encode()) + transform.end()
    return _read_whole(protocol, json.loads(out))


# --- each protocol, streamed and whole ---------------------------------------------------------------------------------


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
def test_a_regrouped_fake_comes_back_in_each_protocols_answer_and_tool_call(protocol, stream):
    mediator = _mediator()
    prepared = _prepared(mediator, protocol, stream=stream)
    fake = _fake(mediator, IBAN).replace(" ", "")
    assert fake not in PROMPT and IBAN not in prepared.body.decode()
    said, args = f"Paying {fake} now.", json.dumps({"iban": fake.lower(), "note": f"to {fake}"})
    answer = _streamed_answer if stream else _whole_answer
    assert answer(mediator, prepared, protocol, said, args) == (
        f"Paying {COMPACT} now.",
        {"iban": COMPACT.lower(), "note": f"to {COMPACT}"},
    )


def test_a_regrouped_fake_comes_back_in_a_websocket_answer():
    mediator = _mediator()
    session = mediator.engine.session("ws:loose")
    frame = json.dumps({"type": "response.create", "model": GPT, "input": PROMPT})
    _, prepared = mediator.mask_ws_frame(frame, session, OPENAI)
    assert prepared is not None and prepared.block_reason is None
    fake = _fake(mediator, IBAN).replace(" ", "")
    rewriter = WSResponseRewriter(mediator, session)
    rewriter.observe(prepared)
    args = json.dumps({"iban": fake})
    frames: list[str] = []
    for _, event in _stream("responses", f"Paying {fake} now.", args):
        frames.extend(rewriter.on_frame(json.dumps(event)))
    said, called = _read_stream("responses", [json.loads(f) for f in frames])
    assert (said, called) == (f"Paying {COMPACT} now.", {"iban": COMPACT})
    assert prepared.restored_by is not None  # its turn's record reads what it was restored with


def test_session_loose_streams_as_static():
    """Review Focus 3: a streamed answer with a loose fake, split at every point, equals the static restore, in text
    and in JSON mode (a tool call's arguments)."""
    mediator = _mediator()
    prepared = _prepared(mediator, "anthropic", stream=True)
    fake = _fake(mediator, IBAN).replace(" ", "")
    said = f"IBAN {fake[:4]} {fake[4:12]}-{fake[12:]}, or {fake.lower()}."
    args = json.dumps({"iban": f"{fake[:2]} {fake[2:]}", "again": fake})
    assert prepared.session is not None
    ctx = mediator.restore_context(prepared.session, prepared.current)
    static = (ctx.text(said), json.loads(ctx.json_text(args)))
    assert static[0] == f"IBAN {COMPACT[:4]} {COMPACT[4:12]}-{COMPACT[12:]}, or {COMPACT.lower()}."
    assert static[1] == {"iban": f"{COMPACT[:2]} {COMPACT[2:]}", "again": COMPACT}
    for at in range(max(len(said), len(args)) + 1):
        assert _streamed_answer(mediator, prepared, "anthropic", said, args, at) == static, at
    assert _streamed_answer(mediator, prepared, "anthropic", said, args) == static  # a character at a time


@pytest.mark.parametrize("protocol", ["responses", "anthropic", "websocket"])
def test_a_regrouped_fake_that_ends_a_stream_with_no_end_of_its_text_is_never_dropped(protocol):
    """A stream may go from its last delta to its end (``response.completed``, ``message_stop``) with no event that
    ends the text. A loose match at the end of a delta is held back (whether a digit follows is not known yet): it goes
    out restored before the end, never dropped (the request-coverage fuzz's echo cases found it)."""
    mediator = _mediator()
    route = "responses" if protocol == "websocket" else protocol
    prepared = _prepared(mediator, route, stream=True)
    assert prepared.session is not None
    fake = _fake(mediator, IBAN).replace(" ", "")
    if protocol == "anthropic":
        events = [
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "pay to "}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": fake}},
            {"type": "message_stop"},
        ]
    else:
        text = {"item_id": "msg_1", "output_index": 0, "content_index": 0}
        events = [
            {"type": "response.created", "response": {"id": "resp_1"}},
            {"type": "response.output_text.delta", **text, "delta": "pay to "},
            {"type": "response.output_text.delta", **text, "delta": fake},
            {"type": "response.completed", "response": {"id": "resp_1", "status": "completed"}},
        ]
    if protocol == "websocket":
        rewriter = WSResponseRewriter(mediator, prepared.session)
        rewriter.observe(prepared)
        out = [json.loads(frame) for event in events for frame in rewriter.on_frame(json.dumps(event))]
    else:
        transform = mediator.response_transform(prepared, "text/event-stream", None)
        assert transform is not None
        wire = b"".join(transform.feed(serialize(e["type"], json.dumps(e))) for e in events) + transform.end()
        out = _events(wire)
    said = "".join(
        (e.get("delta") or {}).get("text", "") if protocol == "anthropic" else e.get("delta", "") for e in out
    )
    assert said == f"pay to {COMPACT}"
    assert out[-1]["type"] in ("message_stop", "response.completed")


def test_nothing_comes_back_loosely_before_a_request_judged_it():
    """The restores carry a fake's loose form only once a request judged it: shown to the conversation by a call that
    judged nothing, the regrouped fake stays as the model wrote it."""
    mediator = _mediator()
    session = mediator.engine.session("not-judged")
    mediator.engine.mask_text(PROMPT, SlotKind.USER_TEXT, session)
    fake = _fake(mediator, IBAN).replace(" ", "")
    assert mediator.restore_context(session).text(f"to {fake}") == f"to {fake}"


# --- the real request path, the recorder, the event loop -------------------------------------------------------------


def _sse(events: list[tuple[str | None, dict[str, Any]]]) -> bytes:
    return b"".join(serialize(kind, json.dumps(event)) for kind, event in events) + b"data: [DONE]\n\n"


async def test_recorded_text_is_what_the_client_got(tmp_path, monkeypatch):
    """Review Focus 3, and Ruling P2-19: a chat completion through the real local gateway, recorder and store. The
    request's own masking judges the conversation's fakes off the event loop (never on it), the regrouped fake comes
    back in the stream, and the history's restored text and arguments are the bytes the client got, its restored count
    counting the loose restores."""
    built = build(Config(ner="off", identity=IdentityConfig(enabled=False)), Vault(ROOT_KEY))
    mediator = Mediator(built.engine, built.verifier)
    store = ExchangeStore(tmp_path / "exchanges.db", ROOT_KEY)
    recorder = Recorder(store, engine=built.engine, history="full")
    judged: list[bool] = []
    judge = built.engine.judge_loose

    def watched(session):
        judged.append(on_a_loop())
        judge(session)

    monkeypatch.setattr(built.engine, "judge_loose", watched)

    def provider(request: httpx.Request) -> httpx.Response:
        sent = json.loads(request.content)["messages"][0]["content"]
        fake = _fake(mediator, IBAN)
        assert fake in sent and IBAN not in sent
        compact = fake.replace(" ", "")
        said = f"I will pay {compact[:4]} {compact[4:]} today."
        events = _stream("chat", said, json.dumps({"iban": compact}), 9)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=httpx.ByteStream(_sse(events)))

    body = json.dumps({"model": GPT, "messages": [{"role": "user", "content": PROMPT}], "stream": True}).encode()
    try:
        app = create_app(
            GatewayConfig(
                mediator=mediator,
                recorder=recorder,
                fixed_routes=[OPENAI],
                client=lambda: httpx.AsyncClient(transport=httpx.MockTransport(provider), trust_env=False),
            )
        )
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:5283") as client,
        ):
            response = await asyncio.wait_for(
                client.post(
                    "/openai/v1/chat/completions",
                    headers={**BEARER, "content-type": "application/json"},
                    content=body,
                ),
                30,
            )
            assert response.status_code == 200, response.text
        said, args = _read_stream("chat", _events(response.content))
        assert said == f"I will pay {COMPACT[:4]} {COMPACT[4:]} today." and args == {"iban": COMPACT}
        assert judged and not any(judged)  # judged by the request, in the thread that masks it
        assert recorder.drain(30)
        [row] = store.list()[0]
        detail = store.detail(row["id"])
        assert detail is not None
        response_detail = detail["response"]
        assert IBAN not in json.dumps(detail) and COMPACT not in json.dumps(detail)  # the history keeps the fakes
        text, spans = reconstruct(response_detail["text"], response_detail["text_spans"], built.engine.vault)
        assert text == said and [s.get("loose") for s in spans] == [True]
        [call] = response_detail["tool_calls"]
        restored_args, _ = reconstruct(call["args"], call["spans"], built.engine.vault)
        assert json.loads(restored_args) == args
        assert row["restored"] == 2

        shown = restore_detail(detail, built.engine.vault)["response"]
        assert shown["text_restored"] == said and json.loads(shown["tool_calls"][0]["args_restored"]) == args
    finally:
        mediator.bridge_executor.shutdown(wait=True)
        mediator.executor.shutdown(wait=True)
        mediator.close()
        recorder.close()
        store.close()


async def _recorded(tmp_path, profile, upstream, path, headers, body, answer, query=""):
    """``body`` sent through the real local gateway, recorder and store, the provider answering ``answer(mediator)``
    (its content type and bytes): the client's answer, the exchange's detail, the vault and the history's row."""
    built = build(Config(profile=profile, ner="off", identity=IdentityConfig(enabled=False)), Vault(ROOT_KEY))
    mediator = Mediator(built.engine, built.verifier)
    _learn(built.engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE)
    store = ExchangeStore(tmp_path / "exchanges.db", ROOT_KEY)
    recorder = Recorder(store, engine=built.engine, history="full")

    def provider(request: httpx.Request) -> httpx.Response:
        assert AMOUNT not in request.content.decode()
        kind, sent = answer(mediator)
        return httpx.Response(200, headers={"content-type": kind}, stream=httpx.ByteStream(sent))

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
                client.post(url, headers={**headers, "content-type": "application/json"}, content=body), 30
            )
            assert response.status_code == 200, response.text
        assert recorder.drain(30)
        [row] = store.list()[0]
        detail = store.detail(row["id"])
        assert detail is not None
        return response.content, detail, built.engine.vault, row
    finally:
        mediator.bridge_executor.shutdown(wait=True)
        mediator.executor.shutdown(wait=True)
        mediator.close()
        recorder.close()
        store.close()


@pytest.fixture(params=[True, False], ids=["switch on", "switch off"])
def put_back(request, monkeypatch) -> bool:
    """``NUMBERS_PUT_BACK`` on (0.19.0: a `DATA` number of the conversation comes back as a JSON number of a call, and
    by its value in a call's string whatever the request masked, design section 6) and off (each stays as in 0.18.0)."""
    monkeypatch.setattr(json_numbers, "NUMBERS_PUT_BACK", request.param)
    return request.param


# A tool call's input given as an object, with the amount's fake as a JSON number (by value and exact) and in strings.
_OBJECT_INPUT = {"total": 9974.760, "exact": 9974.76, "amount": "9,974.76", "again": "9974.76"}


@pytest.mark.parametrize("shape", ["anthropic whole", "gemini whole", "gemini streamed"])
async def test_the_history_reads_a_tool_input_given_as_an_object_as_the_client_got_it(tmp_path, shape, put_back):
    """Review 1's I1: a tool call's input given as an object (Anthropic's whole answer, Gemini's arguments) has its
    strings restored, and its numbers by value once the switch is on (never while it is off); the history reads it so
    (no restore counted where the client got none), and its restored arguments are what the client got."""
    output = json.dumps({"customer": "ACME", "amount": AMOUNT})
    if shape.startswith("anthropic"):
        call = {"type": "tool_use", "id": TOOL_ID, "name": "invoice", "input": {}}
        result = {"type": "tool_result", "tool_use_id": TOOL_ID, "content": output}
        messages = [
            {"role": "user", "content": "check the invoice"},
            {"role": "assistant", "content": [call]},
            {"role": "user", "content": [result]},
        ]
        body = json.dumps({"model": CLAUDE, "max_tokens": 10, "messages": messages}).encode()
        route = (ANTHROPIC, "/anthropic/v1/messages", {"x-api-key": "sk-ant-api-test"}, "")
        stream = False
    else:
        stream = shape.endswith("streamed")
        contents = [
            {"role": "user", "parts": [{"text": "check the invoice"}]},
            {"role": "model", "parts": [{"functionCall": {"name": "invoice", "args": {}}}]},
            {"role": "user", "parts": [{"functionResponse": {"name": "invoice", "response": {"output": output}}}]},
        ]
        body = json.dumps({"contents": contents}).encode()
        call_name = "streamGenerateContent" if stream else "generateContent"
        path = f"/gemini/v1beta/models/gemini-3-pro:{call_name}"
        route = (GEMINI, path, {"x-goog-api-key": "AIzaSyFAKE"}, "alt=sse" if stream else "")
    protocol = "anthropic" if shape.startswith("anthropic") else "gemini"

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        args = json.dumps(_OBJECT_INPUT)
        if stream:
            return "text/event-stream", _sse(_stream(protocol, "ok", args))
        return "application/json", json.dumps(_whole(protocol, "ok", args)).encode()

    upstream, path, headers, query = route
    wire, detail, vault, row = await _recorded(tmp_path, "max", upstream, path, headers, body, answer, query)
    _, called = _read_stream(protocol, _events(wire)) if stream else _read_whole(protocol, json.loads(wire))
    number = float(AMOUNT) if put_back else 9974.76  # the fake as a JSON number: its value once the switch is on
    assert called == {"total": number, "exact": number, "amount": "4,500.00", "again": AMOUNT}
    [call] = detail["response"]["tool_calls"]
    restored, spans = reconstruct(call["args"], call["spans"], vault)
    assert json.loads(restored) == called
    counted = 4 if put_back else 2  # the two strings, and the two numbers put back where they are
    assert len(spans) == counted and row["restored"] == counted


def test_the_recorder_reads_an_answer_by_what_it_was_restored_with():
    """A verdict that turns between the answer and its record (a value kept since takes the fake's key) moves the
    conversation's restores: the record still reads the answer by those it was restored with."""
    mediator = _mediator()
    prepared = _prepared(mediator, "chat")
    assert prepared.session is not None
    ctx = mediator.restore_context(prepared.session, prepared.current, prepared)
    assert prepared.restored_by is ctx and any(r.loose for r in ctx.text_restores)
    session = prepared.session
    session.loose_safe, session.loose_epoch = {}, 10**9  # judged unsafe since, as a value kept elsewhere would have it
    assert not any(r.loose for r in mediator.engine.restores(session, json_mode=False))
    recorder = Recorder(None, engine=mediator.engine)
    snap = recorder._snapshot(prepared)
    assert snap.text == tuple(ctx.text_restores) and snap.json == tuple(ctx.json_restores)
    assert any(r.loose for r in snap.text)


# --- DATA numbers in a tool call's arguments ------------------------------------------------------------------------


def _invoice(mediator: Mediator, stream: bool = False) -> bytes:
    """A chat completion whose tool answered with an invoice's amount (strict data mode masks it)."""
    call = {"id": CALL_ID, "type": "function", "function": {"name": "invoice", "arguments": "{}"}}
    messages = [
        {"role": "user", "content": "check the invoice"},
        {"role": "assistant", "content": None, "tool_calls": [call]},
        {"role": "tool", "tool_call_id": CALL_ID, "content": json.dumps({"customer": "ACME", "amount": AMOUNT})},
    ]
    return json.dumps({"model": GPT, "messages": messages, "stream": stream}).encode()


@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
def test_a_data_number_of_the_request_comes_back_by_value_in_a_tool_calls_arguments(stream, put_back):
    """Revision 16: a `DATA` number of ``current`` written with other separators comes back by its value inside a
    string of a tool call's arguments; outside one, a JSON number (`9974.760`, `[9974,76]`), it is left as written and
    kept for the report, whatever restore it is of (review 1's I2: put back there, it would leave in clear when the
    call is sent back); in prose it is never restored. Once the switch is on, the JSON number `9974.760` comes back as
    its value in the answer (design section 6: the step hides it when the call is sent back), and still stays, refused,
    in a context that does not carry the request's word on numbers (``restore_context`` without the request); two
    integers, `[9974,76]`, stay either way."""
    mediator = _mediator("max")
    amount = _learn(mediator.engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE)
    prepared = mediator.prepare(OPENAI, "POST", "/openai/v1/chat/completions", BEARER, _invoice(mediator, stream))
    assert prepared.block_reason is None and AMOUNT_FAKE in prepared.body.decode()
    assert amount.id in prepared.current
    args = '{"amount":"9,974.76","total":9974.760,"split":[9974,76],"exact":"9974.76"}'
    checked: list[Restored] = []
    if stream:
        said, called = _streamed_answer(mediator, prepared, "chat", "Total 9,974.76.", args)
        assert prepared.restored_by is not None
    else:
        said, called = _whole_answer(mediator, prepared, "chat", "Total 9,974.76.", args)
    assert said == "Total 9,974.76."  # prose: reported, never restored
    total = float(AMOUNT) if put_back else 9974.76
    assert called == {"amount": "4,500.00", "total": total, "split": [9974, 76], "exact": AMOUNT}
    assert prepared.session is not None
    ctx = mediator.restore_context(prepared.session, prepared.current)
    ctx.checked = checked.append
    restored = ctx.json_text(args)
    assert restored == '{"amount":"4,500.00","total":9974.760,"split":[9974,76],"exact":"4500.00"}'
    [done] = checked
    bare, split = restored.index("9974.760"), restored.index("9974,76")
    refused = [(r.start, r.end, r.entity_id) for r in done.refused]
    assert refused == [(bare, bare + 8, amount.id), (split, split + 7, amount.id)]
    assert [restored[a:b] for a, b in done.spans] == ["4,500.00", "4500.00"]


@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
def test_a_number_put_back_in_a_tool_call_leaves_masked_when_the_history_is_sent_back(stream, put_back):
    """Review 1's I2: a `DATA` number of a tool call's arguments written as a JSON number (by its value, or its exact
    fake) goes back to the provider as its fake when the agent sends that call back: never in clear. While the switch
    is off the client got the model's own number; once it is on the client got the value (`4500.0`), which the step
    hides as its fake, written as a JSON number in its place."""
    mediator = _mediator("max")
    _learn(mediator.engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE)
    first = mediator.prepare(OPENAI, "POST", "/openai/v1/chat/completions", BEARER, _invoice(mediator, stream))
    assert first.block_reason is None
    args = '{"total":9974.760,"exact":9974.76,"amount":"9,974.76"}'
    answer = _streamed_answer if stream else _whole_answer
    _, called = answer(mediator, first, "chat", "", args)
    assert first.restored_by is not None  # what it put back marked as given back, as the gateway marks it before the
    mediator.engine.vault.mark(sorted(first.restored_by.to_mark))  # answer goes out (``Mediator.marked_off_loop``)
    if put_back:
        assert called == {"total": 4500.0, "exact": 4500.0, "amount": "4,500.00"}  # put back by value
        restored = '{"total":4500.000,"exact":4500.00,"amount":"4,500.00"}'  # as the client got them
    else:
        assert called == {"total": 9974.76, "exact": 9974.76, "amount": "4,500.00"}  # outside a string: as written
        restored = '{"total":9974.760,"exact":9974.76,"amount":"4,500.00"}'  # the arguments as the client got them
    assert json.loads(restored) == called
    call = {"id": "call_2", "type": "function", "function": {"name": "pay", "arguments": restored}}
    messages = json.loads(_invoice(mediator))["messages"] + [
        {"role": "assistant", "content": None, "tool_calls": [call]},
        {"role": "tool", "tool_call_id": "call_2", "content": "paid"},
    ]
    body = json.dumps({"model": GPT, "messages": messages}).encode()
    again = mediator.prepare(OPENAI, "POST", "/openai/v1/chat/completions", BEARER, body)
    assert again.block_reason is None, again.block_reason
    sent = json.loads(again.body)["messages"][3]["tool_calls"][0]["function"]["arguments"]
    assert "4500" not in again.body.decode() and "4,500" not in again.body.decode(), sent
    assert json.loads(sent) == json.loads(args)  # the model's own bytes, as it wrote them


def test_a_second_request_repeating_the_history_has_an_empty_current(put_back):
    """A request that repeats the history masks nothing new (``current`` is empty). While the switch is off, a `DATA`
    number of the conversation in a call's string comes back only for its own request's values, and stays here; once it
    is on, it comes back whatever the request masked (design section 6, rule 8)."""
    mediator = _mediator("max")
    amount = _learn(mediator.engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE)
    first = mediator.prepare(OPENAI, "POST", "/openai/v1/chat/completions", BEARER, _invoice(mediator))
    assert amount.id in first.current
    again = mediator.prepare(OPENAI, "POST", "/openai/v1/chat/completions", BEARER, _invoice(mediator))
    assert again.block_reason is None and again.session is first.session
    assert again.current == frozenset()
    _, called = _whole_answer(mediator, again, "chat", "ok", '{"amount":"9,974.76"}')
    assert called == {"amount": "4,500.00" if put_back else "9,974.76"}  # off: no fake of its own request, as written


def test_a_tool_call_given_as_an_object_puts_a_data_number_back_inside_its_strings():
    """Anthropic's whole answer gives a tool call's input as an object: its strings are restored as a text, the `DATA`
    numbers of ``current`` among them."""
    mediator = _mediator("max")
    _learn(mediator.engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE)
    call = {"type": "tool_use", "id": TOOL_ID, "name": "invoice", "input": {}}
    messages = [
        {"role": "user", "content": "check the invoice"},
        {"role": "assistant", "content": [call]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": TOOL_ID, "content": json.dumps({"amount": AMOUNT})}]},
    ]  # fmt: skip
    raw = json.dumps({"model": CLAUDE, "max_tokens": 10, "messages": messages}).encode()
    prepared = mediator.prepare(ANTHROPIC, "POST", "/anthropic/v1/messages", {"x-api-key": "sk-ant-api-test"}, raw)
    assert prepared.block_reason is None and prepared.current
    _, called = _whole_answer(mediator, prepared, "anthropic", "ok", '{"amount": "9.974,76 EUR"}')
    assert called == {"amount": "4.500,00 EUR"}


def test_a_data_number_left_as_written_is_shown_so_and_one_put_back_by_value_laid_out_as_written():
    """The history lays a `DATA` number put back by value out as the model wrote it (``reconstruct``), and a loose
    match's value likewise; a span it cannot read so any more shows the value as it is kept."""
    mediator = _mediator("max")
    amount = _learn(mediator.engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE)
    masked = '{"amount":"9.974,76"}'
    at = masked.index("9.974,76")
    span = {"masked_start": at, "masked_end": at + 8, "entity": amount.id, "type": "DATA", "number": True}
    assert reconstruct(masked, [span], mediator.engine.vault)[0] == '{"amount":"4.500,00"}'


# --- the plugin's bridge ---------------------------------------------------------------------------------------------


SESSION = "4f6c1a52-0d1e-4b8e-9a37-2c5e8d0b7a11"


def test_the_plugins_rehydrate_restores_the_same(put_back):
    """The plugin masks a prompt (judged in the bridge's thread, once masked) and restores the model's text and a tool
    call's input: the regrouped fake comes back, and a `DATA` number of the request in the tool's input by its value;
    of a later request too once the switch is on (design section 6, rule 8), of its own request alone while it is
    off."""
    mediator = _mediator("max")
    _learn(mediator.engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE)
    bridge = Bridge(mediator, "token")
    judged: list[bool] = []
    judge = mediator.engine.judge_loose

    def watched(session):
        judged.append(on_a_loop())
        judge(session)

    mediator.engine.judge_loose = watched  # type: ignore[method-assign]
    items = [
        {"text": PROMPT, "kind": "user_text"},
        {"text": json.dumps({"amount": AMOUNT}), "kind": "tool_result", "tool": "Bash"},
    ]
    _, out, _, _, _ = bridge._mask({"session": SESSION, "items": items})
    assert IBAN not in out[0]["text"] and AMOUNT_FAKE in out[1]["text"]
    assert judged == [False]
    fake = _fake(mediator, IBAN).replace(" ", "")
    restored, total, _ = bridge._rehydrate({"session": SESSION, "items": [f"pay {fake.lower()}"]})
    assert restored == [f"pay {COMPACT.lower()}"] and total == 1
    restored, total, _ = bridge._rehydrate(
        {"session": SESSION, "items": [fake, "9,974.76", "Total 9,974.76"], "model": True}
    )
    assert restored == [COMPACT, "4,500.00", "Total 4,500.00"] and total == 3
    assert judged == [False, False, False]
    # Not a tool call's input: a number is never put back by its value.
    assert bridge._rehydrate({"session": SESSION, "items": ["9,974.76"]})[0] == ["9,974.76"]
    # The next request of the conversation masks nothing new: no number of its own.
    bridge._mask({"session": SESSION, "items": [{"text": "go on", "kind": "user_text"}]})
    later = bridge._rehydrate({"session": SESSION, "items": ["9,974.76"], "model": True})[0]
    assert later == ["4,500.00" if put_back else "9,974.76"]
