"""The applications API, in an identity's space on a Latet server: ``POST /_latet/apps/v1/scan``, ``mask`` and
``unmask``, each taking a list of texts (``{"texts": [...], "kind": "prose" | "data"}``; an unmask's
``{"texts": [...], "shown": [...], "check": true}``) and answering a list in the same order; and ``forget`` (Task
11b), taking a list of values (``{"values": [...]}``) and answering how many the vault forgot and how many it did not
hold. Mounted beside the plugin's bridge in an API key's space on a server alone (``create_app``): a computer has none
of it, nor a person's space.

The server's gate checks the call's token (``Authorization: Bearer``, an API key's: a person's is refused) and hands the
call on with what the token may do and its key's ``check_every_unmask`` (``scope["latet.grant"]``, which no client can
set): a call without it, or for another identity, is refused here too. Each operation needs its own permission:
``scan``, ``mask``, ``unmask`` or ``forget``, which no other brings and a token without permissions of its own does not
hold.

Every call runs on the space's bridge thread, as the plugin's do (an unmask's entry in the administration log apart,
written in the server's log threads), with a session of its own that keeps nothing (``Session.kept``): an
application's call is no conversation. ``scan`` says where the space's rules find values, and keeps nothing: the vault
learns nothing, and the local reviewer, which would teach it, does not read it (R1). ``mask`` masks each text as one
text with the space's fakes, the space's own fakes taken as values like any other (``keep_surrogates=False``), then lets
the local reviewer read it within its time (R8), every text whatever the gateway's requests wait for; a text it stops
answers ``blocked`` and no text, and the Live Reviewer never holds one: an application cannot wait for a person.
``unmask`` restores every fake of the space's vault, whatever call made it; checked, where the call asks for it
(``shown``, or ``"check": true``) or its key's administrator turned ``check_every_unmask`` on, those a model wrote in
another layout too where it is safe, and it answers where a fake may still be, by type, class, place and reason, never
by its text (``Engine.unmask_checked``; ``shown``, the masked text the model was given for each text, puts its fakes in
scope: notes/leftover-fakes-design.md, section 3); otherwise as 0.17 restored, at its speed (``Engine.unmask``). It is
written in the administration log before its answer is made, by counts alone: a log that cannot be written refuses it.
``forget`` takes each value, found exactly as it is given, out of the space's vault with everything that names it
(``PgVaultStore.forget_values``), its entry in the administration log written in the same transaction
(``apps.forgotten``: a log that cannot be written forgets nothing), then out of the space's memory, its engine's masked
texts dropped; the other instances drop it as they hear of it. A value forgotten is masked with a new fake the next
time it is met, and its old fake restores nothing. Each answered
``scan`` and ``mask`` is recorded as an ``apps`` event of counts for the server's edition (E4: the key, its token's id,
the values a mask masked by type, each once a call, and the texts it did not answer; never a text, a value or a fake);
``unmask`` and ``forget`` are in the administration log, which reaches the SIEM from there. Positions are Unicode code
points: in the text sent for ``scan``, in the text answered for ``mask`` and ``unmask``.

An error is ``{"error": words}``, and its words never quote a text: 400 a body that is not one, 403 a permission the
token lacks, 404 another path under the prefix, 405 another method, 422 texts whose words name more of the vault's
values or fakes than one call may weigh (nothing of it masked or restored), 507 a vault that is full, 500 another
masking failure (by its words, which name no value), 503 a store that does not answer, an unmask or a forget the log
did not take, or a scan, mask or unmask while the space's settings are being applied.

A scan, mask or unmask that comes while the space's settings are being applied (``Engine.applying``) waits for them to
be all in place, as a request over HTTP does (``request_policy.settled``, the same bound), and is answered under them;
one whose apply outlasts the wait, or that comes while the settings that ran before could not be put back
(``Engine.stranded``), or whose answer an apply began over, is refused (503, ``SETTINGS_CHANGED``): nothing of a call is
masked, scanned or restored under settings half applied, nor given (minors after 0.11, item 23's fix round). Nor is it
recorded: a call refused so is counted in no metric, a scan or a mask so refused records no ``apps`` event (E4), and an
unmask refused so has no entry in the administration log, since the check comes before each; an unmask's entry, once
written, is answered (the 0.12 merge's reviews, L2, L4). Each gated operation asks that check itself, and one that never
asks is refused (503): the gate fails closed."""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from latet import observe
from latet.bridge.api import STORE_UNAVAILABLE, a_store_not_answering
from latet.bridge.review import MASKED, inline_review
from latet.engine import wellformed
from latet.engine.guard import Unmasked
from latet.engine.lookup import LookupLimitExceeded
from latet.engine.masker import MaskReport
from latet.engine.pipeline import WITHHELD_DUMP, Session
from latet.engine.stored import StoredVault
from latet.engine.types import EntityClass, SlotKind
from latet.engine.vault import MaskingError
from latet.events import apps_event
from latet.gateway import request_policy
from latet.gateway.mediate import Masked, Mediator, ReviewItem
from latet.gateway.recorder import replacement_dicts
from latet.logline import Paced, described
from latet.server.settings import APPS_API
from latet.server.vault import NotRecorded, TooManyCandidates, VaultFull

if TYPE_CHECKING:
    from latet.gateway.app import OnServer

__all__ = ["APPS_API", "APPS_REVIEW_SECONDS", "MOST_TEXTS", "SETTINGS_CHANGED", "Apps", "values_asked"]

log = logging.getLogger(__name__)

MOST_TEXTS = 1000  # texts one call takes at most, and values one forget takes at most
APPS_REVIEW_SECONDS = 30.0  # what the local reviewer is given on a call, when llm_review.budget_ms says nothing (R8)
APPS_SESSION = "apps"  # the key of every call's session, which keeps nothing
# What a text is: written by people (messages, documents), masked as the gateway masks your messages; or data (logs,
# records, a program's output), masked as a tool's output (R2).
KINDS = {"prose": SlotKind.USER_TEXT, "data": SlotKind.TOOL_RESULT}
# What the local reviewer reads of a call before it answers: every text, of either kind, whatever ``llm_review.inline``
# narrows for the gateway's requests, whose other texts it reads after they leave. An application has no later moment.
_INLINE = tuple(kind.value for kind in KINDS.values())
_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]  # each answered here: 405 but POST
NOT_A_KEY = "the applications API takes an API key's token"
NO_LOG = "the unmask could not be written in the administration log, so nothing was restored: try again"
NO_FORGET_LOG = "the forget could not be written in the administration log, so nothing was forgotten: try again"
FAILED = "the applications API could not answer this call: try again"
# A scan, mask or unmask refused because the space's settings were being applied as it came or as it was answered.
SETTINGS_CHANGED = "the settings of this space changed while the call was answered: send it again"
# An unmask whose ``check`` is neither true nor false (400).
CHECK = "check is true or false: true checks each text and answers unrestored, as shown does"
# The operations that read texts by the space's settings, gated by the mark of an apply under way (forget is not).
_UNDER_THE_SETTINGS = frozenset({"scan", "mask", "unmask"})
_WITHHELD = "[withheld by Latet: "


def _error(status: int, words: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"error": words}, status_code=status, headers=headers)


def _object(raw: bytes) -> dict[str, Any] | None:
    """A call's body as a JSON object; None where it is not one (not JSON, nested too deep, another value)."""
    try:
        data = wellformed.loads(raw)
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def _listed(data: dict[str, Any]) -> list[str] | str:
    """The texts of a call's body (``texts``), or the words of its refusal (400), which quote nothing of it."""
    texts = data.get("texts")
    if not isinstance(texts, list) or not all(isinstance(text, str) for text in texts):
        return "texts is a list of texts"
    if not texts:
        return "texts holds one text at least"
    if len(texts) > MOST_TEXTS:
        return f"texts holds {MOST_TEXTS} texts at most: send the others in another call"
    return texts


def _texts(raw: bytes) -> tuple[list[str], SlotKind] | str:
    """In the bridge's thread: the texts of a scan's or a mask's body, and their kind (``prose`` when it says none); or
    the words of its refusal (400), which quote nothing of it."""
    data = _object(raw)
    if data is None:
        return 'the body is a JSON object: {"texts": [text, ...], "kind": "prose" or "data"}'
    texts = _listed(data)
    if isinstance(texts, str):
        return texts
    kind = data.get("kind", "prose")
    if not isinstance(kind, str) or kind not in KINDS:
        return "kind is prose (text people wrote) or data (logs, records, a program's output)"
    return texts, KINDS[kind]


def _unmask_body(raw: bytes) -> tuple[list[str], list[str | None] | None, bool] | str:
    """In the bridge's thread: the texts of an unmask's body, for each the masked text the model was given (``shown``:
    a list as long as ``texts``, each a text or null; None where the body has none), and whether it asks for the checks
    (``check``: true or false, false where the body has none); or the words of its refusal (400), which quote nothing
    of it. A ``kind`` is read by no unmask, and left as it is."""
    data = _object(raw)
    if data is None:
        return 'the body is a JSON object: {"texts": [text, ...], "shown": [masked text or null, ...], "check": true}'
    texts = _listed(data)
    if isinstance(texts, str):
        return texts
    shown = data.get("shown")
    if "shown" in data and (
        not isinstance(shown, list)
        or len(shown) != len(texts)
        or not all(entry is None or isinstance(entry, str) for entry in shown)
    ):
        return "shown is a list as long as texts, each the masked text the model was given or null"
    check = data.get("check", False)
    if not isinstance(check, bool):
        return CHECK
    return texts, shown, check


def values_asked(raw: bytes) -> tuple[list[str]] | str:
    """In the bridge's thread (in the administration's, for its own forget): the values a forget's body names
    (``{"values": [value, ...]}``, ``MOST_TEXTS`` at most, each a text); or the words of its refusal (400), which quote
    nothing of it."""
    try:
        data = wellformed.loads(raw)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        return 'the body is a JSON object: {"values": [value, ...]}'
    values = data.get("values")
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        return "values is a list of the values to forget, each a text"
    if not values:
        return "values holds one value at least"
    if len(values) > MOST_TEXTS:
        return f"values holds {MOST_TEXTS} values at most: send the others in another call"
    return (values,)


def _counts(types: Iterable[str]) -> dict[str, int]:
    return dict(Counter(types))


def _place(etype: str, eclass: EntityClass | str, start: int, end: int) -> dict[str, Any]:
    """A value found or replaced, as an application reads it: its type, its class, where it is."""
    name = eclass.name if isinstance(eclass, EntityClass) else eclass
    return {"type": etype, "class": name.lower(), "start": start, "end": end}


def _unmasked(done: Unmasked) -> dict[str, Any]:
    """In the bridge's thread: a checked unmask's result, as an application reads it: the text restored, how many
    values, how many times a part of a person's fake was put back alone (``restored_parts``: each place counted, so
    not a count of values as ``restored`` is), the places where a fake may still be (``unrestored``, as ``_place``
    gives a value's place, and why: one reason of ``guard.Reason``; type and class "" where none is known, as over a
    text not checked), and ``shown_mismatch`` only where the text holds a fake its entry of ``shown`` does not."""
    places = [{**_place(p.type, p.eclass, p.start, p.end), "reason": p.reason} for p in done.unrestored]
    result: dict[str, Any] = {
        "text": done.text,
        "restored": done.restored,
        "restored_parts": done.restored_parts,
        "unrestored": places,
    }
    if done.shown_mismatch:
        result["shown_mismatch"] = True
    return result


def _counted(done: list[Unmasked], shown: int) -> dict[str, int]:
    """The counts of a checked unmask's entry in the administration log (``apps.unmasked``), never a text: the values
    restored (``restored``), the texts that came with an entry of ``shown`` (``shown``), the values restored by a loose
    match (``loose``), the parts of persons' fakes put back alone (``restored_parts``, each place counted), the places
    answered where a fake may still be (``unrestored``), the texts not read whole (``not_checked``: a `not-checked`
    place among theirs), and those that hold a fake their entry does not (``shown_mismatch``)."""
    return {
        "restored": sum(each.restored for each in done),
        "shown": shown,
        "loose": sum(each.loose for each in done),
        "restored_parts": sum(each.restored_parts for each in done),
        "unrestored": sum(len(each.unrestored) for each in done),
        "not_checked": sum(any(p.reason == "not-checked" for p in each.unrestored) for each in done),
        "shown_mismatch": sum(each.shown_mismatch for each in done),
    }


def _rendered(answer: dict[str, Any]) -> JSONResponse:
    """In the bridge's thread: an answer of texts, rendered there (the event loop every identity shares would wait)."""
    return JSONResponse(answer)


def _withheld_reason(done: Masked) -> str:
    """Why a text Latet withheld in its masking (a tool output past the dump guard) is not answered: its notice's own
    words, which count values and name none."""
    if done.text.startswith(WITHHELD_DUMP):
        return done.text.removeprefix(_WITHHELD).removesuffix("]")
    return "Latet withheld this text"


def _masked_results(out: list[dict[str, Any]], degraded: list[str]) -> tuple[JSONResponse, int, Counter[str], int]:
    """In the bridge's thread: ``mask``'s answer, each text with its replacements' places in the text it answers, or
    why it is not answered (``blocked``: the local reviewer stopped it, or its masking withheld it, the first time or
    once masked again with what the reviewer found), and what ran weaker on the call (``degraded``: a detector's name,
    ``llm-review``), said only when something did; how many values were replaced in the texts answered (every
    replacement); the values masked by type in the texts answered, each value once a call (M8: its vault's entry, as an
    exchange counts each once a conversation; one with no entry, a value redacted, each time); and how many texts were
    not answered."""
    results: list[dict[str, Any]] = []
    replaced = 0
    kinds: Counter[str] = Counter()
    seen: set[str] = set()  # each value once a call (M8), as an exchange counts each once in a conversation
    blocked = 0
    for entry in out:
        done: Masked = entry[MASKED]
        if entry.get("blocked") or done.withheld:
            results.append({"blocked": entry.get("blocked") or _withheld_reason(done)})
            blocked += 1
            continue
        placed = replacement_dicts(done.replacements)
        places = [_place(r["type"], r["class"], r["masked_start"], r["masked_end"]) for r in placed]
        replaced += len(places)
        for r in placed:
            entity = r.get("entity")
            if entity is None or entity not in seen:
                kinds[r["type"]] += 1
                if entity is not None:
                    seen.add(entity)
        results.append({"text": done.text, "replacements": places, "counts": _counts(p["type"] for p in places)})
    answer: dict[str, Any] = {"results": results}
    if degraded:
        answer["degraded"] = sorted(set(degraded))
    return _rendered(answer), replaced, kinds, blocked


@dataclass(frozen=True, slots=True)
class _Answered:
    """A scan's or a mask's answer, and the counts of its ``apps`` event (E4), which the call's endpoint records once
    the answer is given (``Apps._call``): a call whose answer a save began over is refused, and records none."""

    response: Response
    masked: Mapping[str, int] = field(default_factory=dict)
    stopped: int = 0


class Apps:
    """The applications API's routes in an identity's space on a Latet server (the module's words)."""

    def __init__(self, mediator: Mediator, on_server: OnServer) -> None:
        self.mediator = mediator
        self.engine = mediator.engine
        self.on_server = on_server
        self._unanswered = Paced()  # calls answered 503 because a store did not answer, said once a minute
        self._failed = Paced()  # calls that failed otherwise, said once a minute by the error's type
        self._unlogged = Paced()  # unmasks and forgets refused because the administration log did not take them
        self._unrecorded = Paced()  # events not recorded: said once a minute
        self._unsettled = Paced()  # calls refused because the space's settings were being applied, said once a minute
        self._unasked = Paced()  # gated calls refused because their operation never asked ``overtaken``: a fault

    def routes(self) -> list[Route]:
        return [
            Route(f"{APPS_API}/scan", self._call("scan", self.scan), methods=_METHODS),
            Route(f"{APPS_API}/mask", self._call("mask", self.mask), methods=_METHODS),
            Route(f"{APPS_API}/unmask", self._call("unmask", self.unmask, _unmask_body), methods=_METHODS),
            Route(f"{APPS_API}/forget", self._call("forget", self.forget, values_asked), methods=_METHODS),
            Route(APPS_API, self.nowhere, methods=_METHODS),
            Route(f"{APPS_API}/{{rest:path}}", self.nowhere, methods=_METHODS),
        ]

    def _through_the_gate(self, request: Request) -> dict[str, Any] | None:
        """What the token of a call the server's gate handed on may do (``latet.grant``), for this space's identity
        alone: None for a call that did not come so."""
        grant = request.scope.get("latet.grant")
        if request.scope.get("latet.identity") != self.on_server.identity or not isinstance(grant, dict):
            return None
        return grant

    def _call(
        self,
        operation: str,
        work: Callable[..., Awaitable[Response | _Answered]],
        read: Callable[[bytes], tuple[Any, ...] | str] | None = None,
    ) -> Callable[[Request], Awaitable[Response]]:
        """``work`` behind the checks of every call: the gate's grant (403), the method (405), the permission of
        ``operation`` (403), the body (400, read and checked in the bridge's thread by ``read``, ``_texts`` unless
        another is given, whose parts ``work`` is given after the request, the grant and ``overtaken``, which says
        whether an apply of the settings came over the call: 503 then, nothing of it recorded; a gated operation that
        answers without asking it is refused all the same, 503, the gate failing closed); and its failures
        answered: a full vault 507, another masking failure 500, a store that does not answer 503, anything else 500,
        each said in the log by its words when they name no value (a masking failure's), else by the error's type. A
        scan's or a mask's ``apps`` event is recorded once its answer is given, never for one refused."""
        reader = read if read is not None else _texts
        gated = operation in _UNDER_THE_SETTINGS

        async def endpoint(request: Request) -> Response:
            grant = self._through_the_gate(request)
            if grant is None:
                return _error(403, NOT_A_KEY)
            if request.method != "POST":
                return _error(405, "the applications API takes POST", {"allow": "POST"})
            permissions = grant.get("permissions")
            if not isinstance(permissions, list) or operation not in permissions:
                return _error(403, f"this token lacks the {operation} permission")
            try:
                raw = await request.body()
            except ClientDisconnect:  # gone, or its body past the server's limit (answered 413 there): nothing to say
                return Response(status_code=400)
            engine = self.engine
            if gated:  # settings being applied waited for first; refused while they are, or cannot be put back
                await request_policy.settled(engine)
            # The applies begun counted before the mark is looked at: one that begins between the two is under way
            # as the mark is read, or counted over the answer (the second fix round, R4).
            begun = engine.applies
            if gated and engine.applying:
                return self._settings_changed()

            asked = [False]

            def overtaken() -> bool:
                """An apply under way, or begun since the call came: what the call made is not given. ``work`` asks it
                once its texts are read and before anything records it (its count in the metrics, a scan's or a mask's
                ``apps`` event, recorded here as ``work`` returns with nothing awaited between, an unmask's entry in
                the administration log), so that a call refused is recorded nowhere (the 0.12 merge's reviews, L2 and
                L4). Forget is not gated, and never overtaken."""
                asked[0] = True
                return gated and bool(engine.applying or engine.applies != begun)

            try:
                given = await self.mediator.run_bridge(reader, raw)
                if isinstance(given, str):
                    return _error(400, given)
                answer = await work(request, grant, overtaken, *given)
                if gated and not asked[0]:  # fails closed: never answered across a save it did not ask about
                    return self._never_asked(operation)  # nor recorded as answered
                if isinstance(answer, _Answered):  # a scan's or a mask's, given: its event recorded (E4)
                    self._recorded(operation, grant, answer.masked, answer.stopped)
                    return answer.response
                return answer
            except VaultFull as exc:  # nothing of the call is answered, nothing leaves in clear (R9)
                full = f"its limit is {exc.limit} values" if exc.limit is not None else "it holds the most it may"
                return _error(507, f"this API key's vault is full: {full}; latet server keys limit raises it")
            except (TooManyCandidates, LookupLimitExceeded) as exc:  # nothing of it masked or restored; no value named
                return _error(422, str(exc))
            except MaskingError as exc:  # its words name no value, as the bridge's
                # The vault's store, asked for the values a text may hold, did not answer (``StoredVault``): as below.
                if exc.__cause__ is not None and a_store_not_answering(exc.__cause__):
                    return self._not_answering(exc.__cause__)
                log.error("an applications API call failed: %s", exc)
                return _error(500, f"masking failed: {exc}")
            except Exception as exc:  # by its type alone: a driver's words, or a traceback, can quote a text
                if a_store_not_answering(exc):
                    return self._not_answering(exc)
                if count := self._failed.due():
                    many = f" ({count} since the line before)" if count > 1 else ""
                    log.error("an applications API call failed (%s)%s", described(exc), many)
                return _error(500, FAILED)

        return endpoint

    def _settings_changed(self) -> Response:
        """A call refused because the space's settings were being applied (or could not be put back): 503, in fixed
        words, said in the log once a minute."""
        if count := self._unsettled.due():
            many = f" ({count} since the line before)" if count > 1 else ""
            log.warning("an applications API call was answered 503: the space's settings were being applied%s", many)
        return _error(503, SETTINGS_CHANGED)

    def _never_asked(self, operation: str) -> Response:
        """A gated operation that answered without asking whether an apply came over it (``overtaken``), a fault of
        Latet's own: refused as one an apply came over (503, in the same fixed words), whether one did or not, so that
        nothing is answered across a save unchecked; said in the log once a minute, with the operation's name (the
        review of the 0.12.1 minors, L2)."""
        if count := self._unasked.due():
            many = f" ({count} since the line before)" if count > 1 else ""
            log.error(
                "an applications API call was refused: its operation (%s) never asked whether the space's settings "
                "changed over it%s",
                operation,
                many,
            )
        return _error(503, SETTINGS_CHANGED)

    def _not_answering(self, exc: BaseException) -> Response:
        """A call a store did not answer: 503, said in the log once a minute by the error's type."""
        if count := self._unanswered.due():
            many = f" ({count} since the line before)" if count > 1 else ""
            said = "an applications API call was answered 503: a store did not answer (%s)%s"
            log.warning(said, described(exc), many)
        return _error(503, STORE_UNAVAILABLE)

    async def nowhere(self, request: Request) -> Response:
        """Another path under the prefix: 404, once the call is known to have come through the gate."""
        if self._through_the_gate(request) is None:
            return _error(403, NOT_A_KEY)
        return _error(404, "there is no such route in the applications API")

    async def scan(
        self,
        request: Request,
        grant: dict[str, Any],
        overtaken: Callable[[], bool],
        texts: list[str],
        kind: SlotKind,
    ) -> Response | _Answered:
        """``{texts, kind?}`` → ``{results: [{findings: [{type, class, start, end}], counts}]}``: counted in the
        metrics and its ``apps`` event recorded once it is given, never when an apply came over it (503)."""
        answer, found = await self.mediator.run_bridge(self._scan, texts, kind)
        if overtaken():
            return self._settings_changed()
        observe.apps("scan", len(texts), found)
        return _Answered(answer)  # its event the call alone: a scan masks nothing, and what it found is the caller's

    def _scan(self, texts: list[str], kind: SlotKind) -> tuple[JSONResponse, int]:
        """In the bridge's thread: where the space's rules find values in each text, by the rules ``mask`` masks it by,
        with nothing kept (``Engine.find``). The values the texts may hold are brought into memory first, in one call
        to the vault's store for all of them (``Vault.prefetch``), and held while they are read; the call's lines are
        read as one text (``Masker.joined``), each answered with what was found in it."""
        session = Session(APPS_SESSION, kept=False)
        results: list[dict[str, Any]] = []
        found = 0
        vault = self.engine.vault
        with vault.holding(scoped=True):
            for attempt in range(2):
                results, found = [], 0
                vault.prefetch(texts)
                with self.mediator._masker(session).joined(texts, kind):
                    for text in texts:
                        spans = self.engine.find(text, kind, session)
                        found += len(spans)
                        findings = [_place(s.etype, s.eclass, s.start, s.end) for s in spans]
                        results.append({"findings": findings, "counts": _counts(s.etype for s in spans)})
                refresh = getattr(vault, "refresh", None)
                if attempt or refresh is None or not refresh(anew=True):
                    break  # one final counter boundary; continuous writers cannot make an unbounded retry
        return _rendered({"results": results}), found

    async def mask(
        self,
        request: Request,
        grant: dict[str, Any],
        overtaken: Callable[[], bool],
        texts: list[str],
        kind: SlotKind,
    ) -> Response | _Answered:
        """``{texts, kind?}`` → ``{results: [{text, replacements: [{type, class, start, end}], counts}], degraded?}``,
        a result ``{blocked}`` for a text the local reviewer or the dump guard stopped, and ``degraded`` the names of
        what ran weaker on the call (a detector that did not read a text, a review that did not end), when something
        did. The local reviewer reads every text, of either kind, within ``llm_review.budget_ms``, else
        ``APPS_REVIEW_SECONDS`` (R8), and nothing of them later; the Live Reviewer never holds them. Counted in the
        metrics and its ``apps`` event recorded once it is given, never when an apply came over it (503)."""
        session, out, reviews, degraded = await self.mediator.run_bridge(self._mask, texts, kind)
        if reviews:
            degraded = await inline_review(
                self.mediator, session, reviews, out, degraded, budget_s=APPS_REVIEW_SECONDS, background=False
            )
        answer, replaced, kinds, blocked = await self.mediator.run_bridge(_masked_results, out, degraded)
        if overtaken():
            return self._settings_changed()
        observe.apps("mask", len(texts), replaced)
        return _Answered(answer, kinds, blocked)

    def _recorded(self, operation: str, grant: Mapping[str, Any], masked: Mapping[str, int], stopped: int) -> None:
        """The call's ``apps`` event, for a server's Enterprise Edition (R7): the key, its token's id, the values a mask
        masked by type and the texts it did not answer; never a text. Never raises, and never waits: the call is
        answered whatever its event does. Unmask and forget record none: the administration log has each."""
        record = self.on_server.record
        if record is None:
            return
        try:
            # The token as the gate names it: anything but its id (``t_...``) is refused by ``apps_event``, and a grant
            # that names none is refused here, never an event left without it in silence nor one with something else.
            token = grant.get("token")
            if not isinstance(token, str) or not token:
                raise ValueError("the gate's grant names no token")
            event = apps_event(operation, identity=self.on_server.identity, token=token, masked=masked, stopped=stopped)
            record(event)
        except Exception as exc:  # by its type: its words could quote what it was given
            if count := self._unrecorded.due():
                many = f" ({count} since the line before)" if count > 1 else ""
                log.warning("an applications API call's event was not recorded (%s)%s", described(exc), many)

    def _mask(
        self, texts: list[str], kind: SlotKind
    ) -> tuple[Session, list[dict[str, Any]], list[ReviewItem], list[str]]:
        """In the bridge's thread: each text masked as one text, a value found in it taken as real whatever it is (the
        space's own fakes too), then those a later text made stale masked again (``settle``); what the local reviewer is
        to read of them, and what ran weaker (``MaskReport.degraded``). The values the texts may hold are brought into
        memory first, in one call to the vault's store for all of them (``Vault.prefetch``), and held while they are
        masked: a value found once is masked for ever. The call's lines are read as one text (``Masker.joined``), each
        masked with what was found in it; a text masked again (``settle``) is read alone."""
        session = Session(APPS_SESSION, kept=False)  # a new one each call: it holds what it was shown in its memory
        report = MaskReport()
        config = self.mediator.review_config(session)
        if config is not None:  # what the gateway's requests do not wait for is reviewed after; an application's, now
            config = config.model_copy(update={"inline": list(_INLINE)})  # a list of its own, each call
        masker = self.mediator._masker(session)
        vault = self.engine.vault
        with vault.holding(scoped=True):
            vault.prefetch(texts)
            call = self.mediator.call()
            unread = [text for text in texts if not self.engine.cached(text, kind, session, keep_surrogates=False)]
            with masker.joined(unread, kind, report):
                done = [
                    self.mediator.mask_value(
                        text, kind, session, report, keep_surrogates=False, call=call, as_text=True
                    )
                    for text in texts
                ]
            self.mediator.settle(call)  # a text masked before a later one of the call taught the vault a value in it
        out: list[dict[str, Any]] = []
        reviews: list[ReviewItem] = []
        for index, masked in enumerate(done):
            out.append({"text": masked.text, "count": len(masked.replacements), MASKED: masked})
            if config is not None:
                review = self.mediator.review_item(config, masker, index, kind, masked)
                if review is not None:
                    reviews.append(review)
        return session, out, reviews, sorted(set(report.degraded))

    async def unmask(
        self,
        request: Request,
        grant: dict[str, Any],
        overtaken: Callable[[], bool],
        texts: list[str],
        shown: list[str | None] | None,
        check: bool,
    ) -> Response:
        """``{texts, shown?, check?}`` → ``{results: [{text, restored, restored_parts?, unrestored?,
        shown_mismatch?}]}``: every fake of the space's vault in each text restored, and how many values. Checked where
        the call asks for it (``shown``, or ``check`` true) or its key's administrator turned ``check_every_unmask`` on
        (the grant says so, ``Identity``'s): the fakes a model wrote in another layout restored too where it is safe,
        how many times a part of a person's fake came back alone (``restored_parts``, each place counted), where a fake
        may still be answered (``unrestored``: type, class, where, and why; never a text) and, where the text holds a
        fake its entry of ``shown`` does not, ``shown_mismatch`` (``Engine.unmask_checked``). Otherwise today's exact
        restore at its speed (``Engine.unmask``), each result its text and how many values, as 0.17 answered
        (notes/leftover-fakes-design.md, "Revision of 2026-12-09", items 4 and 19). Written in the administration log
        before the answer is made (``apps.unmasked``: the token, how many texts and values, the counts of ``_counted``
        where it was checked, the client's address; never a text or a value). A log that does not take it refuses the
        call (503), nothing restored in it.

        The texts are restored in the bridge's thread, the entry written in the server's log threads (``audit``),
        where it waits on the log's chain, one entry at a time for the whole server, with the bridge's thread free for
        the space's other calls meanwhile; then the answer is rendered in the bridge's thread (Ruling T5a).

        An apply that came over the texts as they were restored refuses the call (503) before its entry is written, so
        the log holds only unmasks that were given, and a retry is written once (the 0.12 merge's reviews, L2). Once
        the entry is written the call is answered, even when an apply begins meanwhile: its texts were restored under
        settings whole, before that apply began."""
        client = request.scope.get("client")
        address = str(client[0]) if client else None
        checked = shown is not None or check or grant.get("check_every_unmask") is True
        results, counts = await self.mediator.run_bridge(self._unmask, texts, shown, checked)
        if overtaken():  # restored as the settings were changing: not given, nor written in the log
            return self._settings_changed()
        details = {"token": str(grant.get("token")), "texts": len(texts), **counts}
        try:
            if self.on_server.audit is None:
                raise RuntimeError("this space has no administration log")
            await self.on_server.audit("apps.unmasked", details, address)
        except Exception as exc:  # by its type alone: a driver's words can name an address
            if count := self._unlogged.due():
                many = f" ({count} since the line before)" if count > 1 else ""
                log.error(
                    "an unmask was refused: the administration log did not take its entry (%s)%s", described(exc), many
                )
            return _error(503, NO_LOG)
        answer = await self.mediator.run_bridge(_rendered, {"results": results})
        observe.apps("unmask", len(texts), counts["restored"])
        return answer

    def _unmask(
        self, texts: list[str], shown: list[str | None] | None, checked: bool
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        """In the bridge's thread: the texts restored, checked where the call asks for the checks (``checked``,
        ``_checked``) and otherwise as 0.17 restored them (``_restored``), as an application reads them, and the counts
        of the call's entry in the administration log."""
        if checked:
            return self._checked(texts, shown)
        return self._restored(texts)

    def _restored(self, texts: list[str]) -> tuple[list[dict[str, Any]], dict[str, int]]:
        """In the bridge's thread: the texts restored (``Engine.unmask``), each with how many values, and the counts of
        the call's entry (``restored``), what 0.17 answered and wrote: nothing restored from another layout, nothing
        checked. The fakes the texts may hold are asked for first, in one call to the vault's store for all of them
        (``Vault.prefetch_fakes``), and nothing of a check (``_loose_read``) or of the values the texts' words name;
        where the store changed during the call, all of it is read again once, with a budget of its own
        (``refresh(anew=True)``, Ruling R31)."""
        results: list[dict[str, Any]] = []
        restored = 0
        vault = self.engine.vault
        with vault.holding():
            for attempt in range(2):
                results, restored = [], 0
                vault.prefetch_fakes(texts)
                for text in texts:
                    found, count = self.engine.unmask(text)
                    restored += count
                    results.append({"text": found, "restored": count})
                refresh = getattr(vault, "refresh", None)
                if attempt or refresh is None or not refresh(anew=True):
                    break
        return results, {"restored": restored}

    def _checked(self, texts: list[str], shown: list[str | None] | None) -> tuple[list[dict[str, Any]], dict[str, int]]:
        """In the bridge's thread: the texts restored and checked (``Engine.unmask_checked``), each with its entry of
        ``shown`` (the masked text the model was given, or None), as an application reads them (``_unmasked``), and the
        counts of the call's entry in the administration log (``_counted``). Asked of the vault's store first, once for
        all the texts: the fakes the texts and the entries given may hold (``Vault.prefetch_fakes``), with what a check
        of them reads, the values the runs a fake's loose key claims hold among it (``Masker.known_in``, never the
        values of every word of the texts: plan 2's Task 1); a text, or an entry (an empty one has nothing to read),
        the store was not asked about is never read whole (``Vault.covered``), and answered not checked. Each text is
        handed on with its own entry right after it: what a check reads is read in that order, so that where the
        call's share of it runs out (``LookupBudget.loose_cut``) the texts before, each with its entry, are read whole
        and checked (Ruling R30). Where the store changed during the call (another call of the key kept a value), all
        of it is read again once, with a budget of its own (``refresh(anew=True)``, Ruling R31): the answers are the
        second attempt's."""
        entries = shown if shown is not None else [None] * len(texts)
        given = [entry for entry in entries if entry is not None]
        paired = [
            each for text, entry in zip(texts, entries, strict=True) for each in (text, entry) if each is not None
        ]
        done: list[Unmasked] = []
        vault = self.engine.vault
        with vault.holding():
            for attempt in range(2):
                vault.prefetch_fakes(paired)
                done = [self.engine.unmask_checked(text, entry) for text, entry in zip(texts, entries, strict=True)]
                refresh = getattr(vault, "refresh", None)
                if attempt or refresh is None or not refresh(anew=True):
                    break
        return [_unmasked(each) for each in done], _counted(done, len(given))

    async def forget(
        self, request: Request, grant: dict[str, Any], overtaken: Callable[[], bool], values: list[str]
    ) -> Response:
        """``{values}`` → ``{forgotten, unknown}``: each value, found exactly as it is given (another case, another
        written form is another value, as the vault keeps it), taken out of the space's vault with everything that names
        it and the local reviewer's remembered answers that found it, and how many of the values (each counted once)
        the vault did not hold (Task 11b). Written in the administration log in the same transaction, before the answer
        is made (``apps.forgotten``: the token, how many values, how many forgotten and not held, the client's address;
        never a value), in the server's log threads (``OnServer.forget``): a log that does not take it forgets nothing
        (503). Then out of the space's memory, in the bridge's thread: its working set (``StoredVault.forgotten``) and
        the texts its engine masked before, which may hold their fakes; the other instances drop them as they hear of
        it (``spaces._forget``). An apply of the settings does not gate it: ``overtaken`` is never true here."""
        client = request.scope.get("client")
        address = str(client[0]) if client else None
        if self.on_server.forget is None:
            raise RuntimeError("this space cannot forget values")  # by its type: 500
        details = {"token": str(grant.get("token")), "values": len(values)}
        try:
            ids, unknown, generation = await self.on_server.forget(values, details, address)
        except NotRecorded as exc:
            if count := self._unlogged.due():
                many = f" ({count} since the line before)" if count > 1 else ""
                log.error("a forget was refused: the administration log did not take its entry (%s)%s", exc, many)
            return _error(503, NO_FORGET_LOG)
        await self.mediator.run_bridge(self._forgotten, ids, generation, values)
        observe.apps("forget", len(values), len(ids))
        return JSONResponse({"forgotten": len(ids), "unknown": unknown})

    def _forgotten(self, ids: list[str], generation: int | None, values: list[str]) -> None:
        """In the bridge's thread: the values its store forgot out of the space's memory (an API key's working set at
        once, with the generation its new fakes are drawn in from then on, ``StoredVault.forgotten``; another vault one
        by one), the local reviewer's answers remembered in memory that found one of ``values`` (review 11b's N3), and
        the texts its engine masked before dropped, held values or not: one may hold a fake of theirs; and what the last
        step of masking read that held one (``Engine.forgotten``: nothing is kept after a Forget)."""
        vault = self.engine.vault
        if isinstance(vault, StoredVault):
            vault.forgotten(ids, generation)
            if self.mediator.reviewer is not None:
                self.mediator.reviewer.forget_answers(values)
        else:
            for entity_id in ids:
                vault.forget(entity_id)
        self.engine.rules_changed()
        self.engine.forgotten(ids)
