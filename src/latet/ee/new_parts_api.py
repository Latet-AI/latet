"""The deciders' routes of new parts (Latet Enterprise, 0.16.0: ``notes/unknown-values-design.md`` §4 and §6), under
``/_latet/api/v1/ee/approvals/new-parts``: the security team lists the company's cards (and each person's of a
destination of their own, which it decides for them alone), decides them, lists the company's approvals and revokes
them for everyone; an API key's controllers list and decide the cards of their keys, for that key alone. E3's
EeRoutes behind the one RULES row of ``/ee/approvals`` (the routes check who decides themselves) and E1's gates by kind:
the lists ``manage`` (in every standing of a license that lists approvals), decisions and revokes ``serve`` (refused
once a trial ended).

What a decider's list shows of a card is its kinds, places, holders and counts, never a value, a shape, an example, a
length or a new member's place: a new field's leaf sits at or below the member the client named, so its place, its
parent's too, can be the client's names (``/hint/a``, where ``hint`` is the new member); it is "a new field", with its
holder and leaf. The security team opens a company card's values (each part's place in full and what the card shows of
it: a value, an ID's or a cache key's shape, a model's name) under the Live Reviewer's safeguards alone (design §6,
Security 6; ``values``): a person of the security role, in a session the company's sign-in opened, from the server's
own pages, the opening written first in the administration log (``approval.opened``, by the card's id alone, once an
hour at most for each decider and card), and nothing shown where it cannot be written (503 ``opening-unrecorded``).
Administrators and a key's controllers open no values: an API key's card shows its kinds, places and counts alone. A
decider among a part's requesters approves it only when two others, none of their keys, met it too
(``ee.new_parts.may_approve``); a card where nobody of the security team may says so. A company card's requesters are
those of its tallies and those of the record of who met each company field in the last 30 days (``ee.new_part_met``,
``notes/company-met-record-design.md`` §5.4), whatever became of their cards: the security team's list reads it once
for all the cards it shows, and an approval reads it before it weighs the rule and again in its own transaction, where
the rule is weighed again on what it holds then, for the parts the approval writes (403 ``requesters`` where it says
no). A record that cannot be read refuses the list and an approval (503 ``unread``), never weighed without it; a
refusal weighs no rule, and reads no record. A key's controllers decide under no requesters' rule, and read no record.
A decision and a revoke are written in their store's own transaction, which first weighs, as it finds them, the license
(``serve``), who decides (the security role's ``approvals.decide``, or the key's control) and the session (the
company's sign-in where its settings ask for it), and writes its entry in the administration log (``approval.new_part``,
``approval.new_part.revoked``) by kinds and places alone."""

from __future__ import annotations

import functools
import logging
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final, TypeVar

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from latet.ee.approvals import SECURITY
from latet.ee.approvals_api import from_our_pages, opened_by_company_sign_in, opened_since, write_opening
from latet.ee.new_part_met import MetFound, MetPlace, NewPartMet
from latet.ee.new_parts import NOBODY_MAY, as_weighed, may_approve, weighed
from latet.ee.roles import can
from latet.ee.routes import VIA, EeRoute, Refused, company_sign_in, held, json_body
from latet.ee.server import settings_in
from latet.gateway.approved_parts import (
    APPROVAL_ID,
    ISSUED_BY,
    ApprovalGone,
    ApprovalsFull,
    ApprovedPart,
    NotRenewable,
    NotWeighed,
    Weighed,
    approval_state,
    renewable,
)
from latet.gateway.cards import (
    ANY_TEXT_WORDS,
    CARD_ID,
    Allowed,
    AnyTextChosen,
    Card,
    CardNotYours,
    CardStale,
    NotWithoutOthers,
    PartsChosen,
    Tally,
    Weighing,
    field_tally,
)
from latet.gateway.parts_service import chosen_parts
from latet.gateway.profile_ids import profile_label
from latet.logline import Paced

if TYPE_CHECKING:
    from latet.ee.approvals import CentralApprovals
    from latet.ee.edition import EnterpriseEdition
    from latet.ee.people import Changing
    from latet.ee.routes import Who
    from latet.gateway.cards import Decided
    from latet.gateway.parts_service import NewParts
    from latet.server.app import Server

T = TypeVar("T")
log = logging.getLogger(__name__)
# The list's failures to read whether the security team renews now: said once a minute at most for the instance.
RENEWABLE_UNREAD = Paced()
FEATURE: Final = "approvals"
NOT_YOURS: Final = "only the people who decide on it see it and decide on it"
REQUESTERS: Final = (
    "you met this yourself: another person of your security team decides it, or two others meet it first"
)
NO_CARD: Final = "no card waits for you with that id"
NO_APPROVAL: Final = "no approved new part of the company has that id"
STALE: Final = "it no longer waits as it was listed: list them again"
FULL: Final = "no room for another approved part: revoke one the company no longer needs first"
CHOSEN: Final = "action is approve or refuse; parts, when given, the indices of the card's parts, each once"
ANY_TEXT: Final = ANY_TEXT_WORDS
UNREAD: Final = "the company's new parts cannot be read now: try again"
UNREACHED: Final = "the key's space cannot be reached on this instance now: try again"
NOT_ROUTED: Final = "the security team does not decide these now: each person decides their own"
NOT_IN_USE: Final = "only an approval in use is renewed: one that ended, was revoked or is suspended is not"
NOT_RENEWABLE: Final = (
    "this approval does not keep how it was decided (made before Latet kept it, or met by too many people to keep):"
    " nobody renews it, and once it ends the next request that carries it opens a new card"
)
# How long a decider's opening of a card's values counts as written (seconds): opened again within it, through any
# instance, no new entry; past it, a new one (the instances' own clocks, as the administration log's times are).
OPENED_FOR: Final = 3600.0
# Whom each requester stands for now (``may_approve``'s ``people``): nobody, an empty set, for a key no enabled person
# controls or an identity that is gone.
People = dict[str, frozenset[str]]
# The decision's own transaction, as its check tells it from any later one of the same request (``_met_held``).
_TRANSACTION: Final = "SELECT txid_current()"


@dataclass(frozen=True, slots=True)
class Decider:
    """Who asks, as the routes weigh them (from E3's copies; a decision weighs them again in its own transaction): a
    person of the security team (``security``), and the API keys they control (``keys``)."""

    id: str
    security: bool
    keys: frozenset[str]


def offers_any_text(part: Any) -> bool:
    """Whether a part may be approved as any text at all (design §4a): a new member's leaf whose value is a string."""
    return part.kind == "member" and part.leaf == "string"


def met_places(card: Card, wide: Collection[int]) -> list[MetPlace]:
    """What the record of who met each company field is asked of ``card``: each of its parts by its value, and those of
    ``wide`` (indices of its parts) by their field too, at the card's scope, destination and profile."""
    where = (card.scope, card.destination, card.profile)
    places = [MetPlace(*where, part) for part in card.parts]
    return places + [MetPlace(*where, card.parts[index], wide=True) for index in wide]


def _part(
    card: Card, index: int, tally: Tally | None, may: bool, nobody: bool, values: bool, wide: bool = False
) -> dict[str, Any]:
    part = card.parts[index]
    people = len(tally.requesters) if tally is not None else 0
    view: dict[str, Any] = {
        "index": index,
        "kind": part.kind,
        # A new field's place, its parent's too, can be names the client chose: shown with its values alone.
        "place": part.place if values or part.kind != "member" else None,
        "holder": part.holder,
        "leaf": part.leaf,
        "people": people,
        "requests": tally.requests if tally is not None else 0,
        "alone": people == 1,
        "may_approve": may,
        "nobody": nobody,
        "may_any_text": wide,
    }
    if values:  # what the card shows of it, the same for every requester: never one requester's example or length
        view["shown"] = part.shown
    return view


def card_view(
    card: Card,
    tallies: tuple[Tally | None, ...],
    indices: Collection[int],
    *,
    waiting_for: str,
    may: Callable[[Tally | None], bool],
    nobody: Callable[[Tally | None], bool] = lambda tally: False,
    owner_name: str | None = None,
    values: bool = False,
    wide: Callable[[int], bool] = lambda index: False,
) -> dict[str, Any]:
    """A card as a decider's list shows it: its id, whose own it is (a person's or a key's, by id and name; none for the
    company's), its destination's name, its profile in Latet's words, whom it waits for, when it was opened, and each
    part shown (``indices``: those no detector stops now) by index, kind, place (none for a new field), holder, leaf and
    counts, with whether this decider may approve it and whether nobody of the security team may (then the card says
    so, by its code ``NOBODY_MAY``, which the dashboard words), and whether it may approve it as any text (``wide``:
    a new field's string whose every requester, of any value at that field, the rule lets this decider approve over,
    Ruling R50); never a value. With ``values`` (the security team's
    opening, under its safeguards: ``NewPartsApi.values``), each part's place in full and what the card shows of it
    (``shown``: a value, an ID's or a cache key's shape, a model's name; None where it shows none)."""
    parts = [
        _part(card, index, tallies[index], may(tallies[index]), nobody(tallies[index]), values, wide(index))
        for index in indices
    ]
    return {
        "id": card.id,
        "scope_kind": card.scope.kind,
        "owner": card.scope.owner or None,
        "owner_name": owner_name,
        "destination": card.destination.name,
        "profile_label": profile_label(card.profile),
        "waiting_for": waiting_for,
        "opened": card.opened.isoformat(),
        "parts": parts,
        "others": len(card.parts) - len(parts),
        "nobody": NOBODY_MAY if any(part["nobody"] for part in parts) else None,
        "values": values,
    }


def approved_view(row: ApprovedPart, now: datetime, *, applies: bool, owner_name: str | None = None) -> dict[str, Any]:
    """A company's approval (or one its security team made for a person alone) as the security team lists it: its id,
    scope and whose own it is (by id and name), its kind, place (none for a new member), holder and leaf, destination
    and profile, who issued it, when, until when, its state now by the database's clock (``applies``: whether the
    company's approvals apply now, its license's state), how many requesters met it, how many people refused it for
    themselves, whether it lets any text through at its place (design §4a), and whether it can be renewed at all
    (``renewable``: it keeps what its decision weighed, whole; one made by 0.17.0 or earlier does not, nor one whose
    kept inputs overflowed, and nobody renews it);
    never a value, a shape, a model's name or a member's name."""
    part = row.part
    return {
        "id": row.id,
        "scope_kind": row.scope.kind,
        "owner": row.scope.owner or None,
        "owner_name": owner_name,
        "kind": part.kind,
        "place": None if part.kind == "member" else part.place,
        "holder": part.holder,
        "leaf": part.leaf,
        "destination": row.destination.name,
        "profile_label": profile_label(row.profile),
        "issued_by": ISSUED_BY[row.issuer],
        "granted": row.granted.isoformat(),
        "ends": row.ends.isoformat(),
        "state": approval_state(row, "", now, applies),
        "requesters": len(row.requesters),
        "refused_by": len(row.refused_by),
        "any_text": row.any_text,
        "renewable": renewable(row),
    }


class NewPartsApi:
    """The deciders' routes of new parts (the module's words), over the company's ``NewParts`` (``company``) and, for a
    key's controllers, the key's space on this instance. ``met``: the record of who met each company field, the
    edition's (``EnterpriseEdition.new_part_met``), which the security team's list and decisions read; required, and
    where it cannot be read (none given included) they answer 503 ``unread``."""

    def __init__(
        self,
        edition: EnterpriseEdition,
        server: Server,
        central: CentralApprovals,
        company: NewParts,
        met: NewPartMet,
    ) -> None:
        self.edition = edition
        self.server = server
        self.central = central
        self.company = company
        self.met = met

    def routes(self) -> list[EeRoute]:
        manage: dict[str, Any] = {"kind": "manage", "feature": FEATURE, "admin": False}
        serve: dict[str, Any] = {"kind": "serve", "feature": FEATURE, "admin": False}
        return [
            EeRoute("GET", "/approvals/new-parts", self.cards, **manage),
            EeRoute("GET", "/approvals/new-parts/approved", self.approved, **manage),
            # A card's values are read to decide on it: refused once a trial ended, as deciding is (a text's, R61).
            EeRoute("GET", "/approvals/new-parts/{card}/values", self.values, **serve),
            EeRoute("POST", "/approvals/new-parts/{card}", self.decide, **serve),
            EeRoute("DELETE", "/approvals/new-parts/approved/{approval}", self.revoke, **serve),
            EeRoute("POST", "/approvals/new-parts/approved/{approval}/renew", self.renew, **serve),
        ]

    # --- who asks -------------------------------------------------------------------------------------------------

    def _weigh(self, person: str) -> Decider | None:
        directory = self.central.directory
        roles = directory.roles(person)
        if roles is None:
            return None
        keys = frozenset(key.id for key in directory.controlled(person))
        return Decider(person, can(roles, SECURITY), keys)

    async def _decider(self, who: Who, *, security: bool = False) -> Decider:
        """The person who asks, when they decide something here (the security team; with ``security``, it alone);
        403 ``not-yours`` otherwise."""
        person = who.identity_id
        found = await who.run(self._weigh, person) if isinstance(person, str) and person else None
        if found is None or not (found.security or (found.keys and not security)):
            raise Refused(403, NOT_YOURS, code="not-yours")
        return found

    def _members(self) -> list[tuple[str, frozenset[str]]]:
        """The security team now, each with the keys they control: who the requesters' rule is weighed for when a
        card says whether anyone may approve it."""
        directory = self.central.directory
        team = self.central.deciding()
        return [(person.id, frozenset(key.id for key in directory.controlled(person.id))) for person in team]

    def _people(self, requesters: Collection[str]) -> People:
        """In the request's threads: whom each of ``requesters`` stands for now in the requesters' rule (R39): a person
        themselves; an API key the enabled people who control it, as People has them now, nobody (an empty set) where
        none does; an identity that is gone, nobody. The rule counts one that stands for nobody as the people who stood
        behind it when it met the part, as the record keeps them, and where it keeps none, together with every other
        such requester as one."""
        people = self.edition.people
        assert people is not None
        named: People = {}
        for requester in requesters:
            found = self.server.identities.get(requester)
            if found is None:
                named[requester] = frozenset()
            elif found.kind == "key":
                named[requester] = frozenset(people.controlling(requester))
            else:
                named[requester] = frozenset({requester})
        return named

    async def _met(self, places: Collection[MetPlace]) -> MetFound:
        """What the record of who met each company field holds of ``places``, in one read of its own (``found``: three
        statements, whatever their number); 503 ``unread`` where it cannot be read, a record missing included: the
        rule is never weighed without it."""
        try:
            return await self.met.found(places)
        except Exception as exc:  # its words can name the database
            raise Refused(503, UNREAD, code="unread") from exc

    def _met_held(
        self,
        me: Decider,
        named: People,
        weighed: Callable[[], Collection[tuple[MetPlace, Tally | None]]],
    ) -> Callable[[Any], None]:
        """The approval's second weighing of the requesters' rule, for the writes it makes (``guarded``): at its first
        call it keeps the transaction it is given, the decision's own write. In that transaction, every time it is
        called (first, and again before the entries of the administration log), it reads what the record holds there
        (``found_in``), any meeting committed before it counted, of the parts ``weighed`` gives (those the rule weighed
        last before the write, the ones the approval writes, each at its place, by value or by field for any text, with
        the tally the write uses), and weighs the rule again on that read for each of them (``may_approve``, for
        ``me``): whom each requester stands for is ``named``, as the decision read it, and one it does not name (met
        since) the rule counts as it counts a requester who stands for nobody, as the people behind it or, where it
        names none, together with every other such requester as one (one of a field row or a closed record only finds
        the decider). Where it says no for a part, the approval is refused (``NotWithoutOthers``, 403 ``requesters``),
        nothing written; 503 ``unread`` where it cannot be read. In any later transaction (a write after the decision
        committed, the approvals' prune) it reads nothing and passes, so that no meeting since turns a decision written
        into a refusal."""
        met = self.met
        kept: list[Any] = []  # the decision's transaction, once its first call has read it

        def held(conn: Any) -> None:
            try:
                row = conn.execute(_TRANSACTION).fetchone()
                if row is None:
                    raise OSError("the database answered no row")
                if not kept:
                    kept.append(row[0])
                elif row[0] != kept[0]:  # a later transaction: the decision committed already
                    return
                parts = [(place, tally) for place, tally in weighed() if tally is not None]
                if not parts:
                    return
                now = met.found_in(conn, [place for place, _tally in parts])
            except Exception as exc:  # its words can name the database
                raise Refused(503, UNREAD, code="unread") from exc
            for place, tally in parts:
                if not may_approve(me.id, tally, me.keys, named, now.met(place)):
                    raise NotWithoutOthers()

        return held

    async def _fresh(self, who: Who, *, settle: bool = False) -> None:
        """The company's approvals and cards read again where any instance wrote them since; 503 when they cannot be.
        ``settle``: once the cards no longer go to the security team, those that still wait (one an instance opened from
        a copy of the settings older than the change) dropped first, as turning central approvals off drops them; the
        drop decided again in its own transaction (``_drop_unrouted``)."""
        try:
            await self.company.refresh(cards=True)
            if settle and await self.company.cards.count() and not await who.run(self.central.company_routes):
                drop = getattr(self.company.backend, "drop_pending", None)
                if drop is not None:
                    await who.run(self._drop_unrouted, drop)
                    await self.company.refresh(cards=True)
        except Exception as exc:  # its words can name the database
            raise Refused(503, UNREAD, code="unread") from exc

    def _drop_unrouted(self, drop: Callable[..., int]) -> None:
        """In the request's threads: the company's cards that wait dropped (``drop_pending``), unless its transaction,
        once the company's lock is taken, finds that they still go to the security team (``company_routes`` with the
        settings as stored: ``_routes_in``), so that this instance's copy of the settings, older than a change made on
        another (central approvals turned on), drops no card opened since. The license is this instance's copy, as
        ``company_routes`` reads it, read before that transaction: no second connection while it holds the lock."""
        licensed = bool(self.central.licensed())
        drop(unless=lambda conn: licensed and self._routes_in(conn))

    def _routes_in(self, conn: Any) -> bool:
        """In a decision's transaction: whether the company's cards go to the security team as it finds the settings
        (``changes: security``), or by a floor of `exceptions: company` (one that cannot be read counts as one)."""
        if settings_in(conn).approvals.changes == "security":
            return True
        try:
            return bool(self.central.company_decides(None))
        except Exception:
            return True

    def _in_force(
        self,
        person: str,
        via: object,
        key: str | None,
        conn: Any,
        *,
        deciding: bool = True,
        routed: Callable[[Any], str] | None = None,
    ) -> None:
        """In a decision's or a revoke's own transaction, first and again before its entry: the license as it finds it
        lets the company decide (``serve``), the person decides as they asked to (the security role, or the control of
        ``key``) as it finds them, past every copy, and their session may change what applies to everyone. Whether the
        company's cards go to the security team weighs a decision alone (``deciding``): with central approvals turned
        off, the company's approvals keep applying until revoked or ended (design §4), so the security team still
        revokes them for everyone. A decision on a key's card weighs there too that the key's cards go to its
        controllers (``routed``: ``Edition.parts_go_to_in``, prepared before the write; none given refuses): one routed
        elsewhere meanwhile (central approvals turned on while its parts were read again) is someone else's, 403
        ``not-yours``; a read that fails raises, nothing written."""
        people = self.edition.people
        assert people is not None
        if (refused := held(self.edition.licensing.standing_in(conn), "serve", FEATURE)) is not None:
            raise refused
        roles = people.roles_in(conn, person)
        if roles is None:
            raise Refused(403, NOT_YOURS, code="not-yours")
        if key is None and not can(roles, SECURITY):
            raise Refused(403, NOT_YOURS, code="not-yours")
        if deciding and key is None and not self._routes_in(conn):  # central approvals off since the card opened
            raise Refused(403, NOT_ROUTED, code="not-routed")
        if key is not None and person not in people.controlling(key, conn=conn):
            raise Refused(403, NOT_YOURS, code="not-yours")
        if deciding and key is not None and (routed is None or routed(conn) != "controllers"):
            raise Refused(403, NOT_YOURS, code="not-yours")
        if (refused := company_sign_in(lambda: settings_in(conn), via)) is not None:
            raise refused

    # --- the cards --------------------------------------------------------------------------------------------------

    async def _fields(
        self, waiting: Collection[tuple[Card, tuple[Tally | None, ...]]], chosen: Callable[[Card], Collection[int]]
    ) -> dict[tuple[str, int], Tally | None]:
        """Who met each field a part of ``waiting`` may be approved as any text at (the parts ``chosen`` names of
        each card, a new field's string alone), by card and index (``field_tally``, Rulings R50 and R51): the tallies
        of every card that waits (``waiting``), the company's refused parts' records and its approvals kept, in any
        state."""
        refused = await self.company.cards.refused_records()
        approvals = self.company.approved.rows
        everyone = [tally for _card, tallies in waiting for tally in tallies]
        fields: dict[tuple[str, int], Tally | None] = {}
        for card, _tallies in waiting:
            for index in chosen(card):
                if type(index) is int and 0 <= index < len(card.parts) and offers_any_text(card.parts[index]):
                    fields[card.id, index] = field_tally(card, card.parts[index], everyone, refused, approvals)
        return fields

    async def _weighers(
        self, who: Who, me: Decider, waiting: Collection[tuple[Card, tuple[Tally | None, ...]]]
    ) -> tuple[Callable[[Tally | None], bool], Callable[[Tally | None], bool], Callable[[Card, int], bool]]:
        """Whether ``me`` may approve a part by its tally (the requesters' rule), whether nobody of the security team
        may, and whether ``me`` may approve a card's part as any text (a new field's string, weighed by every requester
        of its field: ``_fields``, Rulings R50 and R51), for the company's cards that wait (``waiting``, with their
        parts' tallies), each weighing what the record of who met each company field holds of the part too (``_met``:
        one read for every part of every card by its value, and every new field's string by its field; 503 ``unread``
        where it cannot be read), the people each requester stands for, the record's included, read once, in the
        request's threads."""
        team = await who.run(self._members)
        fields = await self._fields(waiting, lambda card: range(len(card.parts)))
        places = [
            place
            for card, _tallies in waiting
            for place in met_places(card, [index for index, part in enumerate(card.parts) if offers_any_text(part)])
        ]
        found = await self._met(places)
        every = {one for _card, tallies in waiting for tally in tallies if tally for one in tally.requesters}
        every |= {one for tally in fields.values() if tally is not None for one in tally.requesters}
        every |= found.requesters()
        named = await who.run(self._people, every)

        def may(tally: Tally | None) -> bool:
            return may_approve(me.id, tally, me.keys, named, found.of_tally(tally) if tally is not None else None)

        def nobody(tally: Tally | None) -> bool:
            met = found.of_tally(tally) if tally is not None else None
            return not any(may_approve(person, tally, keys, named, met) for person, keys in team)

        def wide(card: Card, index: int) -> bool:
            if (card.id, index) not in fields:
                return False
            field = found.met(MetPlace(card.scope, card.destination, card.profile, card.parts[index], wide=True))
            return may_approve(me.id, fields[card.id, index], me.keys, named, field)

        return may, nobody, wide

    def _names(self, owners: Collection[str]) -> dict[str, str]:
        """In the request's threads: the name of each of ``owners`` (whose own a card or an approval is: a person's or
        a key's), by id; none for an identity no longer there."""
        found: dict[str, str] = {}
        for owner in owners:
            if owner and owner not in found and (identity := self.server.identities.get(owner)) is not None:
                found[owner] = identity.name
        return found

    async def cards(self, request: Request, who: Who) -> Response:
        """``{cards: [...]}``: the cards that wait for this person to decide, oldest first: the company's (and each
        person's of a destination of their own, with whose it is) for the security team, each part re-checked with
        every detector by its opener's rules (one a detector now stops is not shown, nor approved); their keys' for a
        key's controllers. By kinds, places and counts alone (``card_view``), in every session: the security team opens
        a card's values one at a time (``values``). Who may approve each company card's part weighs the record of who
        met each company field too, read once for the whole list (``_weighers``): 503 ``unread`` where it cannot be."""
        me = await self._decider(who)
        await self._fresh(who, settle=True)
        shown: list[dict[str, Any]] = []
        if me.security:
            held = await self.company.deciding()
            may, nobody, wide = await self._weighers(who, me, [(card, tallies) for card, tallies, _indices in held])
            names = await who.run(self._names, [card.scope.owner for card, _tallies, _indices in held])
            for card, tallies, indices in held:
                name = names.get(card.scope.owner)
                view = card_view(
                    card, tallies, indices, waiting_for="security", may=may, nobody=nobody, owner_name=name,
                    wide=functools.partial(wide, card),
                )  # fmt: skip
                shown.append(view)
        if me.keys:
            keys = await who.run(self._keys_cards, me.keys)
            names = await who.run(self._names, [card.scope.owner for card, _tallies in keys])
            for card, tallies in keys:
                every, name = range(len(card.parts)), names.get(card.scope.owner)
                # A key's controllers decide for that key alone, under no requesters' rule: any text where it is one.
                offered = functools.partial(lambda held, index: offers_any_text(held.parts[index]), card)
                view = card_view(
                    card, tallies, every, waiting_for="controllers", may=lambda tally: True, owner_name=name,
                    wide=offered,
                )  # fmt: skip
                shown.append(view)
        return JSONResponse({"cards": shown})

    async def values(self, request: Request, who: Who) -> Response:
        """A company card with its values (``card_view`` with ``values``), for the security team under the Live
        Reviewer's safeguards (design §6, Security 6): from the server's own pages (403 ``not-our-page``) and a session
        the company's sign-in opened (403 ``company-sign-in``), both before anything is read; by a person of the
        security role (403 ``not-yours`` to anyone else, administrators and a key's controllers included: a key's card
        shows no values), while the company's cards go to the security team (403 ``not-routed``); each part re-checked
        with every detector by its opener's rules, as the list shows it; and the opening written in the administration
        log before anything of it is answered (``_opened``: 503 ``opening-unrecorded`` when it cannot be, nothing of the
        card in the answer). Who may approve it weighs the record of who met each company field, as the list does (503
        ``unread`` where it cannot be read, before the opening is written). 404 for no company card that waits with that
        id."""
        from_our_pages(request)  # before anything is read
        opened_by_company_sign_in(request)  # [D6], before anything is read
        card_id = request.path_params["card"]
        if not CARD_ID.fullmatch(card_id):
            raise Refused(404, NO_CARD)
        me = await self._decider(who, security=True)
        await self._fresh(who)
        if not await who.run(self.central.company_routes):
            raise Refused(403, NOT_ROUTED, code="not-routed")
        held = await self.company.cards.deciding()
        found = [(card, tallies) for card, tallies in held if card.id == card_id]
        listed = await self.company.listed(card_id) if found else None
        if not found or not listed:  # none waits, or none of its parts would be listed now
            raise Refused(404, NO_CARD)
        [(card, tallies)] = found
        may, nobody, wide = await self._weighers(who, me, held)
        name = (await who.run(self._names, [card.scope.owner])).get(card.scope.owner)
        await self._opened(who, me, card)  # kept before anything of it is shown
        view = card_view(
            card, tallies, listed, waiting_for="security", may=may, nobody=nobody, owner_name=name, values=True,
            wide=functools.partial(wide, card),
        )  # fmt: skip
        return JSONResponse(view)

    async def _opened(self, who: Who, me: Decider, card: Card) -> None:
        """The security team's opening of a card's values, kept in the administration log before anything of it is
        shown, in a transaction of its own (the license weighed there, ``serve``, as for a decision; the decider's
        security role read there, past every copy): one entry (``approval.opened``, of kind ``new-parts``, its item the
        card's id, its target whose own the card is, none for the company's) for each decider and card an hour
        (``OPENED_FOR``), with no value, no field's name and no place in it. An opening that cannot be written shows
        nothing (503 ``opening-unrecorded``), as a text's does (``approvals_api.write_opening``, ``opened_since``)."""
        people = self.edition.people
        assert people is not None
        since = self.server.clock() - OPENED_FOR

        def opening(within: Changing) -> None:
            within.people = False  # it names whose card it is and changes nothing of anyone (R38)
            roles = people.roles_in(within.conn, me.id)
            if roles is None or not can(roles, SECURITY):
                raise Refused(403, NOT_YOURS, code="not-yours")
            if not opened_since(within.conn, within.actor, card.id, since, kind="new-parts"):
                # OPENED as a literal, so what the change touches can be read from it (tests/ee/people/test_people.py)
                details = {"kind": "new-parts", "item": card.id, "route": "security"}
                within.note("approval.opened", card.scope.owner or None, details)

        await write_opening(who, opening, "a card's values")

    def _keys_cards(self, keys: frozenset[str]) -> list[tuple[Card, tuple[Tally | None, ...]]]:
        """In the request's threads: the cards of ``keys`` whose cards go to their controllers now, oldest first, read
        from PostgreSQL in each key's store (``key_parts``, as the administration's list reads them)."""
        from latet.server.space_parts import key_parts

        server = self.server
        found: list[tuple[Card, tuple[Tally | None, ...]]] = []
        for key_id in sorted(keys):
            key = server.identities.get(key_id)
            if key is None or key.disabled or self.edition.parts_go_to(key.ref()) != "controllers":
                continue
            kept = key_parts(server, key_id).kept_cards()
            tallies = {(tally.destination, tally.profile, tally.part.key()): tally for tally in kept.tallies}
            for card in kept.cards:
                found.append((card, tuple(tallies.get((card.destination, card.profile, p.key())) for p in card.parts)))
        return sorted(found, key=lambda item: (item[0].opened, item[0].id))

    async def _guarded(self, check: Callable[[Any], object], work: Callable[[], Awaitable[T]]) -> T:
        """``work`` with every write it makes weighed first by ``check`` in its own transaction (``guarded``), and its
        refusals answered in their codes."""
        from latet.server.space_parts import guarded

        try:
            with guarded(check):
                return await work()
        except NotWithoutOthers:
            raise Refused(403, REQUESTERS, code="requesters") from None
        except CardNotYours:
            raise Refused(403, NOT_YOURS, code="not-yours") from None
        except CardStale:
            raise Refused(409, STALE, code="stale") from None
        except ApprovalsFull:
            raise Refused(409, FULL, code="full") from None
        except PartsChosen:
            raise Refused(400, CHOSEN) from None
        except AnyTextChosen:
            raise Refused(400, ANY_TEXT, code="any-text") from None
        except NotWeighed:
            raise Refused(409, NOT_RENEWABLE, code="not-renewable") from None
        except NotRenewable:
            raise Refused(409, NOT_IN_USE, code="stale") from None

    async def decide(self, request: Request, who: Who) -> Response:
        """``{action: "approve" | "refuse", parts?: [int], any_text?: [int]}``: a card decided, whole or by its parts'
        indices, ``any_text`` naming those of them approved as any text there (design §4a: a new field whose value is a
        text, under the same rules). The company's by the security team (issuer ``security``), under the requesters'
        rule (403 ``requesters``), its requesters those of the tallies and of the record of who met each company field
        (read for an approval alone, first by each part's value and by the field of each part approved as any text, then
        again in the decision's own transaction, where the rule is weighed again on it for the parts the approval
        writes: ``_weighed``, ``_met_held``; 503 ``unread`` where it cannot be read, nothing written; a refusal weighs
        no rule and reads no record), while its
        cards go to the security team (403 ``not-routed`` once central approvals are off); approved with its parts left
        out, the parts its list shows now (``NewParts.listed``) and no other (R39). A key's by one of its controllers
        (issuer ``controllers``), for that key alone, reading no record. ``{ok, state, approvals}``; 400 ``any-text``,
        403 ``not-yours``, 404 for no card that waits for this person with that id, 409 ``stale`` or ``full``."""
        card_id = request.path_params["card"]
        try:
            chosen = chosen_parts(await json_body(request, who))
        except AnyTextChosen:
            raise Refused(400, ANY_TEXT, code="any-text") from None
        if chosen is None:
            raise Refused(400, CHOSEN)
        approve, indices, wide = chosen
        if not CARD_ID.fullmatch(card_id):
            raise Refused(404, NO_CARD)
        me = await self._decider(who)
        via = request.scope.get(VIA)
        await self._fresh(who)
        waiting = (await self.company.cards.waiting()).get(card_id)
        if waiting is not None:
            if not me.security:
                raise Refused(403, NOT_YOURS, code="not-yours")
            if not await who.run(self.central.company_routes):  # weighed again in the decision's own transaction
                raise Refused(403, NOT_ROUTED, code="not-routed")
            if approve and indices is None:  # "approve all": the parts the list shows this decider, and no other
                listed = await self.company.listed(card_id)
                if not listed:
                    raise Refused(409, STALE, code="stale")
                indices = list(listed)
            # A refusal weighs no rule: it reads no record, and goes through where none can be read.
            allowed, met_held, weighing = await self._weighed(who, me, waiting, wide) if approve else (None, None, None)
            in_force = functools.partial(self._in_force, me.id, via, None)

            def check(conn: Any) -> None:
                in_force(conn)
                if met_held is not None:
                    met_held(conn)

            company = self.company
            decided: Decided = await self._guarded(
                check,
                lambda: company.decide_card(
                    card_id,
                    approve=approve,
                    parts=indices,
                    decider=me.id,
                    issuer="security",
                    allowed=allowed,
                    any_text=wide,
                    weighing=weighing,
                ),
            )
        else:
            decided = await self._decide_a_keys(who, me, via, card_id, approve, indices, wide)
        return JSONResponse({"ok": True, "state": decided.state, "approvals": list(decided.approvals)})

    async def _weighed(
        self, who: Who, me: Decider, waiting: Card, wide: list[int] | None
    ) -> tuple[Allowed, Callable[[Any], None], Weighing]:
        """For ``me``'s approval of the company's card ``waiting`` (``wide``: the indices of its parts approved as any
        text), the requesters' rule: whether ``me`` may approve each part, given its tally (``CardBook.decide``'s
        ``allowed``), weighing who met it in the last 30 days, by its value and by its field where it is approved as
        any text (``_met``, read here: 503 ``unread`` where it cannot be), and the rule's second weighing, on the
        record as the decision's own transaction reads it (``_met_held``, one check, its transaction kept), of the
        parts ``allowed`` weighed last: ``CardBook.decide`` weighs the parts chosen before the re-check, and those the
        re-check left again right before the write, in the same order, so that a part weighed again starts that last
        pass; where the re-check left none, no such pass is made, and the transaction weighs nothing (Ruling 13: the
        decision only ends the card, and writes no approval). The people each requester stands for are read once, in
        the request's threads; a requester the first read did not name refuses the part, never guessed. And what the
        rule weighed of each part approved (``weighed``: what the record said of it, and whom each requester stood for),
        which its approval keeps, so that a renewal weighs the rule again as it was weighed then (``CardBook.decide``'s
        ``weighing``)."""
        held = await self.company.cards.deciding()
        kept = [tallies for card, tallies in held if card.id == waiting.id]
        met = {one for tallies in kept for tally in tallies if tally is not None for one in tally.requesters}
        # A part approved as any text is weighed by every requester of its field (Rulings R50, R51): named too.
        fields = await self._fields(held, lambda card: (wide or ()) if card.id == waiting.id else ())
        met |= {one for field in fields.values() if field is not None for one in field.requesters}
        # Who met each part in the last 30 days, by its value, and by its field where it is approved as any text:
        # read before the rule is weighed, and again in the decision's own transaction (``_met_held``).
        parts = waiting.parts
        fielded = [
            index
            for index in dict.fromkeys(wide or ())
            if type(index) is int and 0 <= index < len(parts) and offers_any_text(parts[index])
        ]
        places = met_places(waiting, fielded)
        asked = {place.key() for place in places}
        by_field = {parts[index].key() for index in fielded}
        found = await self._met(places)
        met |= found.requesters()
        named = await who.run(self._people, met)
        # Each pass of ``allowed`` over the parts, by part, at its place with its tally; the last one last.
        passes: list[dict[Any, tuple[MetPlace, Tally | None]]] = [{}]

        def allowed(card: Card, part: Any, tally: Tally | None) -> bool:
            place = MetPlace(card.scope, card.destination, card.profile, part, wide=part.key() in by_field)
            if part.key() in passes[-1]:  # weighed again: the pass right before the write
                passes.append({})
            passes[-1][part.key()] = (place, tally)
            # Someone who met it since these were read stands for no one known yet: decided again, never guessed.
            if tally is None or place.key() not in asked:  # a part the record was not read for: never weighed
                return False
            of_part = found.met(place)
            if any(
                one not in named for one in (*tally.requesters, *of_part.requesters, *of_part.closed, *of_part.fields)
            ):
                return False
            return may_approve(me.id, tally, me.keys, named, of_part)

        def weighing(card: Card, part: Any, tally: Tally | None) -> Weighed:
            place = MetPlace(card.scope, card.destination, card.profile, part, wide=part.key() in by_field)
            return weighed(tally.requesters if tally is not None else (), named, found.met(place))

        # Ruling 13: weighed in the write's transaction, the pass made after the re-check alone; where it left no part,
        # there is none, and a decision that only ends the card is never refused for what was met meanwhile.
        held = self._met_held(me, named, lambda: list(passes[-1].values()) if len(passes) > 1 else [])
        return allowed, held, weighing

    async def _decide_a_keys(
        self,
        who: Who,
        me: Decider,
        via: object,
        card_id: str,
        approve: bool,
        indices: list[int] | None,
        wide: list[int] | None = None,
    ) -> Decided:
        from latet.server.space_parts import card_holder
        from latet.server.spaces import SpaceUnavailable

        holders = await who.run(card_holder, self.server.db, card_id)
        if len(holders) != 1 or holders[0] not in me.keys:
            raise Refused(404, NO_CARD)
        key = await who.run(self.server.identities.current, holders[0])
        if key is None or key.disabled or key.kind != "key":
            raise Refused(404, NO_CARD)
        try:
            runtime = await self.server.spaces.runtime(key)
            fresh = runtime.gateway.exception_fresh
            if fresh is not None:
                await fresh()  # what other instances wrote of its cards since, read first
        except SpaceUnavailable:
            raise Refused(503, UNREACHED, code="unreached") from None
        parts = runtime.new_parts
        if parts is None:
            raise Refused(503, UNREACHED, code="unreached")
        # Whom the key's cards go to, weighed again in the write's transaction (``_in_force``): what is read outside
        # it (the license, this instance's copy) read here, never while that transaction holds a connection.
        routed = await who.run(self.edition.parts_go_to_in, key.ref())
        return await self._guarded(
            functools.partial(self._in_force, me.id, via, key.id, routed=routed),
            lambda: parts.decide_card(
                card_id, approve=approve, parts=indices, decider=me.id, issuer="controllers", any_text=wide
            ),
        )

    # --- the company's approvals --------------------------------------------------------------------------------

    async def approved(self, request: Request, who: Who) -> Response:
        """``{approved: [...], renewable}``: the company's approvals, and those its security team made for a person
        alone, newest first, each by its kind, place and counts and its state now (``approved_view``); and whether the
        security team renews them now (``renewable``: while the company's cards go to it, as ``renew`` weighs it); for
        the security team alone."""
        await self._decider(who, security=True)
        await self._fresh(who)
        now, applies = self.company.now(), await who.run(self.edition.company_parts_apply)
        renewable = await self._renewable(who)
        rows = sorted(self.company.approved.rows, key=lambda row: (row.granted, row.id), reverse=True)
        names = await who.run(self._names, [row.scope.owner for row in rows])
        listed = [approved_view(row, now, applies=applies, owner_name=names.get(row.scope.owner)) for row in rows]
        return JSONResponse({"approved": listed, "renewable": renewable})

    async def _renewable(self, who: Who) -> bool:
        """Whether the security team renews the company's approvals now: while the company's cards go to it, as
        ``renew`` weighs it first. False where that cannot be read (the settings, the license), so that no Renew is
        offered while the list, and each revoke, still answer; the failure logged by its type alone (its words can name
        the database), once a minute at most."""
        try:
            return bool(await who.run(self.central.company_routes))
        except Exception as exc:
            if count := RENEWABLE_UNREAD.due():
                log.warning(
                    "whether the security team renews approvals now could not be read (%s): none is offered%s",
                    type(exc).__name__,
                    f" ({count} times since the line before)" if count > 1 else "",
                )
            return False

    async def renew(self, request: Request, who: Who) -> Response:
        """An approval of the company's, or one its security team made for a person alone, renewed by a person of the
        security team for 90 days from the database's clock (``NewParts.renew_for_everyone``: granted anew then), its
        entry ``approval.new_part`` with the decision ``renew`` in the write's transaction. It widens, so it is
        weighed as a decision is: by a person of the security role alone (403 ``not-yours`` to anyone else, whom it
        lets through, an administrator, an auditor, a key's controller), while the company's cards go to the security
        team (403 ``not-routed`` once central approvals are off, where a revoke still goes through), in a session the
        company's sign-in opened where the settings ask for it, the license letting the company decide (``serve``):
        each weighed again in the write's own transaction (``_in_force``). Under the requesters' rule (403
        ``requesters``): its requesters are those the approval keeps and those of the record of who met each company
        field in the last 30 days, by its value or, for one of any text, by its field (``_renewal_weighed``), read
        before and again in that transaction, where the rule is weighed again (``_met_held``; 503 ``unread`` where it
        cannot be read, nothing written). Only one in use now, as listed and as its write finds it: 409 ``stale`` for
        one that ended, was revoked, was declared or is suspended. Only one that keeps what its decision weighed
        (``ApprovedPart.weighed``), whole, as listed and as its write finds it: 409 ``not-renewable`` for one made by
        0.17.0 or earlier, or rewritten by such an instance, or whose kept inputs overflowed, or cannot be read whole
        as its record names them (nobody renews it; it ends, and a new card opens). Those inputs are read here, for
        this renewal alone (``NewParts.weighed``: the company's store keeps them apart, and no read of the approvals
        fetches them); 503 ``unread`` where the store cannot be reached, 404 where the approval is no longer kept
        there (pruned since the list was read); the write renews it only while its record names the inputs read
        here. ``{ok, ends}``; 404 for no approval of that
        id."""
        approval = request.path_params["approval"]
        if not APPROVAL_ID.fullmatch(approval):
            raise Refused(404, NO_APPROVAL)
        me = await self._decider(who, security=True)
        via = request.scope.get(VIA)
        await self._fresh(who)
        row = self.company.approved.get(approval)
        if row is None:
            raise Refused(404, NO_APPROVAL)
        if not await who.run(self.central.company_routes):  # weighed again in the write's own transaction
            raise Refused(403, NOT_ROUTED, code="not-routed")
        if approval_state(row, "", self.company.now()) != "active":
            raise Refused(409, NOT_IN_USE, code="stale")
        if row.weighed is None or not renewable(row):  # and again as its write finds it (``NotWeighed``)
            raise Refused(409, NOT_RENEWABLE, code="not-renewable")
        try:
            kept = await self.company.weighed(row)  # read now, for this renewal alone
        except NotWeighed:
            raise Refused(409, NOT_RENEWABLE, code="not-renewable") from None
        except ApprovalGone:  # pruned since it was listed, on any instance
            raise Refused(404, NO_APPROVAL) from None
        except Exception as exc:  # its words can name the database
            raise Refused(503, UNREAD, code="unread") from exc
        met_held = await self._renewal_weighed(who, me, row, kept)
        in_force = functools.partial(self._in_force, me.id, via, None)

        def check(conn: Any) -> None:
            in_force(conn)
            met_held(conn)

        company = self.company
        renewing = functools.partial(company.renew_for_everyone, approval, actor=me.id, weighed=row.weighed)
        done = await self._guarded(check, renewing)  # the write re-checks the inputs ``kept`` was read under
        renewed = self.company.approved.get(approval)
        if not done or renewed is None:
            raise Refused(404, NO_APPROVAL)
        return JSONResponse({"ok": True, "ends": renewed.ends.isoformat()})

    async def _renewal_weighed(self, who: Who, me: Decider, row: ApprovedPart, kept: Weighed) -> Callable[[Any], None]:
        """For ``me``'s renewal of ``row``, the requesters' rule (``may_approve``) twice, each of which must let ``me``
        (403 ``requesters`` otherwise). As things stand now, as a decision weighs it: over the requesters the approval
        keeps (the first 64 its card's tally gave it, or its field's for one of any text), as one tally of its part at
        its place, and those the record of who met each company field holds of it in the last 30 days (``_met``: 503
        ``unread`` where it cannot be read), by its value, or by its field for one of any text, the people each stands
        for read once; and as the decision weighed it then (``as_weighed``), on the inputs the approval kept of it
        (``kept``), the keys ``me`` controlled then and controls now theirs, nobody where they overflowed. A part a
        company approval lets through is not recorded while it applies, and the record lapses long before a renewal,
        so that the kept inputs say who met it then. Gives the rule's second weighing as things stand, on the record
        as the write's own transaction reads it (``_met_held``)."""
        place = MetPlace(row.scope, row.destination, row.profile, row.part, wide=row.any_text)
        # Never written: its id only has to be one (a tally's "t" and 10 hexadecimal characters, as an approval's ten).
        tally = Tally("t" + row.id[1:], row.scope, row.destination, row.profile, row.part, row.requesters, 0, (), (), 0)
        found = await self._met([place])
        named = await who.run(self._people, {*row.requesters, *found.requesters()})
        now = may_approve(me.id, tally, me.keys, named, found.met(place))
        if not now or not as_weighed(me.id, tally, me.keys, kept):
            raise Refused(403, REQUESTERS, code="requesters")
        return self._met_held(me, named, lambda: [(place, tally)])

    async def revoke(self, request: Request, who: Who) -> Response:
        """An approval of the company's revoked for everyone by a person of the security team, at once (it narrows:
        every space's content epoch moves where it is read), its entry ``approval.new_part.revoked`` in the write's
        transaction, with central approvals turned off too (the company's approvals keep applying then, until revoked
        or ended). ``{ok}``, again for one revoked already; 403 ``not-yours`` for anyone else (a person refuses one for
        themselves in their own dashboard); 404 for no approval of that id."""
        approval = request.path_params["approval"]
        if not APPROVAL_ID.fullmatch(approval):
            raise Refused(404, NO_APPROVAL)
        me = await self._decider(who, security=True)
        via = request.scope.get(VIA)
        await self._fresh(who)
        row = self.company.approved.get(approval)
        if row is None:
            raise Refused(404, NO_APPROVAL)
        if row.state == "revoked":
            return JSONResponse({"ok": True})
        company = self.company
        done = await self._guarded(
            functools.partial(self._in_force, me.id, via, None, deciding=False),
            lambda: company.revoke_for_everyone(approval, actor=me.id),
        )
        if not done:
            raise Refused(404, NO_APPROVAL)
        return JSONResponse({"ok": True})
