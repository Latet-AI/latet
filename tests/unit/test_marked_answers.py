"""A value given back is marked before the first event that holds it leaves (0.19.0's Task 4; design section 3, "When"):
the vault writes the mark of a strict value put back in an answer's text or a tool call, and of a phone or a card put
back as digits alone, at the await that exists before an event goes out, on every protocol, streamed, whole and over a
WebSocket, and on the bridge's thread for the Claude Code plugin. One write for the new values of an event, on a thread
of the marks' own, once in the life of the vault; a mark that cannot be written stops the answer there with Latet's
error, nothing of the value sent. A value only shown to the model, a tool's output on the screen and the applications
API mark nothing."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx
import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

from latet.bridge.api import STORE_UNAVAILABLE, Bridge
from latet.bridge.apps import Apps
from latet.config import Config, FieldRule, IdentityConfig
from latet.engine.build import build
from latet.engine.types import EntityClass
from latet.engine.vault import Vault
from latet.gateway.app import GatewayConfig, OnServer, create_app
from latet.gateway.mediate import Mediator
from latet.gateway.prepared import Prepared
from latet.gateway.response_transforms import WSResponseRewriter
from latet.gateway.routes import Upstream
from latet.protocols.sse import serialize

from ..conftest import ROOT_KEY
from .test_conversation_loose import (
    ANTHROPIC,
    BEARER,
    CALL_ID,
    CLAUDE,
    GEMINI,
    GPT,
    OPENAI,
    PROTOCOLS,
    SESSION,
    TOOL_ID,
    _events,
    _sse,
    _stream,
    _whole,
)
from .test_leftover_hold import _Provider
from .test_unmask_checked import PHONE, _learn

CODE, CODE_FAKE = "AFT-8659-3438", "EES-1878-6009"  # a strict value (`DATA`, ``STRUCT``): marked once put back
OTHER, OTHER_FAKE = "BKR-4410-2981", "QTP-9921-0047"
TEXT = f"Pay the invoices, then call {PHONE}."
OUTPUT = json.dumps({"invoice": CODE, "other": OTHER})  # a tool's output: strict data mode masks its values
SAID = f"Invoice {CODE_FAKE} is paid."
ARGS = json.dumps({"invoice": CODE_FAKE})


class _Marks:
    """A vault's store of marks (its ``on_mark``): each write's ids and the thread it ran on; ``failing``, it does not
    answer; ``gate``, set, it answers."""

    def __init__(self) -> None:
        self.writes: list[list[str]] = []
        self.threads: list[str] = []
        self.failing = False
        self.gate: threading.Event | None = None

    def __call__(self, ids) -> list[str]:
        self.threads.append(threading.current_thread().name)
        if self.gate is not None:
            self.gate.wait(30)
        if self.failing:
            raise OSError("the disk is full")
        self.writes.append(list(ids))
        return list(ids)

    def marked(self) -> set[str]:
        return {entity_id for write in self.writes for entity_id in write}


def _mediator(marks: _Marks, **config: Any) -> Mediator:
    built = build(
        Config(**{"profile": "max", "ner": "off", "identity": IdentityConfig(enabled=False), **config}),
        Vault(ROOT_KEY, on_mark=marks),
    )
    _learn(built.engine, "DATA", EntityClass.STRUCT, CODE, CODE_FAKE)
    _learn(built.engine, "DATA", EntityClass.STRUCT, OTHER, OTHER_FAKE)
    return Mediator(built.engine, built.verifier)


def _id(mediator: Mediator, value: str) -> str:
    entity = mediator.engine.vault.by_original(value)
    assert entity is not None
    return entity.id


def _fake(mediator: Mediator, value: str) -> str:
    entity = mediator.engine.vault.by_original(value)
    assert entity is not None
    return entity.surrogate


def _closed(mediator: Mediator) -> None:
    mediator.executor.shutdown(wait=True)
    mediator.bridge_executor.shutdown(wait=True)
    getattr(mediator, "marks_executor", mediator.executor).shutdown(wait=True)
    mediator.close()


def _request(protocol: str, stream: bool, text: str = TEXT) -> tuple[Upstream, str, dict[str, str], bytes, str]:
    """A request of ``protocol`` whose user writes ``text`` and whose tool answered ``OUTPUT``: its route, path,
    headers, body and query."""
    if protocol == "anthropic":
        messages = [
            {"role": "user", "content": text},
            {"role": "assistant", "content": [{"type": "tool_use", "id": TOOL_ID, "name": "invoices", "input": {}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": TOOL_ID, "content": OUTPUT}]},
        ]
        body: dict[str, Any] = {"model": CLAUDE, "max_tokens": 10, "messages": messages, "stream": stream}
        return ANTHROPIC, "/anthropic/v1/messages", {"x-api-key": "sk-ant-api-test"}, json.dumps(body).encode(), ""
    if protocol == "chat":
        call = {"id": CALL_ID, "type": "function", "function": {"name": "invoices", "arguments": "{}"}}
        messages = [
            {"role": "user", "content": text},
            {"role": "assistant", "content": None, "tool_calls": [call]},
            {"role": "tool", "tool_call_id": CALL_ID, "content": OUTPUT},
        ]
        body = {"model": GPT, "messages": messages, "stream": stream}
        return OPENAI, "/openai/v1/chat/completions", BEARER, json.dumps(body).encode(), ""
    if protocol == "responses":
        body = {"model": GPT, "input": _input(text), "stream": stream}
        return OPENAI, "/openai/v1/responses", BEARER, json.dumps(body).encode(), ""
    contents = [
        {"role": "user", "parts": [{"text": text}]},
        {"role": "model", "parts": [{"functionCall": {"name": "invoices", "args": {}}}]},
        {"role": "user", "parts": [{"functionResponse": {"name": "invoices", "response": {"output": OUTPUT}}}]},
    ]
    path = f"/gemini/v1beta/models/gemini-3-pro:{'streamGenerateContent' if stream else 'generateContent'}"
    body = {"contents": contents}
    return GEMINI, path, {"x-goog-api-key": "AIzaSyFAKE"}, json.dumps(body).encode(), "alt=sse" if stream else ""


def _input(text: str = TEXT) -> list[dict[str, Any]]:
    """A Responses request's input: the user's ``text``, a call, and its tool's ``OUTPUT``."""
    return [
        {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]},
        {"type": "function_call", "call_id": CALL_ID, "name": "invoices", "arguments": "{}"},
        {"type": "function_call_output", "call_id": CALL_ID, "output": OUTPUT},
    ]


async def _prepared(mediator: Mediator, protocol: str, stream: bool, text: str = TEXT) -> Prepared:
    """A request of ``protocol`` (``_request``), prepared off the event loop as the gateway prepares it."""
    upstream, path, headers, body, query = _request(protocol, stream, text)
    prepared = await asyncio.to_thread(mediator.prepare, upstream, "POST", path, headers, body, query=query)
    assert prepared.block_reason is None, prepared.block_reason
    assert CODE not in prepared.body.decode() and CODE_FAKE in prepared.body.decode()
    return prepared


async def _streamed(
    mediator: Mediator, prepared: Prepared, events: list[tuple[str | None, dict[str, Any]]], marks: _Marks
) -> list[tuple[bytes, set[str]]]:
    """Each piece of a streamed answer as the gateway sends it (``restored``, then ``restored_end``), with what the
    store had marked when the piece was handed on."""
    transform = mediator.response_transform(prepared, "text/event-stream", None)
    assert transform is not None
    out: list[tuple[bytes, set[str]]] = []
    for kind, event in events:
        async for piece in transform.restored(serialize(kind, json.dumps(event))):
            out.append((piece, marks.marked()))
    out.append((await transform.restored_end(), marks.marked()))
    return out


async def _whole_answer(mediator: Mediator, prepared: Prepared, body: Any) -> bytes:
    transform = mediator.response_transform(prepared, "application/json", None)
    assert transform is not None
    async for piece in transform.restored(json.dumps(body).encode()):
        assert piece == b""  # held until it is whole
    return await transform.restored_end()


async def _websocket(mediator: Mediator, frames: list[dict[str, Any]], marks: _Marks) -> list[tuple[str, set[str]]]:
    """A Codex WebSocket turn asked as ``_input``, answered with ``frames``: each frame as it goes to the client
    (``WSResponseRewriter.restored``), with what the store had marked then."""
    session = mediator.engine.session("ws:marked")
    frame = json.dumps({"type": "response.create", "model": GPT, "input": _input()})
    _, prepared = await asyncio.to_thread(mediator.mask_ws_frame, frame, session, OPENAI)
    assert prepared is not None and prepared.block_reason is None
    rewriter = WSResponseRewriter(mediator, session)
    rewriter.observe(prepared)
    out: list[tuple[str, set[str]]] = []
    for event in frames:
        for sent in await rewriter.restored(json.dumps(event)):
            out.append((sent, marks.marked()))
    return out


def _text_events(protocol: str, pieces: list[str]) -> list[tuple[str | None, dict[str, Any]]]:
    """A streamed answer of ``protocol`` whose one text block comes in ``pieces``, a delta each."""
    if protocol == "anthropic":
        return [
            ("message_start", {"type": "message_start", "message": {"id": "msg_1", "role": "assistant", "content": []}}),
            ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}),
            *(("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": p}}) for p in pieces),
            ("content_block_stop", {"type": "content_block_stop", "index": 0}),
            ("message_stop", {"type": "message_stop"}),
        ]  # fmt: skip
    if protocol == "chat":
        base = {"id": "chatcmpl-1", "object": "chat.completion.chunk", "model": GPT}
        return [
            *((None, {**base, "choices": [{"index": 0, "delta": {"content": p}}]}) for p in pieces),
            (None, {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}),
        ]
    if protocol == "responses":
        text = {"item_id": "msg_1", "output_index": 0, "content_index": 0}
        message = {"type": "message", "id": "msg_1", "role": "assistant", "content": []}
        return [
            ("response.created", {"type": "response.created", "response": {"id": "resp_1", "output": []}}),
            ("response.output_item.added", {"type": "response.output_item.added", "output_index": 0, "item": message}),
            *(("response.output_text.delta", {"type": "response.output_text.delta", **text, "delta": p}) for p in pieces),
        ]  # fmt: skip
    return [
        (None, {"candidates": [{"index": 0, "content": {"role": "model", "parts": [{"text": p}]}}]}) for p in pieces
    ]


# --- marked before the event that holds it --------------------------------------------------------------------------

SHAPES = [*((p, "streamed") for p in PROTOCOLS), *((p, "whole") for p in PROTOCOLS), ("responses", "websocket")]


@pytest.mark.parametrize(("protocol", "shape"), SHAPES)
async def test_a_given_value_is_marked_before_its_event_goes_out(protocol, shape):
    """The store holds the value's mark before the transform hands on the first bytes that hold it, in its text and in
    its tool call; nothing is written before the value is put back."""
    marks = _Marks()
    mediator = _mediator(marks)
    try:
        code = _id(mediator, CODE)
        if shape == "websocket":
            out = await _websocket(mediator, [event for _, event in _stream("responses", SAID, ARGS)], marks)
            holding = [seen for sent, seen in out if CODE in sent]
        elif shape == "streamed":
            prepared = await _prepared(mediator, protocol, True)
            pieces = await _streamed(mediator, prepared, _stream(protocol, SAID, ARGS), marks)
            holding = [seen for piece, seen in pieces if CODE.encode() in piece]
        else:
            prepared = await _prepared(mediator, protocol, False)
            assert marks.writes == []
            body = await _whole_answer(mediator, prepared, _whole(protocol, SAID, ARGS))
            assert CODE.encode() in body
            holding = [marks.marked()]
        assert holding and all(code in seen for seen in holding)
        assert marks.writes == [[code]]  # one write, once
    finally:
        _closed(mediator)


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_a_code_in_the_first_delta_is_marked_before_it_leaves(protocol):
    """Review Focus 3 (P1): the value whole in the first delta of a block of three goes out with that delta, marked
    before it: the mark waits for no block's end."""
    marks = _Marks()
    mediator = _mediator(marks)
    try:
        prepared = await _prepared(mediator, protocol, True)
        events = _text_events(protocol, [f"Invoice {CODE_FAKE}, then", " it is", " paid."])
        pieces = await _streamed(mediator, prepared, events, marks)
        first = next(i for i, (piece, _) in enumerate(pieces) if CODE.encode() in piece)
        last = next(i for i, (_, event) in enumerate(events) if " paid." in json.dumps(event))
        assert first < last  # before the block's last delta (a Responses stream holds one delta back: the next)
        assert _id(mediator, CODE) in pieces[first][1]
    finally:
        _closed(mediator)


# --- a mark that cannot be written ------------------------------------------------------------------------------------


async def _through_the_gateway(mediator: Mediator, protocol: str, stream: bool) -> httpx.Response:
    """One exchange of ``protocol`` through the real local gateway, the provider answering ``SAID`` and a call of
    ``ARGS`` with the strict value's fake."""
    upstream, path, headers, sent, query = _request(protocol, stream)
    answer = _sse(_stream(protocol, SAID, ARGS)) if stream else json.dumps(_whole(protocol, SAID, ARGS)).encode()
    kind = "text/event-stream" if stream else "application/json"

    def provider(request: httpx.Request) -> httpx.Response:
        assert CODE not in request.content.decode()
        return httpx.Response(200, headers={"content-type": kind}, stream=httpx.ByteStream(answer))

    app = create_app(
        GatewayConfig(
            mediator=mediator,
            fixed_routes=[upstream],
            client=lambda: httpx.AsyncClient(transport=httpx.MockTransport(provider), trust_env=False),
        )
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:5283") as client,
    ):
        url = f"{path}?{query}" if query else path
        return await asyncio.wait_for(
            client.post(url, headers={**headers, "content-type": "application/json"}, content=sent), 30
        )


def _ws_through_the_gateway(mediator: Mediator, frames: list[dict[str, Any]]) -> tuple[list[str], Mapping[str, Any]]:
    """A Codex WebSocket turn through the real gateway, asked as ``_input``, the provider answering ``frames``: what the
    client got, and how the socket closed."""
    provider = _Provider("{}", each=[frames])
    app = create_app(
        GatewayConfig(mediator=mediator, upstreams=[Upstream("relay", "/relay", f"http://127.0.0.1:{provider.port}")])
    )
    got: list[str] = []
    try:
        with (
            TestClient(app, base_url="http://127.0.0.1:5283") as client,
            client.websocket_connect("/relay/v1/responses", headers={"host": "127.0.0.1:5283"}) as socket,
        ):
            socket.send_json({"type": "response.create", "model": GPT, "input": _input()})
            for _ in range(200):  # a frame for each character of the stream
                message = socket.receive()
                if message["type"] == "websocket.close":
                    return got, message
                got.append(message.get("text") or "")
    finally:
        provider.close()
    raise AssertionError("the socket did not close")


@pytest.mark.parametrize(("protocol", "shape"), SHAPES)
async def test_a_mark_that_fails_stops_the_answer_with_latets_error(protocol, shape):
    """A store that does not answer: a stream ends with Latet's error event in its protocol's shape, a whole answer is
    a 502 with nothing of its body, a WebSocket's leg fails (1011, ``_CANNOT_GO_ON``); nothing of the value goes out."""
    from latet.gateway.ws import _CANNOT_GO_ON

    marks = _Marks()
    marks.failing = True
    mediator = _mediator(marks)
    try:
        if shape == "websocket":
            frames = [event for _, event in _stream("responses", SAID, ARGS)]
            got, closed = await asyncio.to_thread(_ws_through_the_gateway, mediator, frames)
            assert (closed["code"], closed.get("reason")) == (1011, _CANNOT_GO_ON)
            assert not any(CODE in frame for frame in got)
            return
        response = await _through_the_gateway(mediator, protocol, shape == "streamed")
        assert CODE not in response.text and marks.marked() == set()
        if shape == "whole":
            assert response.status_code == 502
            assert CODE_FAKE not in response.text and "Invoice" not in response.text
            assert "it was not passed on" in response.text
            return
        events = _events(response.content)
        words = _stop_words(protocol, events[-1]) if protocol in ("anthropic", "gemini") else ""
        if protocol == "chat":
            assert (events[-1]["error"]["type"], events[-1]["error"]["code"]) == ("latet_error", "latet_blocked")
            words = events[-1]["error"]["message"]
        if protocol == "responses":
            assert (events[-1]["type"], events[-1]["code"]) == ("error", "latet_blocked")
            words = events[-1]["message"]
        if protocol == "anthropic":
            assert events[-1]["error"]["type"] == "api_error"
        assert words.startswith("Latet: ") and "the rest of it was not passed on" in words
    finally:
        _closed(mediator)


def _stop_words(protocol: str, event: dict[str, Any]) -> str:
    """The words of Latet's error that ends a stream it stopped (not a hold's: ``test_leftover_hold``)."""
    if protocol == "anthropic":
        assert event["type"] == "error"
        return event["error"]["message"]
    assert (event["error"]["code"], event["error"]["status"]) == (500, "INTERNAL")
    return event["error"]["message"]


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_the_end_of_a_stream_stops_on_a_failed_mark(protocol):
    """A text a stream's end flushes (no event ended it, the value its last piece): its mark fails there, and the end
    is Latet's error, nothing of the value; before, the end's checks ran outside the ``try`` that answers the stop."""
    marks = _Marks()
    mediator = _mediator(marks)
    try:
        prepared = await _prepared(mediator, protocol, True)
        transform = mediator.response_transform(prepared, "text/event-stream", None)
        assert transform is not None
        events = _text_events(protocol, ["Paid: ", CODE_FAKE])
        if protocol == "anthropic":
            events = events[:-2]  # neither the block's end nor the message's
        if protocol == "chat":
            events = events[:-1]  # no finish
        wire = b""
        for kind, event in events:
            async for piece in transform.restored(serialize(kind, json.dumps(event))):
                wire += piece
        assert CODE.encode() not in wire and marks.writes == []  # held back: whether it goes on is not known yet
        marks.failing = True
        end = await transform.restored_end()
        assert CODE.encode() not in end and b"the rest of it was not passed on" in end
        assert transform.stopped == "MarkStopped"
    finally:
        _closed(mediator)


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_an_answer_stopped_at_each_event_left_nothing_unmarked_out(protocol):
    """The store stops answering at each event in turn: whatever went out before the stop holds no value that is not
    marked, and the stop comes at the first event with one."""
    events = _stream(protocol, SAID, ARGS, at=len("Invoice "))
    for at in range(len(events) + 1):
        marks = _Marks()
        mediator = _mediator(marks)
        try:
            prepared = await _prepared(mediator, protocol, True)
            transform = mediator.response_transform(prepared, "text/event-stream", None)
            assert transform is not None
            wire = b""
            for i, (kind, event) in enumerate(events):
                marks.failing = i >= at
                async for piece in transform.restored(serialize(kind, json.dumps(event))):
                    wire += piece
            marks.failing = len(events) >= at
            wire += await transform.restored_end()
            if CODE.encode() in wire:
                assert _id(mediator, CODE) in marks.marked(), at
            else:
                assert transform.stopped == "MarkStopped", at
        finally:
            _closed(mediator)


# --- what is written, and when --------------------------------------------------------------------------------------


async def test_a_value_marked_once_is_never_written_again():
    marks = _Marks()
    mediator = _mediator(marks)
    try:
        for _ in range(3):
            prepared = await _prepared(mediator, "anthropic", True)
            await _streamed(mediator, prepared, _stream("anthropic", SAID, ARGS), marks)
            body = await _whole_answer(mediator, await _prepared(mediator, "chat", False), _whole("chat", SAID, ARGS))
            assert CODE.encode() in body
        assert marks.writes == [[_id(mediator, CODE)]]
    finally:
        _closed(mediator)


async def test_only_new_values_wait():
    """An answer whose values are all marked waits for no write (nothing goes to the marks' thread); one with a new
    value beside a marked one writes the new one alone."""
    marks = _Marks()
    mediator = _mediator(marks)
    submitted: list[Callable[..., Any]] = []
    submit = mediator.marks_executor.submit

    def counted(fn, *args, **kwargs):
        submitted.append(fn)
        return submit(fn, *args, **kwargs)

    mediator.marks_executor.submit = counted  # type: ignore[method-assign]
    try:
        code, other = _id(mediator, CODE), _id(mediator, OTHER)
        await asyncio.to_thread(mediator.engine.vault.mark, [code])
        assert marks.writes == [[code]]
        prepared = await _prepared(mediator, "anthropic", True)
        await _streamed(mediator, prepared, _stream("anthropic", SAID, ARGS), marks)
        assert submitted == [] and marks.writes == [[code]]
        said = f"Invoices {CODE_FAKE} and {OTHER_FAKE} are paid."
        prepared = await _prepared(mediator, "anthropic", True)
        await _streamed(mediator, prepared, _stream("anthropic", said, ARGS), marks)
        assert marks.writes == [[code], [other]]
    finally:
        _closed(mediator)


async def test_a_phone_put_back_as_digits_is_marked():
    """A phone's fake the model wrote as digits alone, put back so, in its text and in a tool call's string."""
    marks = _Marks()
    mediator = _mediator(marks)
    try:
        prepared = await _prepared(mediator, "chat", True)
        digits = "".join(ch for ch in _fake(mediator, PHONE) if ch.isdigit())[2:]  # its national number
        pieces = await _streamed(
            mediator, prepared, _stream("chat", f"Calling {digits}.", json.dumps({"to": digits})), marks
        )
        real = "".join(ch for ch in PHONE if ch.isdigit())[2:]
        holding = [seen for piece, seen in pieces if real.encode() in piece]
        assert holding and all(_id(mediator, PHONE) in seen for seen in holding)
    finally:
        _closed(mediator)


async def test_a_phone_put_back_with_its_plus_is_not():
    """Put back as it was written, with its `+` and its spaces, a phone is no number a tool reads as digits: no mark."""
    marks = _Marks()
    mediator = _mediator(marks)
    try:
        prepared = await _prepared(mediator, "chat", True)
        fake = _fake(mediator, PHONE)
        pieces = await _streamed(
            mediator, prepared, _stream("chat", f"Calling {fake}.", json.dumps({"to": fake})), marks
        )
        assert any(PHONE.encode() in piece for piece, _ in pieces)
        assert marks.writes == []
    finally:
        _closed(mediator)


async def test_a_field_rules_value_is_marked():
    """P3: a field rule's value (``STRUCT``, its own type) put back is marked as strict data mode's are."""
    marks = _Marks()
    mediator = _mediator(marks, fields=[FieldRule(name="note_*", type="note")])
    try:
        note = "cliente VIP da trattare bene"
        call = {"id": CALL_ID, "type": "function", "function": {"name": "notes", "arguments": "{}"}}
        messages = [
            {"role": "user", "content": TEXT},
            {"role": "assistant", "content": None, "tool_calls": [call]},
            {"role": "tool", "tool_call_id": CALL_ID, "content": f"id,note_interne\n1,{note}\n"},
        ]
        body = json.dumps({"model": GPT, "messages": messages}).encode()
        prepared = await asyncio.to_thread(
            mediator.prepare, OPENAI, "POST", "/openai/v1/chat/completions", {"authorization": "Bearer x"}, body
        )
        assert prepared.block_reason is None and note not in prepared.body.decode()
        entity = mediator.engine.vault.by_original(note)
        assert entity is not None and entity.eclass == EntityClass.STRUCT and entity.etype == "NOTE"
        out = await _whole_answer(mediator, prepared, _whole("chat", f"The note: {entity.surrogate}.", ARGS))
        assert note.encode() in out
        assert entity.id in marks.marked()
    finally:
        _closed(mediator)


async def test_a_value_only_shown_is_not_marked():
    """A strict value the request showed the model and no answer put back, and a value of another class put back (a
    person's e-mail address), have no mark."""
    marks = _Marks()
    mediator = _mediator(marks)
    try:
        email = "mario.rossi@acme.it"
        prepared = await _prepared(mediator, "anthropic", True, f"{TEXT} Write to {email}.")
        said = f"I will write to {_fake(mediator, email)}."
        pieces = await _streamed(mediator, prepared, _stream("anthropic", said, json.dumps({"to": "nobody"})), marks)
        assert any(email.encode() in piece for piece, _ in pieces)
        assert marks.writes == []
    finally:
        _closed(mediator)


def test_an_apps_unmask_marks_nothing():
    """The applications API marks nothing: an application unmasks whole tables, and holds both texts."""
    marks = _Marks()
    mediator = _mediator(marks)
    try:
        apps = Apps(mediator, OnServer("https://latet.invalid", "u_key", kind="key"))
        for checked in (False, True):
            results, _ = apps._unmask([f"invoice {CODE_FAKE}", f"call {OTHER_FAKE}"], None, checked)
            assert CODE in json.dumps(results)
        assert marks.writes == []
    finally:
        _closed(mediator)


async def test_a_mark_for_an_entry_forgotten_meanwhile_is_skipped():
    """A value forgotten between its restore and its mark: no mark of it is written, and the answer goes on."""
    marks = _Marks()
    mediator = _mediator(marks)
    try:
        vault = mediator.engine.vault
        code = _id(mediator, CODE)
        mark = vault.mark

        def forgotten_first(ids):
            vault.forget(code)
            return mark(ids)

        vault.mark = forgotten_first  # type: ignore[method-assign]
        prepared = await _prepared(mediator, "anthropic", True)
        transform = mediator.response_transform(prepared, "text/event-stream", None)
        assert transform is not None
        wire = b""
        for kind, event in _stream("anthropic", SAID, ARGS):
            async for piece in transform.restored(serialize(kind, json.dumps(event))):
                wire += piece
        wire += await transform.restored_end()
        assert transform.stopped is None and marks.writes == []
        assert _events(wire)[-1]["type"] == "message_stop"
    finally:
        _closed(mediator)


async def test_the_marks_are_written_off_the_event_loop_and_off_the_engines_thread():
    """Every mark is written on the marks' own thread: the event loop serves the others while the write waits, and
    the engine's one thread may be reading another conversation's document for seconds meanwhile. An answer too large
    for the loop, restored on the engine's thread, has its marks written there too."""
    marks = _Marks()
    mediator = _mediator(marks)
    busy = threading.Event()
    try:
        prepared = await _prepared(mediator, "anthropic", True)
        mediator.executor.submit(busy.wait, 30)  # the engine's thread, reading another conversation's document
        marks.gate = threading.Event()
        answer = asyncio.create_task(_streamed(mediator, prepared, _stream("anthropic", SAID, ARGS), marks))
        deadline = time.monotonic() + 16  # by the clock: on Windows with Python 3.12 a nap can end at once
        while not marks.threads:
            if time.monotonic() > deadline:
                break
            await asyncio.sleep(0.01)  # the loop goes on while the write waits
        assert marks.threads and not answer.done()
        marks.gate.set()
        await answer
        busy.set()
        long = f"{'x' * 300_000} {OTHER_FAKE}."
        prepared = await _prepared(mediator, "chat", True)
        await _streamed(mediator, prepared, _stream("chat", long, ARGS, at=len(long) // 2), marks)
        assert marks.writes == [[_id(mediator, CODE)], [_id(mediator, OTHER)]]
        assert len(marks.threads) == 2 and all(name.startswith("latet-marks") for name in marks.threads)
    finally:
        busy.set()
        _closed(mediator)


# --- the Claude Code plugin -----------------------------------------------------------------------------------------


def _plugin(marks: _Marks) -> tuple[Bridge, Mediator]:
    mediator = _mediator(marks)
    bridge = Bridge(mediator, "token")
    items = [{"text": TEXT, "kind": "user_text"}, {"text": OUTPUT, "kind": "tool_result", "tool": "invoices"}]
    masked = bridge._mask({"session": SESSION, "items": items})[1]
    assert CODE not in json.dumps(masked) and CODE_FAKE in json.dumps(masked)
    return bridge, mediator


def _rehydrated(bridge: Bridge, data: dict[str, Any]) -> dict[str, Any]:
    return json.loads(bytes(bridge._rehydrated(data).body))


def test_the_screen_marks_an_assistants_text_and_never_a_tools_output():
    """What marks in the plugin is what the model wrote: a tool call's input (``model``), an assistant's text on the
    screen (``shown: "assistant"``). A tool's output on the screen (no ``shown``) marks nothing: it never left as a fake
    the model used. The writes run on the bridge's thread, before the answer."""
    marks = _Marks()
    bridge, mediator = _plugin(marks)
    try:
        code, other = _id(mediator, CODE), _id(mediator, OTHER)
        shown = _rehydrated(bridge, {"session": SESSION, "items": [f"Invoice {CODE_FAKE}"]})
        assert shown["items"] == [f"Invoice {CODE}"] and marks.writes == []
        typed = _rehydrated(bridge, {"session": SESSION, "items": [f"Invoice {CODE_FAKE}"], "shown": "assistant"})
        assert typed["items"] == [f"Invoice {CODE}"] and marks.writes == [[code]]
        called = _rehydrated(bridge, {"session": SESSION, "items": [f"pay {OTHER_FAKE}"], "model": True})
        assert called["items"] == [f"pay {OTHER}"] and marks.writes == [[code], [other]]
    finally:
        _closed(mediator)


def test_a_mark_the_plugins_bridge_cannot_write_answers_503():
    """The plugin's bridge answers 503 when the mark cannot be written, as for any store that does not answer: the
    plugin denies the call ("Latet could not restore the real values"), and nothing of the value goes back."""
    marks = _Marks()
    bridge, mediator = _plugin(marks)
    marks.failing = True
    try:
        with TestClient(Starlette(routes=bridge.routes())) as client:
            answer = client.post(
                "/_latet/engine/v1/rehydrate",
                json={"session": SESSION, "items": [f"pay {CODE_FAKE}"], "model": True},
                headers={"x-latet-token": "token"},
            )
        assert answer.status_code == 503 and answer.json() == {"error": STORE_UNAVAILABLE}
        assert CODE not in answer.text
    finally:
        _closed(mediator)
