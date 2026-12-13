"""The approved new parts and their cards, as the gateway, the dashboard's API and a server talk to them
(``notes/unknown-values-design.md`` §3 to §5): ``NewParts``, one object over one backend (a computer's
``state.local.LocalParts``; a server's space's ``server.space_parts.PgParts``, and the company's from Task 14).

It keeps the approvals as one immutable index (``approved``, ``approved_parts.ApprovedParts``), read again from the
backend whenever its counter moves (``refresh``): a request's parts are looked up in it when the request is judged
(``admission``) and its approvals vetted again at every send (``vetted``), by the time its stored records are read by
(``Forwarder.exception_fresh``: a server's database clock). It opens and joins the cards of a request whose parts wait
(``blocked``, ``cards.CardBook``), and decides, revokes, refuses for oneself and renews. A write that narrows (a
revoke, a refusal for oneself, the approvals a release declares, moved at the first read, and those let go by
``refresh``) tells ``changed`` once it is done (on a computer
``Mediator.live_changed``, which moves the content epoch so that no body verified before it is reused); one that
widens (a card approved, a renewal) only reads the approvals again, so that a request in flight, one you have just
answered in the Live Reviewer included, is not refused for it (Ruling R28). Another process's write reaches it through
the backend's counter (on a server, read with the database's clock before each request and frame is judged:
``Spaces.exceptions_fresh``, which reads the cards again too, ``refresh(cards=True)``): what it narrows tells
``changed`` as it is read, what widens only reads again. None touches the settings or the routes: no
``apply_config``, no rules version, no WebSocket ended (§5).

Who decides a requester's cards comes from ``routing`` (``self``: the person, every computer's and, on a server
without central approvals, each person's; ``administration`` for an API key there; ``security`` or a key's
``controllers`` with Latet Enterprise, Task 14); a requester's own approvals count only while they
decide on theirs (``own_counts``), the company's only while ``company_counts`` says they apply, and never for a
destination of the requester's own.

With Latet Enterprise each space's ``NewParts`` is given the company's (``company``: one for every space of an
instance, over ``ee.new_parts.CompanyParts``): a request whose cards go to the security team opens or joins the
company's card (a destination of the requester's own: a card of theirs the security team decides for them alone), its
parts are looked up among the company's approvals after the requester's own, and the requester's list and revokes
reach the company's approvals that are theirs to see. Every request a space blocks there is first written in the
company's record of who met each company field (its ``met``, a ``state.protocols.MetRecord``:
``notes/company-met-record-design.md`` §5.2), whatever follows and whoever decides its cards, before it is answered; and
so is every request an approval of the requester's own lets through, before it is sent (``passed``, the addendum's
A.3)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal, cast

from latet.gateway import declared_parts
from latet.gateway.approved_parts import (
    APPROVAL_DAYS,
    ApprovedPart,
    ApprovedParts,
    Destination,
    Issuer,
    NotRenewable,
    NotWeighed,
    PartsAdmission,
    PartsScope,
    Weighed,
    WeighedApart,
    approval_state,
    issued_counts,
    renewable,
)
from latet.gateway.cards import (
    DEFAULT_LIMITS,
    Allowed,
    AnyTextChosen,
    Blocked,
    Card,
    CardBook,
    CardLimits,
    CardNotYours,
    CardView,
    Decided,
    PartKey,
    Recheck,
    RefusedPart,
    SharedHour,
    Tally,
    WaitingFor,
    Weighing,
    days_after,
)
from latet.gateway.new_parts import NewPart

if TYPE_CHECKING:
    from latet.gateway.mediate import Mediator
    from latet.state.protocols import MetRecord, PartsBackend

log = logging.getLogger(__name__)

# How long an approval that ended, was revoked or was declared stays listed (its state shown) before ``refresh`` lets
# it go.
KEPT_AFTER = timedelta(days=30)
# The parts of one request a card takes at most: the coverage ledger bounds a request's new members' texts (4096), a
# card's sealed record and its tallies are bounded here, a request past it answered as one no card could be opened for.
PARTS_MOST = 64
_DECIDERS: frozenset[str] = frozenset({"security", "administration", "controllers"})
# Who issues a person's own approvals (``approved_parts``' R24 classes): only they renew what they issued.
_OWN_ISSUERS = frozenset({"person", "owner"})
_RECHECK = "new-parts|recheck"  # the conversation a part's re-check is read in: never recorded, so never sent before


def _indices(given: object) -> list[int] | None:
    """A list of a card's parts' indices, each once and at most ``PARTS_MOST`` of them; None for anything else."""
    if (
        type(given) is not list
        or len(given) > PARTS_MOST
        or any(type(index) is not int or index < 0 for index in given)
        or len(set(given)) != len(given)
    ):
        return None
    return given


def chosen_parts(data: dict[str, Any]) -> tuple[bool, list[int] | None, list[int] | None] | None:
    """A card's decision as its body says it (``{action: "approve" | "refuse", parts?: [int], any_text?: [int]}``):
    whether it approves, the parts chosen (None: all of them), and those of them approved as any text there (design
    §4a; None: none). None for a body that says neither, or whose parts are not indices. Raises ``AnyTextChosen`` for
    an ``any_text`` that is not a list of indices, each once, among the parts chosen where they are named, or given
    with a refusal: whether each is a new field whose value is a string is the card's to say (``CardBook.decide``)."""
    action, parts, wide = data.get("action"), data.get("parts"), data.get("any_text")
    if action not in ("approve", "refuse"):
        return None
    if parts is not None and (_indices(parts) is None or not parts):
        return None
    if wide is not None:
        if _indices(wide) is None or (wide and action != "approve"):
            raise AnyTextChosen()
        if parts is not None and not set(wide) <= set(parts):
            raise AnyTextChosen()
    return action == "approve", parts, wide


class NewParts:
    """The approvals and cards of one backend. ``clock``: the time cards are opened and decided at and approvals
    pruned by (aware; a computer's, a server's database clock). ``changed``: told after each write that narrows.
    ``routing``: whom a requester's cards wait for (``self``, ``security``, ``administration``, ``controllers``).
    ``company_counts``: whether the company's approvals apply now (Latet Enterprise's licence state; never on a
    computer). ``recheck``: of a card's parts, those no detector stops now, read with the requester's rules and vault
    (``cards.Recheck``; ``detectors_recheck`` on a computer). ``kind``: the kind of scope a requester's own cards and
    approvals are of (a person's ``identity``, or an API key's ``key``). ``company``: the company's approvals and cards
    (Latet Enterprise's, on a server; None everywhere else). ``reached``: told in place of ``changed`` whom a narrowing
    reaches (the identities whose requests it can stop; None: everyone), for approvals many identities share (the
    company's): an approval of a person's own reaches them alone, a refusal for oneself whoever refused. ``met``: the
    record of who met each company field (``state.protocols.MetRecord``), the company's alone (Latet Enterprise's;
    None everywhere else), which each space's blocked requests write (``blocked``), and those an approval of the
    requester's own lets through (``passed``). ``shared_hour``: the new cards each requester opened in the hour on every
    instance of a server (``cards.SharedHour``), weighed beside its card book's own count; None on a computer."""

    def __init__(
        self,
        backend: PartsBackend,
        *,
        clock: Callable[[], datetime],
        changed: Callable[[], None],
        routing: Callable[[str], str] = lambda _: "self",
        company_counts: Callable[[], bool] = lambda: False,
        recheck: Recheck,
        limits: CardLimits = DEFAULT_LIMITS,
        kind: Literal["identity", "key"] = "identity",
        company: NewParts | None = None,
        reached: Callable[[frozenset[str] | None], None] | None = None,
        met: MetRecord | None = None,
        shared_hour: SharedHour | None = None,
    ) -> None:
        self._backend = backend
        self.company = company
        self.met = met
        self._reached = reached
        self._clock = clock
        self._changed = changed
        self.routing = routing
        self.company_counts = company_counts
        self._recheck = recheck
        self.kind: Literal["identity", "key"] = kind
        # Nothing read yet: it admits nothing until ``refresh`` (``ready``) reads what is kept.
        self.approved = ApprovedParts((), version=-1)
        self.cards = CardBook(backend, clock=clock, limits=limits, routing=self._waits_for, shared_hour=shared_hour)
        self._loaded = False
        self._reading = asyncio.Lock()

    def __repr__(self) -> str:
        return f"NewParts(approved={len(self.approved)}, version={self.approved.version}, loaded={self._loaded})"

    @property
    def backend(self) -> PartsBackend:
        """What its approvals and cards are kept in."""
        return self._backend

    def now(self) -> datetime:
        """The time its cards are opened and decided at, and its approvals' states are said by (the dashboard's list):
        a computer's clock; a server's database clock, as its space last read it."""
        return self._clock()

    # --- who decides --------------------------------------------------------------------------------------------------

    def own_counts(self, requester: str) -> bool:
        """Whether ``requester``'s own approvals count: only while they decide on their own cards (design §4)."""
        return self.routing(requester) == "self"

    def security(self, requester: str) -> bool:
        """Whether ``requester``'s cards go to the security team (central approvals): what the waiting words say."""
        return self.routing(requester) == "security"

    def waits_for(self, requester: str) -> WaitingFor:
        """Whom ``requester``'s own cards wait for (``you``, the security team, the administration, a key's
        controllers): what the waiting words say."""
        return self._waits_for(self.scope_of(requester))

    def _waits_for(self, scope: PartsScope) -> WaitingFor:
        """Whom a scope's cards wait for: the company's, its security team; a person's or a key's, as ``routing`` says
        of its owner (``self``: that person, ``you``). Anything else waits for the security team, whom no person is."""
        if scope.kind == "company":
            return "security"
        found = self.routing(scope.owner)
        if found == "self":
            return "you"
        return cast(WaitingFor, found) if found in _DECIDERS else "security"

    def scope_of(self, requester: str) -> PartsScope:
        """The scope of ``requester``'s own cards and approvals."""
        return PartsScope(self.kind, requester)

    # --- judged at the send -------------------------------------------------------------------------------------------

    def _counts(self, requester: str) -> tuple[bool, bool]:
        # A company's approval never applies to a destination of the requester's own, even one of a shared name (§4):
        # ``own`` says so to the index, which still counts there what the security team approved for that person.
        return self.own_counts(requester), self.company_counts()

    def _shares(self, requester: str) -> bool:
        """Whether the company's cards and approvals are this requester's to see: their cards go to the security team
        (central approvals), and a company is there to keep them."""
        return self.company is not None and self.security(requester)

    def admission(
        self,
        parts: Iterable[NewPart],
        *,
        requester: str,
        destination: Destination,
        profile: str,
        now: datetime,
        own: bool = False,
    ) -> PartsAdmission:
        """What the approvals held now make of ``parts`` of ``requester``'s request to ``destination`` under
        ``profile``, at ``now`` (the time its stored records are read by): the approvals it uses, and the parts none
        admits. ``own``: a destination of the requester's own, where no company approval applies. The requester's own
        approvals first, then those the company keeps (Latet Enterprise: the company's, and those its security team
        made for this requester alone), each of which the decision names as the company's, the security team's
        (``approved-company``). Each part admitted is given with the approval that admitted it, the requester's own
        list's first (``PartsAdmission.admitted``)."""
        own_counts, company_counts = self._counts(requester)
        where = {"requester": requester, "destination": destination, "profile": profile, "now": now, "own": own}
        found = self.approved.admits(parts, own_counts=own_counts, company_counts=company_counts, **where)
        if self.company is None or not found.missing:
            return found
        more = self.company.approved.admits(found.missing, own_counts=False, company_counts=company_counts, **where)
        return PartsAdmission(
            found.approvals,
            (*found.company, *more.approvals, *more.company),
            more.missing,
            (*found.admitted, *more.admitted),
        )

    def grants(self, row: ApprovedPart, requester: str) -> bool:
        """Whether ``row`` counts for ``requester`` by whose it is and who issued it, its state and time apart
        (``approved_parts.issued_counts``): a person's own approval grants nothing while their cards go elsewhere."""
        own_counts, company_counts = self._counts(requester)
        return issued_counts(row, requester, own_counts=own_counts, company_counts=company_counts)

    def vetted(self, ids: Iterable[str], *, requester: str, now: datetime, own: bool = False) -> bool:
        """Whether each approval of ``ids`` a decision used still counts for ``requester`` at ``now``: read at every
        send and after every wait, so that a revoke, a refusal for oneself, a suspension or an end stops it. Each is
        looked up where it is kept: among the requester's own, else the company's."""
        own_counts, company_counts = self._counts(requester)
        mine = [approval for approval in ids if self.approved.get(approval) is not None]
        others = [approval for approval in ids if self.approved.get(approval) is None]
        where = {"requester": requester, "now": now, "company_counts": company_counts, "own": own}
        if not self.approved.vetted(mine, own_counts=own_counts, **where):
            return False
        if not others:
            return True
        return self.company is not None and self.company.approved.vetted(others, own_counts=False, **where)

    async def ready(self) -> None:
        """The approvals kept read once (``refresh``), before the first request is judged by them; the company's too."""
        if not self._loaded:
            await self.refresh()
        if self.company is not None:
            await self.company.ready()

    async def refresh(self, *, cards: bool = False) -> bool:
        """The approvals read again from the backend, the index rebuilt where its counter moved. Before the index is
        built, each through the backend's own write, so that the counter binding holds, and each telling ``changed``
        (it narrows): those that ended, were revoked or were declared more than ``KEPT_AFTER`` ago are let go
        (``prune``); then, at the first read (a start of Latet: a computer's, a space built on a server, an instance's
        company's), the approvals this release declares (``declared_parts.DECLARED``: one by value of exactly that
        part) move to ``declared`` (``declare``), each granting nothing from then on and ending then, ``changed`` told
        whom they reached. Rows that grant less than the index held (another process's revoke, refusal for oneself,
        suspension, declaration or earlier end, read here) tell ``changed`` too, once the index holds them, so that no
        body verified before them is reused; rows that only widen tell nothing (Ruling R28). ``cards``: where the
        counter moved, the cards are read again as well at their next use (a server's space, whose cards other
        instances write: ``CardBook.reread``). True where the index changed."""
        async with self._reading:
            rows, counter = await self._backend.load()
            before = self._clock() - KEPT_AFTER
            if any(row.ends < before for row in rows):
                try:
                    await self._backend.prune(before)
                finally:
                    self._tell(frozenset())  # what ended a month ago lets nothing through: it reaches nobody
                rows, counter = await self._backend.load()
            if not self._loaded:  # after the prune: an approval let go is never declared, nor logged so
                declared = declared_parts.DECLARED  # read here: a test gives its own
                moving = [row for row in rows if declared_parts.declaring(row, declared) is not None]
                if moving:
                    try:
                        await self._backend.declare(declared, actor=declared_parts.ACTOR)
                    finally:
                        self._tell(_reach(moving))
                    rows, counter = await self._backend.load()
            changed = not self._loaded or counter != self.approved.version
            if changed:
                narrowed, whom = _narrowed(self.approved.rows, rows, now=self._clock())
                self.approved = ApprovedParts(rows, version=counter)
                if narrowed:
                    self._tell(whom)
                if cards:
                    await self.cards.reread(counter)
            self._loaded = True
            return changed

    # --- a request that waits -----------------------------------------------------------------------------------------

    async def blocked(
        self,
        parts: Sequence[NewPart],
        *,
        requester: str,
        destination: Destination,
        profile: str,
        label: str,
        examples: Mapping[PartKey, str] | None = None,
        own: bool = False,
    ) -> tuple[Blocked, str | None]:
        """A request of ``requester`` whose ``parts`` wait (those no approval admits): the card of its exact set
        opened or joined (``waiting``), a part's refused record that lasts (``refused``), with the id, or no card
        opened (``limit``: past ``PARTS_MOST`` parts, ``request``, or ``CardBook.blocked``'s own bounds, ``hour`` or
        ``full``), with its cause (``cards.LimitCause``). ``examples``: its IDs and cache keys as sent, by part, of
        which a card keeps the cut alone (``cards.cut_example``). Where the requester's cards go to the security team
        (Latet Enterprise), the company's card: of the company's own scope for a built-in or shared destination, whose
        approval covers every person and key; of the requester's own scope for a destination of theirs (``own``),
        decided for them alone.

        First, before anything else is decided about it, where the company keeps a record of who met each company field
        (its ``met``, Latet Enterprise's): that the requester met each of its parts, all of them (the request too large
        included), under the scope the company's card of it would have, whoever decides the requester's cards now (the
        security team, the person, a key's controllers, the administration), so that every outcome leaves the same trace
        and central approvals turned on later find the meetings of the last 30 days. Awaited before the request is
        answered. A record that fails all the same, against its word (``MetRecord.meet`` never raises), is logged by its
        exception's type alone, and the request is answered as it would be: that meeting is lost, never the answer."""
        company = self.company
        if company is not None and company.met is not None:
            try:
                await company.met.meet(
                    parts,
                    requester=requester,
                    kind=self.kind,
                    scope=self.scope_of(requester) if own else PartsScope("company", ""),
                    destination=destination,
                    profile=profile,
                )
            except Exception as exc:  # its words are the record's, which may name the database: its type alone
                log.warning("the record of who met a new part could not be written (%s)", type(exc).__name__)
        if len({part.key() for part in parts}) > PARTS_MOST:
            return "limit", "request"
        if self.company is not None and self._shares(requester):
            return await self.company.cards.blocked(
                parts,
                requester=requester,
                scope=self.scope_of(requester) if own else PartsScope("company", ""),
                destination=destination,
                profile=profile,
                label=label,
                examples=examples,
            )
        return await self.cards.blocked(
            parts,
            requester=requester,
            scope=self.scope_of(requester),
            destination=destination,
            profile=profile,
            label=label,
            examples=examples,
        )

    # --- a request that passes ----------------------------------------------------------------------------------------

    async def passed(
        self,
        admission: PartsAdmission,
        *,
        requester: str,
        destination: Destination,
        profile: str,
        own: bool = False,
    ) -> None:
        """A request of ``requester`` to ``destination`` under ``profile`` that approvals let through (``admission``,
        what its decision was made with), given to the company's record of who met each company field before it is sent,
        where the company keeps one (its ``met``, Latet Enterprise's: the addendum's A.3 of
        ``notes/company-met-record-design.md``): each part an approval of the requester's own scope admitted, whoever
        issued it (the requester, the security team for them alone, a key's controllers, the administration). Which
        approval that is comes from the approval's own scope, looked up among the requester's approvals, else the
        company's, never from the list that keeps it (the company's also keeps the security team's approvals for one
        person alone). A part goes by its value, or by its field where its approval is of any text, whose values vary; a
        part a company approval admitted goes nowhere, since everyone may send it, and a request with no part left asks
        nothing. Under the scope the company's card of it would have, as ``blocked`` gives it: the company's, or the
        requester's own for a destination of theirs (``own``).

        Awaited before the request is sent, with no bound on the wait, which would let a decider who stalls the record
        pass unrecorded; the approvals are vetted again after it (``vetted``, at every send), so that a revoke meanwhile
        still stops the request. A record that fails all the same, against its word (``MetRecord.passed`` never raises),
        is logged by its exception's type alone, and the request is sent as it would be: that meeting is lost, never the
        request."""
        company = self.company
        if company is None or company.met is None:
            return
        values: list[NewPart] = []
        fields: list[NewPart] = []
        for part, approval in admission.admitted:
            row = self.approved.get(approval)
            if row is None:
                row = company.approved.get(approval)
            if row is None or row.scope.kind == "company":
                continue
            (fields if row.any_text else values).append(part)
        if not values and not fields:
            return
        try:
            await company.met.passed(
                values,
                fields,
                requester=requester,
                kind=self.kind,
                scope=self.scope_of(requester) if own else PartsScope("company", ""),
                destination=destination,
                profile=profile,
            )
        except Exception as exc:  # its words are the record's, which may name the database: its type alone
            log.warning("the record of who met a new part could not be written (%s)", type(exc).__name__)

    # --- what the dashboard shows ------------------------------------------------------------------------------------

    async def _passing(self, record: Card | RefusedPart, parts: tuple[NewPart, ...]) -> frozenset[PartKey]:
        return frozenset(part.key() for part in await self._recheck(record, parts) if type(part) is NewPart)

    async def shown_cards(self, *, viewer: str, history_on: bool) -> list[tuple[CardView, Card]]:
        """The cards that wait as ``viewer`` sees them (``CardBook.cards``: the parts their own requests met), each
        beside its card, every part shown read again with every detector, with the requester's rules and vault as they
        are now (``recheck``; §3, "when the card is shown"): a part a detector now stops is taken off its view, and
        stays refused (its request's finding refuses it), and a card left with none to show is not listed (Review
        Focus 5). With ``history_on`` False the views hold no value, which is read again all the same. Where the
        viewer's cards go to the security team, the company's that their requests met, and none of their own (those
        wait for nobody now: their next request opens the company's)."""
        views = await self.cards.cards(viewer=viewer, history_on=history_on)
        held = await self.cards.waiting()
        if self.company is not None and self._shares(viewer):
            views = await self.company.cards.cards(viewer=viewer, history_on=history_on)
            held = await self.company.cards.waiting()
        shown: list[tuple[CardView, Card]] = []
        for view in views:
            card = held.get(view.id)
            if card is None:  # decided or dropped meanwhile
                continue
            passing = await self._passing(card, tuple(card.parts[part.index] for part in view.parts))
            kept = tuple(part for part in view.parts if card.parts[part.index].key() in passing)
            if kept:
                shown.append((replace(view, parts=kept), card))
        return shown

    async def listed(self, card_id: str) -> tuple[int, ...] | None:
        """The parts of a card that waits that a decider's list shows now (``deciding``): those no detector stops,
        each read again with its opener's rules; None for no card of that id waiting."""
        card = (await self.cards.waiting()).get(card_id)
        if card is None:
            return None
        passing = await self._passing(card, card.parts)
        return tuple(index for index, part in enumerate(card.parts) if part.key() in passing)

    async def deciding(self) -> list[tuple[Card, tuple[Tally | None, ...], tuple[int, ...]]]:
        """The cards that wait as a decider's list is made from them (Latet Enterprise's security team): every card,
        oldest first, with its parts' tallies and the indices of the parts no detector stops now, each read again with
        its opener's rules (``recheck``, as ``shown_cards`` reads a requester's); a card left with none is not listed.
        The client's text is in what it gives: the caller shows kinds, places and counts alone."""
        listed = []
        for card, tallies in await self.cards.deciding():
            passing = await self._passing(card, card.parts)
            indices = tuple(index for index, part in enumerate(card.parts) if part.key() in passing)
            if indices:
                listed.append((card, tallies, indices))
        return listed

    async def to_decide(self, *, viewer: str) -> int:
        """How many cards wait for ``viewer``'s own decision (the dashboard's badge): those their requests met that wait
        for them (``CardView.waiting_for`` "you"), counted from the cards as kept, with no value read and no detector
        run, so that the menu may read it often. A card every shown part of which a detector now stops still counts,
        though ``shown_cards`` lists it no more, until it is decided or dropped."""
        views = await self.cards.cards(viewer=viewer, history_on=False)
        return sum(1 for view in views if view.waiting_for == "you")

    async def shown_refused(self, *, viewer: str) -> list[RefusedPart]:
        """The refused parts' records that last and that ``viewer``'s requests met (``CardBook.refused_parts``), each
        part read again as a card's is when shown: one a detector now stops is not listed, nor asked about again (its
        request's finding refuses it). Where the viewer's cards go to the security team, the company's."""
        kept = []
        book = self.company.cards if self.company is not None and self._shares(viewer) else self.cards
        for record in await book.refused_parts(viewer=viewer):
            if record.part.key() in await self._passing(record, (record.part,)):
                kept.append(record)
        return kept

    async def ask_again(self, refused_id: str, *, requester: str) -> bool:
        """A refused part's record lifted once by ``requester`` (``CardBook.ask_again``): its next request opens a card.
        No approval changes, so nothing is read again and ``changed`` is not told. Where the requester's cards go to
        the security team, one of the company's, whose card then goes to the security team."""
        if self.company is not None and self._shares(requester):
            return await self.company.cards.ask_again(refused_id, requester=requester)
        return await self.cards.ask_again(refused_id, requester=requester)

    # --- deciding, and what follows -----------------------------------------------------------------------------------

    def _tell(self, whom: frozenset[str] | None) -> None:
        """A narrowing told: to ``reached`` with whom it reaches where it is given, else to ``changed``."""
        if self._reached is not None:
            self._reached(whom)
        else:
            self._changed()

    async def _narrowing(self, whom: frozenset[str] | None = None) -> None:
        """After a write that narrows: the approvals read again, and the narrowing told (``whom`` it reaches) whatever
        the reading does."""
        try:
            await self.refresh()
        finally:
            self._tell(whom)

    def _narrowed(self, approval: str, change: Callable[[Any], Any]) -> None:
        """The approval ``approval`` changed in memory before its write (a revoke, a refusal for oneself): what only
        narrows applies at once, and the index is read again whatever the write does (its version unknown)."""
        rows = [change(row) if row.id == approval else row for row in self.approved.rows]
        self.approved = ApprovedParts(rows, version=-1)

    async def decide_card(
        self,
        card_id: str,
        *,
        approve: bool,
        parts: Sequence[int] | None = None,
        decider: str,
        issuer: Issuer,
        allowed: Allowed | None = None,
        any_text: Sequence[int] | None = None,
        weighing: Weighing | None = None,
    ) -> Decided:
        """Approve or refuse a card's ``parts`` (``CardBook.decide``, the parts re-checked with every detector before
        any is approved; who may decide it read from ``routing``; ``allowed``, the requesters' rule of Latet
        Enterprise, and ``weighing``, what it weighed of each part, which each approval keeps;
        ``any_text``, the parts approved as any text there, design §4a), then the approvals and the cards
        read again where another process wrote them meanwhile. It narrows nothing that may leave now: ``changed`` is
        not told (Ruling R28). A card of the company's (one the requester's own requests met, waiting for the security
        team) is decided there, which refuses anyone but the security team. Raises as ``CardBook.decide`` does, nothing
        written then."""
        company = self.company
        theirs = company is not None and card_id not in await self.cards.waiting()
        if theirs and company is not None and card_id in await company.cards.waiting():
            return await company.decide_card(
                card_id, approve=approve, parts=parts, decider=decider, issuer=issuer, allowed=allowed,
                any_text=any_text, weighing=weighing,
            )  # fmt: skip
        decided = await self.cards.decide(
            card_id, approve=approve, parts=parts, decider=decider, issuer=issuer, recheck=self._recheck,
            allowed=allowed, any_text=any_text, weighing=weighing,
        )  # fmt: skip
        await self.refresh(cards=True)
        return decided

    # --- the approvals a requester sees ---------------------------------------------------------------------------

    def _visible(self, row: ApprovedPart, viewer: str) -> bool:
        return row.scope.kind == "company" or row.scope == self.scope_of(viewer)

    def held_rows(self, viewer: str) -> list[ApprovedPart]:
        """The approvals ``viewer`` sees: their own and the company's kept here, and the company's that are theirs to
        see (the company's own, and those the security team made for them alone)."""
        rows = [row for row in self.approved.rows if self._visible(row, viewer)]
        if self.company is not None:
            rows += [row for row in self.company.approved.rows if self._visible(row, viewer)]
        return rows

    def held(self, approval: str, viewer: str) -> ApprovedPart | None:
        """The approval of that id among those ``viewer`` sees (``held_rows``), None otherwise."""
        row = self.approved.get(approval)
        if row is None and self.company is not None:
            row = self.company.approved.get(approval)
        return row if row is not None and self._visible(row, viewer) else None

    def _kept_by_company(self, approval: str) -> bool:
        return (
            self.approved.get(approval) is None
            and self.company is not None
            and (self.company.approved.get(approval) is not None)
        )

    def _own(self, approval: str, by: str) -> Any:
        row = self.approved.get(approval)
        if row is None:
            return None
        if row.scope.kind == "company" or row.scope.owner != by:
            raise CardNotYours()
        return row

    def _issued_by(self, approval: str, by: str) -> Any:
        """``by``'s own approval that ``by`` issued, for a write that widens it (a renewal): only one the person issued
        (``person``; ``owner`` on a computer), and only while their own approvals count (``own_counts``). Any other:
        ``CardNotYours``. One the security team issued, kept by the company, is its own to renew from its list
        (``renew_for_everyone``, Latet Enterprise); an API key's that the administration or its controllers issued is
        renewed by nobody yet (their renewal is to come: until then, a new card once it ends)."""
        row = self._own(approval, by)
        if row is not None and (row.issuer not in _OWN_ISSUERS or not self.own_counts(by)):
            raise CardNotYours()
        return row

    async def revoke(self, id: str, by: str, *, actor: str | None = None) -> bool:
        """``by``'s own approval revoked (a company's is revoked by its security team alone, Task 14): False where no
        approval of that id is held. Applies at once in memory, before its write. ``actor``: who revokes it, as a
        server's administration log names them (``by`` itself unless given: the administration's token revokes an
        API key's, ``admin:<token id>``). One the company keeps for ``by`` alone (the security team's, for a
        destination of theirs) is revoked there: it only narrows what is theirs."""
        if self._kept_by_company(id):
            assert self.company is not None
            return await self.company.revoke(id, by, actor=actor)
        row = self._own(id, by)
        if row is None:
            return False
        self._narrowed(id, lambda kept: replace(kept, state="revoked"))
        try:
            found = await self._backend.set_state(id, "revoked", actor=actor if actor is not None else by)
        finally:
            await self._narrowing(_whom(row))
        return found is not None

    async def revoke_for_everyone(self, id: str, *, actor: str) -> bool:
        """An approval of any scope revoked by ``actor``, who may (the caller says so: Latet Enterprise's security
        team, for the company): False where no approval of that id is held. As ``revoke``: at once in memory, its
        write naming ``actor``, ``changed`` told."""
        row = self.approved.get(id)
        if row is None:
            return False
        self._narrowed(id, lambda kept: replace(kept, state="revoked"))
        try:
            found = await self._backend.set_state(id, "revoked", actor=actor)
        finally:
            await self._narrowing(_whom(row))
        return found is not None

    async def refuse_for(self, id: str, person: str) -> bool:
        """A company's approval refused by ``person`` for themselves (their requests ask again): False where no
        company approval of that id is held. Applies at once in memory, before its write. The company's own kept
        (Latet Enterprise) is refused there."""
        if self._kept_by_company(id):
            assert self.company is not None
            return await self.company.refuse_for(id, person)
        row = self.approved.get(id)
        if row is None or row.scope.kind != "company":
            return False
        self._narrowed(id, lambda kept: replace(kept, refused_by=kept.refused_by | {person}))
        try:
            found = await self._backend.refuse_for(id, person)
        finally:
            await self._narrowing(frozenset({person}))  # it stops their requests alone
        return found is not None

    async def renew(self, id: str, by: str) -> bool:
        """``by``'s own approval, one ``by`` issued while their own approvals count (``_issued_by``: never one the
        security team, the administration or a key's controllers issued), renewed for ``APPROVAL_DAYS`` from now
        (granted anew at the backend's own time), then the approvals read again: it widens, so ``changed`` is not told
        (Ruling R28). False where no approval of that id is held, ``CardNotYours`` for one not ``by``'s to renew,
        ``NotRenewable`` (a ``ValueError``) for one revoked or declared, here or as its write finds it (the approvals
        read again then too). The company's
        are its security team's to renew (``renew_for_everyone``): ``CardNotYours``."""
        if self._kept_by_company(id):
            raise CardNotYours()
        row = self._issued_by(id, by)
        if row is None:
            return False
        if row.state in ("revoked", "declared"):
            raise NotRenewable()
        try:
            found = await self._backend.renew(id, days_after(self._clock(), APPROVAL_DAYS), actor=by)
        finally:  # read again whatever the write does: one it refused was revoked or declared meanwhile
            await self.refresh()
        return found is not None

    async def weighed(self, row: ApprovedPart) -> Weighed:
        """What the decision of ``row``, an approval the index holds, weighed, whole (``PartsBackend.weighed``): read
        for the security team's renewal alone, never with the approvals. ``NotWeighed`` where nobody renews it (none
        kept, overflowed, or not read whole as its record names it); ``ApprovalGone`` where it is kept no more."""
        return await self._backend.weighed(row)

    async def renew_for_everyone(self, id: str, *, actor: str, weighed: Weighed | WeighedApart | None = None) -> bool:
        """An approval of any scope kept here renewed by ``actor``, who may (the caller says so: Latet Enterprise's
        security team, for the company's approvals and those it made for one person alone), for ``APPROVAL_DAYS`` of
        elapsed time from the backend's own time (granted anew then), its write naming ``actor``; then the approvals
        read again: it widens, so ``changed`` is not told (Ruling R28). Only one in use now: active, carried by this
        version and not ended, as the index holds it and again as its write finds it (``active``), so that a revoke
        or an end since, on any instance, is never renewed; ``NotRenewable`` otherwise (ended, revoked, declared or
        suspended), nothing written, the approvals read again all the same. And only one that keeps what its decision
        weighed (``ApprovedPart.weighed``), as the index holds it and as its write finds it (``weighed``):
        ``NotWeighed`` for one made by 0.17.0 or earlier, or rewritten by such an instance meanwhile, or whose kept
        inputs overflowed, or whose record, as its write finds it, names other inputs than those the renewal weighed
        (``weighed``: the ``ApprovedPart.weighed`` the caller read them under; the index's where not given). False
        where no approval of that id is held."""
        row = self.approved.get(id)
        if row is None:
            return False
        if approval_state(row, "", self._clock()) != "active":
            raise NotRenewable()
        if not renewable(row):
            raise NotWeighed()
        ends = days_after(self._clock(), APPROVAL_DAYS)
        try:
            as_read = row.weighed if weighed is None else weighed
            found = await self._backend.renew(id, ends, actor=actor, active=True, weighed=True, as_read=as_read)
        finally:  # read again whatever the write does: one it refused changed meanwhile, on another instance
            await self.refresh()
        return found is not None


def _whom(row: ApprovedPart) -> frozenset[str] | None:
    """Whose requests an approval lets through: a company's, everyone's (None); a person's or a key's, its owner's."""
    return None if row.scope.kind == "company" else frozenset({row.scope.owner})


def _reach(rows: Iterable[ApprovedPart]) -> frozenset[str] | None:
    """Whose requests some approvals let through together: everyone's (None) where one is a company's."""
    reached: set[str] = set()
    for row in rows:
        whom = _whom(row)
        if whom is None:
            return None
        reached |= whom
    return frozenset(reached)


def _narrowed(
    held: Iterable[ApprovedPart], read: Iterable[ApprovedPart], *, now: datetime
) -> tuple[bool, frozenset[str] | None]:
    """Whether the approvals ``read`` grant less than those ``held`` did at ``now`` (one that was active and had not
    ended is gone, no longer active, ends earlier, or was refused for themselves by someone more), and whom that
    reaches: everyone (None) for a company's gone, no longer active or ending earlier; those who refused it for
    themselves since; a person's or a key's, its owner. A renewal, a new approval, and a change to one that granted
    nothing (ended already: an old one let go) widen or change nothing."""
    after = {row.id: row for row in read}
    reached: set[str] = set()
    narrowed = False
    for row in held:
        if row.state != "active" or row.ends <= now:
            continue
        found = after.get(row.id)
        if found is None or found.state != "active" or found.ends < row.ends:
            whom = _whom(row)
            if whom is None:
                return True, None
            narrowed = True
            reached |= whom
        elif not found.refused_by <= row.refused_by:
            narrowed = True
            reached |= found.refused_by - row.refused_by
    return narrowed, frozenset(reached)


def _texts_of(part: NewPart) -> list[str]:
    """What a part's re-check reads: what its card shows (a value, an ID's or a cache key's shape, a model's name) and,
    of a new member, the names of its place, the client's too."""
    texts = [part.shown] if part.shown else []
    if part.kind == "member":
        for segment in part.place.split("/")[1:]:
            name = segment.replace("~1", "/").replace("~0", "~")
            if name != "*" and name not in texts:
                texts.append(name)
    return texts


def _clean(mediator: Mediator, parts: Sequence[NewPart]) -> list[NewPart]:
    from latet.engine.verifier import NewMembersUnread

    kept = []
    for part in parts:
        texts = _texts_of(part)
        if texts:
            try:
                found = mediator.verifier.verify((), _RECHECK, record=False, new_members=texts)
            except NewMembersUnread:  # not read in time: taken off, as a part a detector stops
                continue
            if found.blocking:
                continue
        kept.append(part)
    return kept


def detectors_recheck(
    mediator: Mediator,
) -> Callable[[Card | RefusedPart, tuple[NewPart, ...]], Awaitable[Collection[NewPart]]]:
    """A computer's ``recheck``: each part's value or name read again with your rules and vault as they are now, every
    detector the final check reads a new member with (the name model included), in the engine's thread; one a
    detector now stops is taken off its card (§3, Review Focus 5), when it is shown and when it is approved. A part
    whose card shows no value is read on every request anyway."""

    async def recheck(card: Card | RefusedPart, parts: tuple[NewPart, ...]) -> Collection[NewPart]:
        del card  # a computer's cards and refused parts are all yours: read with your rules
        return await mediator.run(_clean, mediator, parts)

    return recheck
