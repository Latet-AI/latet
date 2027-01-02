"""WebSocket relay (Codex's Responses API over WebSocket), one upstream connection per client.

On a Latet server the gate gives the socket's app what counts its turns in its identity's requests in flight
(``latet.turns`` in its scope): a turn is counted from the client's frame that asks until the answer's last event (or
until the frame is blocked, or the socket ends), never the socket's whole life, so that an idle session holds no place.
A turn past the cap is refused with an error frame, nothing of it sent.

What answers one frame of the client's carries at most as many frames as a stream carries events
(``latet.protocols.sse.MAX_EVENTS``), each one an event restored on the event loop every identity shares: past it the
turn is stopped with an error frame, and both connections close, nothing more of it read or passed on.

A socket's conversation is read in the engine's thread, as an HTTP request's is (on a server a round trip to Valkey, and
the values another instance showed it loaded from PostgreSQL). Its two legs, the client's frames and the upstream's,
end with the relay, whatever ends it (on a server, its space closing cancels it): a leg that fails (a turn the engine's
thread, gone as its space closes, could not mask) closes the socket with 1011, nothing of that turn sent."""

from __future__ import annotations

import asyncio
import contextlib
import functools
import itertools
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from starlette.responses import Response
from starlette.types import Message
from starlette.websockets import WebSocket, WebSocketDisconnect
from websockets.asyncio.client import ClientConnection
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.frames import CloseCode

from latet.engine.pipeline import RequestScope, request_scope
from latet.engine.session import Session
from latet.gateway import request_policy, request_profiles, request_transport
from latet.gateway.approved_parts import NO_PARTS, Destination, destination_origin
from latet.gateway.capture import Capture, Exchange
from latet.gateway.coverage import Envelope, EnvelopeProof, EnvelopeRefused, envelope_of, frame_envelope, inventory
from latet.gateway.forward import (
    HELD_CODE,
    REDIRECTED,
    RequestParts,
    approvals_ended,
    count_removed,
    decision_passes,
    error_shape,
    history_coverage,
    kept_visible,
    local_fresh,
    marked,
    own_destination,
    record_refusal,
    redirected,
    refusal_words,
    settle_parts,
    settled,
    stopped,
    upstream_error,
)
from latet.gateway.headers import WS_HANDSHAKE_DROP, unread_redacted
from latet.gateway.launch_authority import ABSENT, REQUEST_LAUNCH, RequestLaunch
from latet.gateway.lease import ExchangeLease
from latet.gateway.mediate import Mediator
from latet.gateway.new_parts import waiting
from latet.gateway.outcome import (
    BLOCK_CODES,
    Block,
    Pass,
    SendDecision,
    decide,
    finalize,
    policy_for,
    refuse,
    response_plan,
)
from latet.gateway.prepared import Prepared
from latet.gateway.profile_ids import WS_SUFFIX
from latet.gateway.recorder import Outcome, Recorder, ResponseCapture, agent_of
from latet.gateway.request_audit import RequestAudit, SafeDecisionRecord, emit_decision, reason_code, route_code
from latet.gateway.request_policy import LocalAuthority
from latet.gateway.request_transport import SendRefusal
from latet.gateway.response_finalizer import ResponseFinalizer, drain_task
from latet.gateway.response_transforms import STOPPED_ANSWER, WSResponseRewriter, held_failed
from latet.gateway.routes import RouteTable, Upstream, wire_path
from latet.logline import fault
from latet.protocols import sse
from latet.protocols.rewrite import LeftoverHeld
from latet.protocols.sse import MAX_DECODED, ResponseTooLarge, TooManyEvents, too_large, too_many
from latet.server import egress
from latet.server.egress import EgressRefused

if TYPE_CHECKING:
    from concurrent.futures import ThreadPoolExecutor

    from latet.gateway.parts_service import NewParts

# Handshake response headers that belong to each leg's own negotiation.
_ACCEPT_DROP = WS_HANDSHAKE_DROP | {"date", "server", "content-length", "content-type"}
_SESSION_HEADERS = ("session-id", "session_id", "thread-id", "x-session-id")
# Why a WebSocket to a destination of the identity's own is closed before it opens: a close's reason holds 123 bytes
# at most, so it says what matters (the address's words go to an HTTP request's answer).
_NOT_REACHED = "latet: the server may not reach this destination for you: nothing was sent"
# Why a WebSocket is closed (1011) when Latet cannot go on with it: its conversation could not be read (a store did not
# answer), or a turn or an answer could not be (the engine's thread gone as its space closes). Nothing unread is sent.
_UNREAD_CONVERSATION = "latet: this conversation could not be read now: nothing was sent"
# A close reason is at most 123 bytes: Google's Live API on a route that refuses what Latet does not read.
_LIVE_UNREAD = "latet: Latet does not read Google's Live API yet, so it does not connect: nothing was sent"
_CANNOT_GO_ON = "latet: this connection could not go on: nothing more of it was sent"
# A handshake the guarded transport would not open as it was decided (never in Phase 1).
_NOT_CONNECTED = "latet: Latet could not open this connection as it was decided: nothing was sent"
# Why a WebSocket is closed (1008) at a frame of its client's: an approval a frame it sent before used was revoked,
# refused for oneself, suspended or ended since (notes/unknown-values-design.md §5). Neither that frame nor any after
# it was sent; a connection whose frames never used it goes on.
_APPROVAL_ENDED = "latet: an approval this connection used is no longer in force: nothing more was sent"
# The same as the history says it of the frame it came at, and a frame that came once its connection's rules had moved
# (1008): neither was sent, and its client sends it again on a new connection.
_APPROVAL_GONE = "an approval this connection used is no longer in force: send it again"
_RULES_MOVED = "the settings changed while this connection was open: send it again"
# A frame whose approvals could not be judged (their clock or the approvals kept could not be read), as over HTTP: not
# sent on their word.
_PARTS_UNREAD = "request exception state unavailable"
# M1, as over HTTP: an approval's use that could not be kept visible is not used.
_UNSEEN = "request exception status could not be kept visible"
# What a frame sent under approvals is counted as (M1): a frame's (3), sent once, its answer not correlated.
_FRAME_SENT = SafeDecisionRecord(source=3, outcome=2, coverage=1, attempts=1)
# What the log says of a WebSocket that an approval no longer in force ended: Latet's words alone.
_ENDED_LOG = "an approval its turns used is not in force"
# A gateway with no mediator (no request protection): what the same request over HTTP is told, in a close's reason.
_UNPROTECTED = "latet: request protection is unavailable: nothing was sent"
# D5, in a close's reason (at most 123 bytes): Latet is off in the socket's project, so it opens nothing there.
_OFF_CLOSED = "latet: Latet is off in this project: turn it on there, or reach the provider directly"
# The events that end a turn's answer, as ``ResponseCapture`` judges a turn done.
_TURN_ENDS = frozenset({"response.completed", "response.done", "response.incomplete", "response.failed", "error"})
# The events after which nothing more of a turn's answer is restored, so that its hold may go (RC-REC-11 (c)). Not an
# ``error``: one may come mid-answer and the answer go on. Ambiguous errors keep one connection owner until its
# outstanding generations finish or the socket closes; successful supersedes consolidate into the newest hold.
_ANSWER_ENDS = _TURN_ENDS - {"error"}
# Each WebSocket's number in this process, for its envelopes: never reused, as an object's id is once it is freed.
_CONNECTIONS = itertools.count(1)


log = logging.getLogger(__name__)


def frame_destination(upstream: Upstream, wire: str) -> Destination | None:
    """The destination the approvals of a connection's frames are looked up by (design §4): its route's name and the
    origin of the URL a request over HTTP on its path goes to (``Upstream.target``, never the connection's ``wss``
    form, which ``destination_origin`` keeps apart), so that what was approved over HTTP admits the same place in a
    frame, and two destinations at one address stay two. None where that URL names no origin: nothing of its frames is
    looked up then, and what waits waits with no card, as over HTTP."""
    try:
        return Destination(upstream.name, destination_origin(upstream.target(wire, "")))
    except ValueError:
        return None


def _blocks_checked(outcome: Any) -> int:
    """How many blocks of a turn's answer the guard has checked so far (``Prepared.checked``), 0 for none."""
    prepared = getattr(outcome, "prepared", None)
    return len(getattr(prepared, "checked", None) or ())


def _ends_turn(data: str, ends: frozenset[str] = _TURN_ENDS) -> bool:
    """Whether an upstream's text frame ends the turn it answers (``ends``: by default any event that gives its place
    back): read only when it names such an event (most frames are deltas, and name none)."""
    if not any(end in data for end in ends):
        return False
    try:
        found = json.loads(data)
    except ValueError:
        return False
    return isinstance(found, dict) and found.get("type") in ends


async def _closed(websocket: WebSocket, block: Block) -> None:
    """A socket refused before anything of it was read or connected: closed with its decision's code and words."""
    await websocket.close(code=block.status, reason=block.reason)


def _envelope_refusal(upstream: Upstream, code: str) -> Block:
    """The decision of a handshake refused for its envelope, made of its category alone (``EnvelopeRefused.code``), as
    an HTTP request's is: nothing else of the error goes into it, nor into what is made of it (its log lines)."""
    return refuse("ws-handshake", upstream.name, code, f"request envelope refused ({code})", 1008)


def _handshake_recorded(
    recorder: Recorder | None,
    upstream: Upstream,
    template: str,
    shook: Any,
    status: int,
    prepared: Prepared,
    *,
    profile: str | None = None,
    removed: int = 0,
    error: str | None = None,
    block_code: str | None = None,
) -> None:
    """A handshake in the history as the same request over HTTP is, its route template and its decision's coverage, no
    header kept: refused at its decision, its category's code (``block_code``), never the name it was refused
    for; or sent as it was decided and answered without a socket by its provider: refused (``status`` its own),
    redirected (502, ``error`` ``redirect``, never followed) or not reached (502, ``upstream-unreachable``). Once its
    profile admitted it, that profile's id and the count of headers it removes, as over HTTP."""
    if recorder is None or not recorder.enabled:
        return
    outcome = Outcome({}, upstream.name, template, "ws", time.time(), status=status)
    outcome.prepared = prepared
    outcome.history_code = history_coverage(shook)
    outcome.block_code = block_code
    outcome.profile = profile
    outcome.removed_headers = removed
    outcome.error = error
    recorder.finish(outcome)


def _refusal_code(unsent: SendRefusal) -> str:
    """The code a decision the transport would not send is refused by: its own where it is a refusal's, as over HTTP."""
    return unsent.code if unsent.code in BLOCK_CODES else "refused"


def _loosened(admission: request_profiles.Admission) -> EnvelopeRefused | None:
    """The refusal of a handshake its profiles would admit only by what is taken over HTTP alone, refused as it would be
    without it (fail closed, never loosened): a request exception (only HTTP takes one), the envelope's open list
    (HTTP's, on Anthropic's families alone, which no handshake has: OpenAI's or ChatGPT's), or a new model (a
    handshake's profiles, OpenAI's and ChatGPT's Responses, name no model in their path: one would wait for no card
    here). None for a handshake admitted as it is."""
    if admission.exceptions:
        return admission.exceptions[0][1]
    if admission.open:
        return admission.open[0][1]
    if admission.new_parts:
        return EnvelopeRefused("envelope-new-model")
    return None


async def _envelope_closed(
    websocket: WebSocket,
    recorder: Recorder | None,
    upstream: Upstream,
    wire: str,
    error: EnvelopeRefused,
    shook: Block,
) -> None:
    """A handshake refused for its envelope, nothing connected (P2-8a, root's ruling 5): its decision (``shook``, made
    by ``_envelope_refusal``) and the log keep its category alone, as an HTTP request's do; the 1008 close tells the
    agent that category and the header's or query parameter's name, never a value (``EnvelopeRefused.close_reason``),
    and the history records it as a refused request over HTTP is recorded (``record_refusal``), under the route
    template its profiles would read it by."""
    log.warning("blocked WebSocket envelope: %s", error.code)  # as an HTTP request's: its fixed category alone
    template = request_profiles.refused_template(upstream, "POST", wire)  # a handshake is read as its POST
    record_refusal(recorder, upstream, template, shook, 0, status=error.status)
    await websocket.close(code=CloseCode.POLICY_VIOLATION, reason=error.close_reason())


async def _pinned(
    pin: Callable[[str], Awaitable[tuple[str, str, dict[str, Any]]]], url: str
) -> tuple[tuple[str, ...], int]:
    """The addresses a WebSocket to a destination of the identity's own connects to, the first of them that answers, and
    its port: checked now, as an HTTP request's are (``pin``, given the destination's own form of ``url``;
    ``egress.checked``). Raises EgressRefused: nothing is sent."""
    parts = urlsplit(url)
    checked, _, extensions = await pin(parts._replace(scheme="https" if parts.scheme == "wss" else "http").geturl())
    address = urlsplit(checked)
    addresses = egress.checked(extensions, address.hostname or "")
    if not addresses:
        raise EgressRefused("its address cannot be used")
    return addresses, address.port or (443 if address.scheme == "https" else 80)


@dataclass(slots=True, repr=False)
class _ResponseTurn:
    finalizer: ResponseFinalizer
    outcome: Outcome | None
    sent: asyncio.Event = field(default_factory=asyncio.Event)
    transported: asyncio.Event = field(default_factory=asyncio.Event)


@dataclass(slots=True, repr=False)
class _Opened:
    """A WebSocket as ``_handshake`` opened it: the mediator that reads its frames (and the executor its answers are
    screened in), its route (``upstream``, matched by ``wire``; ``path``, its client's) and the rules it was decided
    under (``authority``), its handshake as it came (``handshake``, of which each frame's envelope is made) and as its
    profiles admitted it (``admission``; ``profile_id`` and ``warning_path``, its template), its launch, its client's
    headers (``lowered``; ``kept``, what records keep of them), its capture (``exchange``), its conversation and the
    rewriter of its answers, its connection to its provider (``up``), the headers its client was accepted with, and
    the route its audit units name (``handshake_route``). Printed, it shows its type alone: it holds its client's
    headers and its conversation."""

    mediator: Mediator
    executor: ThreadPoolExecutor
    upstream: Upstream
    wire: str
    path: str
    authority: LocalAuthority
    handshake: Envelope
    admission: request_profiles.Admission
    launch: RequestLaunch
    lowered: dict[str, str]
    kept: list[tuple[str, str]]
    profile_id: str
    warning_path: str
    exchange: Exchange | None
    session: Session
    rewriter: WSResponseRewriter
    up: ClientConnection
    accept_headers: list[tuple[bytes, bytes]]
    handshake_route: int


async def relay(
    websocket: WebSocket,
    routes: RouteTable,
    capture: Capture,
    mediator: Mediator | None = None,
    recorder: Recorder | None = None,
    tutorial: bool = False,  # the tutorial's sandbox: a stopped turn's error points to its own pane
    pin: Callable[[str], Awaitable[tuple[str, str, dict[str, Any]]]] | None = None,
    personal: Callable[[], set[str]] | None = None,
    request_audit: RequestAudit | None = None,
    new_parts: NewParts | None = None,
    parts_fresh: Callable[[], Awaitable[tuple[datetime, bool]]] | None = None,
    requester: str = "",
) -> None:
    """``pin`` and ``personal``: on a Latet server, how a destination of the identity's own is reached (the address
    checked when the server connects) and the names of those destinations, as the forwarder's.

    ``new_parts``: the approved new parts and their cards (``parts_service.NewParts``), which a ``response.create``
    frame takes (they alone: a frame still takes no request exception), looked up by the destination the connection
    was opened to (``frame_destination``) and its handshake's HTTP profile, for ``requester`` (the identity on a
    server, ``""`` on a computer), by the time ``parts_fresh`` reads (the forwarder's ``exception_fresh``: a server's
    database clock); judged before any reviewer is asked, again after the reviews and right before the frame is
    sent. A frame whose parts wait opens or joins a card and is answered an error frame;
    a connection keeps the approvals its frames used, and one of them no longer in force closes it (1008) at its next
    frame, nothing more of it sent. None: none kept, and a frame whose parts wait waits with no card."""
    opened = await _handshake(websocket, routes, capture, mediator, recorder, pin, personal, request_audit)
    if opened is None:
        return
    accept_headers, upstream, wire, profile_id = opened.accept_headers, opened.upstream, opened.wire, opened.profile_id
    recording = recorder is not None and recorder.enabled
    response_headers = [(k.decode("latin-1"), v.decode("latin-1")) for k, v in accept_headers]
    turns = websocket.scope.get("latet.turns")
    destination = frame_destination(upstream, wire) if new_parts is not None else None
    http_profile = profile_id.removesuffix(WS_SUFFIX) if profile_id.endswith(WS_SUFFIX) else None
    own = own_destination(upstream, personal)
    fresh = parts_fresh or local_fresh
    connection = _Connection(
        websocket=websocket,
        opened=opened,
        recorder=recorder,
        tutorial=tutorial,
        request_audit=request_audit,
        new_parts=new_parts,
        requester=requester,
        recording=recording,
        response_headers=response_headers,
        turns=turns,
        destination=destination,
        http_profile=http_profile,
        own=own,
        fresh=fresh,
    )
    legs = {
        asyncio.create_task(connection.client_to_upstream(), name="latet-ws-client"),
        asyncio.create_task(connection.upstream_to_client(opened.up), name="latet-ws-upstream"),
    }
    try:
        await asyncio.wait(legs, return_when=asyncio.FIRST_COMPLETED)
    finally:
        await connection.close(legs)


async def _handshake(
    websocket: WebSocket,
    routes: RouteTable,
    capture: Capture,
    mediator: Mediator | None,
    recorder: Recorder | None,
    pin: Callable[[str], Awaitable[tuple[str, str, dict[str, Any]]]] | None,
    personal: Callable[[], set[str]] | None,
    request_audit: RequestAudit | None,
) -> _Opened | None:
    """A client's WebSocket opened (``relay``'s arguments): its route matched, its envelope admitted by its profiles,
    its conversation read, its handshake decided and opened to its provider (at the address checked now, for a
    destination of the identity's own), and its client accepted with the provider's headers. None where it was
    refused before anything of it was relayed: closed, or answered as its provider answered without a socket, each
    said and recorded as it is. One audit unit for it, emitted whatever ends it."""
    shook = None
    handshake_route = 0
    handshake_attempts = handshake_answers = handshake_status = None
    handshake_reason = None
    try:
        # One launch authority on both machines: its ingress refused a carrier it denies before here.
        launch = websocket.scope.pop(REQUEST_LAUNCH, None)
        if launch is None:
            launch = ABSENT
        if type(launch) is not RequestLaunch:
            await _closed(websocket, shook := refuse("ws-handshake", None, "proof-incomplete", _NOT_CONNECTED, 1008))
            return
        path = websocket.url.path
        wire = wire_path(websocket.scope)
        upstream = routes.match(wire)
        handshake_route = route_code(upstream)
        # Each refusal before reading the socket is its handshake's decision, a Block (its close code and words),
        # nothing of it connected.
        if upstream is None or not upstream.websocket:
            await _closed(websocket, shook := refuse("ws-handshake", None, "no-route", "", 4404))
            return
        if upstream.refuses_unread:  # Google's Live API: frames Latet does not read, never relayed as they came
            await _closed(websocket, shook := refuse("ws-handshake", upstream.name, "unread", _LIVE_UNREAD, 4400))
            return

        if mediator is None:  # as over HTTP: request protection is unavailable
            await _closed(
                websocket, shook := refuse("ws-handshake", upstream.name, "proof-incomplete", _UNPROTECTED, 1008)
            )
            return
        executor = mediator.executor
        # Settings being applied are waited for first, as over HTTP (``request_policy.settled``): its authority is
        # taken once they are all in place, never under the mark, where no handshake could pass. One whose apply
        # outlasts the wait is refused as before.
        await request_policy.settled(mediator.engine)
        authority = LocalAuthority.capture(mediator.engine, upstream, routes, wire)
        url = upstream.ws_target(wire, websocket.url.query)
        # The handshake as it came, before any change: each frame's envelope is the socket's route with the frame.
        handshake = envelope_of(websocket.scope, "ws-handshake", upstream.name, connection=next(_CONNECTIONS))
        try:
            admission = request_profiles.admit(inventory(handshake), upstream, unknown_members=mediator.unknown_members)
        except EnvelopeRefused as error:
            # Its decision from its category alone: nothing else of the error reaches what is made of ``shook``.
            shook = _envelope_refusal(upstream, error.code)
            await _envelope_closed(websocket, recorder, upstream, wire, error, shook)
            return
        if (loosened := _loosened(admission)) is not None:
            shook = _envelope_refusal(upstream, loosened.code)
            await _envelope_closed(websocket, recorder, upstream, wire, loosened, shook)
            return
        warning_path = admission.profile.template
        profile_id = admission.profile.id  # what each turn's history names its profile by, as a request over HTTP
        incoming = [(k.decode("latin-1"), v.decode("latin-1")) for k, v in websocket.headers.raw]
        lowered = {k.lower(): v for k, v in incoming}
        headers = list(admission.headers)
        # What records keep (each turn's history, a capture): a header sent unread by its role never in clear, whatever
        # its name, as over HTTP.
        kept = unread_redacted(headers, admission.unread)
        exchange = capture.exchange("ws", upstream.name, "GET", url)
        if exchange:
            exchange.request(unread_redacted(incoming, admission.unread), b"", None)

        key = next((f"{h}:{lowered[h]}" for h in _SESSION_HEADERS if lowered.get(h)), None)
        try:
            # In the engine's thread, as an HTTP request's (``Mediator.prepare``): on a server it is a round trip to
            # Valkey, and the values another instance showed the conversation are loaded from PostgreSQL.
            session = await mediator.run(mediator.engine.session, key or f"ws:{id(websocket)}")
            # Strict envelope and empty-body authority before connecting. The guarded transport also checks the concrete
            # handshake websockets builds before a byte of it is written.
            selection_token = request_scope.set(RequestScope())
            try:
                handshake_arena = await mediator.run(
                    mediator.prepare_handshake, upstream, wire, lowered, admission.checked, session, launch
                )
            finally:
                request_scope.reset(selection_token)
        except Exception as exc:  # a store that did not answer, or the engine's thread gone (its space closes)
            kind = type(exc).__name__
            log.warning(
                "not connected %s: its conversation could not be read (%s)", warning_path, kind, exc_info=fault(exc)
            )
            if exchange:
                exchange.response_end(error=type(exc).__name__)
            unread = refuse("ws-handshake", upstream.name, "conversation-unread", _UNREAD_CONVERSATION, 1011)
            shook = unread
            record_refusal(recorder, upstream, warning_path, unread, 0, status=503)
            await _closed(websocket, unread)
            return
        rewriter = WSResponseRewriter(mediator, session)
        handshake_arena.route_authority = authority
        proof = EnvelopeProof(
            handshake,
            len(admission.inventory.entries),
            admission.profile.id,
            admission.treatments,
            admission.headers,
            url,
            admission.checked,
            admission.removed,
            admission.inventory.limits.header_occurrences,
            admission.inventory.limits.header_bytes,
        )
        shook = finalize(
            handshake_arena,
            handshake,
            policy_for(handshake_arena),
            response_plan(handshake_arena),
            envelope_proof=proof,
        )
        authorized = (
            request_transport.validate_connect(shook, handshake, policy_for(handshake_arena), headers, handshake_arena)
            if not isinstance(shook, Block)
            else SendRefusal("block")
        )
        if isinstance(authorized, SendRefusal):
            handshake_attempts = handshake_answers = 0
            handshake_reason = reason_code(authorized.code)
        pinned: tuple[tuple[str, ...], int] | None = None
        if not isinstance(authorized, SendRefusal) and pin is not None and own_destination(upstream, personal):
            try:
                pinned = await _pinned(pin, url)
            except EgressRefused:
                shook = refuse("ws-handshake", upstream.name, "egress-refused", _NOT_REACHED, 4400)
                record_refusal(recorder, upstream, warning_path, shook, 0, status=400)
                await _closed(websocket, shook)
                return
        try:
            up = (
                await request_transport.connect_ws(authorized, url, pinned, MAX_DECODED)
                if not isinstance(authorized, SendRefusal)
                else authorized
            )
        except InvalidStatus as exc:
            status = exc.response.status_code
            handshake_attempts = handshake_answers = 1
            count_removed(mediator, admission.removed)  # the handshake reached its provider: what it removed left
            handshake_status = status
            # Following a redirect would take the frames there unmasked.
            answered = functools.partial(
                _handshake_recorded,
                recorder,
                upstream,
                warning_path,
                shook,
                prepared=handshake_arena,
                profile=profile_id,
                removed=admission.removed,
            )
            if redirected(status, exc.response.headers):
                log.warning("not connected %s: the upstream answered a redirect, which is not followed", warning_path)
                if exchange:
                    exchange.response_end(error="redirect")
                answered(502, error="redirect")
                refused = upstream_error(REDIRECTED.format(status=status), 502, shape=error_shape(upstream, None))
                await websocket.send_denial_response(refused)
                return
            answered(status, error=None)
            # Relay the upstream's refusal (401, 426...) so the client reacts as it would directly.
            denial_headers = {k: v for k, v in exc.response.headers.raw_items() if k.lower() not in _ACCEPT_DROP}
            if exchange:
                exchange.response_start(status, list(denial_headers.items()))
                exchange.response_end(error="handshake refused")
            await websocket.send_denial_response(
                Response(bytes(exc.response.body or b""), status_code=status, headers=denial_headers)
            )
            return
        except Exception as exc:  # by its type alone: its words can name the address or a header
            log.warning("not connected %s: upstream unreachable (%s)", warning_path, type(exc).__name__)
            if exchange:
                exchange.response_end(error=type(exc).__name__)
            _handshake_recorded(
                recorder,
                upstream,
                warning_path,
                shook,
                502,
                handshake_arena,
                profile=profile_id,
                removed=admission.removed,
                error="upstream-unreachable",
            )
            await websocket.close(code=1011, reason="latet: upstream unreachable")
            return
        if isinstance(up, SendRefusal):  # refused at its decision (an off project's too), or not opened as decided
            handshake_attempts = handshake_answers = 0
            handshake_reason = reason_code(up.code)
            log.warning("not connected %s: %s", warning_path, up.code)
            if exchange:
                exchange.response_end(error="not-sendable")
            off = isinstance(shook, Block) and handshake_arena.off
            if isinstance(shook, Block):  # in the history as the same refusal over HTTP is
                _handshake_recorded(
                    recorder,
                    upstream,
                    warning_path,
                    shook,
                    shook.status,
                    handshake_arena,
                    profile=profile_id,
                    removed=admission.removed,
                    block_code=shook.code,
                )
            else:  # decided, and not opened as it was decided: Latet's own failure
                unopened = refuse("ws-handshake", upstream.name, _refusal_code(up), _NOT_CONNECTED, 1008)
                record_refusal(recorder, upstream, warning_path, unopened, 0, status=500)
            await websocket.close(code=CloseCode.POLICY_VIOLATION, reason=_OFF_CLOSED if off else _NOT_CONNECTED)
            return

        assert up.response is not None  # set once the handshake succeeded
        handshake_attempts = handshake_answers = 1
        handshake_status = 101
        count_removed(mediator, admission.removed)
    finally:
        # Exactly one handshake unit, before local accept/long frame relay.
        if type(shook) is Block:
            handshake_attempts = handshake_answers = 0
            handshake_status = None
        emit_decision(
            request_audit,
            shook,
            source=2,
            method=9,
            route=handshake_route,
            attempts=handshake_attempts,
            answered=handshake_answers,
            status=handshake_status,
            reason=handshake_reason,
        )
    accept_headers = [
        (k.encode("latin-1"), v.encode("latin-1"))
        for k, v in up.response.headers.raw_items()
        if k.lower() not in _ACCEPT_DROP
    ]
    if exchange:
        exchange.response_start(101, [(k.decode(), v.decode()) for k, v in accept_headers])
    await websocket.accept(headers=accept_headers)
    return _Opened(
        mediator=mediator,
        executor=executor,
        upstream=upstream,
        wire=wire,
        path=path,
        authority=authority,
        handshake=handshake,
        admission=admission,
        launch=launch,
        lowered=lowered,
        kept=kept,
        profile_id=profile_id,
        warning_path=warning_path,
        exchange=exchange,
        session=session,
        rewriter=rewriter,
        up=up,
        accept_headers=accept_headers,
        handshake_route=handshake_route,
    )


def _let_go(leases: list[ExchangeLease]) -> None:
    while leases:
        leases.pop().release()


@dataclass(slots=True, repr=False)
class _FrameAudit:
    """A frame of its client's as its leg reads it (``_Connection._one_frame``), for what is settled whatever ends it:
    its ``size``, its audit unit (its decision, its attempts and answers, the transport's reason), the reservations of
    the approvals it is sent under (``held``), whether it was handed to its provider (``carried``, or may have been,
    raising), its preparation (``prepared``, whose receipt is closed) and the turn it opened (``provisional``, stopped
    where it never left). Printed, it shows its type alone: its preparation holds the frame."""

    size: int = 0
    decision: SendDecision | None = None
    attempts: int | None = None
    answers: int | None = None
    reason: int | None = None
    carried: bool = False
    held: list[Any] = field(default_factory=list)
    prepared: Prepared | None = None
    provisional: _ResponseTurn | None = None


@dataclass(slots=True, repr=False, eq=False)
class _Connection:
    """A WebSocket ``_handshake`` opened (``opened``), as its two legs relay it: its client's frames to its provider
    (``client_to_upstream``), its provider's frames to its client (``upstream_to_client``), until its ``close``. The
    state both legs share is its own: the turn whose answer comes (``active``) and the one being settled
    (``closing``), the holds of its turns' conversation (``pending``, ``answering``) and how many of its frames were
    sent and answered whole (``sent_generation``, ``completed_generation``), whether its turn is counted, what ended
    it. Printed, it shows its type alone: it holds its client's headers and its conversation."""

    websocket: WebSocket
    opened: _Opened
    recorder: Recorder | None
    tutorial: bool  # the tutorial's sandbox: a stopped turn's error points to its own pane
    request_audit: RequestAudit | None
    new_parts: NewParts | None
    requester: str
    # One dashboard record per turn: a response.create frame and the events answering it.
    recording: bool
    response_headers: list[tuple[str, str]]
    # On a server: the turn in flight, counted in its identity's requests in flight (the module's words). One at a time
    # for a socket: a frame sent while one is answered belongs to it.
    turns: Any
    # What the approvals of its frames' new parts are looked up by: the destination it was opened to, in its HTTP form,
    # and its handshake's HTTP profile (a body's part on a WebSocket's own profile carries nothing), a destination of
    # the identity's own apart (no company approval applies there). Never merged into its route.
    destination: Destination | None
    http_profile: str | None
    own: bool
    fresh: Callable[[], Awaitable[tuple[datetime, bool]]]
    active: _ResponseTurn | None = None
    closing: _ResponseTurn | None = None
    stopping: bool = False
    too_big: bool = False  # the upstream sent a message larger than Latet reads
    flooded: bool = False  # the upstream sent more frames for one of the client's than a stream has events
    held: bool = False  # a turn's answer stopped at a tool call by the rule "hold"
    counted: bool = False  # its turn in flight is counted (``turns``)
    # The upstream's frames since the client last sent one: at most a stream's events (the module's words), each one
    # restored on the event loop. Counted afresh only when the client asks: an end of a turn the upstream writes
    # itself, as often as it likes, counts for nothing.
    answered: int = 0
    # The pending frame owns its hold until refusal or send. Successful supersedes replace one connection owner,
    # releasing its exact old handle only after a new hold protects the whole session. Scalar generations track oldest
    # completions without retaining a lease per ambiguous error/retry.
    pending: list[ExchangeLease] = field(default_factory=list)
    # One bounded connection owner, plus pending while the next send runs.
    answering: list[ExchangeLease] = field(default_factory=list)
    sent_generation: int = 0
    completed_generation: int = 0
    revoked: bool = False
    # The approvals its frames were sent under, each once: one no longer in force ends it at its next frame.
    used: dict[str, None] = field(default_factory=dict)
    ended: bool = False  # it was ended so (1008, ``_APPROVAL_ENDED``)

    def take(
        self, expected: _ResponseTurn | None, reason: str | None = None, *, terminal: bool = False
    ) -> _ResponseTurn | None:
        if expected is None:
            return None
        if self.active is not expected:
            return self.closing if self.closing is expected else None
        if self.closing is not None:
            raise RuntimeError("response-closing-owner")
        self.active = None
        self.closing = expected
        if terminal:
            expected.transported.clear()
        expected.finalizer.seal(expected.outcome, complete=reason is None, error=reason)
        expected.outcome = None
        return expected

    async def barrier(self, *, propagate: bool = True) -> None:
        owner = self.closing
        if owner is None:
            return
        # A provider can complete during send_frame; both transport decisions
        # settle before screening can commit or another request can take ownership.
        try:
            await owner.sent.wait()
            await owner.transported.wait()
        except asyncio.CancelledError:
            owner.finalizer.stop()
            raise
        await owner.finalizer.complete(propagate=propagate)
        if self.closing is owner:
            self.closing = None

    def turn_over(self) -> None:
        turns = self.turns
        if self.counted and turns is not None:
            self.counted = False
            turns.end()

    def judged_parts(self) -> RequestParts | None:
        """What a frame's new parts are judged with, or None where none are looked up (no approvals kept, no origin)."""
        destination, http_profile, new_parts, own = self.destination, self.http_profile, self.new_parts, self.own
        requester = self.requester
        if new_parts is None or destination is None or http_profile is None:
            return None
        return RequestParts(new_parts, requester, destination, http_profile, own)

    async def parts_now(self) -> datetime | None:
        """The time a frame's approvals are judged by (``parts_fresh``), the approvals kept read first where they were
        not yet; None, said in the log by its type alone, where either cannot be read."""
        fresh, new_parts = self.fresh, self.new_parts
        assert new_parts is not None
        try:
            now, _ = await fresh()
            await new_parts.ready()
        except Exception as exc:
            log.warning("not sent a WebSocket turn: its approvals unread (%s)", type(exc).__name__)
            return None
        return now

    def still_in_force(self, now: datetime) -> bool:
        """Whether every approval a frame it sent used still counts at ``now``."""
        new_parts, own, requester, used = self.new_parts, self.own, self.requester, self.used
        if not used:
            return True
        assert new_parts is not None
        return new_parts.vetted(tuple(used), requester=requester, now=now, own=own)

    async def error_frame(self, kind: str, message: str) -> None:
        websocket = self.websocket
        await websocket.send_text(json.dumps({"type": "error", "error": {"type": kind, "message": message}}))

    async def _refused_here(self, kind: str, said: str) -> None:
        """A turn refused before it was sent: its place given back, what its frame held let go, its agent told
        ``said`` in an error frame of ``kind``."""
        self.turn_over()  # nothing will answer it
        _let_go(self.pending)  # nor restore anything for it
        await self.error_frame(kind, said)

    def _not_sent(self, audit: _FrameAudit, code: str, reason: str, status: int) -> Block:
        """The refusal of a frame read and not sent, in the history as a request refused over HTTP is
        (``record_refusal``)."""
        opened = self.opened
        block = refuse("ws-frame", opened.upstream.name, code, reason, status)
        record_refusal(self.recorder, opened.upstream, opened.warning_path, block, audit.size)
        return block

    def _rules_moved(self, audit: _FrameAudit) -> bool:
        """The connection ends at this frame, its rules moved since it was opened. Returns False: its leg ends."""
        self.revoked = True
        self._not_sent(audit, "settings-changed", _RULES_MOVED, 400)
        return False

    def _approval_gone(self, audit: _FrameAudit) -> bool:
        """The connection ends at this frame, an approval its frames used no longer in force. Returns False: its leg
        ends."""
        self.ended = True
        log.warning("ended a WebSocket %s: %s", self.opened.warning_path, _ENDED_LOG)
        self._not_sent(audit, "settings-changed", _APPROVAL_GONE, 400)
        return False

    async def unread_parts(self, audit: _FrameAudit) -> None:
        """A turn whose approvals could not be judged (``parts_now``): refused, nothing of it sent, as a request over
        HTTP is (503), its agent told so."""
        audit.decision = self._not_sent(audit, "envelope-state-unavailable", _PARTS_UNREAD, 503)
        audit.attempts = audit.answers = 0
        await self._refused_here("latet_error", stopped(_PARTS_UNREAD, self.tutorial))

    async def refused_turn(
        self, block: Block, said: str, prepared: Prepared | None, data: str | bytes, started: float
    ) -> None:
        """A turn its decision refused (``block``), or that waits again right before it was sent: logged by its words,
        on the dashboard as a request stopped over HTTP is, its agent told ``said``, nothing of it sent."""
        recorder, recording = self.recorder, self.recording
        opened = self.opened
        admission, kept, lowered, profile_id = opened.admission, opened.kept, opened.lowered, opened.profile_id
        upstream, warning_path = opened.upstream, opened.warning_path
        log.warning("blocked a WebSocket turn: %s", block.reason)
        if recording and recorder is not None:  # on the dashboard as a request stopped over HTTP is
            # Over at once, never in `turn`: the turn answering goes on, this frame never left.
            recorder.finish(
                Outcome(
                    lowered,
                    upstream.name,
                    warning_path,  # its route template, as a request over HTTP is recorded
                    "ws",
                    started,
                    prepared,
                    400,
                    request_headers=kept,
                    body_bytes=len(data),
                    payload=data,
                    block_code=block.code,
                    history_code=history_coverage(block),
                    profile=profile_id,
                    removed_headers=admission.removed,  # what its profile removed at the handshake
                )
            )
        await self._refused_here("latet_blocked", said)

    async def client_to_upstream(self) -> None:
        websocket = self.websocket
        audit = _FrameAudit()  # the frame in flight: none yet
        try:
            while True:
                if audit.prepared is not None:
                    audit.prepared.close_receipt()
                    audit.prepared = None
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    break
                audit = _FrameAudit()
                if not await self._one_frame(message, audit):
                    return
        except (WebSocketDisconnect, ConnectionClosed):
            pass
        finally:
            provisional = audit.provisional
            if provisional is not None and not provisional.sent.is_set():
                provisional.finalizer.stop()
                self.take(provisional, "not-sent")
                provisional.sent.set()
            if audit.prepared is not None:
                audit.prepared.close_receipt()

    async def _one_frame(self, message: Message, audit: _FrameAudit) -> bool:
        """A frame of its client's (``message``) read, decided, and sent or refused, its audit unit emitted and what
        it held settled whatever ends it (``audit``).
        Returns True where the leg goes on (the frame sent or refused), False where the connection ends at it (its
        rules moved, an approval it used no longer in force, the relay stopping)."""
        request_audit, turns, tutorial, used = self.request_audit, self.turns, self.tutorial, self.used
        opened = self.opened
        authority, handshake_route, mediator = opened.authority, opened.handshake_route, opened.mediator
        upstream = opened.upstream
        came = message.get("text")
        audit.size = len(came if came is not None else message.get("bytes") or b"")
        selection_token = request_scope.set(RequestScope())
        try:
            if not authority.valid():
                return self._rules_moved(audit)
            if used:  # the approvals its frames used, judged at its client's next frame
                now = await self.parts_now()
                if now is None:  # not sent on their word, its turn not counted
                    audit.decision = self._not_sent(audit, "envelope-state-unavailable", _PARTS_UNREAD, 503)
                    audit.attempts = audit.answers = 0
                    await self.error_frame("latet_error", stopped(_PARTS_UNREAD, tutorial))
                    return True
                if not self.still_in_force(now):  # one revoked or ended: it ends here, this frame not sent
                    return self._approval_gone(audit)
            # A turn asked: counted, or refused with nothing of it sent
            if turns is not None and not self.counted:
                if (refused := turns.begin()) is not None:  # its decision, a ``Block``, before it is read
                    busy = refuse("ws-frame", upstream.name, "busy", refused, 429)
                    audit.decision = busy
                    audit.attempts = audit.answers = 0
                    await self.error_frame("latet_busy", busy.reason)
                    return True
                self.counted = True
            read = await self._masked(message, audit)
            if read is None:
                return True
            came, data, started, judged = read
            decided = await self._decided(audit, came, data, started, judged)
            if isinstance(decided, bool):
                return decided
            decision, envelope, judged = decided
            authorized = await self._authorized(audit, data, started, decision, envelope, judged)
            if isinstance(authorized, bool):
                return authorized
            creates, frame = authorized
            return await self._sent(audit, data, started, decision, judged, creates, frame)
        finally:
            # The approvals it was sent under counted as used, or let go where it never left.
            sent_under = audit.attempts == 1 and type(audit.decision) is Pass
            settled(request_audit, audit.held, _FRAME_SENT if sent_under else None)
            if not audit.carried and audit.prepared is not None:
                # Refused or failed before it left (its authority gone, its decision a refusal, an error): a
                # decider's approval of its texts (Latet Enterprise), never taken, is recorded as withheld.
                mediator.not_given(audit.prepared)
            try:
                emit_decision(
                    request_audit,
                    audit.decision,
                    source=3,
                    method=9,
                    route=handshake_route,
                    attempts=audit.attempts,
                    answered=audit.answers,
                    reason=audit.reason,
                )
            finally:
                try:
                    if audit.prepared is not None:
                        audit.prepared.close_receipt()
                finally:
                    request_scope.reset(selection_token)

    async def _masked(
        self, message: Message, audit: _FrameAudit
    ) -> tuple[str | bytes, str | bytes, float, RequestParts | None] | None:
        """A frame as it came (``came``) and as it will leave (``data``), masked (none read of a binary one), then
        read by its reviewers, which it runs through ``_reviewed``; when it was read and what its new parts are judged
        with.
        Returns those four, or None where the frame was refused (its approvals unread): the leg goes on."""
        pending, websocket = self.pending, self.websocket
        opened = self.opened
        launch, lowered, mediator, session = opened.launch, opened.lowered, opened.mediator, opened.session
        upstream, wire = opened.upstream, opened.wire
        text = message.get("text")
        came: str | bytes = text if text is not None else message.get("bytes") or b""  # as it came
        data = came
        started = time.time()
        if text is None:  # a server reads none: refused there
            audit.prepared = mediator.unread_frame("a binary frame", session)
            judged = None
        else:
            # Given up while it masks: what it holds is released as the executor ends.
            try:
                data, prepared = await mediator.run_held(
                    mediator.mask_ws_frame, text, session, upstream, wire, websocket.url.query, launch, lowered
                )
            except Exception:  # whatever failed, nothing is prepared, so nothing is sent: the connection ends with it
                audit.decision = self._not_sent(audit, "conversation-unread", _UNREAD_CONVERSATION, 503)
                audit.attempts = audit.answers = 0
                raise
            audit.prepared = prepared
            if prepared is not None and prepared.lease is not None:
                pending.append(prepared.lease)
            reviewed = await self._reviewed(audit, data)
            if reviewed is None:
                return None
            data, judged = reviewed
        return came, data, started, judged

    async def _reviewed(self, audit: _FrameAudit, data: str | bytes) -> tuple[str | bytes, RequestParts | None] | None:
        """A frame masked, read by its reviewers: its new parts looked up in the approvals first, then its local
        reviewer, then you when the Live Reviewer is on, its parts judged again after them.
        Returns the frame as it will leave and its parts, or None where it was refused (its approvals unread): the
        leg goes on."""
        opened = self.opened
        lowered, mediator, path = opened.lowered, opened.mediator, opened.path
        prepared = audit.prepared
        judged: RequestParts | None = None  # what its new parts are judged with, while approvals admit them
        # What a turn carries that Latet does not know yet, looked up in the approvals before any reviewer is asked:
        # one every part of which is approved is reviewed as any other, one any part of which waits is shown to none.
        # Judged again after the reviews, at its decision, and right before it is sent.
        if (
            prepared is not None
            and not prepared.block_reason
            and prepared.protocol == "responses"
            and waiting(prepared.unknown_members, prepared.new_parts)
        ):
            judged = self.judged_parts()
        if judged is not None:
            assert prepared is not None
            epoch = prepared.body_epoch
            before = epoch.token if epoch is not None else None
            now = await self.parts_now()
            if now is None:
                await self.unread_parts(audit)
                return None
            # Whether reading them moved the content epoch (approvals another instance narrowed, read
            # now): its turn, masked before, proves it no more (``RequestParts.narrowed``).
            judged.narrowed = epoch is not None and epoch.token is not before
            await judged.first_reading(prepared, now, mediator)  # as over HTTP
        if prepared is not None and not prepared.block_reason:
            masked = prepared.masked_count
            if prepared.reviews:  # the local reviewer reads it first
                prepared = audit.prepared = await mediator.review_prepared(prepared)
            if not prepared.block_reason:  # then you, when the Live Reviewer is on
                prepared = audit.prepared = await mediator.live_prepared(prepared, agent_of(lowered, path)[0])
            # Written anew on any change they made, an image withheld or covered with no text masked as
            # well: as a body over HTTP, which leaves as ``prepared.body`` holds it.
            if not prepared.block_reason and (prepared.amended or prepared.masked_count != masked):
                assert prepared.frame_payload is not None
                data = prepared.frame_payload
        if judged is not None and prepared is not None:
            if prepared.block_reason:
                judged = None
            else:  # judged again after the reviews (the Live Reviewer waits until you answer)
                now = await self.parts_now()
                if now is None:
                    await self.unread_parts(audit)
                    return None
                judged.admission = judged.admit(prepared, now)
        return data, judged

    async def _decided(
        self, audit: _FrameAudit, came: str | bytes, data: str | bytes, started: float, judged: RequestParts | None
    ) -> tuple[SendDecision, Envelope, RequestParts | None] | bool:
        """A frame's decision, once, as it will leave, its card opened where its parts wait.
        Returns the decision, its envelope and the parts it rests on; or, the frame refused, True where the leg goes
        on and False where its rules moved (the connection ends)."""
        tutorial = self.tutorial
        opened = self.opened
        authority, handshake, profile_id = opened.authority, opened.handshake, opened.profile_id
        rewriter, upstream = opened.rewriter, opened.upstream
        prepared = audit.prepared
        # Its decision, once, as it will leave (written anew): a frame read or not, refused or a ``Pass``.
        if not authority.valid():
            return self._rules_moved(audit)
        envelope = frame_envelope(handshake, came)
        if prepared is not None:
            prepared.route_authority = authority
            prepared.profile = profile_id  # its handshake's, which its words are told by
            if prepared.control_target is not None:
                prepared.control_current = rewriter.target_check(prepared.control_target)
                if not prepared.control_current():
                    prepared.block_reason = "cancel target is not the current response of this connection"
        parts = judged.admission if judged is not None else NO_PARTS
        decision = audit.decision = decide(prepared, envelope, payload=data, parts=parts)
        if prepared is not None and not prepared.opaque_current():
            decision = audit.decision = refuse(
                envelope.transport,
                upstream.name,
                "evidence",
                "opaque evidence expired; send the request again",
                400,
            )
        decision, judged = await settle_parts("ws-frame", upstream.name, decision, prepared, judged, require_ids=False)
        audit.decision = decision
        if isinstance(decision, Block):
            audit.attempts = audit.answers = 0
            await self.refused_turn(decision, refusal_words(decision, tutorial), prepared, data, started)
            return True
        return decision, envelope, judged

    async def _authorized(
        self,
        audit: _FrameAudit,
        data: str | bytes,
        started: float,
        decision: SendDecision,
        envelope: Envelope,
        judged: RequestParts | None,
    ) -> tuple[bool, request_transport.AuthorizedFrame] | bool:
        """A frame decided, right before it is sent: the answer it supersedes settled, the approvals of its connection
        and its own judged again, its rules still in force, and the transport's authorization of it.
        Returns whether it opens a turn and the frame authorized; or, the frame refused, True where the leg goes on
        and False where the connection ends here."""
        request_audit, tutorial, used = self.request_audit, self.tutorial, self.used
        opened = self.opened
        authority, rewriter, up, upstream = opened.authority, opened.rewriter, opened.up, opened.upstream
        prepared, held = audit.prepared, audit.held
        # End the exact old owner before final authority/transport validation.
        creates = prepared is None or prepared.protocol != "ws-cancel"
        if creates:
            self.take(self.active, "superseded")
        await self.barrier()
        if self.stopping:
            return False
        if used or judged is not None:
            # Right before it is sent, by the time read now: an approval a frame of its connection used before that
            # no longer counts ends the connection, this frame unsent; one its own decision used makes what it
            # admitted wait again.
            now = await self.parts_now()
            if now is None:
                await self.unread_parts(audit)
                return True
            if not self.still_in_force(now):
                return self._approval_gone(audit)
            if judged is not None:
                assert prepared is not None
                if not judged.vetted(now):
                    decision, said = await approvals_ended("ws-frame", upstream.name, prepared, judged, now)
                    audit.decision = decision
                    audit.attempts = audit.answers = 0
                    await self.refused_turn(decision, said, prepared, data, started)
                    return True
                # Its send guard vets them by this reading's time from now on.
                judged.now = now
                if not kept_visible(request_audit, held, (), judged.ids):
                    # An approval in use is visible while it is used; unseen, it is not used.
                    log.warning("not sent a WebSocket turn: %s", _UNSEEN)
                    audit.decision = self._not_sent(audit, "envelope-state-unavailable", _UNSEEN, 503)
                    audit.attempts = audit.answers = 0
                    await self._refused_here("latet_error", stopped(_UNSEEN, tutorial))
                    return True
        if not authority.valid():
            return self._rules_moved(audit)
        # Recheck the original live predicate without changing its sealed identity.
        if prepared is not None and (
            (prepared.control_current is not None and not prepared.control_current()) or not prepared.opaque_current()
        ):
            frame = SendRefusal("evidence")
        else:
            frame = (
                request_transport.validate_frame(
                    decision,
                    prepared,
                    envelope,
                    policy_for(prepared),  # the rules its turn was decided under (``decide``)
                    up,
                    on_send=rewriter.begin if creates else None,
                )
                if not isinstance(decision, Block)
                else SendRefusal("block")
            )
        if isinstance(frame, SendRefusal):  # a decision the transport would not send (none does yet)
            audit.attempts = audit.answers = 0
            audit.reason = reason_code(frame.code)
            if not authority.valid():
                return self._rules_moved(audit)
            log.warning("not sent a WebSocket turn: %s", frame.code)
            unsent = f"Latet could not send this turn as it was decided ({frame.code})"
            self._not_sent(audit, _refusal_code(frame), unsent, 500)
            told = stopped(unsent, tutorial)
            await self._refused_here("latet_error", told)
            return True
        return creates, frame

    async def _sent(
        self,
        audit: _FrameAudit,
        data: str | bytes,
        started: float,
        decision: SendDecision,
        judged: RequestParts | None,
        creates: bool,
        frame: request_transport.AuthorizedFrame,
    ) -> bool:
        """A frame authorized, sent to its provider: the turn it opens owning its answer from here, the holds of its
        conversation handed on once it left.
        Returns True where the leg goes on, False where its rules moved as the transport would not send it."""
        answering, pending, recorder, recording = self.answering, self.pending, self.recorder, self.recording
        response_headers, tutorial, used = self.response_headers, self.tutorial, self.used
        opened = self.opened
        admission, authority, exchange, executor = opened.admission, opened.authority, opened.exchange, opened.executor
        kept, lowered, mediator, profile_id = opened.kept, opened.lowered, opened.mediator, opened.profile_id
        rewriter, up, upstream, warning_path = opened.rewriter, opened.up, opened.upstream, opened.warning_path
        prepared = audit.prepared
        provisional = audit.provisional = None
        if creates:
            seen = ResponseCapture("responses")
            seen.metadata(response_headers)
            owner = ResponseFinalizer(seen, executor, recorder if recording else None, exchange, 101, terminal=False)
            outcome = (
                Outcome(
                    lowered,
                    upstream.name,
                    warning_path,
                    "ws",
                    started,
                    prepared,
                    101,
                    time.time(),
                    request_headers=kept,
                    body_bytes=len(data),
                    payload=data,
                    # Its coverage and what it was let through by, from its own decision, as over HTTP: a
                    # WebSocket takes no request exception, but approved new parts.
                    history_code=history_coverage(decision),
                    passes=decision_passes(decision),
                    profile=profile_id,
                    removed_headers=admission.removed,  # what its profile removed at the handshake
                )
                if recording
                else None
            )
            provisional = audit.provisional = self.active = _ResponseTurn(owner, outcome)
            del seen, owner, outcome
            provisional.transported.set()
        if exchange:
            exchange.ws("up", data)
        self.answered = 0  # a turn asked: its answer counted from here
        # Keep both generations protected while send_frame awaits. Consolidation happens only after a
        # successful send, without a further await: a refused replacement cannot orphan the old answer.
        if pending:
            self.sent_generation += 1  # reserve before awaiting: the provider may complete during send
        if prepared is not None and prepared.protocol != "ws-cancel":
            rewriter.observe(prepared)
        if judged is not None:  # what it may carry to its provider from here: judged at each next frame
            used.update(dict.fromkeys(judged.ids))
        audit.carried = True
        try:
            unsent = await request_transport.send_frame(up, frame)
        except BaseException:
            if provisional is not None:
                provisional.finalizer.stop()
                self.take(provisional, "not-sent")
            raise
        finally:
            if provisional is not None:
                provisional.sent.set()
        if unsent is not None:  # none does yet
            audit.carried = False
            if provisional is not None:
                provisional.outcome = None  # its refusal is its record, never the turn it would have opened
                provisional.finalizer.stop()
                self.take(provisional, "not-sent")
            provisional = audit.provisional = None
            audit.attempts = audit.answers = 0
            audit.reason = reason_code(unsent.code)
            if not authority.valid():
                return self._rules_moved(audit)
            told = f"Latet could not send this turn as it was decided ({unsent.code})"
            self._not_sent(audit, _refusal_code(unsent), told, 500)
            log.warning("not sent a WebSocket turn: %s", unsent.code)
            if pending:
                self.sent_generation -= 1
            if self.completed_generation == self.sent_generation:
                _let_go(answering)  # rollback can reveal an old completion received during send
            _let_go(pending)
            self.turn_over()
            await self.barrier()
            await self.error_frame("latet_error", stopped(told, tutorial))
            return True
        provisional = audit.provisional = None
        audit.attempts = 1  # successful send_frame return only; no correlated answer/status
        if pending and self.completed_generation == self.sent_generation:
            _let_go(pending)  # this very answer completed while send_frame awaited
        if pending:
            heir = pending.pop().transfer()
            _let_go(answering)  # the new hold covers all session values, including old answers' values
            answering.append(heir)
            _let_go(pending)
        if prepared is not None:  # it reached the upstream: what it carried left
            mediator.left(prepared)
            await mediator.approval_given(prepared)  # a decider's approval of it, taken now it has left
        return True

    async def upstream_to_client(self, conn: ClientConnection) -> None:
        answering, pending, websocket = self.answering, self.pending, self.websocket
        opened = self.opened
        rewriter = opened.rewriter
        try:
            async for data in conn:
                self.answered += 1
                if self.answered > sse.MAX_EVENTS:  # stopped: an error frame, and both connections close
                    self.flooded = True
                    log.warning("stopped a WebSocket turn's answer: %s", TooManyEvents.__name__)
                    self.take(self.active, "response-budget")
                    told = marked(STOPPED_ANSWER.format(too_many(sse.MAX_EVENTS)))
                    with contextlib.suppress(Exception):
                        await self.error_frame("latet_blocked", told)
                    conn.transport.abort()  # dropped at once: no closing handshake waits behind what it still sends
                    return
                owner = self.active
                terminal_owner = None
                sealed = None  # a terminal frame's turn, as it was sealed: taken again if that frame is held
                blocks = 0  # how many blocks of its answer the guard had checked as it was sealed
                if owner is not None:
                    owner.finalizer.capture.frame(data)
                    if isinstance(data, str) and _ends_turn(data):
                        sealed = owner.outcome
                        blocks = _blocks_checked(sealed)
                        terminal_owner = self.take(owner, terminal=True)
                try:
                    if isinstance(data, str):
                        if self.counted and _ends_turn(data):
                            self.turn_over()
                        frames = await rewriter.restored(data)
                        for frame in frames:
                            await websocket.send_text(frame)
                        if terminal_owner is not None:  # its last event relayed: recorded whole whatever comes next
                            if _blocks_checked(sealed) > blocks:  # its last frame's own check found more: counted too
                                terminal_owner.finalizer.rechecked(sealed)
                            terminal_owner.finalizer.relayed()
                        if (
                            (answering or pending)
                            and self.completed_generation < self.sent_generation
                            and _ends_turn(data, _ANSWER_ENDS)
                        ):
                            self.completed_generation += 1
                            if self.completed_generation == self.sent_generation:
                                _let_go(answering)
                    else:
                        rewriter.on_binary()  # read no more than a text that does not parse
                        await websocket.send_bytes(data)
                except LeftoverHeld as stop:
                    # The rule "hold": a tool call of the turn's answer with a place where a fake may be left.
                    # Nothing of its frame went; the turn is recorded stopped, the agent is told why as its answer
                    # failing (``held_failed``: an error frame Codex waits on, the cause unsaid), and both connections
                    # close, as when the upstream floods: the rest of the turn is never passed on, and the agent's
                    # next turn opens a socket of its own.
                    self.held = True
                    log.warning("stopped a WebSocket turn's answer: %s", LeftoverHeld.__name__)
                    if owner is not None and owner.outcome is not None:
                        owner.outcome.block_code = HELD_CODE
                    self.take(owner, HELD_CODE)
                    if terminal_owner is not None:  # sealed as its last frame came: recorded stopped all the same
                        terminal_owner.finalizer.held(sealed, HELD_CODE)
                    failed = held_failed(str(stop), rewriter.response_id)
                    with contextlib.suppress(Exception):
                        await websocket.send_text(json.dumps(failed))
                    conn.transport.abort()
                    return
                except BaseException:
                    if owner is not None:
                        owner.finalizer.stop()
                        self.take(owner, "response-transport")
                    raise
                finally:
                    if terminal_owner is not None:
                        terminal_owner.transported.set()
                    owner = None
                if terminal_owner is not None:
                    terminal_owner = None
                    await self.barrier()
        except ConnectionClosed as closed:
            if closed.sent is not None and closed.sent.code == CloseCode.MESSAGE_TOO_BIG:  # refused here: said so
                self.too_big = True
                log.warning("stopped a WebSocket turn's answer: %s", ResponseTooLarge.__name__)
                told = marked(STOPPED_ANSWER.format(too_large(MAX_DECODED)))
                with contextlib.suppress(Exception):
                    await self.error_frame("latet_blocked", told)

    async def close(self, legs: set[asyncio.Task[None]]) -> None:
        """What ends the relay, whatever ends it (``relay``'s ``finally``, ``legs`` its two legs' tasks)."""
        answering, pending, websocket = self.answering, self.pending, self.websocket
        opened = self.opened
        exchange, rewriter, up, warning_path = opened.exchange, opened.rewriter, opened.up, opened.warning_path
        self.stopping = True
        self.take(self.active, "closed")  # a turn cut off mid-answer: its answer omitted, as it was
        if self.closing is not None:
            # Nothing to one relayed whole (``ResponseFinalizer.relayed``), recorded whole
            self.closing.finalizer.stop()
        rewriter.close()
        # Both legs end with the relay, whatever ends it: one of them, or its own task cancelled (on a server, its space
        # closing: ``spaces.Space.end_long``), so that neither reads its client nor its upstream any more. One that
        # failed (a turn or an answer the engine's thread, gone, could not read) closes the socket with 1011, and is
        # said by its type, and where it failed (``fault``); nothing of what it was given was sent. What needs no wait
        # is done first: a task cancelled again at each of its waits (a cancel scope's) still counts its turn over and
        # sends both close frames.
        for leg in legs:
            leg.cancel()  # each stops at its next wait: nothing more of it read or sent
        failed = [
            error
            for leg in legs
            if leg.done() and not leg.cancelled() and (error := leg.exception()) is not None
            if not isinstance(error, (WebSocketDisconnect, ConnectionClosed))
        ]
        if failed:
            kind = type(failed[0]).__name__
            log.warning("ended a WebSocket %s: %s", warning_path, kind, exc_info=fault(failed[0]))
        code = (
            CloseCode.MESSAGE_TOO_BIG
            if self.too_big
            else CloseCode.POLICY_VIOLATION
            if self.flooded or self.held or self.revoked or self.ended
            else CloseCode.INTERNAL_ERROR
            if failed
            else (up.close_code or 1000)
        )
        self.turn_over()
        _let_go(pending)  # what its turns hold, whatever ends it (each lease once)
        _let_go(answering)

        captured = exchange

        def captured_end() -> None:
            if captured:
                captured.response_end(error="response-error" if failed else None)

        def captured_end_later() -> None:  # once a turn settling alone has ended, nobody there to be told of a failure
            with contextlib.suppress(Exception):
                captured_end()

        async def finish_connection() -> None:
            await asyncio.gather(*legs, return_exceptions=True)
            # The turn last answered whole settles alone (bounded by its engine's ``ALONE_PER_ENGINE``), recorded
            # whole, so that the close waits for none of its screening; the raw capture ends after its publication. A
            # turn cut off, or one past the bound, is waited for as before.
            last = self.closing
            alone = last is not None and last.finalizer.leave(captured_end_later)
            if not alone:
                await self.barrier(propagate=False)
            with contextlib.suppress(Exception):
                await up.close()
            with contextlib.suppress(Exception):
                if failed:
                    await websocket.close(code=code, reason=_CANNOT_GO_ON)
                elif self.ended and code == CloseCode.POLICY_VIOLATION:  # an approval it used is no longer in force
                    await websocket.close(code=code, reason=_APPROVAL_ENDED)
                else:
                    await websocket.close(code=code if 1000 <= code < 5000 else 1000)
            if not alone:
                captured_end()

        def stop_closing() -> None:
            if self.closing is not None:
                self.closing.finalizer.stop()

        await drain_task(asyncio.create_task(finish_connection(), name="latet-ws-close"), stop_closing, propagate=False)
