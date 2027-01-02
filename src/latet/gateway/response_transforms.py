"""What restores the real values in a provider's answer as it passes (``Mediator.response_transform``): a whole
answer (``JSONTransform``), a stream of events (``SSETransform``) or a WebSocket's messages
(``WSResponseRewriter``), and what ends an answer Latet stopped."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import threading
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from latet.engine import wellformed
from latet.engine.pipeline import placed_once
from latet.engine.session import Session
from latet.gateway.provenance import (
    _BATCH_BYTES,
    _NAME_BYTES,
    ECHO_ENTRY_BYTES,
    OpaqueCapture,
    Remembered,
    _Records,
    remembered_size,
)
from latet.protocols.base import dumps_compact
from latet.protocols.rewrite import (
    AnthropicStream,
    ChatStream,
    GeminiStream,
    LeftoverHeld,
    ResponsesStream,
    RestoreContext,
    _json_size,
    _utf8_size,
    restore_anthropic_message,
    restore_chat_completion,
    restore_gemini_answer,
    restore_response_body,
)
from latet.protocols.sse import ResponseError, SSEEvent, SSEParser, StreamDecoder, serialize, too_large

if TYPE_CHECKING:
    from latet.gateway.mediate import Mediator
    from latet.gateway.prepared import Prepared


# The most the event loop restores at once, decoded: an answer, an event of a stream or a WebSocket message larger than
# this is restored on the engine's thread, in turn with masking (``Mediator.run``). Restoring one as large as Latet
# reads takes seconds, and the event loop carries every other agent's streams (on a Latet server, every identity's); a
# little is restored where it is read, waiting behind no masking.
RESTORED_ON_LOOP = 64 * 1024
# Events of a stream restored on the event loop in one step at most: a piece of 64 KiB can end a thousand tiny ones,
# each read, restored and written again; past that many, the rest are restored in further steps, others served between.
RESTORED_EVENTS_AT_ONCE = 256


class ResponseTransform:
    drops_encoding = True
    streams = True  # what it restores goes out as it comes (False: once the answer is whole)
    stopped: str | None = None  # a stream Latet stopped: why (an error's type); nothing goes out after

    def feed(self, chunk: bytes) -> bytes:  # pragma: no cover - interface
        raise NotImplementedError

    def pieces(self, chunk: bytes) -> Iterator[bytes]:
        """What goes out for ``chunk``, in pieces when it decodes to many."""
        yield self.feed(chunk)

    def end(self) -> bytes:  # pragma: no cover - interface
        raise NotImplementedError

    async def restored(self, chunk: bytes) -> AsyncIterator[bytes]:
        """``pieces``, for the event loop: what is too large to restore there is restored on the engine's thread."""
        for out in self.pieces(chunk):
            yield out

    async def restored_end(self) -> bytes:
        """``end``, for the event loop, as ``restored``."""
        return self.end()

    def close(self) -> None:
        """Release terminal transport state. Whole-body transforms need no stream lifecycle action."""


# What ends a stream Latet stopped: the events it read before are passed on, then this, in the shape of an error of the
# client's SDK. And what answers an answer stopped whole.
_STOPPED_STREAM = "{}: the rest of it was not passed on"
STOPPED_ANSWER = "{}: it was not passed on"


class MarkStopped(ResponseError):
    """An answer stopped before the event that would give a value back: the value's mark as given back could not be
    written (``Mediator.marked_off_loop``). Its words name no value, no fake and no count."""

    def __init__(self) -> None:
        super().__init__("the real values of this answer could not be recorded as given back")


def held_failed(text: str, response_id: str | None) -> dict[str, Any]:
    """What ends a Responses answer (a stream, or a WebSocket's turn) the rule "hold" stopped at a tool call: the
    response failed, its error's code `invalid_prompt`, which Codex shows in ``text`` and does not try again (as the
    real agents showed). An `error` event it reads as a stream cut short, tried again with the calls it already ran
    (over a WebSocket it waits on it), and a failure of another code as one to try again."""
    response: dict[str, Any] = {"status": "failed", "error": {"code": "invalid_prompt", "message": text}}
    return {"type": "response.failed", "response": {"id": response_id, **response} if response_id else response}


@dataclass(slots=True)
class _RewrittenEvents:
    data: bytes
    remembered: list[Remembered]
    named: list[str] = field(default_factory=list)
    charge: int = -1  # detached from worker staging only when its owner accepts the validated batch
    json_charge: int = 0
    # Under the rule "hold": the tool call the answer stops at, before which ``data`` ends; or, a tool call's block kept
    # for the engine's thread, what its event restored (``then``) and the events after it (``rest``), which wait for its
    # check.
    stop: LeftoverHeld | None = None
    then: bytes = b""
    rest: list[SSEEvent] | None = None
    # The values to mark as they were before the event of ``then`` was restored: put back where its check holds it
    # (``SSETransform._unmarked``), as nothing of it goes out then.
    unmarked: set[str] | None = None


def _unparsed(data: str | None) -> bool:
    """Whether an event's data is a text that does not parse: not an event with no data, nor a stream's `[DONE]`, nor
    JSON that parses (to null)."""
    if data is None or data.strip() in ("", "[DONE]"):
        return False
    try:
        wellformed.loads(data)
    except ValueError:
        return True
    return False


def _json_work(value: Any) -> bool:
    """Whether an event carries structured tool work, including a mixed text/tool completion."""
    if isinstance(value, list):
        return any(_json_work(part) for part in value)
    if not isinstance(value, dict):
        return False
    if value.get("type") in (
        "tool_use",
        "input_json_delta",
        "function_call",
        "mcp_call",
        "shell_call",
        "local_shell_call",
    ):
        return True
    if str(value.get("type", "")).startswith("response.function_call_arguments."):
        return True
    return "arguments" in value or any(_json_work(part) for part in value.values())


def _detached(stream: Any) -> Any:
    """An empty terminal view. The engine's unfinished work retains exclusive ownership of the old dictionaries."""
    terminal = copy.copy(stream)
    terminal.ctx = copy.copy(stream.ctx)
    terminal.budget = copy.copy(stream.budget)
    terminal.budget.held = 0
    terminal.budget.reconstructed = 0
    terminal.ctx.budget = terminal.budget
    terminal.ctx.restored_ids = []
    terminal.ctx.to_mark = set()
    terminal.ctx.restored_in = {}
    terminal.ctx.remember = lambda masked, restored, ids, places: None
    terminal.channels = {}
    if isinstance(stream, ResponsesStream):
        terminal.held = None
        terminal.held_charge = 0
    if isinstance(stream, ChatStream):
        terminal.last = None
        terminal.last_charge = 0
    return terminal


class _StreamWork:
    """Bounded results owned by one existing engine task until its awaiting owner accepts them."""

    def __init__(self, stream: Any) -> None:
        self.stream = stream
        self.remember = stream.ctx.remember
        self.pending: list[Remembered] = []
        self.named: list[str] = []
        self.charge = 0
        self.json_charge = 0
        self.json_batch = False
        stream.ctx.remember = self.stage

    def stage(self, masked: str, restored: str, ids: Sequence[str], places: Sequence[tuple[int, int]]) -> None:
        # Held as the records read them (``placed_once``), and counted so: a value put back again and again on a line
        # waits there once, each line that names it still counted.
        held, where = placed_once(restored, ids, places)
        size = remembered_size(masked, restored, held, where)
        if self.charge + size > self.stream.budget.limit:
            raise too_large(self.stream.budget.limit)
        if self.stream.ctx._json_scope:
            self.stream.budget.keep(size)
            self.json_charge += size
        self.charge += size
        self.pending.append((masked, restored, held, where))

    def name(self, response_id: str) -> None:
        size = _utf8_size(response_id) + _NAME_BYTES
        if self.charge + size > self.stream.budget.limit:
            raise too_large(self.stream.budget.limit)
        self.stream.budget.keep(size)
        self.charge += size
        self.json_charge += size
        self.named.append(response_id)

    def clear(self) -> None:
        self.pending.clear()
        self.named.clear()
        self.stream.budget.release(self.json_charge)
        self.charge = 0
        self.json_charge = 0
        self.json_batch = False

    def close(self) -> None:
        self.clear()
        self.stream.close()
        self.stream.budget.held = 0
        self.stream.budget.reconstructed = 0
        self.stream.ctx.restored_ids.clear()


class SSETransform(ResponseTransform):
    """A stream restored event by event. One that does not decode, is larger once decoded than Latet reads, or holds an
    event that never ends, is stopped (``stopped``): the events read before are passed on, then an error in the shape
    the client's SDK reads, and nothing after."""

    def __init__(
        self,
        protocol: str,
        ctx: RestoreContext,
        content_encoding: str | None,
        on_response_id: Callable[[str], None],
        *,
        mediator: Mediator | None = None,
        opaque: OpaqueCapture | None = None,
    ) -> None:
        self.protocol = protocol
        self.opaque = opaque
        self.decoder = StreamDecoder(content_encoding)
        self.parser = SSEParser()
        self.on_response_id = on_response_id
        self.mediator = mediator  # its engine's thread restores events too large for the event loop
        self.stopped: str | None = None  # why it was stopped: an error's type
        self.response_id: str | None = None  # a Responses answer's id, as its `response.created` gives it
        if protocol == "anthropic":
            self.rewriter: Any = AnthropicStream(ctx)
        elif protocol == "chat":
            self.rewriter = ChatStream(ctx)
        elif protocol == "gemini":
            self.rewriter = GeminiStream(ctx)
        else:
            self.rewriter = ResponsesStream(ctx)
        self.ctx = ctx
        self._work = _StreamWork(self.rewriter)
        self._busy = False

    def _events(self, events: list) -> _RewrittenEvents:
        work = self._work
        self._busy = True
        try:
            batch = _RewrittenEvents(b"", work.pending, work.named)
            batch.data = self._rewrite_events(events, work, batch)
            return batch
        finally:
            work.stream.budget.release_reconstructed()
            if self.stopped is not None:
                work.close()
            self._busy = False

    def _commit(self, batch: _RewrittenEvents, work: _StreamWork | None = None) -> bytes:
        work = work or self._work
        if batch.charge < 0:
            self._accept(batch, work)
        try:
            for record in batch.remembered:
                work.remember(*record)
            for response_id in batch.named:
                self.on_response_id(response_id)
            return batch.data
        finally:
            batch.remembered.clear()
            batch.named.clear()
            if self.stopped is None:
                work.stream.budget.release(batch.json_charge)
                work.stream.ctx.restored_ids.clear()
                work.json_batch = False

    def _accept(self, batch: _RewrittenEvents, work: _StreamWork) -> None:
        batch.charge = work.charge
        batch.json_charge = work.json_charge
        work.pending = []
        work.named = []
        work.charge = 0
        work.json_charge = 0

    def _encoded(
        self, work: _StreamWork, item: dict[str, Any], name: str | None, newline: bytes, already: int
    ) -> bytes:
        if work.json_batch:
            work.stream.budget.check(2 * already + 2 * _json_size(item) + 256)
        return serialize(name, dumps_compact(item), newline)

    def _rewrite_events(self, events: list, work: _StreamWork, batch: _RewrittenEvents) -> bytes:
        out = bytearray()
        rewriter = work.stream
        ctx = rewriter.ctx
        guard = ctx.guard
        holds = guard is not None and guard.hold
        work.json_batch = any(channel.json_mode for channel in rewriter.channels.values())
        for at, ev in enumerate(events):
            if self.stopped is not None:
                return b""
            mark = len(out)
            unmarked = ctx.to_mark.copy() if holds else None
            self._rewrite_event(ev, work, out)
            if not holds:
                continue
            assert guard is not None
            assert unmarked is not None
            # Under the rule "hold": nothing of the event that ends a tool call held goes out, nor is any value it put
            # back marked as given back; what follows a tool call checked on the engine's thread waits for its check
            # (``SSETransform._held``), and so does the mark of the values the event that ended it put back.
            batch.stop = guard.stop()
            if batch.stop is not None:
                del out[mark:]
                ctx.to_mark = unmarked
                break
            if guard.waiting():
                batch.then, batch.rest, batch.unmarked = bytes(out[mark:]), events[at + 1 :], unmarked
                del out[mark:]
                break
        if work.json_batch:
            rewriter.budget.check(2 * len(out))
        return bytes(out)

    def _rewrite_event(self, ev: SSEEvent, work: _StreamWork, out: bytearray) -> None:
        """``ev`` restored, at the end of ``out``."""
        rewriter = work.stream
        if ev.data == "[DONE]" and isinstance(rewriter, ChatStream):
            if work.json_batch:
                rewriter.budget.check(2 * (len(out) + len(ev.raw)))
            extra = rewriter.on_done()
            if extra is not None:
                out += self._encoded(work, extra, None, ev.newline, len(out))
            out += ev.raw
            return
        obj = ev.json()
        if self.opaque is not None:
            self.opaque.event(obj)
        work.json_batch |= _json_work(obj)
        if work.json_batch:
            rewriter.budget.check(2 * (len(out) + len(ev.raw)))
        if not isinstance(obj, dict):
            if obj is None and _unparsed(ev.data):  # passed on unread: `not-checked`, under hold the stop
                rewriter.ctx.unread()
            out += ev.raw
            return
        if self.protocol == "responses" and obj.get("type") == "response.created":
            rid = (obj.get("response") or {}).get("id")
            if isinstance(rid, str):
                work.name(rid)
                self.response_id = rid
        if isinstance(rewriter, ChatStream):
            new = rewriter.on_chunk(obj)
            result = None if new is None else [new]
        else:
            result = rewriter.on_event(obj)
        if result is None:
            out += ev.raw
            return
        for item in result:
            name = item.get("type") if ev.event is not None else None
            out += self._encoded(work, item, name, ev.newline, len(out))

    def _out(self, batch: _RewrittenEvents) -> bytes:
        """``batch`` as it goes out, where nothing is awaited (``pieces``, ``end``): under the rule "hold", up to the
        tool call it stops at, then the stop; a tool call's block kept for the engine's thread checked here first."""
        out = self._commit(batch)
        while batch.stop is None and batch.rest is not None:
            guard = self.ctx.guard
            if guard is not None:
                guard.run_pending()
            batch.stop = guard.stop() if guard is not None else None
            if batch.stop is None:
                then, batch = batch.then, self._events(batch.rest)
                out += then + self._commit(batch)
        return out + self._stop(batch.stop) if batch.stop is not None else out

    def _unmarked(self, batch: _RewrittenEvents, ctx: RestoreContext) -> None:
        """Under the rule "hold", once the blocks kept for the engine's thread were checked there: where the tool call
        that ``batch`` waited for is held, the values the event that ended it put back are not marked as given back,
        since nothing of that event goes out (``_held``)."""
        if batch.stop is None and batch.unmarked is not None:
            guard = ctx.guard
            if guard is not None and guard.stop() is not None:
                ctx.to_mark = batch.unmarked

    async def _held(self, batch: _RewrittenEvents) -> bytes:
        """``batch`` as it goes out once its blocks kept for the engine's thread were checked there: under the rule
        "hold", up to the tool call it stops at, then the stop; or the event that ended a tool call found clean, then
        the events after it."""
        if batch.stop is None and batch.rest is not None:
            guard = self.ctx.guard
            batch.stop = guard.stop() if guard is not None else None
            if batch.stop is None:
                return batch.data + batch.then + await self._restore(batch.rest)
        return batch.data + self._stop(batch.stop) if batch.stop is not None else batch.data

    def _read(self, chunk: bytes) -> Iterator[list[SSEEvent] | bytes]:
        """For each piece ``chunk`` decodes to, the events it ends, to restore; the error that ends the stream when it
        is stopped (bytes, passed on as they are), and nothing once it was."""
        if self.stopped is not None:
            return
        try:
            for piece in self.decoder.pieces(chunk):
                yield self.parser.feed(piece)
                if self.stopped is not None:
                    return
        except ResponseError as exc:
            yield self._stop(exc)

    def _last(self) -> list[SSEEvent] | bytes:
        """The events the decoder's last bytes end, to restore; or, as bytes, the error that ends the stream when it is
        stopped (nothing once it was)."""
        if self.stopped is not None:
            return b""
        try:
            return self.parser.feed(self.decoder.flush())
        except ResponseError as exc:
            return self._stop(exc)

    async def _restore(self, events: list[SSEEvent]) -> bytes:
        """``events`` restored: on the engine's thread when they are too large to restore on the event loop (an event
        that a piece ends may have begun megabytes before); else on the loop, in this identity's turn
        (``Mediator.restoring``), the loop serving others before its next step."""
        if self.stopped is not None:
            return b""
        work = self._work
        try:
            if self.mediator is None:
                return self._out(self._events(events))
            if sum(len(event.raw) for event in events) + self.rewriter.budget.held > RESTORED_ON_LOOP:
                self._busy = True  # ownership transfers before queuing, not after the worker starts
                batch = await self.mediator.run(self._events, events)
            else:
                async with self.mediator.restoring:
                    batch = self._events(events)
                    await asyncio.sleep(0)
            # Acceptance follows normal completion of validation/serialization. Provenance is model output,
            # not proof of transport delivery; its existing store calls stay on the engine's thread.
            if self.stopped is not None:
                work.close()
                return b""
            self._accept(batch, work)
            records = _Records(
                batch.remembered, batch.named, work.remember, self.on_response_id, batch.charge + _BATCH_BYTES
            )
            try:
                # No await between reservation/submission and output. Only detached records reach the executor.
                self.mediator.provenance.submit(records)
            finally:
                work.stream.budget.release(batch.json_charge)
                work.stream.ctx.restored_ids.clear()
                work.json_batch = False
            await self.mediator.commit_opaque(self.opaque, len(batch.data) + 64)
            await self.mediator.checked_off_loop(work.stream.ctx)
            self._unmarked(batch, work.stream.ctx)
            await self.mediator.marked_off_loop(work.stream.ctx)  # the values its events put back, before they go
            return await self._held(batch)
        except ResponseError as exc:
            return self._stop(exc)

    def pieces(self, chunk: bytes) -> Iterator[bytes]:
        """What goes out for ``chunk``, a piece for each piece it decodes to; the error that ends the stream when it is
        stopped (and nothing once it was)."""
        for read in self._read(chunk):
            try:
                yield read if isinstance(read, bytes) else self._out(self._events(read))
            except ResponseError as exc:
                yield self._stop(exc)

    async def restored(self, chunk: bytes) -> AsyncIterator[bytes]:
        """``pieces``, for the event loop: the events a piece ends restored ``RESTORED_EVENTS_AT_ONCE`` at a time, each
        step in this identity's turn."""
        for read in self._read(chunk):
            if isinstance(read, bytes):
                yield read
                continue
            if not read:
                yield b""  # a piece that ends no event (one of megabytes, being read): the loop's turn all the same
                continue
            for start in range(0, len(read), RESTORED_EVENTS_AT_ONCE):
                yield await self._restore(read[start : start + RESTORED_EVENTS_AT_ONCE])

    def feed(self, chunk: bytes) -> bytes:
        return b"".join(self.pieces(chunk))

    def end(self) -> bytes:
        read = self._last()
        try:
            if isinstance(read, bytes):
                return read
            out = self._out(self._events(read))
            if self.stopped is not None:
                return out
            ended = self._ended()
        except ResponseError as exc:
            return self._stop(exc)
        guard = self.ctx.guard
        if guard is not None and guard.waiting():
            guard.run_pending()
        return self._after_end(out, ended)

    async def restored_end(self) -> bytes:
        read = self._last()
        if isinstance(read, bytes):
            return read
        steps = range(0, len(read), RESTORED_EVENTS_AT_ONCE)
        try:
            out = b"".join([await self._restore(read[start : start + RESTORED_EVENTS_AT_ONCE]) for start in steps])
            if self.stopped is not None:
                return out
            ctx, guard = self.ctx, self.ctx.guard
            unmarked = ctx.to_mark.copy() if guard is not None and guard.hold else None
            ended = self._ended()
            if self.mediator is not None:  # the blocks its end ended, and the values they put back
                await self.mediator.checked_off_loop(ctx)
                if guard is not None and unmarked is not None:  # held: what the rewriter held never goes out
                    stop = guard.stop()  # (``_after_end``), unless the stop is for a part that could not be read
                    if stop is not None and not stop.unread:
                        ctx.to_mark = unmarked
                await self.mediator.marked_off_loop(ctx)
        except ResponseError as exc:
            return self._stop(exc)
        return self._after_end(out, ended)

    def _ended(self) -> tuple[bytes, bytes]:
        """The stream's end: what the rewriter still holds, and what never ended, as it came."""
        out = b"".join(serialize(e.get("type"), dumps_compact(e)) for e in self.rewriter.on_end())
        rest = self.parser.rest()
        if rest.strip():  # an event the stream never ended goes on unread: reported `not-checked`, never clean
            self.ctx.unread()
        return out, rest

    def _after_end(self, out: bytes, ended: tuple[bytes, bytes]) -> bytes:
        """``out``, then the stream's end (``ended``: what the rewriter held, what never ended); under the rule "hold",
        the stop in its place where a tool's input it ended (a text one: a Responses custom tool's, a Gemini argument
        streamed) is held, or, after what the rewriter held, in place of what never ended."""
        held, rest = ended
        guard = self.ctx.guard
        stop = guard.stop() if guard is not None and self.stopped is None else None
        if stop is None:
            return out + held + rest
        return out + (held if stop.unread else b"") + self._stop(stop)

    def close(self) -> None:
        self.stopped = self.stopped or "CancelledError"
        if self.opaque is not None:
            self.opaque.close()
        if self._busy:
            self.rewriter = _detached(self._work.stream)
            self.ctx = self.rewriter.ctx
            self._work = _StreamWork(self.rewriter)
        else:
            self._work.close()
        self.parser.rest()

    def _stop(self, error: ResponseError) -> bytes:
        """The event that ends a stream Latet stopped, in the shape the client's SDK reads as an error. A tool call the
        rule "hold" stopped is told in its own words (``rewrite.held_words``), as a refusal its agent shows and does not
        try again (as the real agents showed): Anthropic's `invalid_request_error`, which Claude Code shows with its
        words (an `api_error` it shows as "Server error mid-response", the cause hidden, and before anything else of the
        answer it sends the request again), and Google's 400, which its clients do not retry as they do a 500."""
        if self.stopped is not None:
            return b""
        self.stopped = type(error).__name__
        self.close()
        held = isinstance(error, LeftoverHeld)  # a Responses stream's ends as Codex shows it: ``held_failed``
        text = str(error) if held else f"Latet: {_STOPPED_STREAM.format(error)}"
        if self.protocol == "anthropic":
            said = {
                "type": "error",
                "error": {"type": "invalid_request_error" if held else "api_error", "message": text},
            }
            return serialize("error", dumps_compact(said))
        if self.protocol == "chat":
            said = {"error": {"message": text, "type": "latet_error", "code": "latet_blocked"}}
            return serialize(None, dumps_compact(said))
        if self.protocol == "gemini":  # Google's shape, ``error`` its first key: its Python SDK knows an error by it
            said = (
                {"error": {"code": 400, "message": text, "status": "INVALID_ARGUMENT"}}
                if held
                else {"error": {"code": 500, "message": text, "status": "INTERNAL"}}
            )
            return serialize(None, dumps_compact(said))
        if held:
            return serialize("response.failed", dumps_compact(held_failed(text, self.response_id)))
        return serialize("error", dumps_compact({"type": "error", "code": "latet_blocked", "message": text}))


class _RefusedUnread(ResponseTransform):
    """An answer of a content type Latet does not read, under the rule "hold": taken as a whole answer, so that nothing
    of it goes on, and refused as its first bytes come (``LeftoverHeld``, `not-checked`), the client answered 400 with
    the words (``Forwarder._restored_whole``). An empty one holds nothing to check: passed on, not flagged."""

    streams = False

    def __init__(self, ctx: RestoreContext) -> None:
        self.ctx = ctx

    def feed(self, chunk: bytes) -> bytes:
        if not chunk:
            return b""
        self.ctx.unread()
        raise LeftoverHeld("", ["not-checked"], unread=True)

    def end(self) -> bytes:
        return b""


class JSONTransform(ResponseTransform):
    """An answer restored once it is whole: held decoded meanwhile, never more than Latet reads (``MAX_DECODED``),
    whatever its encoding. Past that, or when it does not decode, ``ResponseError``: nothing of it is passed on."""

    streams = False

    def __init__(
        self,
        protocol: str,
        ctx: RestoreContext,
        content_encoding: str | None,
        *,
        mediator: Mediator | None = None,
        opaque: OpaqueCapture | None = None,
    ) -> None:
        self.protocol = protocol
        self.opaque = opaque
        self.ctx = ctx
        self.decoder = StreamDecoder(content_encoding)
        self.mediator = mediator  # its engine's thread restores an answer too large for the event loop
        self.buf = bytearray()

    def _held(self, data: bytes) -> None:
        if len(self.buf) + len(data) > self.decoder.limit:
            raise too_large(self.decoder.limit)
        self.buf += data

    def pieces(self, chunk: bytes) -> Iterator[bytes]:
        """Nothing goes out before the answer is whole: what ``chunk`` decodes to is held, a piece at a time."""
        for piece in self.decoder.pieces(chunk):
            self._held(piece)
            yield b""

    def feed(self, chunk: bytes) -> bytes:
        for _ in self.pieces(chunk):
            pass
        return b""

    async def restored_end(self) -> bytes:
        if self.mediator is None or len(self.buf) <= RESTORED_ON_LOOP:
            result = self.end()
        else:
            result = await self.mediator.run(self.end)
        if self.mediator is not None:
            await self.mediator.commit_opaque(self.opaque, len(result) + 64)
            await self.mediator.checked_off_loop(self.ctx)
        self._hold()
        if self.mediator is not None:  # the values it puts back, before any of it goes out
            await self.mediator.marked_off_loop(self.ctx)
        return result

    def _hold(self) -> None:
        """Under the rule "hold": ``LeftoverHeld`` where a tool call of the answer has a place (its blocks checked)."""
        guard = self.ctx.guard
        stop = guard.stop() if guard is not None else None
        if stop is not None:
            raise stop

    def close(self) -> None:
        if self.opaque is not None:
            self.opaque.close()

    def _unread(self) -> bytes:
        """The answer as it came, never read (it does not parse, or is no answer Latet reads): reported `not-checked`,
        never clean, where it holds anything."""
        if self.buf.strip():
            self.ctx.unread()
        return bytes(self.buf)

    def end(self) -> bytes:
        self._held(self.decoder.flush())
        try:
            body = wellformed.loads(self.buf)
        except ValueError:
            return self._checked(self._unread())  # under the rule "hold", refused
        if self.opaque is not None:
            self.opaque.body(body)
        if self.protocol == "gemini" and isinstance(body, dict | list):  # an array: a stream not sent as events
            return self._checked(dumps_compact(restore_gemini_answer(self.ctx, body)).encode())
        if not isinstance(body, dict):
            return self._checked(self._unread())
        if self.protocol == "anthropic":
            body = restore_anthropic_message(self.ctx, body)
        elif self.protocol == "chat":
            body = restore_chat_completion(self.ctx, body)
        elif self.protocol == "responses":
            body = restore_response_body(self.ctx, body)
        return self._checked(dumps_compact(body).encode())

    def _checked(self, result: bytes) -> bytes:
        """``result``, its tool calls checked under the rule "hold" (``_hold``): where nothing awaits their check on the
        engine's thread (``restored_end``), they are checked here."""
        guard = self.ctx.guard
        if guard is not None and guard.waiting() and self.mediator is None:
            guard.run_pending()
        self._hold()
        return result


@dataclass(slots=True, repr=False)
class _ResponseState:
    """One precharged socket state; no ID history and no authority after ambiguous overlap."""

    lock: Any = field(default_factory=threading.RLock)
    generation: int = 0
    phase: str = "idle"
    digest: bytes | None = None
    token: object | None = None
    closed: bool = False


class WSResponseRewriter:
    """Server → client frames of a Codex WebSocket session."""

    def __init__(self, mediator: Mediator, session: Session) -> None:
        self.mediator = mediator
        self.session = session
        self.stream: ResponsesStream | None = None
        self.version: tuple[int, int, int, frozenset[str]] = (-1, -1, -1, frozenset())
        self.prepared: Prepared | None = None  # the turn whose answer comes now (``observe``)
        self.stopped = False
        self._busy = False
        self._deferred = False
        self._work: _StreamWork | None = None
        self._name = mediator._on_response_id(session)
        self.response_id: str | None = None  # the turn's answer's id, as its `response.created` gives it
        self.opaque: OpaqueCapture | None = None
        # None: never sent; False: stateless quarantine after reservation failure or closure.
        self._target: _ResponseState | bool | None = None

    def _clear_target(self) -> None:
        state = self._target
        self._target = False
        if isinstance(state, _ResponseState):
            with state.lock:
                if not state.closed:
                    state.closed = True
                    state.digest = state.token = None
                    self.mediator.echoes.release(ECHO_ENTRY_BYTES)

    def begin(self) -> None:
        """Called synchronously by the turn's authorized send (``AuthorizedFrame.on_send``) right before it sends a
        create."""
        if self.stopped:
            raise ValueError("WebSocket response state closed")
        state = self._target
        if state is False:
            return
        if state is None:
            if not self.mediator.echoes.reserve(ECHO_ENTRY_BYTES):
                self._target = False  # prior untracked generations can never become explicit-ID authority
                return
            try:
                state = _ResponseState()
            except BaseException:
                self.mediator.echoes.release(ECHO_ENTRY_BYTES)
                raise
            self._target = state
            if self.stopped:
                self._clear_target()
                raise ValueError("WebSocket response state closed")
        assert isinstance(state, _ResponseState)
        with state.lock:
            if state.closed:
                raise ValueError("WebSocket response state closed")
            if state.generation == 2**63 - 1:
                raise ValueError("WebSocket generation limit")
            state.generation += 1
            state.digest = state.token = None
            state.phase = "awaiting" if state.phase in {"idle", "terminal"} else "disabled"

    def target_check(self, value: str) -> Callable[[], bool]:
        digest = hashlib.sha256(value.encode("utf-8")).digest()
        token = None
        state = self._target
        if isinstance(state, _ResponseState):
            with state.lock:
                if not state.closed and state.phase == "active" and state.digest == digest:
                    token = state.token

        def current_target() -> bool:
            found = self._target
            if not isinstance(found, _ResponseState):
                return False
            with found.lock:
                return (
                    not self.stopped
                    and not found.closed
                    and found.phase == "active"
                    and token is not None
                    and found.token is token
                )

        return current_target

    def _observe_target(self, event: dict[str, Any], generation: int) -> None:
        from latet.gateway.body_coverage import _ID

        state = self._target
        if not isinstance(state, _ResponseState):
            return
        with state.lock:
            if self.stopped or state.closed or generation != state.generation or state.phase == "disabled":
                return
            kind = event.get("type")
            if kind in {"response.completed", "response.done", "response.incomplete", "response.failed", "error"}:
                state.digest = state.token = None
                state.phase = "terminal"
            elif kind == "response.created":
                state.digest = state.token = None
                awaiting = state.phase == "awaiting"
                state.phase = "disabled"
                response = event.get("response")
                value = response.get("id") if isinstance(response, dict) else None
                if (
                    not awaiting
                    or generation == 0
                    or not isinstance(value, str)
                    or len(value) > 512
                    or not _ID.fullmatch(value)
                ):
                    return
                state.digest = hashlib.sha256(value.encode("utf-8")).digest()
                state.token = object()
                state.phase = "active"

    def _target_generation(self) -> int:
        state = self._target
        if not isinstance(state, _ResponseState):
            return 0
        with state.lock:
            return state.generation

    def observe(self, prepared: Prepared) -> None:
        if self.opaque is not None:
            self.opaque.close()
        self.opaque = self.mediator.opaque_capture(prepared)
        self.prepared = prepared
        guard = self.stream.ctx.guard if self.stream is not None else None
        if guard is not None:  # a turn's blocks go on its own request, whatever restores it shares with the last one
            guard.blocks = prepared.checked
            guard.hold, guard.held = self.mediator.holds(self.session), None  # the rule as it is at this turn

    def _ctx(self) -> ResponsesStream:
        # Restores are rebuilt when the session learnt new entities (a new response.create), its fakes' loose forms were
        # judged otherwise (``Session.loose_epoch``), or the turn masked other entities for the first time.
        prepared = self.prepared
        current = prepared.current if prepared is not None else frozenset()
        session = self.session
        version = (len(session.entity_ids), self.mediator.engine.vault.version, session.loose_epoch, current)
        if self.stream is None or version != self.version:
            self.stream = ResponsesStream(self.mediator.restore_context(session, current, prepared))
            self._work = _StreamWork(self.stream)
            self.version = version
        elif prepared is not None and prepared.restored_by is None:  # the same restores: its turn's record reads them
            prepared.restored_by = self.stream.ctx
        return self.stream

    async def restored(self, text: str) -> list[str]:
        """``on_frame``, for the event loop: a message too large to restore there is restored on the engine's thread."""
        if self.stopped:
            return []
        self._deferred = True
        try:
            held = self.stream.budget.held if self.stream is not None else 0
            # Character length is a lower bound: only bounded small strings need a byte-size allocation here.
            large = len(text) + held > RESTORED_ON_LOOP or len(text.encode("utf-8")) + held > RESTORED_ON_LOOP
            if large:
                self._busy = True
                out, held = await self.mediator.run(self._observed_frame, text)
                self._busy = False
            else:
                out, held = self._observed_frame(text)
            await self.mediator.commit_opaque(self.opaque, held)
            if self.stream is not None and not self.stopped:
                await self.mediator.checked_off_loop(self.stream.ctx)
                self._hold(self.stream)  # a tool call checked on the engine's thread, held: its frame never goes
                await self.mediator.marked_off_loop(self.stream.ctx)  # the values its frames put back, before they go
            if self.stopped:
                return []
            work = self._work
            if work is None:
                return out
            batch = self._accept(work)
            records = _Records(batch.remembered, batch.named, work.remember, self._name, batch.charge + _BATCH_BYTES)
            try:
                self.mediator.provenance.submit(records)
            finally:
                work.stream.budget.release(batch.json_charge)
                work.stream.ctx.restored_ids.clear()
                work.json_batch = False
            return out
        except ResponseError:
            self.close()
            raise
        finally:
            self._deferred = False

    @staticmethod
    def _hold(stream: ResponsesStream) -> None:
        """Under the rule "hold": ``LeftoverHeld`` where a tool call of the turn's answer has a place."""
        guard = stream.ctx.guard
        stop = guard.stop() if guard is not None else None
        if stop is not None:
            raise stop

    def _observed_frame(self, text: str) -> tuple[list[str], int]:
        out = self.on_frame(text)
        terminal = self.opaque is not None and self.opaque.ready and not self.opaque.closed
        held = sum(_utf8_size(part) + 64 for part in out) if terminal else 0
        return out, held

    def _accept(self, work: _StreamWork) -> _RewrittenEvents:
        batch = _RewrittenEvents(b"", work.pending, work.named, work.charge, work.json_charge)
        work.pending, work.named, work.charge, work.json_charge = [], [], 0, 0
        return batch

    def _commit(self, work: _StreamWork, batch: _RewrittenEvents) -> None:
        try:
            for record in batch.remembered:
                work.remember(*record)
            for response_id in batch.named:
                self._name(response_id)
        finally:
            batch.remembered.clear()
            batch.named.clear()
            if not self.stopped:
                work.stream.budget.release(batch.json_charge)
                work.stream.ctx.restored_ids.clear()
                work.json_batch = False

    def close(self) -> None:
        self.stopped = True
        self._clear_target()
        if self.opaque is not None:
            self.opaque.close()
        if self._work is not None:
            if self._busy:
                self.stream = _detached(self._work.stream)
                self._work = _StreamWork(self.stream)
            else:
                self._work.close()

    def on_binary(self) -> None:
        """A binary frame from the upstream, passed on as it came: read no more than a text frame that does not parse:
        `not-checked` where the conversation holds a fake, and under the rule "hold" the stop (``LeftoverHeld``), before
        the frame goes."""
        if self.stopped or not self.session.entity_ids:
            return
        stream = self.stream if self.stream is not None else self._ctx()
        stream.ctx.unread()
        self._hold(stream)

    def on_frame(self, text: str) -> list[str]:
        if self.stopped:
            return []
        generation = self._target_generation()
        try:
            event = wellformed.loads(text)
        except ValueError:
            if self.session.entity_ids:  # passed on unread: `not-checked`, under hold the stop
                stream = self.stream if self.stream is not None else self._ctx()
                stream.ctx.unread()
                self._hold(stream)
            return [text]
        if not isinstance(event, dict):
            return [text]
        self._observe_target(event, generation)
        if self.opaque is not None:
            self.opaque.event(event)
        if not self.session.entity_ids:
            return [text]
        etype = event.get("type", "")
        stream = self.stream if self.stream is not None and etype != "response.created" else self._ctx()
        work = self._work
        assert work is not None
        deferred = self._deferred
        self._busy = True
        try:
            work.json_batch = _json_work(event) or any(channel.json_mode for channel in stream.channels.values())
            if work.json_batch:
                stream.budget.check(2 * _utf8_size(text))
            if etype == "response.created":
                rid = (event.get("response") or {}).get("id")
                if isinstance(rid, str):
                    work.name(rid)
                    self.response_id = rid
            result = stream.on_event(event)
            if etype in ("response.completed", "response.done", "response.incomplete", "error"):
                tail = stream.on_end()
                result = (result or [event]) + tail if tail else result
            elif etype == "response.failed":
                # A turn's end too: nothing it saw is carried into the next turn on the same restores. Its texts ended
                # with this event (``on_event``). A call's arguments still open never end: none of them went out, held
                # whole until their end under either rule, and they cannot be checked, cut short: `not-checked` under
                # "report", never clean.
                if not stream.ctx.holds and any(channel.json_mode for channel in stream.channels.values()):
                    stream.ctx.unread()
                stream.close()
            self._hold(stream)  # a tool call this frame ended, held: nothing of the frame goes
            out = []
            if result is None:
                out = [text]
            else:
                size = 0
                for item in result:
                    size += _json_size(item)
                    if work.json_batch:
                        stream.budget.check(2 * size)
                    out.append(dumps_compact(item))
            if self.stopped:
                return []
            if not deferred:
                self._commit(work, self._accept(work))
            return out
        finally:
            stream.budget.release_reconstructed()
            if self.stopped:
                work.close()
            self._busy = False
