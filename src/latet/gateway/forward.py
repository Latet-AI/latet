"""HTTP forwarding to the upstream provider, streaming the response back unbuffered (an answer restored once it is
whole is read first, no further than Latet reads it decoded)."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import http.cookiejar
import logging
import ssl
import time
import weakref
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from typing import Any, Literal

import httpx
import truststore
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse

from latet.engine.pipeline import RequestScope, request_scope
from latet.engine.vault import MaskingError
from latet.gateway import request_policy, request_profiles, request_transport
from latet.gateway.approved_parts import NO_PARTS, Destination, PartsAdmission, destination_origin
from latet.gateway.aws import AwsCredentialStore, AwsError, profile_tag
from latet.gateway.body_coverage import BodyProof
from latet.gateway.capture import Capture, Exchange
from latet.gateway.cards import LimitCause
from latet.gateway.cloud import Signing, shape_of
from latet.gateway.coverage import (
    EmptyBodyProof,
    Envelope,
    EnvelopeProof,
    EnvelopeRefused,
    Transport,
    envelope_of,
    envelope_status,
    inventory,
    preflight_scope,
)
from latet.gateway.headers import RESPONSE_DROP, forwardable, unread_redacted
from latet.gateway.launch_authority import ABSENT, REQUEST_LAUNCH, RequestLaunch
from latet.gateway.lease import ExchangeLease
from latet.gateway.mediate import REWRITE, VERIFY, Mediator, protocol_for
from latet.gateway.new_parts import NewPart, waiting
from latet.gateway.outcome import (
    PARTS_WAITING,
    Attempted,
    Block,
    Execution,
    Forward,
    NotAttempted,
    Pass,
    PolicyEvidence,
    SendDecision,
    finalize,
    policy_for,
    refuse,
    response_plan,
)
from latet.gateway.parts_service import PARTS_MOST, NewParts
from latet.gateway.prepared import Prepared
from latet.gateway.profile_ids import YOUR_AGENT, agent_label
from latet.gateway.recorder import Outcome, Recorder, ResponseCapture, agent_of
from latet.gateway.request_audit import (
    RequestAudit,
    SafeDecisionRecord,
    emit_decision,
    method_code,
    reason_code,
    route_code,
)
from latet.gateway.request_policy import LocalAuthority
from latet.gateway.request_transport import SendRefusal
from latet.gateway.response_finalizer import ResponseFinalizer, close_response
from latet.gateway.response_transforms import STOPPED_ANSWER, ResponseTransform
from latet.gateway.routes import Resolved, RouteTable, Upstream, readable_path, wire_path
from latet.gateway.sigv4 import AwsCredentials
from latet.gateway.written import Written
from latet.logline import fault
from latet.protocols.codec import DecodedTooLarge, too_large_words
from latet.protocols.rewrite import LeftoverHeld
from latet.protocols.sse import ResponseError
from latet.server.egress import EgressRefused

log = logging.getLogger(__name__)

# An answer stopped: recorded with the status its client got. ``MarkStopped``: the marks of the values it gives back
# could not be written (``Mediator.marked_off_loop``), so nothing of it that holds one went out.
_REFUSED = ("ResponseError", "ResponseTooLarge", "MarkStopped")
# An answer the rule "hold" stopped at a tool call (``leftovers: hold``, plan 2's Task 12a): its exchange is recorded
# stopped, under this code (``outcome.BLOCK_CODES``), and a whole answer is refused with 400 and these words, which an
# agent shows and never retries (a 5xx would be tried again, the model writing the same call).
_HELD = LeftoverHeld.__name__
HELD_CODE = "leftover-held"
HELD_STATUS = 400
# What an upstream answers to send the request elsewhere: these, and any other 3xx that names a Location. Never
# followed, and never passed on as it came: a client that followed it would send its request, unmasked, straight to
# the address it names, past Latet. The client is answered REDIRECTED instead, a 502 naming no address.
REDIRECTS = frozenset({301, 302, 303, 307, 308})
REDIRECTED = "the provider answered with a redirect ({status}), which Latet does not follow"


def redirected(status: int, headers: Mapping[str, str]) -> bool:
    """Whether an upstream's answer sends the request elsewhere: one of ``REDIRECTS``, or any 3xx naming a Location.
    ``headers``: the answer's, read without regard to case (httpx's, websockets')."""
    return status in REDIRECTS or (300 <= status < 400 and "location" in headers)


def history_coverage(decision: SendDecision) -> int:
    """Freeze only the actual HTTP factory result at its capture seam; never revisit its proof or content."""
    if type(decision) is Forward and (type(decision.proof) is BodyProof or type(decision.proof) is EmptyBodyProof):
        return 21
    if type(decision) is Pass and type(decision.evidence) is PolicyEvidence and type(decision.body_proof) is BodyProof:
        return 25
    if (
        type(decision) is Pass
        and type(decision.evidence) is PolicyEvidence
        and decision.body_proof is None
        and type(decision.envelope_proof) is EnvelopeProof
        and decision.envelope.transport == "http"
        and decision.envelope.body == b""
        and decision.payload == b""
    ):
        # A call with no body (a model list) let through by a rule or an exception of its envelope's: every part of it
        # accounted for, as the same call with nothing to name is (a Forward, 21), so the history shows what it passed
        # by (D4 (b)'s "checked only", an exception), never an unknown coverage (the review of Task 3, M-1).
        return 25
    return 28 if type(decision) is Block else 0


def record_refusal(
    recorder: Recorder | None,
    upstream: Upstream,
    template: str,
    block: Block,
    size: int,
    *,
    status: int | None = None,
    protocol: str | None = None,
) -> None:
    """A request (or a WebSocket's handshake or frame) that Latet read and then refused (``block``), in the history:
    its refusal's code and words, its route's ``template`` and its ``size``. Nothing of it was sent, and nothing it
    carried is kept: no header, and no text of it, masked or not. ``status``: what it is shown as, where the refusal's
    own is a WebSocket's close code."""
    if recorder is None:
        return
    transport = "http" if block.transport == "http" else "ws"
    outcome = Outcome({}, upstream.name, template, transport, time.time(), status=status or block.status)
    outcome.prepared = Prepared(VERIFY, protocol, b"", block_reason=block.reason)
    outcome.body_bytes = size
    outcome.history_code = history_coverage(block)
    outcome.block_code = block.code
    recorder.finish(outcome)


def decision_passes(decision: SendDecision) -> tuple[str, ...]:
    """What a decision rests on besides a complete proof, by fixed categories (``request_policy.PASSES``): each built-in
    rule a ``Pass`` names, ``exception`` when its evidence names a request exception (an envelope's or a body's: a
    request sent under one is always a ``Pass`` that names it), and ``approved`` or ``approved-company`` when it names
    an approved new part of the requester's own or of the company's. Empty for a ``Forward`` and for a ``Block``; never
    a rule's argument, an exception's id or an approval's."""
    if type(decision) is not Pass:
        return ()
    categories = request_policy.PASS_CATEGORIES
    out = {categories[rule] for rule in decision.evidence.rules if rule in categories}
    if decision.evidence.exceptions:
        out.add("exception")
    if decision.evidence.approvals:
        out.add(categories[request_policy.APPROVED_RULE])
    if decision.evidence.company_approvals:
        out.add(categories[request_policy.COMPANY_APPROVED_RULE])
    return tuple(sorted(out))


@dataclass(slots=True)
class _Whole:
    """An answer restored once it is whole, and what it is recorded with as it is read."""

    response: httpx.Response
    seen: ResponseCapture
    finalizer: ResponseFinalizer
    headers: list[tuple[str, str]]


# A refusal a stored exception may lift (``request_profiles._excepted``): one an exception added on another instance
# or worker may name, so the settings in force are read again first when PostgreSQL holds newer ones (RC-REC-3).
_MAY_BE_EXCEPTED = frozenset({"envelope-header-unknown", "envelope-query-unknown"})


async def local_fresh() -> tuple[datetime, bool]:
    """A decision's clock on a computer: its own, the settings in force never read again for it."""
    return datetime.now(UTC), False


def count_removed(mediator: Any, removed: int) -> None:
    """The payload-free saturating count of declared removable headers, a request's over HTTP or a handshake's."""
    if removed:
        mediator.envelope_removed_headers = min((1 << 63) - 1, mediator.envelope_removed_headers + removed)


def _used(admission: Any, prepared: Prepared, upstream: Upstream) -> tuple[tuple[tuple[Any, ...], Any], ...]:
    """What a request lets through by a stored exception, each component with the exceptions that may let it through
    and the refusal it would have had without them (``request_policy.granted`` judges which applies): its envelope's
    (``Admission.exceptions``), and its body's, each named by the rules its body was read by (``body_selectors``; its
    project's already chosen as Latet trusts it, so the refusal stands for a binding that changed meanwhile)."""
    named = request_policy.body_exception_ids(prepared.body_rules)
    rows = {row.id: row for row in upstream.envelope_exceptions}
    body = (((rows[one],), EnvelopeRefused("envelope-binding")) for one in named if one in rows)
    return (*admission.exceptions, *body)


def _newly_open(admission: Any, prepared: Prepared) -> EnvelopeRefused | None:
    """A header the open list lets through at a later reading of the request's envelope (``_judged``) that it was not
    prepared with: one an exception let through at its admission, the exception revoked meanwhile. Its value was not
    read as the open list reads it (a destination credential's never is), so it is refused as it was refused before the
    exception, by that refusal. None: each was there at its preparation, which let it through."""
    kept = set(prepared.envelope_open)
    return next((error for name, error in admission.open if name not in kept), None)


def own_destination(upstream: Upstream, personal: Callable[[], set[str]] | None) -> bool:
    """Whether ``upstream`` is, on a Latet server, a destination of the identity's own: its route says so
    (``Upstream.own``), or its name is among the names of those destinations (``personal``, read only where its route
    does not say so; none on a computer)."""
    return upstream.own or upstream.name in (personal() if personal is not None else ())


@dataclass(slots=True)
class RequestParts:
    """What a request (over HTTP, or a ``response.create`` frame: ``ws.relay``) carries that Latet does not know yet,
    as the approvals of its parts are judged (``NewParts``): the service, the requester, the destination (its name and
    the origin it is sent to; a frame's, the HTTP origin of the URL its connection was opened to) and the profile they
    are looked up by (a frame's, its handshake's HTTP profile), and whether that destination is the requester's own (no
    company approval applies there).
    ``reviewed``: the parts approved before its reviewers were asked (None until then), the only ones that may leave
    admitted, so that what a reviewer was not shown never leaves (their keys hold what the client sent: never in its
    repr); ``admission``: what its decision was made with; ``now``: the time it was last judged by, which its
    send guard vets by (``current``); ``narrowed``: the content epoch moved as its approvals were first read for it
    (on a server, another instance's revoke read then: ``Spaces.exceptions_fresh``), after its body was verified, which
    so proves it no more (``Forwarder._parts_read``)."""

    service: NewParts
    requester: str
    destination: Destination
    profile: str
    own: bool
    reviewed: frozenset[tuple[str, str, str, str, str]] | None = field(default=None, repr=False)
    admission: PartsAdmission = NO_PARTS
    now: datetime | None = None
    narrowed: bool = False

    def admit(self, prepared: Prepared, now: datetime) -> PartsAdmission:
        """Its parts that wait under its way (``new_parts.waiting``) looked up at ``now``: where it was judged before
        its reviewers were asked, a part not approved then still waits, approved since or not, and only the parts it
        lets through keep the approval that admitted them (``PartsAdmission.admitted``)."""
        waits = waiting(prepared.unknown_members, prepared.new_parts)
        found = self.service.admission(
            waits, requester=self.requester, destination=self.destination, profile=self.profile, now=now, own=self.own
        )
        self.now = now
        if self.reviewed is None:
            return found
        reviewed = self.reviewed
        missing = {part.key() for part in found.missing}
        held = tuple(part for part in waits if part.key() in missing or part.key() not in reviewed)
        through = tuple((part, approval) for part, approval in found.admitted if part.key() in reviewed)
        return PartsAdmission(found.approvals, found.company, held, through)

    async def first_reading(self, prepared: Prepared, now: datetime, mediator: Mediator) -> None:
        """Its parts that wait under its way looked up at ``now``, before its reviewers are asked: those approved then
        are the only ones that may leave admitted (``reviewed``, ``Prepared.parts_admitted``), and where each is
        approved its local reviewer reads it as its preparation makes it (``Mediator.approved_reviews``)."""
        first = self.admit(prepared, now)
        missing = {part.key() for part in first.missing}
        waits = waiting(prepared.unknown_members, prepared.new_parts)
        self.reviewed = prepared.parts_admitted = frozenset(p.key() for p in waits if p.key() not in missing)
        if not prepared.waiting():  # each approved: what its local reviewer reads, as its preparation makes it
            await mediator.run(mediator.approved_reviews, prepared)

    async def passed(self) -> None:
        """Its parts an approval of the requester's own let through, given to the company's record of who met each
        company field before it is sent (``NewParts.passed``, by what its decision was made with: ``admission``)."""
        await self.service.passed(
            self.admission, requester=self.requester, destination=self.destination, profile=self.profile, own=self.own
        )

    @property
    def ids(self) -> tuple[str, ...]:
        """The approvals its decision used: its own, then the company's."""
        return (*self.admission.approvals, *self.admission.company)

    def vetted(self, now: datetime) -> bool:
        """Whether the approvals its decision used still count at ``now``."""
        return self.service.vetted(self.ids, requester=self.requester, now=now, own=self.own)

    def current(self) -> bool:
        """Whether they still count as the approvals are held now, by the time it was last judged by: what its send
        guard reads, with no clock (``outcome.sendable``)."""
        return self.now is not None and self.vetted(self.now)


async def carded(
    transport: Transport, destination: str, prepared: Prepared, parts: RequestParts, missing: tuple[NewPart, ...]
) -> Block:
    """The refusal of a request or a frame (``transport``) to ``destination`` whose ``missing`` parts wait, its card
    opened or joined (``NewParts.blocked``), said as the card's state is: waiting (for you, or your security team), one
    of them refused by a record that lasts, or no card opened. Its IDs' and cache keys' examples go to the card's cut
    alone and are dropped here. Should the card not be opened (its store failing), it waits all the same, said in the
    log by the error's type."""
    examples = {key: value for key, value in prepared.part_examples.items() if key in {p.key() for p in missing}}
    prepared.part_examples = {}
    label = agent_label(parts.profile)
    whom = parts.service.waits_for(parts.requester)
    by = {
        "security": whom == "security",
        "administration": whom == "administration",
        "controllers": whom == "controllers",
    }
    try:
        found, held = await parts.service.blocked(
            missing,
            requester=parts.requester,
            destination=parts.destination,
            profile=parts.profile,
            label=label,
            examples=examples,
            own=parts.own,
        )
    except Exception as exc:
        log.warning("a card for what a request carries could not be opened: %s", type(exc).__name__)
        found, held = "waiting", None
    finally:
        examples.clear()
    if found == "refused":
        code, reason = PART_REFUSED, refused_part_words(label, **by)
    elif found == "limit":
        cause: LimitCause = "hour" if held == "hour" else "request" if held == "request" else "full"
        code, reason = PARTS_LIMIT, parts_limit_words(label, len(missing), cause=cause, **by)
    else:
        code, reason = PARTS_WAITING, waiting_words(label, len(missing), **by)
    return refuse(transport, destination, code, reason, envelope_status(code))


async def approvals_ended(
    transport: Transport, destination: str, prepared: Prepared, parts: RequestParts, now: datetime
) -> tuple[Block, str]:
    """The refusal of a request or a frame whose decision used approvals that no longer count at ``now`` (revoked,
    refused for oneself, suspended or ended after it was decided), and the words its agent is told: what they admitted
    waits again, its card opened or joined (``carded``); or, another approval admitting it now, it is refused all the
    same, since it was decided under the one that ended and is sent under nothing. Latet's words alone, no command."""
    missing = parts.admit(prepared, now).missing
    if missing:
        block = await carded(transport, destination, prepared, parts, missing)
        return block, block.reason
    return refuse(transport, destination, "evidence", _APPROVAL_MOVED, 400), _APPROVAL_MOVED_WORDS


async def settle_parts(
    transport: Transport,
    destination: str,
    decision: SendDecision,
    prepared: Prepared | None,
    parts: RequestParts | None,
    *,
    require_ids: bool,
) -> tuple[SendDecision, RequestParts | None]:
    """A request's or a frame's (``transport``) decision as its new parts (``parts``) settle it, and the parts it rests
    on. A refusal because they wait becomes their card's, opened or joined (``carded``), as does a refusal for a proof
    no longer complete where they still wait as judged after approvals another instance narrowed. What a card's
    example is cut from goes with the decision. The parts are kept only for a ``Pass`` that rests on their approvals,
    given to the company's record first; with ``require_ids`` (over HTTP) only where its decision used any approval
    (``RequestParts.ids``), as such a ``Pass`` always has. A frame's ``prepared`` may be None (nothing read of it)."""
    if isinstance(decision, Block) and decision.code == PARTS_WAITING and parts is not None:
        # Its card opened or joined, said as the card is: waiting (for you, or your security team), one of its parts
        # refused by a record that lasts, or none opened.
        assert prepared is not None
        held = parts.admission.missing or waiting(prepared.unknown_members, prepared.new_parts)
        decision = await carded(transport, destination, prepared, parts, held)
    elif (
        isinstance(decision, Block)
        and decision.code == "proof-incomplete"
        and parts is not None
        and parts.narrowed
        and parts.admission.missing
    ):
        # It was verified (a body) or masked (a frame) before approvals another instance narrowed were read here
        # (their reading moved the content epoch), and its parts wait as they are judged now: refused as waiting, its
        # card opened or joined, as one prepared after that reading would be. Nothing of it is sent either way.
        assert prepared is not None
        decision = await carded(transport, destination, prepared, parts, parts.admission.missing)
    if prepared is not None:
        prepared.part_examples = {}  # what a card's example is cut from goes with its decision
    if (
        isinstance(decision, Pass)
        and parts is not None
        and prepared is not None
        and (parts.ids or not require_ids)
        and (decision.evidence.approvals or decision.evidence.company_approvals)
    ):
        # Vetted again as it leaves (``outcome.sendable``), by the approvals as they are held then.
        prepared.parts_current = parts.current
        # What an approval of the requester's own let through, in the company's record before it leaves (Latet
        # Enterprise), with no bound on the wait: its approvals are judged again after it (over HTTP after each wait,
        # ``Forwarder._judged_again``, then its send guard; a frame's right before it is sent), so that a revoke
        # meanwhile still stops it.
        await parts.passed()
        return decision, parts
    return decision, None  # it rests on none of them: nothing to vet


def _newly_new(admission: Any, prepared: Prepared) -> EnvelopeRefused | None:
    """A part its envelope carries at a later reading of it (``_judged``) that it was not prepared with: a model a
    request_resources row admitted at its admission, the row removed meanwhile. It was neither read with every detector
    nor decided as a part, so it is refused (fails closed) as a new model in the path is under ``refuse``. None: each
    was there at its preparation, read and decided with it."""
    kept = {part.key() for part in prepared.envelope_parts}
    if any(part.key() not in kept for part in admission.new_parts):
        return EnvelopeRefused("envelope-new-model")
    return None


def _settings_moved(prepared: Prepared) -> bool:
    """Whether a request's route authority went stale after it was prepared: its route or its rules moved (its settings
    applied again), which is why ``finalize`` refused it, not a part left unaccounted for."""
    authority = prepared.route_authority
    return authority is not None and not authority.valid()


def _approval_not_given(turn: _Turn) -> bool:
    """Whether the texts a decider of the company approved in this request (Latet Enterprise: ``live_prepared``) did
    not leave: refused, or failed, after their approval with no attempt of it begun, whatever refused it (its settings
    changed, its exceptions judged again, their status not kept visible, an error). The batch is then recorded withheld
    (``Mediator.not_given``). Their approval was never taken: it is once an attempt's send answers
    (``Mediator.approval_given``). An attempt begun may have reached its provider, as the decider read it: neither."""
    prepared = turn.prepared
    return prepared is not None and prepared.decider_approval is not None and not isinstance(turn.execution, Attempted)


def _unrouted(prepared: Prepared, upstream: Upstream) -> bool:
    """A rule of its body names an exception its route no longer holds: it is never sent under it."""
    rows = {row.id for row in upstream.envelope_exceptions}
    return any(one not in rows for one in request_policy.body_exception_ids(prepared.body_rules))


def _visible(
    audit: RequestAudit | None, turn: _Turn, sent_under: tuple[Any, ...], approvals: tuple[str, ...] = ()
) -> bool:
    """Each exception a request is sent under, and each approved new part its decision used (``approvals``, under the
    scope ``new-part``: design §5), made visible first (M1, ``kept_visible``), its reservations kept on ``turn`` until
    the request ends. False when one cannot be: the request is not sent."""
    return kept_visible(audit, turn.reservations, sent_under, approvals)


def kept_visible(
    audit: RequestAudit | None, held: list[Any], sent_under: tuple[Any, ...], approvals: tuple[str, ...] = ()
) -> bool:
    """M1, over HTTP and in a WebSocket's frame alike: each exception in ``sent_under`` and each approval in
    ``approvals`` (under the scope ``new-part``) made visible first, its status reserved under the reference its
    identity's audit keeps for it (``RequestAudit.reference_for``), the reservation added to ``held`` until the request
    or the frame ends (``settled``). False, with what ``held`` holds abandoned, when one cannot be (no reference made or
    no status reserved, the audit full): it is not sent. Without an audit owner (a test's gateway) there is nothing to
    reserve."""
    if (not sent_under and not approvals) or audit is None:
        return True
    scopes = request_policy.EXCEPTION_SCOPES
    used = [
        *((row.id, scopes[row.reason]) for row in {one.id: one for one in sent_under}.values()),
        *((one, scopes["new-part"]) for one in dict.fromkeys(approvals)),
    ]
    for row_id, scope in used:
        # The two calls stay back to back, with no await or hand-off to a thread between them: a reference with no
        # status row yet is let go when a reservation of it fails, so another request of the same exception taking
        # its turn in between could reserve under a reference its audit no longer keeps, splitting its status in two
        # (item 10 of the minors after 0.11; the review of Task 4, M-3).
        reference = audit.reference_for(row_id, scope)
        reservation = None if reference is None else audit.reserve_exception(reference)
        if reservation is None:
            for kept in held:
                audit.abandon(kept)
            held.clear()
            return False
        held.append(reservation)
    return True


def _settle(audit: RequestAudit | None, turn: _Turn, attempts: int | None, answers: int | None) -> None:
    """The exceptions' reservations of a request that ended: counted with what happened at its send, or let go."""
    sent = type(turn.decision) is Pass and attempts is not None and attempts > 0
    status = turn.reply_status if answers else None
    record = SafeDecisionRecord(source=1, outcome=2, coverage=1, attempts=attempts, answered=answers, status=status)
    settled(audit, turn.reservations, record if sent else None)


def settled(audit: RequestAudit | None, held: list[Any], record: SafeDecisionRecord | None) -> None:
    """The reservations ``held`` of a request or a frame that ended (``kept_visible``), taken from it: each counted
    under ``record`` where it was sent under them, else (None) let go."""
    taken = list(held)
    held.clear()
    if audit is None:
        return
    for reservation in taken:
        if not (record is not None and audit.finalize(reservation, record)):
            audit.abandon(reservation)


class _KeepsNone(http.cookiejar.DefaultCookiePolicy):
    """No cookie an answer sets is kept: a request carries the cookies its agent sent, and only those."""

    def set_ok(self, cookie: http.cookiejar.Cookie, request: Any) -> bool:
        return False


def cookieless() -> http.cookiejar.CookieJar:
    """The cookie jar of the clients Latet sends with (G2 review C-1). httpx keeps each answer's ``Set-Cookie`` in its
    client's jar and adds it to later requests; Cloudflare sets one on api.openai.com's and chatgpt.com's answers. Kept,
    it would leave with requests their agents never sent it with, and ``request_transport.build``, which refuses a
    request while the client holds a cookie, would refuse every later request until Latet restarts."""
    return http.cookiejar.CookieJar(policy=_KeepsNone())


def client_options(*, trust_env: bool = True) -> dict[str, Any]:
    """What every client Latet sends with is made with (``make_client``), and the tests' recording clients too, so that
    a test of what a client keeps tests Latet's own (G2 re-review N-1): it follows no redirect, keeps no cookie
    (``cookieless``), with its timeouts, and ``trust_env`` as given."""
    return {
        "timeout": httpx.Timeout(connect=20.0, read=600.0, write=120.0, pool=60.0),
        "follow_redirects": False,
        "trust_env": trust_env,
        "cookies": cookieless(),
    }


def make_client(*, trust_env: bool = True) -> httpx.AsyncClient:
    """One pooled client for every upstream, trusting the OS certificate store. It follows no redirect (httpx's default,
    kept on purpose): Latet never goes on to the address an answer names, inside a server's network say, and the agent
    is answered a clear error in place of the redirect, which it would follow with its request unmasked
    (``Forwarder._redirected``). ``trust_env`` False: no proxy and no credential of the environment's (a destination of
    an identity's own, which a server reaches at the addresses it checked, the next tried only when the connection to
    the one before failed: ``request_transport.reaching``). It keeps no cookie (``cookieless``)."""
    context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    if not trust_env:
        return httpx.AsyncClient(transport=request_transport.reaching(context), **client_options(trust_env=False))
    return httpx.AsyncClient(verify=context, **client_options(trust_env=trust_env))


def _raw_headers(request: Request) -> list[tuple[str, str]]:
    return [(k.decode("latin-1"), v.decode("latin-1")) for k, v in request.headers.raw]


ErrorShape = Literal["anthropic", "bedrock", "openai", "google"]
# The names Google's errors give each status (google.rpc.Code), which its SDKs show.
_GOOGLE_STATUS = {
    400: "INVALID_ARGUMENT",
    404: "NOT_FOUND",
    413: "INVALID_ARGUMENT",
    500: "INTERNAL",
    502: "UNAVAILABLE",
}


def marked(message: str) -> str:
    """``message`` marked as coming from Latet, once: a message that names Latet first is marked already."""
    return message if message.startswith("Latet") else f"Latet: {message}"


def upstream_error(message: str, status: int = 502, *, shape: ErrorShape) -> Response:
    """An error in the shape the client's SDK parses, marked as coming from Latet (`marked`). Never a 401 or
    403: Claude Code takes those for a failed login."""
    text = marked(message)
    if shape == "openai":
        body: dict[str, object] = {"error": {"message": text, "type": "latet_error", "code": "latet_blocked"}}
    elif shape == "google":
        body = {"error": {"code": status, "message": text, "status": _GOOGLE_STATUS.get(status, "UNKNOWN")}}
    else:
        body = {"type": "error", "error": {"type": "invalid_request_error", "message": text}}
        if shape == "bedrock":
            body["message"] = text  # where Bedrock's own errors say it, and what Claude Code shows first
    return JSONResponse(body, status_code=status, headers={"x-should-retry": "false"})


@dataclass(slots=True)
class _Turn:
    """What ``Forwarder.handle`` learns of a request as it is forwarded: what its masking prepared, whether the relay of
    a restored stream lets the conversation's hold go itself, its decision (``outcome``): a refusal (``Block``, also
    of a request refused before its content was read), a ``Forward`` or a ``Pass`` under a built-in rule; and what
    happened at its send (``execution``: not attempted, and why, or attempted, how many times, with the provider's last
    status). The transport sends only from ``decision``, for the arena ``prepared`` is. ``renewer``:
    the task that renews its hold while its answer is awaited (``renewing``), owned by its lease once it holds."""

    prepared: Prepared | None = None
    streams: bool = False
    decision: SendDecision | None = None
    execution: Execution | None = None
    renewer: asyncio.Task[None] | None = None
    route: int = 0
    replies: int = 0
    reply_status: int | None = None
    refusal: int | None = None
    # The status reservations of the request exceptions it is sent under (M1): each made visible before it is sent,
    # settled as it ends (``Forwarder.handle``).
    reservations: list[Any] = field(default_factory=list)

    def refused(self, block: Block) -> Block:
        """``block`` its decision: nothing of it is sent."""
        self.decision, self.execution = block, NotAttempted(block.code)
        return block


@dataclass(slots=True, repr=False)
class _Http:
    """An HTTP request as ``Forwarder._handle`` reads it up to its preparation: its envelope admitted, its route
    resolved and its record begun (``outcome``), with the rules it is read under (``authority``, taken again as they
    move while it is prepared) and the mediator that prepares it. Printed, it shows its type alone: it holds the
    request's unmasked body and headers."""

    request: Request
    turn: _Turn
    wire: str
    read: str
    upstream: Upstream
    authority: request_policy.LocalAuthority
    launch: RequestLaunch
    body: bytes
    envelope: Envelope
    admission: request_profiles.Admission
    query: str
    resolved: Resolved
    signing: Signing | None
    url: str
    path: str
    lowered: dict[str, str]
    outcome: Outcome | None
    mediator: Mediator


@dataclass(slots=True, repr=False)
class _Send:
    """How a request decided is sent (``Forwarder._attempts``): where (``url``, and ``host_header`` and ``extensions``
    for a destination of the identity's own, through ``client``), signed by ``signer`` when Latet signs, with the
    client's ``headers`` and its prepared ``body``, recorded by ``exchange``; and what it is sent under (``used``,
    ``sent_under``, ``parts``), judged again before a second attempt. ``received``: its size as it came. Printed, it
    shows its type alone: its headers carry the client's own key where Latet does not sign."""

    url: str
    host_header: str | None
    extensions: dict[str, Any] | None
    client: httpx.AsyncClient
    signer: tuple[AwsCredentials, str] | None
    headers: list[tuple[str, str]]
    exchange: Exchange | None
    received: int
    body: bytes
    used: tuple[tuple[tuple[Any, ...], Any], ...]
    sent_under: tuple[Any, ...]
    parts: RequestParts | None


def _replied(turn: _Turn, attempt: int, response: httpx.Response) -> None:
    """Attempt ``attempt`` of ``turn`` answered: counted, with the provider's status (one outside HTTP's range kept
    as none)."""
    turn.replies += 1
    turn.reply_status = response.status_code if 100 <= response.status_code <= 599 else None
    turn.execution = Attempted(attempt, response.status_code)


def _envelope_proof(http: _Http, sent_under: tuple[Any, ...], envelope_count: int) -> EnvelopeProof:
    """What a request's envelope was admitted as (``http.admission``), for its decision to check it against, with the
    exceptions of its envelope it is sent under (the first ``envelope_count`` of ``sent_under``)."""
    envelope, admission, resolved = http.envelope, http.admission, http.resolved
    return EnvelopeProof(
        envelope,
        len(admission.inventory.entries),
        admission.profile.id,
        admission.treatments,
        admission.headers,
        resolved.url,
        admission.checked,
        admission.removed,
        admission.inventory.limits.header_occurrences,
        admission.inventory.limits.header_bytes,
        tuple(dict.fromkeys(row.id for row in sent_under[:envelope_count])),
        admission.rules,  # "checked only" when the open list let a header or a beta value through
    )


# How often a conversation's hold is renewed while its answer is awaited (``renewing``), well within the vault's
# ``HOLD_SECONDS`` (600); and for how long at most, should an answer never end (a relay that never starts).
RENEW_SECONDS = 60.0
# How many times a request is prepared again because the rules moved while it was prepared
# (``Forwarder._prepare_settled``): settings that keep moving past that still refuse it.
_REDERIVE = 2
RENEW_CAP = 3600.0


async def renewing(engine: Any, turn: _Turn) -> None:
    """While ``turn``'s answer is awaited, what its conversation's vault holds for it renewed every ``RENEW_SECONDS``
    (``Engine.renew``, on the event loop: a lock and a time): a model silent for longer than the hold before its first
    token (a long reasoning phase) keeps the values its answer restores (the re-review's R-I2); an API key's too. Ends
    once the answer is let go (its lease released: ``Forwarder._answered``, or the stream that owns it), for a turn that
    held nothing, once the engine is gone or its space closed (it holds the engine weakly, as the lease does: a stream
    whose relay never ends keeps no closed space alive, r6), or past ``RENEW_CAP``. Each renewal goes through the turn's
    lease (``ExchangeLease.renew``): a lease released, or handed on and released since, renews nothing."""
    held = weakref.ref(engine)
    del engine
    began = time.monotonic()
    while time.monotonic() - began < RENEW_CAP:
        await asyncio.sleep(RENEW_SECONDS)
        prepared = turn.prepared
        if prepared is None:
            continue  # still being masked
        lease = prepared.lease
        if lease is None or held() is None or not lease.renew():
            return


def error_shape(upstream: Upstream, prepared: Prepared | None, *, method: str = "", path: str = "") -> ErrorShape:
    """The shape this request's client reads: Anthropic's for the Messages API, whatever the route, with
    Bedrock's own field for a Bedrock call; Google's for the Gemini API and for Google's calls on Vertex (a request
    Latet read as another's than Claude's: Claude Code reads Anthropic's)."""
    shape = prepared.shape if prepared is not None else shape_of(method, path)
    if upstream.name == "bedrock" or shape in ("bedrock", "bedrock-count"):
        return "bedrock"
    # A refused envelope has no arena yet. Route syntax chooses its error format only, never send authority.
    protocol = prepared.protocol if prepared is not None else protocol_for(method, path) if method else None
    if upstream.name == "gemini" or protocol == "gemini":
        return "google"
    if upstream.name == "vertex" and prepared is not None and protocol != "anthropic":
        return "google"
    return "anthropic" if protocol == "anthropic" or upstream.name in ("anthropic", "vertex") else "openai"


# Requests refused before their content is read: what their client is told (each a ``Block``, nothing of it sent).
_NO_ROUTE = "no upstream for this path"
_UNREAD = "Latet does not read this kind of request, so it does not send it"
_NO_SUCH_ROUTE = "there is no such route"
# A request that could not be prepared: a store did not answer while its conversation was read, or the engine's thread
# is gone as its space closes.
_UNREAD_CONVERSATION = "this conversation could not be read now: send it again"
# A destination of the identity's own the server may not reach: its ``Block`` names no address (its agent is told the
# address's words, which are never logged nor kept).
_NOT_REACHED = "the server may not reach this destination for you"
# A request whose settings changed after it was prepared, which is not taken again (its route changed, or it was
# reviewed under the rules before): refused, its agent told so.
_SETTINGS_MOVED = "the settings changed while this request was prepared: send it again"
# A request whose route the settings removed between two attempts of it (AWS's expired token): its first one left.
_ROUTE_GONE = "the route of this request was removed while it was sent"
# A request decided under an approval of its new parts that ended meanwhile, another one admitting them now: refused,
# its agent told to send it again (what was decided, and made visible, is what it leaves under, or nothing).
_APPROVAL_MOVED = "an approval this request was decided under changed while it was sent: send it again"
_APPROVAL_MOVED_WORDS = (
    "Latet stopped this request: an approval it was decided under changed while it was sent, and nothing was sent. "
    "Send it again."
)
# How the error of a stopped request ends: where to see it. In the tutorial's sandbox, its own page: `latet
# dashboard` would open the user's own dashboard, where the sandbox's requests are not.
_SEE = ". Nothing was sent; run `latet dashboard` to see where it was"
_SEE_IN_TUTORIAL = ". Nothing was sent; see where it was in Latet's pane"


def stopped(reason: str, tutorial: bool = False) -> str:
    """What an agent is told of a request Latet stopped, over HTTP or a WebSocket: Latet named once, why, that
    nothing was sent, and where to see it (in the tutorial's sandbox, its own pane)."""
    # A reason that ends its own sentence keeps its one period: "...its history. Nothing was sent".
    return marked(reason.removesuffix(".") + (_SEE_IN_TUTORIAL if tutorial else _SEE))


def waiting_words(
    label: str, count: int, *, security: bool, administration: bool = False, controllers: bool = False
) -> str:
    """What an agent is told of a request blocked until someone approves what it carries that Latet does not know yet
    (notes/unknown-values-design.md §7), written to the person, not the agent: the agent Latet knows it from (``label``,
    ``profile_ids.agent_label``), how many things wait, that nothing was sent, and where they are reviewed: in Latet's
    dashboard, by the security team (``security``: central approvals), by the server's administration
    (``administration``: an API key's, on a server), or by the people who control the API key (``controllers``: an
    Enterprise key's, without central approvals). Latet's words and a count alone: no name, no value, and no command an
    agent could run, nor the suffix ``stopped`` adds, which names one."""
    things, them = ("1 thing", "it") if count == 1 else (f"{count} things", "them")
    said = f"Latet stopped this request: {_said(label)} sent {things} this version of Latet does not know yet"
    said += ", and nothing was sent."
    if security:
        return f"{said} Your security team reviews {them}; you can retry once they approve."
    if administration:
        return f"{said} The server's administration reviews {them}; you can retry once it approves."
    if controllers:
        return f"{said} The people who control this API key review {them}; you can retry once they approve."
    return f"{said} You can review {them} in Latet's dashboard, under Approvals."


PART_REFUSED = "body-new-part-refused"
PARTS_LIMIT = "body-new-parts-limit"
# The refusals of a request whose new parts wait, are refused by a record or could open no card: told in Latet's own
# words, which say what was sent and where to look themselves.
_PARTS_CODES = frozenset({PARTS_WAITING, PART_REFUSED, PARTS_LIMIT})


def _said(label: str) -> str:
    return label.lower() if label == YOUR_AGENT else label  # mid-sentence; a named agent keeps its capital (R22b)


def refused_part_words(label: str, *, security: bool, administration: bool = False, controllers: bool = False) -> str:
    """What an agent is told of a request one of whose new parts was refused, the refusal lasting (its record, 30
    days): Latet's words alone, no name, no value, no command."""
    said = f"Latet stopped this request: {_said(label)} sent something that was refused in Latet, and nothing was sent."
    if security:
        return f"{said} Your security team refused it; it stays refused for 30 days."
    if administration:
        return f"{said} The server's administration refused it; it stays refused for 30 days."
    if controllers:
        return f"{said} The people who control this API key refused it; it stays refused for 30 days."
    return f"{said} It stays refused for 30 days; you can ask again in Latet's dashboard, under Approvals."


def parts_limit_words(
    label: str,
    count: int,
    *,
    cause: LimitCause,
    security: bool,
    administration: bool = False,
    controllers: bool = False,
) -> str:
    """What an agent is told of a request whose new parts could open no card, with what helps by what stopped it
    (``cause``, ``cards.LimitCause``): one request carrying more than a card takes, split into smaller ones
    (``request``); past the new cards one requester opens in an hour, a retry an hour later, since deciding what waits
    lifts nothing (``request`` and ``hour`` alike for whoever decides); a scope full of other requesters' cards, a
    retry once some are decided, by whoever decides them (``full``). Latet's words and a count alone."""
    things = "1 thing" if count == 1 else f"{count} things"
    said = f"Latet stopped this request: {_said(label)} sent {things} this version of Latet does not know yet"
    said += ", and nothing was sent."
    if cause == "request":
        said += f" One request can hold at most {PARTS_MOST} new things for review"
        return f"{said}; split the work into smaller requests, then retry."
    if cause == "hour":
        return f"{said} Too many new things have been held for review in the last hour; you can retry in an hour."
    said += " Too many new things are waiting"
    if security:
        return f"{said} for your security team; you can retry once they decide some."
    if administration:
        return f"{said} for the server's administration; you can retry once it decides some."
    if controllers:
        return f"{said} for the people who control this API key; you can retry once they decide some."
    return f"{said}: decide some in Latet's dashboard, under Approvals, then retry."


def refusal_words(block: Block, tutorial: bool = False) -> str:
    """What an agent is told of a refusal, over HTTP or a WebSocket: the words of a request whose new parts wait, are
    refused or could open no card as they are (``waiting_words``, ``refused_part_words``, ``parts_limit_words``: they
    say what was sent and where to look themselves), any other as ``stopped`` says it."""
    return block.reason if block.code in _PARTS_CODES else stopped(block.reason, tutorial)


_FURTHER = "No further attempt was sent; prior delivery or processing may have occurred"


def _after_an_attempt(text: str) -> str:
    """What ``stopped`` says, for a request refused after an attempt of it reached its provider (AWS's second attempt,
    its first answered ExpiredToken): no further attempt was sent, and the first may have arrived; never that nothing
    was sent."""
    return text.replace("Nothing was sent", _FURTHER)


_PARTS_NOTHING = ", and nothing was sent."
_PARTS_FURTHER = ", and no further attempt was sent; prior delivery or processing may have occurred."


def _parts_after_an_attempt(words: str) -> str:
    """The words of a request whose parts wait again (``waiting_words``, ``refused_part_words``, ``parts_limit_words``),
    for one an attempt of which reached its provider already (AWS's second attempt, its first answered ExpiredToken): no
    further attempt was sent, and the first may have arrived; never that nothing was sent, nor a command."""
    if _PARTS_NOTHING in words:
        return words.replace(_PARTS_NOTHING, _PARTS_FURTHER, 1)
    return f"{words.removesuffix('.')}{_PARTS_FURTHER}"


def _run_cleanup(*steps: Callable[[], object] | None) -> BaseException | None:
    """Attempt every owned step. Ordinary cleanup failures are observations."""
    interrupted: BaseException | None = None
    for step in steps:
        if step is None:
            continue
        try:
            step()
        except Exception as exc:
            log.warning("HTTP cleanup failed: %s", type(exc).__name__)
        except BaseException as exc:
            if interrupted is None:
                interrupted = exc
    return interrupted


async def _finish_response(
    answer: httpx.Response,
    finalizer: ResponseFinalizer,
    error: str | None,
    *steps: Callable[[], object] | None,
) -> None:
    interrupted = _run_cleanup(*steps)
    if interrupted is not None:
        finalizer.stop()
    await close_response(answer, finalizer, error or ("response-cleanup" if interrupted is not None else None))
    if interrupted is not None and error is None:
        raise interrupted


class _OwnedStream(StreamingResponse):
    """A streamed answer that owns, from the moment it is made, its exchange's lease (a restored stream's, handed on by
    ``Forwarder._answer``) and the provider's answer: its relay releases the one and closes the other as it ends; one
    whose body was never iterated (its client gone before the answer's start, so that its relay's ``finally`` never
    runs) releases its lease, ends its renewer and closes the answer in its own ``finally``, before its ASGI call
    returns, never through a garbage-collection finalizer; one cut short mid-way has its relay closed there too, so
    that the relay's own ``finally`` runs at once, as the finalizer would have run it later.
    Nothing is recorded or sent differently."""

    def __init__(
        self,
        content: AsyncIterator[bytes],
        started: list[bool],
        lease: ExchangeLease | None,
        answer: httpx.Response,
        transform: ResponseTransform | None,
        status_code: int,
        finalizer: ResponseFinalizer,
        outcome: Outcome | None,
    ) -> None:
        super().__init__(content, status_code=status_code)
        self._finalizer, self._outcome = finalizer, outcome
        self._started, self._lease, self._answer, self._transform = started, lease, answer, transform
        self._abandoned = False

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        failed = False
        try:
            await super().__call__(scope, receive, send)
        except BaseException:
            failed = True
            raise
        finally:
            try:
                if self._started[0]:
                    self._outcome = None
                    body = self.body_iterator
                    if isinstance(body, AsyncGenerator):
                        await body.aclose()
                else:
                    await self.abandon()
            except BaseException:
                if not failed:
                    raise

    async def abandon(self) -> None:
        """Let go of an answer whose body was never iterated, at once: its lease released, its renewer ended, the
        provider's answer closed, the record sealed unfinished. The ASGI call's own end does it for a client gone
        before the answer's start; ``Forwarder.handle``, for a response its call never returned (it failed after the
        response was made, an interruption in its last steps), which no server will ever call."""
        if self._started[0] or self._abandoned:
            return
        self._abandoned = True  # once: a second call has nothing left to let go
        self._finalizer.seal(self._outcome, complete=False)
        self._outcome = None
        await _finish_response(
            self._answer,
            self._finalizer,
            "response-unstarted",
            self._transform.close if self._transform is not None else None,
            self._lease.release if self._lease is not None else None,
            self._lease.cancel_renewer if self._lease is not None else None,
        )


@dataclass(slots=True, repr=False)
class _StreamRelay:
    """A streamed answer relayed to its client as it comes (``chunks``): each chunk read by what the model writes
    (``written``) before it goes on, restored (``transform``) or passed on as it came, held within the conversation's
    echo budget while its opaque items are read (``capture``); as it ends, its record sealed, the provider's answer
    closed and its lease (a restored stream's, handed on) released. ``started``: whether its client began to read
    it, which the response that owns it reads (``_OwnedStream``). Printed, it shows its type alone: its preparation
    holds what was masked."""

    response: httpx.Response
    seen: ResponseCapture
    finalizer: ResponseFinalizer
    outcome: Outcome | None
    transform: ResponseTransform | None
    written: Callable[[bytes | None], Awaitable[None]] | None
    capture: Written | None
    lease: ExchangeLease | None
    prepared: Prepared
    mediator: Mediator
    method: str
    path: str
    started: list[bool] = field(default_factory=lambda: [False])

    async def chunks(self) -> AsyncIterator[bytes]:
        response, seen, finalizer, outcome = self.response, self.seen, self.finalizer, self.outcome
        transform, written, capture, lease = self.transform, self.written, self.capture, self.lease
        prepared, mediator, method, path = self.prepared, self.mediator, self.method, self.path
        self.started[0] = True
        error: str | None = None
        completed = False
        pending: list[bytes] = []
        pending_charge = 0
        echo_owner = mediator.echoes if capture is not None and capture.opaque else None
        try:
            # Whole raw JSON stays behind its EOF commit, including trailing chunks. Every owned chunk
            # is charged under the opaque owner cap; SSE commits in written() before its terminal chunk.
            async for chunk in response.aiter_raw(chunk_size=64 * 1024 if echo_owner else None):
                seen.feed(chunk)

                if written is not None:
                    await written(chunk)  # before it is passed on
                if transform is None:
                    if chunk:
                        prepared.passed_unread()
                    if (
                        echo_owner is not None
                        and capture is not None
                        and capture.opaque is not None
                        and capture.holds_answer
                    ):
                        charge = len(chunk) + 128  # bytes object plus rounded pending-list capacity
                        if echo_owner.reserve(charge):
                            pending.append(chunk)
                            pending_charge += charge
                            continue
                        capture.opaque.close()
                        for previous in pending:
                            yield previous
                        pending = []
                        previous = b""
                        echo_owner.release(pending_charge)
                        pending_charge = 0
                        echo_owner = None
                    yield chunk
                    continue
                async for out in transform.restored(chunk):
                    if out:
                        yield out
                    await asyncio.sleep(0)
                if transform.stopped is not None:
                    break
            if written is not None:
                await written(None)
            if pending:
                for previous in pending:
                    yield previous
                pending = []
                previous = chunk = b""
                if echo_owner is not None:
                    echo_owner.release(pending_charge)
                pending_charge = 0
            if transform is not None:
                tail = await transform.restored_end()
                if tail:
                    yield tail
                if transform.stopped is not None:  # the answer, cut at what Latet reads: said, and not recorded whole
                    error = transform.stopped
                    log.warning("stopped the answer to %s %s: %s", method, path, error)
                    if error == _HELD and outcome is not None:  # a tool call held: the exchange was stopped
                        outcome.block_code = HELD_CODE
            completed = error is None
        except BaseException as exc:  # includes the client going away (cancellation)
            error = type(exc).__name__
            raise
        finally:
            finalizer.seal(outcome, complete=completed, error=error)
            if completed:
                # Every byte of it handed to its client: recorded whole whatever the client does next, its request
                # cancelled as it goes at once included.
                finalizer.relayed()
            pending = []
            previous = chunk = b""  # no yielded or queued pending reference survives its reservation
            await _finish_response(
                response,
                finalizer,
                error,
                partial(echo_owner.release, pending_charge) if echo_owner is not None and pending_charge else None,
                capture.opaque.close if capture is not None and capture.opaque is not None else None,
                transform.close if transform is not None else None,
                lease.release if lease is not None else None,
                lease.cancel_renewer if lease is not None else None,
            )


class Forwarder:
    def __init__(
        self,
        routes: RouteTable,
        capture: Capture,
        client: httpx.AsyncClient,
        mediator: Mediator | None = None,
        recorder: Recorder | None = None,
        aws: AwsCredentialStore | None = None,
        token: str | None = None,
        tutorial: bool = False,
        pin: Callable[[str], Awaitable[tuple[str, str, dict[str, Any]]]] | None = None,
        personal: Callable[[], set[str]] | None = None,
        direct: httpx.AsyncClient | None = None,
        request_audit: RequestAudit | None = None,
        exception_fresh: Callable[[], Awaitable[tuple[datetime, bool]]] | None = None,
        new_parts: NewParts | None = None,
        requester: str = "",
    ) -> None:
        self.request_audit = request_audit  # borrowed SAME runtime owner; never Recorder authority
        # The approved new parts and their cards (design §5): what a request whose new parts wait is judged by, and
        # opens or joins a card of; None: none kept (each such request waits, no card opened). ``requester``: whose
        # requests these are, the identity on a server, ``""`` (you) on a computer.
        self.new_parts = new_parts
        self.requester = requester
        # RC-REC-3: the decision's clock (D3: PostgreSQL's on a server) and whether the settings in force were read
        # again because PostgreSQL's counts were ahead of them; a computer's own, never behind.
        self.exception_fresh = exception_fresh or local_fresh
        self.routes = routes
        self.capture = capture
        self.client = client
        self.tutorial = tutorial  # the tutorial's sandbox: a stopped request's error points to its own pane
        self.mediator = mediator
        self.recorder = recorder if recorder is not None and recorder.enabled else None
        self.aws = aws  # credentials for the Bedrock requests Latet signs
        self.token = token  # the key of a signing route is made from it
        # On a Latet server: where a destination of the identity's own goes (the address checked when the server
        # connects), the names of those destinations, and the client they are reached with (no proxy, no redirect).
        self.pin = pin
        self.personal: Callable[[], set[str]] = personal or set
        self.direct = direct

    async def _judged(
        self,
        turn: _Turn,
        upstream: Upstream,
        prepared: Prepared,
        envelope: Any,
        used: tuple[tuple[tuple[Any, ...], Any], ...],
        envelope_count: int,
        method: str,
        wire: str,
        body: bytes | None = None,
        *,
        attempted: bool = False,
    ) -> tuple[tuple[Any, ...], int, datetime] | Response:
        """What a request is sent under, judged by a reading made now (I-1, R-1): the exceptions each of its components
        takes (``request_policy.granted``) by the clock of this reading, so that one that ended meanwhile is refused
        naming it, settings PostgreSQL holds newer than those it was admitted under read first (RC-REC-3: an exception
        revoked on another instance meanwhile, its announcement lost or not), and its route and envelope then taken
        again under them: a revoked exception refuses it as it was refused before the exception, and any other change
        of the rules refuses it at its send (its route authority is stale). A project's applies where Latet trusts
        that project alone: the folders its preparation compared, in its worker (``Prepared.excepted``), never here
        on the event loop (I-6). Its exceptions, how many are its envelope's and the time of this reading (what the
        approvals of its new parts are judged by), or the refusal answered, in the history with ``body``'s size when
        ``body`` is given (``_refusal_record``). ``attempted``: an attempt of it reached its provider already, which a
        refusal's words say (``_after_an_attempt``)."""
        try:
            now, refreshed = await self.exception_fresh()
        except Exception as exc:
            return self._state_unread(turn, upstream, prepared, exc, method, wire, body, attempted=attempted)
        if refreshed:
            matched = self.routes.match(wire)
            if matched is None or matched.name != upstream.name:
                gone = refuse("http", None, "no-route", _NO_ROUTE, 404)
                turn.refused(gone)
                self._refusal_record(upstream, gone, method, wire, body)
                if attempted:  # its first attempt reached its provider: said, in its provider's shape (item 7)
                    text = _after_an_attempt(stopped(_ROUTE_GONE, self.tutorial))
                    return upstream_error(text, 404, shape=error_shape(upstream, prepared))
                return JSONResponse({"error": _NO_ROUTE}, status_code=404)
            try:
                again = request_profiles.admit(
                    inventory(envelope), matched, unknown_members=prepared.unknown_members
                )  # under its own way, as it was prepared
            except EnvelopeRefused as error:
                return self._envelope_refused(
                    turn, matched, prepared, error, method, wire, body=body, attempted=attempted
                )
            if (opened := _newly_open(again, prepared)) is not None:
                return self._envelope_refused(
                    turn, matched, prepared, opened, method, wire, body=body, attempted=attempted
                )
            if (new := _newly_new(again, prepared)) is not None:
                return self._envelope_refused(
                    turn, matched, prepared, new, method, wire, body=body, attempted=attempted
                )
            if _unrouted(prepared, matched):
                binding = EnvelopeRefused("envelope-binding")
                return self._envelope_refused(
                    turn, matched, prepared, binding, method, wire, body=body, attempted=attempted
                )
            used, envelope_count = _used(again, prepared, matched), len(again.exceptions)
        sent_under, refusal = request_policy.granted(used, now, trusted=prepared.excepted)
        if refusal is not None:
            return self._envelope_refused(
                turn, upstream, prepared, refusal, method, wire, body=body, attempted=attempted
            )
        return sent_under, envelope_count, now

    async def _judged_again(
        self,
        turn: _Turn,
        upstream: Upstream,
        prepared: Prepared,
        envelope: Any,
        used: tuple[tuple[tuple[Any, ...], Any], ...],
        sent_under: tuple[Any, ...],
        method: str,
        wire: str,
        body: bytes,
        *,
        sent: bool = False,
        parts: RequestParts | None = None,
    ) -> Response | None:
        """R-1: a request decided under exceptions or approved new parts (``parts``) judged once more (``_judged``)
        after a wait before it leaves. None when the same exceptions still let it through and the approvals its
        decision used still count at the time of this reading (``RequestParts.vetted``); the refusal answered otherwise
        (one ended or revoked, or another one would now apply: what was decided, and made visible, is what it is sent
        under or nothing), in the history with ``body``'s size. ``sent``: before a second attempt, its first having left
        under them: its decision and what happened at its send stay as they were, so that the use is counted as it went
        (M1), no further attempt is made, the record its first attempt makes is its record, and its agent is told that
        the first may have arrived (G2 review I-2)."""
        approvals = parts.ids if parts is not None else ()
        if not sent_under and not approvals:
            return None
        decision, execution = turn.decision, turn.execution
        kept = None if sent else body
        judged = await self._judged(turn, upstream, prepared, envelope, used, 0, method, wire, kept, attempted=sent)
        if not isinstance(judged, Response) and [row.id for row in judged[0]] != [row.id for row in sent_under]:
            binding = EnvelopeRefused("envelope-binding")
            judged = self._envelope_refused(turn, upstream, prepared, binding, method, wire, body=kept, attempted=sent)
        if not isinstance(judged, Response) and parts is not None and approvals:
            if parts.vetted(judged[2]):
                # Its send guard vets them by this reading's time from now on (Ruling R29): a renewal made meanwhile on
                # another instance, granted after its decision's reading, never stops it there.
                parts.now = judged[2]
            else:
                # An approval its decision used was revoked, refused for oneself, suspended or ended meanwhile: what it
                # admitted waits again (a card opened or joined), and nothing (more) of it is sent.
                judged = await self._parts_ended(turn, upstream, prepared, parts, judged[2], method, wire, kept, sent)
        if not isinstance(judged, Response):
            return None
        if sent:
            turn.decision, turn.execution = decision, execution
        return judged

    def _envelope_refused(
        self,
        turn: _Turn,
        upstream: Upstream,
        prepared: Prepared | None,
        error: EnvelopeRefused,
        method: str | None = None,
        wire: str | None = None,
        *,
        body: bytes | None = None,
        attempted: bool = False,
    ) -> Response:
        """A request refused for its envelope, nothing (more) sent: D4's name is the agent's alone; the shared decision,
        the log and the history keep its category. ``body``: the request's, whose size its history record keeps
        (``_refusal_record``); None writes no record (a second attempt, whose first one's record stands).
        ``attempted``: an attempt of it reached its provider already, which its words say (``_after_an_attempt``)."""
        block = refuse("http", upstream.name, error.code, f"request envelope refused ({error.code})", error.status)
        turn.refused(block)
        log.warning("blocked HTTP envelope: %s", error.code)
        if method is not None and wire is not None:
            self._refusal_record(upstream, block, method, wire, body)
        shape = (
            error_shape(upstream, prepared, method=method, path=readable_path(wire))
            if method is not None and wire is not None
            else error_shape(upstream, prepared)
        )
        text = stopped(error.agent_message(), self.tutorial)
        return upstream_error(_after_an_attempt(text) if attempted else text, error.status, shape=shape)

    def _refusal_record(self, upstream: Upstream, block: Block, method: str, wire: str, body: bytes | None) -> None:
        """A request ``block`` refused once it was read, in the history (``record_refusal``; D4, R-79, P2-8a), under
        the route template its profile names, never the request's own path or query. ``body``: as it came, or as it
        would have left, its size alone kept; None writes no record (a second attempt, whose first one's stands)."""
        if self.recorder is None or body is None:
            return
        template = request_profiles.refused_template(upstream, method, wire)
        protocol = protocol_for(method, readable_path(wire))
        record_refusal(self.recorder, upstream, template, block, len(body), protocol=protocol)

    # --- what it carries that Latet does not know yet -----------------------------------------------------------------

    def _parts_of(self, prepared: Prepared, upstream: Upstream, url: str, profile: str) -> RequestParts | None:
        """What the approvals of a request's new parts are judged with (``RequestParts``), for a request whose parts
        wait under its way and that nothing else stops: by its destination's name and the origin of the URL it is sent
        to (a Bedrock or Vertex call's own, whose route names no address), a destination of the identity's own apart.
        None without the approvals kept (each part waits), or with no origin to name (refused as waiting, no card)."""
        if self.new_parts is None or prepared.block_reason:
            return None
        if not waiting(prepared.unknown_members, prepared.new_parts):
            return None
        try:
            where = Destination(upstream.name, destination_origin(url))
        except ValueError:
            return None
        own = own_destination(upstream, self.personal)
        return RequestParts(self.new_parts, self.requester, where, profile, own)

    async def _parts_read(
        self,
        turn: _Turn,
        upstream: Upstream,
        prepared: Prepared,
        parts: RequestParts,
        method: str,
        wire: str,
        body: bytes,
    ) -> datetime | Response:
        """The time the approvals are judged by (``exception_fresh``: a server's database clock, its stores' counters
        read with it, and the approvals and cards read again where another instance wrote them since), the approvals
        kept read first where they were not yet; the refusal answered (503, nothing sent) where either cannot be read.
        Whether that reading moved the content epoch (approvals it narrowed: ``RequestParts.narrowed``) is noted."""
        epoch = prepared.body_epoch
        before = epoch.token if epoch is not None else None
        try:
            now, _ = await self.exception_fresh()
            await parts.service.ready()
        except Exception as exc:
            return self._state_unread(turn, upstream, prepared, exc, method, wire, body)
        parts.narrowed = epoch is not None and epoch.token is not before
        return now

    async def _parts_ended(
        self,
        turn: _Turn,
        upstream: Upstream,
        prepared: Prepared,
        parts: RequestParts,
        now: datetime,
        method: str,
        wire: str,
        body: bytes | None,
        attempted: bool,
    ) -> Response:
        """A request whose decision used approvals that no longer count at ``now`` (revoked, refused for oneself,
        suspended or ended after it was decided): what they admitted waits again, its card opened or joined, and nothing
        (more) of it is sent; in the history with ``body``'s size when it is given. ``attempted``: its first attempt
        reached its provider (AWS's second one is never made), which its words say instead. Its words are those of a
        request whose parts wait, are refused or could open no card (``approvals_ended``), naming no command (design
        §7, Security 8), whether or not an attempt of it left."""
        block, text = await approvals_ended("http", upstream.name, prepared, parts, now)
        turn.refused(block)
        log.warning("blocked HTTP request: %s", block.code)
        self._refusal_record(upstream, block, method, wire, body)
        shape = error_shape(upstream, prepared, method=method, path=readable_path(wire))
        return upstream_error(_parts_after_an_attempt(text) if attempted else text, block.status, shape=shape)

    def _state_unread(
        self,
        turn: _Turn,
        upstream: Upstream,
        prepared: Prepared | None,
        exc: Exception,
        method: str,
        wire: str,
        body: bytes | None,
        *,
        attempted: bool = False,
    ) -> Response:
        """The state a stored exception is judged by could not be read (RC-REC-3): refused, never sent on its word, in
        the history with ``body``'s size when it is given. ``attempted``: an attempt of it reached its provider already,
        which its words say (``_after_an_attempt``)."""
        log.warning("not sent %s: settings unread (%s)", upstream.name, type(exc).__name__)
        reason = "request exception state unavailable"
        block = refuse("http", upstream.name, "envelope-state-unavailable", reason, 503)
        turn.refused(block)
        self._refusal_record(upstream, block, method, wire, body)
        text = stopped(reason, self.tutorial)
        return upstream_error(
            _after_an_attempt(text) if attempted else text, 503, shape=error_shape(upstream, prepared)
        )

    def _may_sign(self, signing: Signing) -> bool:
        """A session's route, or a profile's whose key this Latet made (another program cannot)."""
        if self.aws is None:
            return False
        if signing.profile is None:
            return True
        return bool(self.token) and hmac.compare_digest(
            signing.key or "", profile_tag(self.token or "", signing.profile)
        )

    async def _credentials(self, signing: Signing) -> AwsCredentials:
        assert self.aws is not None
        if signing.profile is not None:
            return await self.aws.profile(signing.profile)
        return self.aws.session(signing.session or "")

    async def _route(
        self, upstream: Upstream, url: str, request: Request, path: str
    ) -> tuple[str, str | None, dict[str, Any] | None] | Response:
        """Where a request to ``upstream`` goes: a destination of the identity's own (on a server) to the address
        checked now, with the Host header and TLS name to keep (``pin``); any other to ``url`` as it is, with neither.
        Or the answer that stops the request, when the address is one the server may not reach for the identity."""
        if self.pin is None or not own_destination(upstream, self.personal):
            return url, None, None
        try:
            return await self.pin(url)
        except EgressRefused as error:  # its words name the identity's own destination: said to its agent, never logged
            log.warning("not sent %s %s: egress refused", request.method, path)
            return upstream_error(str(error) + ". Nothing was sent", 400, shape=error_shape(upstream, None))

    async def _prepared(
        self,
        upstream: Upstream,
        request: Request,
        read: str,
        lowered: dict[str, str],
        body: bytes,
        path: str,
        outcome: Outcome | None,
        turn: _Turn,
        checked: tuple[str, ...] = (),
        envelope_occurrences: int = 0,
        query: str = "",
        launch: RequestLaunch = ABSENT,
        body_grants: Any = None,
        envelope_open: tuple[tuple[str, EnvelopeRefused], ...] = (),
        envelope_family: str | None = None,
        envelope_parts: tuple[NewPart, ...] = (),
    ) -> Prepared | Response:
        """The request masked (``Mediator.prepare``); or the answer that stops it, when the vault is at its limit or no
        fake is free and ``prepare`` lets it through, when its body would decode past a server's ``max_request_mb``, or
        when its preparation failed, a store not answering while its conversation is read (503, as a WebSocket's):
        never sent unmasked, nor decoded further, and refused (``turn.decision``). A request stopped so is recorded as
        one Latet stopped, with its reason (``_refused``). ``envelope_open``: what D4 (b)'s open list let through at its
        envelope (its profile's ``envelope_family``), which its preparation refuses unless Latet only checks it.
        ``envelope_parts``: what its envelope carries that Latet does not know yet (its admission's ``new_parts``)."""
        assert self.mediator is not None
        try:
            # Given up while it masks: what the masking holds is released as the executor ends (RC-REC-11 (b)).
            return await self.mediator.run_held(
                self.mediator.prepare_http,
                upstream,
                request.method,
                read,
                lowered,
                body,
                checked,
                envelope_occurrences,
                query,
                launch=launch,  # always a launch decision: never the preparation seam (G2 review M-3)
                **({"body_grants": body_grants} if body_grants is not None else {}),
                envelope_open=envelope_open,
                envelope_family=envelope_family,
                envelope_parts=envelope_parts,
            )
        except DecodedTooLarge as error:  # a few KiB that would inflate past the limit: stopped (its words, the limit)
            log.warning("stopped %s %s: %s", request.method, path, type(error).__name__)
            reason, status = too_large_words(error), envelope_status("too-large")
            turn.refused(refuse("http", upstream.name, "too-large", reason, status))
            if outcome is not None:
                outcome.history_code = 28
            self._refused(outcome, upstream, request.method, read, body, reason, status, "too-large")
            return upstream_error(stopped(reason, self.tutorial), status, shape=error_shape(upstream, None))
        except MaskingError as error:  # VaultFull, or no fake free: stopped, and said so (its words name no value)
            log.warning("stopped %s %s: %s", request.method, path, type(error).__name__)
            reason = f"masking failed: {error}"
            turn.refused(refuse("http", upstream.name, "masking-failed", reason, 400))
            if outcome is not None:
                outcome.history_code = 28
            self._refused(outcome, upstream, request.method, read, body, reason, 400, "masking-failed")
            return upstream_error(stopped(reason, self.tutorial), 400, shape=error_shape(upstream, None))
        except Exception as error:  # whatever failed, nothing is prepared, so nothing is sent
            kind = type(error).__name__
            log.warning("stopped %s %s: conversation unread (%s)", request.method, path, kind, exc_info=fault(error))
            unread = refuse("http", upstream.name, "conversation-unread", _UNREAD_CONVERSATION, 503)
            turn.refused(unread)
            self._refusal_record(upstream, unread, request.method, wire_path(request.scope), body)
            return upstream_error(stopped(_UNREAD_CONVERSATION, self.tutorial), 503, shape=error_shape(upstream, None))

    def _refused(
        self,
        outcome: Outcome | None,
        upstream: Upstream,
        method: str,
        read: str,
        body: bytes,
        reason: str,
        status: int,
        code: str,
    ) -> None:
        """A request ``prepare`` did not give back, recorded as one Latet stopped (``reason``, never sent; ``code``, its
        refusal's, is what the history's summary says of it): it was shown as a request sent unread, with an error. Its
        status alone: an error's code would read as something else (a signed request's as its AWS login)."""
        if outcome is not None:
            outcome.prepared = Prepared(VERIFY, protocol_for(method, read), b"", block_reason=reason)
            outcome.body_bytes = len(body)
            outcome.block_code = code
        self._record(outcome, status=status)

    async def _sent(
        self,
        turn: _Turn,
        envelope: Envelope,
        attempt: int,
        target: tuple[str, str, list[tuple[str, str]]],
        signer: tuple[AwsCredentials, str] | None,
        route: tuple[str | None, dict[str, Any] | None, httpx.AsyncClient],
    ) -> httpx.Response | SendRefusal:
        """Attempt ``attempt`` of the exchange's decision through the guarded transport (``request_transport``): the
        decision ``turn`` holds, for its own arena and ``envelope``, authorized under the rules in force, then built
        (``target``: the method, the URL and the client's headers; ``signer`` when Latet signs; ``route``: the Host
        header and TLS's name of a destination of the identity's own, and the client) and sent as built; or why it was
        not."""
        method, url, headers = target
        host, extensions, client = route
        credentials: request_transport.Credentials = "aws" if signer is not None else "client"
        if turn.prepared is not None and not turn.prepared.opaque_current():
            return SendRefusal("opaque-expired")
        authorized = request_transport.validate_send(
            turn.decision,
            turn.prepared,
            envelope,
            policy_for(turn.prepared),  # the rules of the way it read new members, as it was prepared
            attempt,
            credentials=credentials,
            attempted=lambda: setattr(turn, "execution", Attempted(attempt, None)),
        )
        if isinstance(authorized, SendRefusal):
            return authorized
        built = request_transport.build(authorized, client, method, url, headers, signer, host, extensions)
        if isinstance(built, SendRefusal):
            return built
        sent = await request_transport.send(client, built)
        if not isinstance(sent, SendRefusal) and self.mediator is not None and turn.prepared is not None:
            # This attempt carried its texts to the provider as a decider of the company read them (Latet
            # Enterprise): their approval is taken now, never before (the merge of 0.12.0's security re-review, R1).
            # Its client gone meanwhile (cancelled), the provider's answer, not handed on, is closed here.
            try:
                await self.mediator.approval_given(turn.prepared)
            except BaseException:
                with contextlib.suppress(Exception):
                    await sent.aclose()
                raise
        return sent

    def _not_sent(
        self,
        turn: _Turn,
        refusal: SendRefusal,
        upstream: Upstream,
        outcome: Outcome | None,
        exchange: Exchange | None,
        *,
        received: int,
    ) -> Response:
        """A decision the transport did not send (``SendRefusal``: it changed, or was never one it may send): nothing
        more of the request is sent, and its client is told so (500: Latet's own failure). No attempt is recorded for a
        first attempt refused; a retry refused keeps the first attempt's.

        A stale decision its route authority refused (``settings_moved``: its rules or its route moved after its
        decision, its settings applied again meanwhile) is refused as a request whose settings changed while it was
        prepared is (``settings-changed``, 400: send it again), never as Latet's own failure (after 0.11, item 3); any
        other stale decision (its launch no longer current, its arena changed, its opaque evidence) keeps its 500, even
        while settings are applied (item 23's fix round, M2). Nothing of it sent, its history row is the row of that
        refusal at its decision: no error, no passes, no header kept, its size as it came (``received``)."""
        turn.refusal = reason_code(refusal.code)  # numeric category only, never raw reason
        moved = refusal.code == "stale" and refusal.settings_moved
        if moved or refusal.code in {"coverage-limit", "opaque-expired"}:
            if moved:
                code, reason, status = "settings-changed", _SETTINGS_MOVED, 400
                turn.refusal = reason_code(code)
            elif refusal.code == "coverage-limit":
                code, reason = refusal.code, "request envelope refused (coverage-limit)"
                status = envelope_status(refusal.code)
            else:
                code, reason, status = "evidence", "opaque evidence expired; send the request again", 400
            block = refuse("http", upstream.name, code, reason, status)
            attempted = isinstance(turn.execution, Attempted)
            if attempted:
                turn.decision = block  # the earlier AWS attempt remains recorded, with its original status
            else:
                turn.refused(block)
            if outcome is not None:
                outcome.history_code = 28
                if not attempted:  # stopped by its code, nothing sent; a retry refused keeps its first attempt's record
                    outcome.block_code, outcome.forwarded = code, None
            said = code if moved else refusal.code  # what the log and the record name: never "stale" for moved settings
            log.warning("blocked HTTP request: %s", said)
            error: str | None = said
            if moved and not attempted and outcome is not None:
                # Recorded as a request refused at its decision because its settings changed is (the fix round's M1):
                # no error, no passes of the decision it was not sent under, no header kept, its size as it came.
                outcome.passes, outcome.request_headers, outcome.body_bytes = (), [], received
                error = None
            self._record(outcome, status=status, error=error)
            text = stopped(reason, self.tutorial)
            if attempted:
                text = _after_an_attempt(text)
            return upstream_error(text, status, shape=error_shape(upstream, turn.prepared))
        log.warning("not sent HTTP request: %s", refusal.code)
        if turn.execution is None:
            turn.execution = NotAttempted(refusal.code)
            if outcome is not None:
                outcome.forwarded = None  # never sent: Latet added no time before a sending that did not happen
        if exchange:
            exchange.response_end(error="not-sendable")
        self._record(outcome, status=500, error="not-sendable")
        text = stopped(f"Latet could not send this request as it was decided ({refusal.code})", self.tutorial)
        if isinstance(turn.execution, Attempted):
            text = _after_an_attempt(text)
        return upstream_error(text, 500, shape=error_shape(upstream, turn.prepared))

    async def handle(self, request: Request) -> Response:
        """``request`` forwarded (``_handled``). A forwarder with no launch ingress before it (neither the computer's
        launch dispatch nor a server's gate, which hand it a launch and the request's selection) makes the selection
        itself, as the WebSocket relay does, so that the request's missing launch is decided as ABSENT, a claim, and
        never reaches the preparation seam that a claimed project loosens (G2 review M-3)."""
        owned = request_scope.set(RequestScope()) if request_scope.get() is None else None
        try:
            return await self._handled(request)
        finally:
            if owned is not None:
                request_scope.reset(owned)

    async def _handled(self, request: Request) -> Response:
        """``request`` forwarded (``_handle``); and what a conversation's vault held in memory for its answer
        (``Engine.hold``: an API key's) let go however the request ends: by the restore of its answer as it is streamed
        (the relay lets it go as it ends), or here, for an answer restored whole, refused, never sent or never
        answered."""
        turn = _Turn()
        renewer = asyncio.create_task(renewing(self.mediator.engine, turn)) if self.mediator is not None else None
        turn.renewer = renewer
        failed = False
        response: Response | None = None
        try:
            response = await self._handle(request, turn)
            return response
        except BaseException:
            failed = True
            raise
        finally:
            if self.mediator is not None and turn.prepared is not None and _approval_not_given(turn):
                self.mediator.not_given(turn.prepared)  # first, whatever the rest of this does; it never raises
            try:
                execution = turn.execution
                attempts = (
                    execution.attempts
                    if type(execution) is Attempted
                    else 0
                    if type(execution) is NotAttempted
                    else None
                )
                answers = (
                    turn.replies if type(execution) is Attempted else 0 if type(execution) is NotAttempted else None
                )
                emit_decision(
                    self.request_audit,
                    turn.decision,
                    source=1,
                    method=method_code(request.method),
                    route=turn.route,
                    attempts=attempts,
                    answered=answers,
                    status=turn.reply_status if answers else None,
                    reason=turn.refusal,
                )
                _settle(self.request_audit, turn, attempts, answers)
            except BaseException:
                if not failed:
                    failed = True
                    raise
            finally:
                # A streamed answer owns its hold and the provider's answer from the moment it is made; one this call
                # never returned (it failed after the answer was made) is never called by a server, and is let go here,
                # as an answer restored whole is.
                unserved = failed and turn.streams
                interrupted = _run_cleanup(
                    turn.prepared.close_receipt if turn.prepared is not None else None,
                    partial(self._answered, turn.prepared) if not turn.streams or unserved else None,
                    renewer.cancel if (not turn.streams or unserved) and renewer is not None else None,
                )
                if unserved and isinstance(response, _OwnedStream):
                    try:
                        await response.abandon()
                    except Exception as exc:
                        log.warning("HTTP cleanup failed: %s", type(exc).__name__)
                if interrupted is not None and not failed:
                    raise interrupted

    async def _handle(self, request: Request, turn: _Turn) -> Response:
        """One HTTP request forwarded, step by step: admitted, prepared, read by its reviewers, decided, sent, and its
        answer handed on. Each step answers its own refusal."""
        http = await self._admitted(request, turn)
        if isinstance(http, Response):
            return http
        settled = await self._prepare_settled(http)
        if isinstance(settled, Response):
            return settled
        prepared, outlasted = settled
        reviewed = await self._reviewed(http, prepared, outlasted)
        if isinstance(reviewed, Response):
            return reviewed
        prepared, parts = reviewed
        decided = await self._decide(http, prepared, parts)
        if isinstance(decided, Response):
            return decided
        sent_under, used, parts = decided
        send = await self._send_plan(http, prepared, sent_under, used, parts)
        if isinstance(send, Response):
            return send
        answer = await self._attempts(http, prepared, send)
        if isinstance(answer, Response):
            return answer
        return await self._answer(http, prepared, answer, send.exchange)

    async def _admitted(self, request: Request, turn: _Turn) -> _Http | Response:
        """A request read up to its preparation: its envelope checked before anything else, its route matched, its
        launch authority and its body (within the mediator's limit) taken, its envelope admitted under settings read
        again where a stored exception may decide it, its call resolved and its signing allowed, its record begun.
        Or its refusal."""
        if self.mediator is None:
            reason = "request protection is unavailable"
            turn.refused(refuse("http", None, "proof-incomplete", reason, 400))
            return upstream_error(stopped(reason, self.tutorial), 400, shape="openai")
        mediator = self.mediator
        try:
            preflight_scope(request.scope)
        except EnvelopeRefused as error:
            reason = f"request envelope refused ({error.code})"
            upstream = self.routes.match(request.scope.get("path", ""))
            turn.route = route_code(upstream)
            turn.refused(refuse("http", upstream.name if upstream else None, error.code, reason, error.status))
            log.warning("blocked HTTP envelope: %s", error.code)
            return upstream_error(
                stopped(error.agent_message(), self.tutorial),
                error.status,
                shape=error_shape(upstream, None) if upstream else "openai",
            )
        wire = wire_path(request.scope)
        upstream = self.routes.match(wire)
        turn.route = route_code(upstream)
        if upstream is None:
            turn.refused(refuse("http", None, "no-route", _NO_ROUTE, 404))
            return JSONResponse({"error": _NO_ROUTE}, status_code=404)
        launch = request.scope.pop(REQUEST_LAUNCH, None)  # one launch authority on both machines
        if launch is None:  # no launch ingress before it: decided as the relay decides it, a claim
            launch = ABSENT
        if type(launch) is not RequestLaunch:
            reason = "request launch authority refused"
            turn.refused(refuse("http", upstream.name, "proof-incomplete", reason, 400))
            return upstream_error(stopped(reason, self.tutorial), 400, shape=error_shape(upstream, None))
        authority = LocalAuthority.capture(mediator.engine, upstream, self.routes, wire)

        body = await self._body_read(request, turn, upstream, mediator)
        if isinstance(body, Response):
            return body
        envelope = envelope_of(request.scope, "http", upstream.name, body)
        # A request that may be decided by a stored exception (one its envelope's admission consulted, one its profile's
        # body selectors could, or a component no profile names, which a new exception may now name: the open list's,
        # as a refused one's, since an exception applies first) reads the settings' counts and the decision's clock
        # first, in one statement; settings behind what PostgreSQL holds are read again before deciding, so that an
        # exception revoked or added on another instance or worker counts at once. A computer's own settings are always
        # the ones in force: its clock alone.
        for again in (False, True):
            refused_by: EnvelopeRefused | None = None
            try:
                # Under the settings' way, its project known only at its preparation (which may only tighten it).
                admission = request_profiles.admit(
                    inventory(envelope), upstream, unknown_members=mediator.unknown_members
                )
            except EnvelopeRefused as error:
                admission, refused_by = None, error
            if refused_by is not None or admission is None:
                may_except = refused_by is not None and refused_by.code in _MAY_BE_EXCEPTED
            else:
                # A new model in its path, which an approved new part may admit, counts as one a stored record may
                # decide too: its stores' counters are read first, as an exception's are.
                may_except = (
                    bool(admission.exceptions)
                    or admission.profile.id in dict(upstream.envelope_body_grants)
                    or any(error.code in _MAY_BE_EXCEPTED for _, error in admission.open)
                    or bool(admission.new_parts)
                )
            if not may_except or again:
                break
            try:
                _, refreshed = await self.exception_fresh()
            except Exception as exc:
                return self._state_unread(turn, upstream, None, exc, request.method, wire, body)
            if not refreshed:
                break
            # Read again: the request is decided by the settings in force now, on its route as they make it.
            matched = self.routes.match(wire)
            if matched is None or matched.name != upstream.name:
                gone = refuse("http", None, "no-route", _NO_ROUTE, 404)
                turn.refused(gone)
                self._refusal_record(upstream, gone, request.method, wire, body)
                return JSONResponse({"error": _NO_ROUTE}, status_code=404)
            upstream = matched
            authority = LocalAuthority.capture(mediator.engine, upstream, self.routes, wire)
        if refused_by is not None or admission is None:
            error = refused_by if refused_by is not None else EnvelopeRefused("envelope-binding")
            return self._envelope_refused(turn, upstream, None, error, request.method, wire, body=body)

        query = envelope.query.decode("ascii")
        resolved = upstream.resolve(request.method, wire, query)
        if resolved is None:  # a cloud's call Latet cannot read (Bedrock's Converse API, another publisher)
            unread = refuse("http", upstream.name, "unread", _UNREAD, 404)
            turn.refused(unread)
            self._refusal_record(upstream, unread, request.method, wire, body)
            return upstream_error(_UNREAD, 404, shape=error_shape(upstream, None))
        signing: Signing | None = resolved.signing
        if signing is not None and not self._may_sign(signing):
            unsigned = refuse("http", upstream.name, "no-signing-route", _NO_SUCH_ROUTE, 404)
            turn.refused(unsigned)
            self._refusal_record(upstream, unsigned, request.method, wire, body)
            return upstream_error(_NO_SUCH_ROUTE, 404, shape="bedrock")
        url = resolved.url
        path = admission.profile.template  # no request-supplied resource/route token in safe records or logs
        incoming = _raw_headers(request)  # lowering is now after every raw occurrence was admitted
        lowered = {k.lower(): v for k, v in incoming}
        received_at = time.time()
        outcome = Outcome(lowered, upstream.name, path, "http", received_at) if self.recorder else None
        if outcome is not None:
            outcome.host = resolved.host
            if signing is not None:
                outcome.signed = f"aws-profile:{signing.profile}" if signing.profile else "aws-session"

        read = readable_path(wire)  # what a server would make of it: `complet%69ons` is `completions`
        return _Http(
            request,
            turn,
            wire,
            read,
            upstream,
            authority,
            launch,
            body,
            envelope,
            admission,
            query,
            resolved,
            signing,
            url,
            path,
            lowered,
            outcome,
            mediator,
        )

    async def _body_read(
        self, request: Request, turn: _Turn, upstream: Upstream, mediator: Mediator
    ) -> bytes | Response:
        """A request's body, read whole within the mediator's limit: one past it is refused as too large, nothing more
        of it read."""
        gathered = bytearray()
        async for chunk in request.stream():
            if len(gathered) + len(chunk) > mediator.body_limit:
                reason, status = too_large_words(DecodedTooLarge(mediator.body_limit)), envelope_status("too-large")
                turn.refused(refuse("http", upstream.name, "too-large", reason, status))
                return upstream_error(stopped(reason, self.tutorial), status, shape=error_shape(upstream, None))
            gathered.extend(chunk)
        return bytes(gathered)

    async def _prepare_settled(self, http: _Http) -> tuple[Prepared, bool] | Response:
        """A request prepared (``_prepared``) under settings applied whole: refused while settings that raised midway
        are in force, prepared again when the rules moved while it was prepared (``_REDERIVE`` times at most), after
        settings being applied are waited for. Its preparation, and whether an apply outlasted that wait (it is then
        refused as it is); or its refusal."""
        request, turn, upstream, wire, read = http.request, http.turn, http.upstream, http.wire, http.read
        lowered, body, path, outcome, admission = http.lowered, http.body, http.path, http.outcome, http.admission
        query, launch, mediator = http.query, http.launch, http.mediator
        if mediator.engine.stranded:
            # Settings that raised midway, and those that ran before raising as well as they were put back: what runs
            # is a mix of both, and nothing is prepared under it, nor sent, until settings are applied whole. Refused
            # as settings that changed, its agent told to send it again.
            log.warning("blocked %s %s: %s", request.method, path, _SETTINGS_MOVED)
            turn.refused(refuse("http", upstream.name, "settings-changed", _SETTINGS_MOVED, 400))
            if outcome is not None:
                outcome.history_code = 28
            self._refused(outcome, upstream, request.method, read, body, _SETTINGS_MOVED, 400, "settings-changed")
            return upstream_error(stopped(_SETTINGS_MOVED, self.tutorial), 400, shape=error_shape(upstream, None))
        attempt = 0
        outlasted = False  # an apply under way outlasted the wait for it: refused as it is
        while True:
            masked = await self._prepared(
                upstream,
                request,
                read,
                lowered,
                body,
                path,
                outcome,
                turn,
                admission.checked,
                len(admission.inventory.entries),
                query,
                launch,
                dict(upstream.envelope_body_grants).get(admission.profile.id),
                admission.open,
                admission.profile.family,
                admission.new_parts,
            )
            if isinstance(masked, Response):
                return masked
            if masked.open_refusal is not None:
                # A request Latet rewrites, with what the open list alone let through at its envelope: refused as its
                # admission refused it before the open list, nothing of it masked or learnt (its preparation stopped
                # before it read a text), recorded as such a refusal is.
                turn.prepared = masked
                return self._envelope_refused(
                    turn, upstream, masked, masked.open_refusal, request.method, wire, body=body
                )
            # Never refused only because the rules moved while it was prepared (on a server, a settings change another
            # instance announced, applied meanwhile): its authority is taken again under the rules now in force, on the
            # same route, and it is prepared again by them; stricter rules may refuse it, looser ones still ask what
            # they ask (the reviewers' approvals below). A route changed meanwhile keeps its refusal. Settings still
            # being applied are waited for first (``request_policy.settled``), the preparation in hand kept meanwhile,
            # so that it is never taken again while they are half applied. Past the wait's bound, or with the mark
            # held for settings that could not be put back, no authority taken now could pass: it is refused as it is,
            # at once, because its settings changed, neither prepared again nor read by a reviewer.
            if attempt >= _REDERIVE or http.authority.valid() or not http.authority.rederivable():
                break
            await request_policy.settled(mediator.engine)
            if mediator.engine.applying:
                outlasted = True
                break
            attempt += 1
            # The first preparation's echo receipt and hold go: the next one reserves and holds its own.
            masked.close_receipt()
            self._answered(masked)
            http.authority = LocalAuthority.capture(mediator.engine, upstream, self.routes, wire)
        prepared = turn.prepared = masked
        return prepared, outlasted

    async def _reviewed(
        self, http: _Http, prepared: Prepared, outlasted: bool
    ) -> tuple[Prepared, RequestParts | None] | Response:
        """A request prepared, read by its reviewers: its new parts looked up in the approvals first, then its local
        reviewer, then you when the Live Reviewer is on; none of them once its settings' apply outlasted the wait for
        it (``outlasted``). The preparation they leave and its parts, or its refusal."""
        request, turn, upstream, authority = http.request, http.turn, http.upstream, http.authority
        url, admission, lowered, mediator = http.url, http.admission, http.lowered, http.mediator
        if prepared.protected_unavailable:
            reason = "request launch authority unavailable"
            unchecked = refuse("http", upstream.name, "proof-incomplete", reason, 503)
            turn.refused(unchecked)
            self._refusal_record(upstream, unchecked, request.method, http.wire, http.body)
            return upstream_error(stopped(reason, self.tutorial), 503, shape=error_shape(upstream, prepared))
        prepared.route_authority = authority
        if prepared.lease is not None and turn.renewer is not None:
            prepared.lease.own_renewer(turn.renewer)  # it renews while the lease holds, and ends with it
        # What it carries that Latet does not know yet, looked up in the approvals before any reviewer is asked: a
        # request every part of which is approved is reviewed as any other, one any part of which waits is shown to
        # none. Judged again after the reviews, at its decision, and after every wait before it leaves.
        parts = None if outlasted else self._parts_of(prepared, upstream, url, admission.profile.id)
        if parts is not None:
            read = await self._parts_read(turn, upstream, prepared, parts, request.method, http.wire, http.body)
            if isinstance(read, Response):
                return read
            await parts.first_reading(prepared, read, mediator)
        if prepared.reviews and not prepared.block_reason and not outlasted:  # the local reviewer reads it first
            prepared = await mediator.review_prepared(prepared)
        if not prepared.block_reason and not outlasted:  # then you, when the Live Reviewer is on
            agent = agent_of(lowered, request.url.path)[0]
            prepared = await mediator.live_prepared(prepared, agent, request.is_disconnected)
        return prepared, parts

    async def _decide(
        self, http: _Http, prepared: Prepared, parts: RequestParts | None
    ) -> tuple[tuple[Any, ...], tuple[tuple[tuple[Any, ...], Any], ...], RequestParts | None] | Response:
        """A request's decision, once (``finalize``), its reviews done: the exceptions it is sent under judged now its
        project is known (``_judged``), its new parts' approvals with them; its card opened where its parts wait; its
        record's fields. What it is sent under (``sent_under``, from ``used``) and the parts its decision rests on,
        or its refusal."""
        request, turn, upstream, envelope = http.request, http.turn, http.upstream, http.envelope
        wire, body, path, admission, outcome = http.wire, http.body, http.path, http.admission, http.outcome
        # Its decision, once: nothing changes its arena from here (a change made later means it sends nothing).
        # The exceptions it is sent under, its envelope's and its body's (``body_selectors``), judged now its project is
        # known and nothing will change it: a project's only where Latet trusts that project, each within its lifetime
        # by the decision's clock (PostgreSQL's on a server).
        used = _used(admission, prepared, upstream)
        envelope_count = len(admission.exceptions)
        sent_under: tuple[Any, ...] = ()
        if not prepared.block_reason and _unrouted(prepared, upstream):
            binding = EnvelopeRefused("envelope-binding")
            return self._envelope_refused(turn, upstream, prepared, binding, request.method, wire, body=body)
        if prepared.block_reason:
            parts = None
        if (used or parts is not None) and not prepared.block_reason:
            # Judged now, after its preparation and its reviews (the Live Reviewer waits until you answer), and again
            # after each wait before it leaves (``_judged``): its exceptions, and the approvals of its new parts by the
            # same reading's time, a part not approved before its reviewers were asked still waiting.
            judged = await self._judged(
                turn, upstream, prepared, envelope, used, envelope_count, request.method, wire, body
            )
            if isinstance(judged, Response):
                return judged
            sent_under, envelope_count, now = judged
            if parts is not None:
                parts.admission = parts.admit(prepared, now)
        proof = _envelope_proof(http, sent_under, envelope_count)
        decision = turn.decision = finalize(
            prepared,
            envelope,
            policy_for(prepared),  # as it read a member no profile declares: the settings' and its project's way
            response_plan(prepared),
            envelope_proof=proof,
            parts=parts.admission if parts is not None else NO_PARTS,
        )
        if isinstance(decision, Block) and decision.code == "proof-incomplete" and _settings_moved(prepared):
            # Its route or rules moved after it was prepared (and reviewed): the settings changed, as its agent, the
            # log, the history and the audit say, never a fault of coverage.
            decision = turn.decision = refuse("http", upstream.name, "settings-changed", _SETTINGS_MOVED, 400)
        decision, parts = await settle_parts("http", upstream.name, decision, prepared, parts, require_ids=True)
        turn.decision = decision
        if outcome is not None:
            outcome.history_code = history_coverage(decision)
            outcome.passes = decision_passes(decision)
            outcome.profile = admission.profile.id
            outcome.removed_headers = admission.removed
            outcome.prepared = prepared
            outcome.body_bytes = len(body)
        if isinstance(decision, Block):
            turn.refused(decision)
            if outcome is not None:
                outcome.block_code = decision.code
            if decision.code == "envelope-sensitive":
                log.warning("blocked HTTP envelope: envelope-sensitive")
            else:
                log.warning("blocked %s %s: %s", request.method, path, decision.reason)
            self._record(outcome, status=decision.status)
            text = refusal_words(decision, self.tutorial)
            return upstream_error(text, decision.status, shape=error_shape(upstream, prepared))
        return sent_under, used, parts

    async def _send_plan(
        self,
        http: _Http,
        prepared: Prepared,
        sent_under: tuple[Any, ...],
        used: tuple[tuple[tuple[Any, ...], Any], ...],
        parts: RequestParts | None,
    ) -> _Send | Response:
        """What a request decided is sent with, read before anything of it leaves: what it is sent under kept visible,
        its destination looked up and pinned, its AWS credentials read where Latet signs, each wait followed by its
        decision judged again (``_judged_again``); the headers it goes with, and its record and capture begun. Or why
        nothing of it is sent."""
        request, turn, upstream, envelope, wire = http.request, http.turn, http.upstream, http.envelope, http.wire
        url, body, path, signing, admission = http.url, http.body, http.path, http.signing, http.admission
        lowered, outcome = http.lowered, http.outcome
        approvals = parts.ids if parts is not None else ()
        if not _visible(self.request_audit, turn, sent_under, approvals):
            # An exception or an approval in use is visible while it is used; unseen, it is not used (503, nothing
            # sent).
            reason = "request exception status could not be kept visible"
            log.warning("not sent %s: %s", path, reason)
            unseen = refuse("http", upstream.name, "envelope-state-unavailable", reason, 503)
            turn.refused(unseen)
            self._refusal_record(upstream, unseen, request.method, wire, body)
            return upstream_error(stopped(reason, self.tutorial), 503, shape=error_shape(upstream, prepared))
        # DNS/pin/connect only after every raw occurrence and checked envelope text was admitted.
        route = await self._route(upstream, url, request, path)
        if isinstance(route, Response):
            unreached = refuse("http", upstream.name, "egress-refused", _NOT_REACHED, 400)
            turn.refused(unreached)
            self._refusal_record(upstream, unreached, request.method, wire, body)
            return route
        received = len(body)  # its size as it came, which a refusal's history row keeps
        body = prepared.body
        url, host_header, extensions = route
        # What it is sent under judged again after each wait before it leaves (its address looked up and pinned,
        # its AWS credentials read, AWS's second attempt), by the same reading: one that ended or was revoked meanwhile
        # sends nothing more.
        again = await self._judged_again(
            turn, upstream, prepared, envelope, used, sent_under, request.method, wire, body, parts=parts
        )
        if again is not None:
            return again
        client = self.direct if host_header is not None and self.direct is not None else self.client

        signer: tuple[AwsCredentials, str] | None = None
        if signing is not None:  # read before anything is built: a login that ended sends nothing
            try:
                signer = (await self._credentials(signing), signing.region)
            except AwsError as error:
                log.warning("not signed %s %s: %s", request.method, path, error.code)
                # Its decision now: a refusal, nothing sent (what it was decided before cannot be sent any more).
                turn.refused(refuse("http", upstream.name, "credentials", str(error), 400))
                if outcome is not None:
                    outcome.history_code = 28
                    outcome.block_code = "credentials"
                prepared.block_reason = str(error)  # the dashboard says why, in plain words
                self._record(outcome, status=400, error=error.code)
                return upstream_error(str(error) + ". Nothing was sent", 400, shape="bedrock")
            again = await self._judged_again(
                turn, upstream, prepared, envelope, used, sent_under, request.method, wire, body, parts=parts
            )
            if again is not None:
                return again
        headers = list(admission.headers)
        if signer is not None:  # the client's own authorization goes: Latet signs instead
            headers = [
                (k, v) for k, v in headers if k.lower() != "authorization" and not k.lower().startswith("x-amz-")
            ]
        # What records keep (the history, a capture): a credential sent unread never in clear, whatever its name.
        kept = unread_redacted(headers, admission.unread)
        if outcome is not None:
            outcome.request_headers = kept
            outcome.body_bytes = len(body)
        exchange = self.capture.exchange("http", upstream.name, request.method, url)
        if exchange:
            exchange.request(kept, body, lowered.get("content-encoding"))

        return _Send(
            url, host_header, extensions, client, signer, headers, exchange, received, body, used, sent_under, parts
        )

    async def _attempts(self, http: _Http, prepared: Prepared, send: _Send) -> httpx.Response | Response:
        """A decided request sent (``_sent``): once, and once more where Amazon found the credentials it was signed
        with stale, its decision judged again before that second attempt; the provider's answer, or why nothing
        more was sent, or that its provider could not be reached (502)."""
        request, turn, upstream, envelope, wire = http.request, http.turn, http.upstream, http.envelope, http.wire
        signing, outcome, mediator = http.signing, http.outcome, http.mediator
        url, host_header, extensions, client, signer = (
            send.url,
            send.host_header,
            send.extensions,
            send.client,
            send.signer,
        )
        headers, exchange, received, body = send.headers, send.exchange, send.received, send.body
        used, sent_under, parts = send.used, send.sent_under, send.parts
        # The decision's own payload, authorized for each attempt (a second one for AWS's expired token), built, then
        # sent as built (``request_transport``); never the arena's body or the request's.
        target, to = (request.method, url, headers), (host_header, extensions, client)
        if outcome is not None:
            outcome.forwarded = time.time()
        attempt = 1
        try:
            response = await self._sent(turn, envelope, attempt, target, signer, to)
            if isinstance(response, SendRefusal):
                return self._not_sent(turn, response, upstream, outcome, exchange, received=received)
            _replied(turn, attempt, response)
            stale = response.headers.get("x-amzn-errortype", "").lower().startswith("expiredtoken")
            if signer is not None and signing is not None and signing.profile and stale:
                # Amazon found the credentials stale: read them again, and send once more (nothing streamed yet).
                await response.aclose()
                assert self.aws is not None
                self.aws.invalidate(signing.profile)
                try:
                    signer = (await self._credentials(signing), signing.region)
                except AwsError as error:
                    self._record(outcome, status=400, error=error.code)
                    return upstream_error(f"{error}. {_FURTHER}", 400, shape="bedrock")
                again = await self._judged_again(
                    turn, upstream, prepared, envelope, used, sent_under, request.method, wire, body, sent=True,
                    parts=parts,
                )  # fmt: skip
                if again is not None:  # no further attempt sent; its first may have been delivered or processed
                    self._record(outcome, status=again.status_code, error="exception")
                    return again
                attempt = 2
                response = await self._sent(turn, envelope, attempt, target, signer, to)
                if isinstance(response, SendRefusal):
                    return self._not_sent(turn, response, upstream, outcome, exchange, received=received)
                _replied(turn, attempt, response)
        except httpx.HTTPError as exc:
            if outcome is not None:
                outcome.status = 502
            failed = ResponseFinalizer(ResponseCapture(None), mediator.executor, self.recorder, exchange, 502)
            failed.seal(outcome, complete=False, error="response-error")
            await failed.complete()
            unreachable = f"upstream {upstream.name} unreachable ({type(exc).__name__})"
            return upstream_error(unreachable, 502, shape=error_shape(upstream, prepared))
        return response

    async def _answer(
        self, http: _Http, prepared: Prepared, response: httpx.Response, exchange: Exchange | None
    ) -> Response:
        """The provider's answer to a request that reached it, handed on to its client: refused when the provider
        answered 401 or 403 to a request Latet removed SDK or tracing headers from, closed unread when it sends the
        request elsewhere, restored once whole where it is restored only whole (``_restored_whole``), streamed
        otherwise (``_StreamRelay``) by a response that owns it (``_OwnedStream``)."""
        request, turn, upstream, admission = http.request, http.turn, http.upstream, http.admission
        path, outcome, mediator = http.path, http.outcome, http.mediator
        content_type = response.headers.get("content-type") or ("text/event-stream" if prepared.stream else "")
        seen = ResponseCapture(
            prepared.protocol,
            content_type,
            response.headers.get("content-encoding"),
            bodyless=request.method == "HEAD",
        )
        seen.metadata(forwardable(response.headers.multi_items(), RESPONSE_DROP))
        finalizer = ResponseFinalizer(seen, mediator.executor, self.recorder, exchange, response.status_code)
        if outcome is not None:
            outcome.status = response.status_code
        mediator.left(prepared)  # it reached its provider: what it carried left
        if admission.removed:
            count_removed(mediator, admission.removed)
            if response.status_code in {401, 403}:
                status = response.status_code
                finalizer.seal(outcome, complete=False, error="headers-removed")
                await close_response(response, finalizer, None)
                return upstream_error(
                    f"the provider answered {status} after Latet removed {admission.removed} SDK/tracing headers",
                    status,
                    shape=error_shape(upstream, prepared),
                )
        if redirected(response.status_code, response.headers):  # neither followed nor passed on
            return await self._redirected(response, finalizer, request.method, path, upstream, prepared, outcome)

        # What the answer is handed on with, set up before anything of it is: its restoring, what the model writes in
        # it read as it passes, and a streamed answer's headers as they go out. Any of it that fails (a header outside
        # latin-1, say) fails here, the provider's answer closed, the hold left to ``handle``'s ``finally``.
        transform = None
        written: Callable[[bytes | None], Awaitable[None]] | None = None
        capture = None
        raw_headers: list[tuple[bytes, bytes]] = []
        try:
            if prepared.mode == REWRITE and response.status_code < 400:
                transform = mediator.response_transform(
                    prepared, content_type, response.headers.get("content-encoding")
                )
            # What the model writes in an answer passed on as it came (Claude Code's), read before each chunk goes on.
            if prepared.session is not None and response.status_code < 400:
                capture = mediator.written(
                    prepared, content_type, response.headers.get("content-encoding"), observe=transform is None
                )
                if capture is not None:
                    written = partial(mediator.read_written, capture, prepared.session)
            drop = RESPONSE_DROP | ({"content-encoding"} if transform is not None else frozenset())
            response_headers = forwardable(response.headers.multi_items(), drop)
            if transform is None or transform.streams:
                raw_headers = [(k.encode("latin-1"), v.encode("latin-1")) for k, v in response_headers]
        except BaseException:
            finalizer.seal(outcome, complete=False, error="response-headers")
            await _finish_response(
                response,
                finalizer,
                "response-headers",
                capture.opaque.close if capture is not None and capture.opaque is not None else None,
                transform.close if transform is not None else None,
            )
            raise
        if transform is not None and not transform.streams:
            whole = _Whole(response, seen, finalizer, response_headers)
            return await self._restored_whole(whole, transform, request.method, path, upstream, prepared, outcome)
        # A restored stream's lease handed on to the response, which releases it as its relay ends, or, unstarted, as
        # its ASGI call does (``_OwnedStream``); the provider's answer is the response's to close in either case.
        lease = prepared.lease
        if lease is not None:
            lease = prepared.lease = lease.transfer()
        relay = _StreamRelay(
            response,
            seen,
            finalizer,
            outcome,
            transform,
            written,
            capture,
            lease,
            prepared,
            mediator,
            request.method,
            path,
        )
        streamed = _OwnedStream(
            relay.chunks(),
            relay.started,
            lease,
            response,
            transform,
            status_code=response.status_code,
            finalizer=finalizer,
            outcome=outcome,
        )
        streamed.raw_headers = raw_headers
        turn.streams = lease is not None  # the request freeze precedes release, including pass-through answers
        return streamed

    def _answered(self, prepared: Prepared | None) -> None:
        """A conversation's answer restored (or ended): what its vault kept in memory for it may go again
        (``Engine.release``; an API key's vault, ``StoredVault.hold``), through its lease: once, and only for a request
        that held (any other release would let another request of the conversation, its answer awaited meanwhile, lose
        its hold), its own hold's count, never a newer one's."""
        if self.mediator is None or prepared is None or prepared.lease is None or prepared.lease.released:
            return
        prepared.lease.release()

    async def _redirected(
        self,
        response: httpx.Response,
        finalizer: ResponseFinalizer,
        method: str,
        path: str,
        upstream: Upstream,
        prepared: Prepared,
        outcome: Outcome | None,
    ) -> Response:
        """An upstream's answer that sends the request elsewhere (``redirected``), streamed or not: closed unread, and
        the client answered 502 with a clear error in its place, with no Location and nothing of the answer, so that it
        has nothing to follow. The log says the provider's status, never the address it names; the record, the 502 the
        client got."""
        status = response.status_code
        if outcome is not None:
            outcome.status = 502
        finalizer.seal(outcome, complete=False, error="redirect")
        await close_response(response, finalizer, None)
        log.warning("stopped the answer to %s %s: a redirect (%d), which is not followed", method, path, status)
        return upstream_error(REDIRECTED.format(status=status), 502, shape=error_shape(upstream, prepared))

    async def _restored_whole(
        self,
        whole: _Whole,
        transform: ResponseTransform,
        method: str,
        path: str,
        upstream: Upstream,
        prepared: Prepared,
        outcome: Outcome | None,
    ) -> Response:
        """An answer restored once it is whole: read first, no further than Latet reads it decoded, so that one that
        does not decode or is larger than that is answered with a clear error rather than cut short, and nothing of it
        is passed on. Then the answer, restored (a large one on the engine's thread, the event loop running meanwhile),
        with the provider's status and headers."""
        response, error = whole.response, None
        completed = False
        try:
            async for chunk in response.aiter_raw():
                whole.seen.feed(chunk)

                async for _ in transform.restored(chunk):  # held: nothing goes out yet
                    await asyncio.sleep(0)  # what one chunk decodes to is held in turns with the others' work
            body = await transform.restored_end()
            completed = True
        except ResponseError as refused:
            error = type(refused).__name__
            log.warning("stopped the answer to %s %s: %s", method, path, error)
            if isinstance(refused, LeftoverHeld):  # its own words, which say it was not passed on
                return upstream_error(str(refused), HELD_STATUS, shape=error_shape(upstream, prepared))
            text = STOPPED_ANSWER.format(refused)
            return upstream_error(text, 502, shape=error_shape(upstream, prepared))
        except BaseException as exc:  # includes the client going away (cancellation)
            error = type(exc).__name__
            raise
        finally:
            if outcome is not None and error in _REFUSED:
                outcome.status = 502
            if outcome is not None and error == _HELD:
                outcome.status, outcome.block_code = HELD_STATUS, HELD_CODE
            whole.finalizer.seal(outcome, complete=completed, error=error)
            await _finish_response(
                response,
                whole.finalizer,
                error,
                transform.close,
                partial(self._answered, prepared),
            )
        answered = Response(body, status_code=response.status_code)
        answered.raw_headers = [
            *((k.encode("latin-1"), v.encode("latin-1")) for k, v in whole.headers),
            (b"content-length", str(len(body)).encode()),
        ]
        return answered

    def _record(self, outcome: Outcome | None, status: int | None = None, error: str | None = None) -> None:
        if outcome is None or self.recorder is None:
            return
        if status is not None:
            outcome.status = status
        outcome.error = outcome.error or error
        self.recorder.finish(outcome)
