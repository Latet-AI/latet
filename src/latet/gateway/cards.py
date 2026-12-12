"""The card (``notes/unknown-values-design.md`` §3): the exact set of new parts one request carried, for one scope,
destination and request profile, which every request carrying that set joins until someone decides it; the tally of
who met each part and how often; a refused part's record, which refuses that part for 30 days; and the book that opens,
joins, shows and decides them (§6: a viewer sees only the parts their own requests met).

Two sets are two cards, even where they share a part, so that one person's part never rides on a card many people
wait on (review I-3). Cards are bounded per scope and per requester inside it, a requester's own oldest card dropping
first, never another's, and new cards per requester are limited per hour; a blocked retry of a card already open counts
in memory and writes at most once a minute (review I-10). A card nobody decides is dropped 30 days after it opened, in
every scope, approving nothing: the next request that carries its set opens a new one.

A card, a tally and a refused part hold a request's value, a member's name, an ID's example and the place they were met
at: the client's text, kept under R-79's exception, as the approval made from a card keeps what the card showed
(``approved_parts``). The backend keeps them sealed and bound to a counter, deletes a card's when it is decided or
dropped, and nothing here formats one."""

from __future__ import annotations

import asyncio
import re
import secrets
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal, Protocol, cast, get_args

from latet.gateway.approved_parts import (
    REQUESTERS_KEPT,
    ApprovedPart,
    Destination,
    Issuer,
    PartsScope,
    ScopeKind,
    Weighed,
    any_text_part,
    approve_parts,
    carried,
    matches,
    may_issue,
    part_from_record,
    part_record,
)
from latet.gateway.new_parts import Leaf, NewPart, PartKind, id_shape

if TYPE_CHECKING:
    from latet.state.protocols import PartsBackend

Blocked = Literal["waiting", "refused", "limit"]
# Why no card could be opened for a request (``Blocked``'s ``limit``), each lifted by something else: its requester
# opened as many new cards as an hour takes (``hour``, ``CardLimits.per_hour``: the hour passing lifts it, deciding
# nothing does), its scope is full of other requesters' cards, none of its own to drop (``full``: decisions lift it), or
# it carries more new parts than a card takes (``request``, ``parts_service.PARTS_MOST``: a smaller request).
LimitCause = Literal["hour", "full", "request"]
CardState = Literal["waiting", "decided", "dropped"]
WaitingFor = Literal["you", "security", "administration", "controllers"]
DecidedState = Literal["approved", "refused", "partly"]
PartKey = tuple[str, str, str, str, str]  # NewPart.key()
# Who decides a scope's cards: the person on a computer (``you``); on a server, the edition says (Tasks 13-14).
Routing = Callable[[PartsScope], WaitingFor]

RECORD = 1  # the version of a card's, a tally's and a refused part's record: one of another version is not read
LABEL_CHARS = 64  # a card's label at most: the agent or the profile it names
_STATES: frozenset[str] = frozenset(get_args(CardState))
CARD_ID = re.compile(r"c[0-9a-f]{10}")  # a card's id, as ``card_id`` makes them
_TALLY_ID = re.compile(r"t[0-9a-f]{10}")
_REFUSED_ID = re.compile(r"r[0-9a-f]{10}")
_ID_KINDS = frozenset({"id", "cache-key"})  # the kinds whose card shows one example of the value seen
_EXAMPLE_TAIL = 4  # the characters of an example's tail kept after its prefix (``at_0193…``)
_ELLIPSIS = "\N{HORIZONTAL ELLIPSIS}"
_HOUR = timedelta(hours=1)
# Who may decide a card, by whom it waits for: the person's own (``owner`` on a computer, ``person`` on a server), the
# security team, the administration or a key's controllers.
_DECIDERS: dict[str, frozenset[str]] = {
    "you": frozenset({"owner", "person"}),
    "security": frozenset({"security"}),
    "administration": frozenset({"administration"}),
    "controllers": frozenset({"controllers"}),
}
# Issuers whose approvals count alike (``ApprovedParts._counts``): an approval already in force of the same class covers
# a part, and deciding it again makes none.
_ISSUER_CLASS = {"owner": "own", "person": "own", "security": "company", "controllers": "company"}


class CardNotYours(Exception):
    """The decider may not decide this card, or ask again about this record: another person's, or one that waits for
    someone else (the security team, the administration, a key's controllers). Its words name no part."""

    def __init__(self) -> None:
        super().__init__("this card is not for you to decide")


class NotWithoutOthers(CardNotYours):
    """The decider is among the requesters of a part they chose (their requests met it, or a key they control did),
    and fewer than two others, none of their keys, met it too (design §4, review I-2): another decider approves it, or
    more requesters meet it first. Its words name no part."""

    def __init__(self) -> None:
        Exception.__init__(self, "you met this yourself: someone else decides it, or two others meet it first")


class PartsChosen(ValueError):
    """The parts a decision names are not indices of the card's parts, each once: nothing was written. Its words name
    no part."""

    def __init__(self) -> None:
        super().__init__("the parts chosen: indices of the card's parts, each once")


# What every route answers for any text it cannot take (400 ``any-text``): Latet's words, never a part's.
ANY_TEXT_WORDS = "any_text: the indices of parts it approves, each once, each a new field whose value is a text"


class AnyTextChosen(ValueError):
    """The parts a decision approves as any text (design §4a) are not indices of parts it approves, each once, each a
    new field's leaf whose value is a string; or a refusal names some: nothing was written. Its words name no part."""

    def __init__(self) -> None:
        super().__init__(ANY_TEXT_WORDS)


class CardStale(Exception):
    """The card no longer waits as it was read: decided, dropped (its days past included), unknown, or written
    meanwhile by another process. Nothing was written."""

    def __init__(self) -> None:
        super().__init__("this card no longer waits as it was read")


@dataclass(frozen=True, slots=True)
class CardLimits:
    """The bounds of cards and refused parts (§3 leaves them to the builder): cards waiting at once for an identity or
    a key (``per_scope``) and for a company (``company``); a requester's own in one scope (``per_requester``), their
    oldest dropping first; new cards a requester opens in an hour; how often a card's counts are written while
    requests join it; how long a card nobody decides waits, from when it opened (``card_days``, in every scope: then it
    is dropped, approving nothing); and how long and how many refused parts' records a scope keeps."""

    per_scope: int = 64
    company: int = 512
    per_requester: int = 16
    per_hour: int = 12
    write_seconds: float = 60.0
    card_days: int = 30
    refused_days: int = 30
    refused_most: int = 256


DEFAULT_LIMITS = CardLimits()


def days_after(start: datetime, days: int) -> datetime:
    """``days`` times 86,400 seconds after ``start``, in UTC: elapsed time, whatever zone ``start`` is given in. A time
    in a zone whose clocks change (the database session's, as psycopg gives it, which a book's clock carries on) would
    take its days in that zone's wall time, an hour off across a change."""
    return start.astimezone(UTC) + timedelta(days=days)


def card_waits(card: Card, now: datetime, limits: CardLimits = DEFAULT_LIMITS) -> bool:
    """Whether ``card`` still waits at ``now`` (the clock its book reads, the database's on a server): a card nobody
    decides ends ``limits.card_days`` times 86,400 seconds after it opened (``days_after``), whatever requests joined it
    since."""
    return now.astimezone(UTC) < days_after(card.opened, limits.card_days)


# What a slot of a shared hour came to (``SharedHour.take``): counted within the limit (``counted``), counted past it
# (``past``), or not counted, the count not answering (``uncounted``: the book's own count decides alone).
Slot = Literal["counted", "past", "uncounted"]


class SharedHour(Protocol):
    """The new cards each requester opened in the hour on every process that opens their cards (a server's instances,
    in Valkey: ``server.space_parts.ValkeyHour``), beside a book's own count, which applies all the same. ``take``: a
    slot taken right before a card opens, and whether it was counted within ``limit`` in the ``window`` seconds from
    the requester's first (``Slot``). ``give_back``: the counted slot of a card whose write failed, never one left
    uncounted. Neither raises (but a cancellation); each answers within a bound of its own, its book's lock held."""

    async def take(self, requester: str, limit: int, window: float) -> Slot: ...

    async def give_back(self, requester: str) -> None: ...


def _aware(value: object) -> bool:
    return isinstance(value, datetime) and value.utcoffset() is not None


def _requesters(value: object) -> bool:
    return type(value) is tuple and len(value) <= REQUESTERS_KEPT and all(isinstance(one, str) for one in value)


def _each_of(pairs: object, requesters: tuple[str, ...], kind: type) -> bool:
    """Whether ``pairs`` holds ``(requester, value)`` pairs, a value of ``kind`` (an int at least 0) for requesters
    among ``requesters``, each once."""
    if type(pairs) is not tuple:
        return False
    whose = []
    for pair in pairs:
        if type(pair) is not tuple or len(pair) != 2 or not isinstance(pair[0], str) or type(pair[1]) is not kind:
            return False
        if kind is int and pair[1] < 0:
            return False
        whose.append(pair[0])
    return len(set(whose)) == len(whose) and set(whose) <= set(requesters)


def _places(scope: object, destination: object, profile: object) -> None:
    if type(scope) is not PartsScope or type(destination) is not Destination:
        raise ValueError("a card's scope or destination")
    if not isinstance(profile, str) or not profile:
        raise ValueError("a card's request profile")


def _carried_parts(parts: Iterable[NewPart]) -> tuple[NewPart, ...]:
    """The distinct parts of a set (by ``NewPart.key``, the first of each kept), each one a card can show: a value, an
    ID, a cache key or a model by what it shows, a member by its value or its kind (Ruling R13)."""
    kept: dict[PartKey, NewPart] = {}
    for part in parts:
        if type(part) is not NewPart:
            raise ValueError("not a new part")
        if part.shown is None and part.kind != "member":
            raise ValueError(f"a new {part.kind} no card can show never reaches one: the walk refuses it")
        kept.setdefault(part.key(), part)
    if not kept:
        raise ValueError("a card holds one new part at least")
    return tuple(kept.values())


@dataclass(frozen=True, slots=True, repr=False)
class Card:
    """One card: ``parts``, the exact set one request carried (each once, in that request's order), for ``scope``,
    ``destination`` and ``profile`` (the request profile's id); ``label``, the agent or profile its requests named;
    ``opened`` when its first request was blocked, by ``requester`` (an identity's or a key's id, ``""`` on a
    computer); ``counter``, the write its row is at; and its ``state``.

    Its parts and label are the client's text: its repr names only its id, its parts' count, its scope's kind, its
    counter and its state (R-79)."""

    id: str
    scope: PartsScope
    destination: Destination
    profile: str
    label: str
    parts: tuple[NewPart, ...]
    opened: datetime
    counter: int
    state: CardState
    requester: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not CARD_ID.fullmatch(self.id):
            raise ValueError("a card's id")
        _places(self.scope, self.destination, self.profile)
        if not isinstance(self.label, str) or not 0 < len(self.label) <= LABEL_CHARS:
            raise ValueError("a card's label")
        if type(self.parts) is not tuple or _carried_parts(self.parts) != self.parts:
            raise ValueError("a card's parts: each once, each one a card can show")
        if not _aware(self.opened) or type(self.counter) is not int or self.counter < 1:
            raise ValueError("a card's time or counter")
        if self.state not in _STATES or not isinstance(self.requester, str):
            raise ValueError("a card's state or requester")

    def part_keys(self) -> frozenset[PartKey]:
        """Its set, by each part's ``NewPart.key``."""
        return frozenset(part.key() for part in self.parts)

    def __repr__(self) -> str:
        return (
            f"Card(id={self.id!r}, parts={len(self.parts)}, scope={self.scope.kind!r}, counter={self.counter}, "
            f"state={self.state!r})"
        )


@dataclass(frozen=True, slots=True, repr=False)
class Tally:
    """Who met one part, in one scope, for one destination and profile, and how often: the first ``REQUESTERS_KEPT``
    distinct requesters and the requests that carried it; for an ID or a cache key, the ``examples`` seen, one per
    requester kept, each cut to its prefix (``cut_example``): the part is keyed by its shape, so the requesters whose
    IDs have that shape meet one part, and each is shown their own example alone, never another's (Security 5, §6);
    for a part the card shows no value of (a member's leaf, keyed without its length), the ``lengths`` of the values
    sent, one per requester kept, each shown to that requester alone (Ruling R27); ``counter``, the write its row is at
    (0: never written)."""

    id: str
    scope: PartsScope
    destination: Destination
    profile: str
    part: NewPart
    requesters: tuple[str, ...]
    requests: int
    examples: tuple[tuple[str, str], ...]
    lengths: tuple[tuple[str, int], ...]
    counter: int

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not _TALLY_ID.fullmatch(self.id):
            raise ValueError("a tally's id")
        _places(self.scope, self.destination, self.profile)
        if type(self.part) is not NewPart or not _requesters(self.requesters):
            raise ValueError("a tally's part or requesters")
        if type(self.requests) is not int or self.requests < 0 or type(self.counter) is not int or self.counter < 0:
            raise ValueError("a tally's counts")
        if not _each_of(self.examples, self.requesters, str) or not _each_of(self.lengths, self.requesters, int):
            raise ValueError("a tally's examples and lengths: one at most for each requester it keeps")

    def met(self, requester: str, example: str | None, length: int | None) -> Tally:
        """One request more, by ``requester``; its example and its value's length kept when it is a requester kept
        with none yet."""
        requesters = self.requesters
        if requester not in requesters and len(requesters) < REQUESTERS_KEPT:
            requesters = (*requesters, requester)
        examples, lengths = self.examples, self.lengths
        if requester in requesters:
            if example is not None and self.example_of(requester) is None:
                examples = (*examples, (requester, example))
            if length is not None and self.length_of(requester) is None:
                lengths = (*lengths, (requester, length))
        return replace(self, requesters=requesters, requests=self.requests + 1, examples=examples, lengths=lengths)

    def example_of(self, requester: str) -> str | None:
        """The example of ``requester``'s own requests, None where none of them carried one or they are not kept."""
        return next((cut for who, cut in self.examples if who == requester), None)

    def length_of(self, requester: str) -> int | None:
        """The length of ``requester``'s own value of a part the card shows no value of, None where they are not
        kept."""
        return next((length for who, length in self.lengths if who == requester), None)

    def __repr__(self) -> str:
        return (
            f"Tally(id={self.id!r}, kind={self.part.kind!r}, people={len(self.requesters)}, requests={self.requests}, "
            f"counter={self.counter})"
        )


@dataclass(frozen=True, slots=True, repr=False)
class RefusedPart:
    """A refused part's record: ``part``, refused for ``scope``, ``destination`` and ``profile`` at ``refused``. While
    it lasts (``CardLimits.refused_days``) a request holding it is refused and opens no card, until a requester asks
    again (``asked_again``), once per record. ``requesters``: those whose requests met it, who may ask again;
    ``counter``: the write its row is at."""

    id: str
    scope: PartsScope
    destination: Destination
    profile: str
    part: NewPart
    refused: datetime
    asked_again: bool
    requesters: tuple[str, ...] = ()
    counter: int = 1

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not _REFUSED_ID.fullmatch(self.id):
            raise ValueError("a refused part's id")
        _places(self.scope, self.destination, self.profile)
        if type(self.part) is not NewPart or not _aware(self.refused) or type(self.asked_again) is not bool:
            raise ValueError("a refused part's part, time or state")
        if not _requesters(self.requesters) or type(self.counter) is not int or self.counter < 1:
            raise ValueError("a refused part's requesters or counter")

    def __repr__(self) -> str:
        return (
            f"RefusedPart(id={self.id!r}, kind={self.part.kind!r}, scope={self.scope.kind!r}, "
            f"asked_again={self.asked_again}, counter={self.counter})"
        )


# Whether a decider may approve one part of a card, given its tally (None where none is kept): the requesters' rule
# (Latet Enterprise's ``ee.new_parts.may_approve``), read again right before anything is written.
Allowed = Callable[[Card, NewPart, Tally | None], bool]
# What the requesters' rule weighed of one part of a card that the decider approves, given its tally (None where none
# is kept): what each approval keeps of it (``ApprovedPart.weighed``).
Weighing = Callable[[Card, NewPart, Tally | None], Weighed]

# What Task 9 gives ``decide``: of the parts it is given of a card (or of a refused part's record, when the dashboard
# shows it), those no detector stops now, read with the requester's rules and vault as they are then (§3: when shown
# and when approved); any other is taken off. What it answers beyond what it was given is ignored.
Recheck = Callable[[Card | RefusedPart, tuple[NewPart, ...]], Awaitable[Collection[NewPart]]]


@dataclass(frozen=True, slots=True, repr=False)
class PartView:
    """One part of a card as a viewer sees it: its ``index`` on the card (what deciding it part by part names), kind,
    place and holder; ``leaf``, its value's JSON kind (Latet's word, given with the history off too: a card says "a
    number" of a number it does not show, and nothing of an empty object or array, Ruling R15); ``shown``, the value,
    shape or name the card shows (None where the viewer's history is off);
    ``example``, one ID or cache key the viewer's own requests sent, cut to its prefix (None for any other kind, with
    history off, or when none of their requests carried one); the ``length`` of the viewer's own value (of a value
    the card shows, the same for everyone; None where the viewer's is not kept, Ruling R27, or where their history is
    off, Ruling R31); and how many distinct requesters (``people``) and requests met it, ``alone`` when one requester
    did."""

    index: int
    kind: PartKind
    place: str
    holder: str
    leaf: Leaf
    shown: str | None
    example: str | None
    length: int | None
    people: int
    requests: int
    alone: bool

    def __repr__(self) -> str:
        return (
            f"PartView(index={self.index}, kind={self.kind!r}, length={self.length}, people={self.people}, "
            f"requests={self.requests})"
        )


@dataclass(frozen=True, slots=True, repr=False)
class CardView:
    """A card as a viewer sees it: its id, label, destination's name, scope's kind, whom it waits for, the parts the
    viewer's own requests met, how many ``others`` it holds, and when it was opened."""

    id: str
    label: str
    destination: str
    scope_kind: ScopeKind
    waiting_for: WaitingFor
    parts: tuple[PartView, ...]
    others: int
    opened: datetime

    def __repr__(self) -> str:
        return (
            f"CardView(id={self.id!r}, parts={len(self.parts)}, others={self.others}, waiting_for={self.waiting_for!r})"
        )


@dataclass(frozen=True, slots=True)
class Decided:
    """What deciding a card did: ``approved`` when every part of the card is approved now, ``refused`` when none is
    (refused, or each taken off because a detector now stops it), ``partly`` otherwise; and the approvals that admit
    its parts, those made and those already in force (never made twice)."""

    state: DecidedState
    approvals: tuple[str, ...]


@dataclass(frozen=True, slots=True, repr=False)
class CardsKept:
    """What a backend keeps of cards: the cards that wait, their parts' tallies and the refused parts' records."""

    cards: tuple[Card, ...] = ()
    tallies: tuple[Tally, ...] = ()
    refused: tuple[RefusedPart, ...] = ()

    def __repr__(self) -> str:
        return f"CardsKept(cards={len(self.cards)}, tallies={len(self.tallies)}, refused={len(self.refused)})"


@dataclass(frozen=True, slots=True, repr=False)
class CardsChange:
    """One write of a backend, in one transaction: cards opened or kept (``cards``) and ended (``ended``, decided or
    dropped: their rows go), tallies kept and gone, refused parts kept and gone, each at its ``counter``, one past the
    one kept (1 for a new row); and the approvals a decision makes (Task 7's rows). ``now``: when, which ends the
    counter rows of rows ended 30 days before."""

    now: datetime
    cards: tuple[Card, ...] = ()
    ended: tuple[Card, ...] = ()
    tallies: tuple[Tally, ...] = ()
    tallies_gone: tuple[Tally, ...] = ()
    refused: tuple[RefusedPart, ...] = ()
    refused_gone: tuple[RefusedPart, ...] = ()
    approvals: tuple[ApprovedPart, ...] = ()

    def empty(self) -> bool:
        return not (
            self.cards
            or self.ended
            or self.tallies
            or self.tallies_gone
            or self.refused
            or self.refused_gone
            or self.approvals
        )

    def __repr__(self) -> str:
        return (
            f"CardsChange(cards={len(self.cards)}, ended={len(self.ended)}, tallies={len(self.tallies)}, "
            f"tallies_gone={len(self.tallies_gone)}, refused={len(self.refused)}, "
            f"refused_gone={len(self.refused_gone)}, approvals={len(self.approvals)})"
        )


def card_id() -> str:
    """A new card's id: ``c`` and 10 lowercase hexadecimal characters."""
    return "c" + secrets.token_hex(5)


def tally_id() -> str:
    return "t" + secrets.token_hex(5)


def refused_id() -> str:
    """A new refused part's record's id: ``r`` and 10 lowercase hexadecimal characters."""
    return "r" + secrets.token_hex(5)


def scope_text(scope: PartsScope) -> str:
    """A scope as a row names it, ``<kind>:<owner>``: what the row is sealed with, with its id and counter."""
    return f"{scope.kind}:{scope.owner}"


def default_routing(scope: PartsScope) -> WaitingFor:
    """Whom a scope's cards wait for, before an edition says otherwise: a person's identity for that person, an API
    key for the administration, the company for its security team."""
    if scope.kind == "identity":
        return "you"
    return "administration" if scope.kind == "key" else "security"


def field_tally(
    card: Card,
    part: NewPart,
    tallies: Iterable[Tally | None],
    refused: Iterable[RefusedPart] = (),
    approvals: Iterable[ApprovedPart] = (),
) -> Tally | None:
    """Who met ``part``'s field, for a part decided as any text (design §4a, Rulings R50 and R51): one tally of every
    requester whose requests met a new part of that kind, place, holder and leaf for ``card``'s scope, destination and
    profile, whatever its value, since the approval reaches every value there and the requesters' rule weighs whoever
    met any of them: those of the cards that wait (each value's tally among ``tallies``, and the one of a text no card
    shows), of the refused parts' records there (``refused``: a card refused is no longer counted by a tally) and of the
    approvals kept there, in any state (``approvals``: a card approved is not either). A card dropped as its requester's
    oldest leaves nothing here: Latet Enterprise's rule adds whom its record of who met each company field holds, every
    value of the field met in the last 30 days, whatever became of the cards. Built on the part's own tally where one is
    kept, its requesters first and the first ``REQUESTERS_KEPT`` kept, its requests summed; never written. None where no
    tally is kept of the field."""
    where, field = (card.scope, card.destination, card.profile), part.key()[:4]

    def there(row: Tally | RefusedPart | ApprovedPart) -> bool:
        return (row.scope, row.destination, row.profile) == where and row.part.key()[:4] == field

    found = {tally.id: tally for tally in tallies if tally is not None and there(tally)}
    if not found:
        return None
    own = next((tally for tally in found.values() if tally.part.key() == part.key()), next(iter(found.values())))
    ordered = [own, *(tally for tally in found.values() if tally is not own)]
    met = [one for tally in ordered for one in tally.requesters]
    met += [one for record in refused if there(record) for one in record.requesters]
    met += [one for row in approvals if there(row) for one in row.requesters]
    requesters = tuple(dict.fromkeys(met))[:REQUESTERS_KEPT]
    requests = sum(tally.requests for tally in ordered)
    return replace(own, requesters=requesters, requests=requests, examples=(), lengths=())


def cut_example(part: NewPart, value: str) -> str | None:
    """One ID or cache key seen, as a card keeps it (§3): its prefix and the first 4 characters of its tail
    (``at_0193…``), where ``value`` has the very shape the part shows; None for any other value or kind."""
    if part.kind not in _ID_KINDS or part.shown is None or not isinstance(value, str):
        return None
    if id_shape(value, bare=part.kind == "cache-key") != part.shown:
        return None
    prefix = part.shown.index("<")
    return value[: prefix + _EXAMPLE_TAIL] + _ELLIPSIS


# --- records -------------------------------------------------------------------------------------------------------


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError
    return value


def _time(value: object) -> datetime:
    parsed = datetime.fromisoformat(_text(value))
    if not _aware(parsed):
        raise ValueError
    return parsed


def _texts(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise ValueError
    return tuple(_text(one) for one in value)


def _where(data: dict[str, Any]) -> tuple[PartsScope, Destination, str]:
    kind, owner = data["scope"]
    name, origin = data["destination"]
    if kind not in get_args(ScopeKind):
        raise ValueError
    scope = PartsScope(cast(ScopeKind, kind), _text(owner))
    return scope, Destination(_text(name), _text(origin)), _text(data["profile"])


def _record(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict) or type(data.get("v")) is not int or data["v"] != RECORD:
        raise ValueError
    return data


def _common(row: Card | Tally | RefusedPart) -> dict[str, Any]:
    return {
        "v": RECORD,
        "id": row.id,
        "scope": [row.scope.kind, row.scope.owner],
        "destination": [row.destination.name, row.destination.origin],
        "profile": row.profile,
    }


def card_record(card: Card) -> dict[str, Any]:
    """A card as the JSON a backend seals (``card_from_record`` reads it back); its counter is its row's."""
    return {
        **_common(card),
        "label": card.label,
        "requester": card.requester,
        "parts": [part_record(part) for part in card.parts],
        "opened": card.opened.isoformat(),
    }


def card_from_record(data: Any, *, counter: int) -> Card:
    """A waiting card from its record, at its row's ``counter``. Raises ``ValueError`` for anything else."""
    try:
        data = _record(data)
        scope, destination, profile = _where(data)
        if not isinstance(data["parts"], list):
            raise ValueError
        parts = tuple(part_from_record(part) for part in data["parts"])
        return Card(
            _text(data["id"]),
            scope,
            destination,
            profile,
            _text(data["label"]),
            parts,
            _time(data["opened"]),
            counter,
            "waiting",
            _text(data["requester"]),
        )
    except (KeyError, TypeError, ValueError):
        raise ValueError("not a card's record") from None


def tally_record(tally: Tally) -> dict[str, Any]:
    return {
        **_common(tally),
        "part": part_record(tally.part),
        "requesters": list(tally.requesters),
        "requests": tally.requests,
        "examples": [list(pair) for pair in tally.examples],
        "lengths": [list(pair) for pair in tally.lengths],
    }


def tally_from_record(data: Any, *, counter: int) -> Tally:
    try:
        data = _record(data)
        scope, destination, profile = _where(data)
        if not isinstance(data["examples"], list):
            raise ValueError
        examples = tuple((_text(who), _text(cut)) for who, cut in data["examples"])
        if not isinstance(data["lengths"], list):
            raise ValueError
        lengths = tuple((_text(who), length) for who, length in data["lengths"])
        return Tally(
            _text(data["id"]),
            scope,
            destination,
            profile,
            part_from_record(data["part"]),
            _texts(data["requesters"]),
            data["requests"],
            examples,
            lengths,
            counter,
        )
    except (KeyError, TypeError, ValueError):
        raise ValueError("not a tally's record") from None


def refused_record(record: RefusedPart) -> dict[str, Any]:
    return {
        **_common(record),
        "part": part_record(record.part),
        "refused": record.refused.isoformat(),
        "asked_again": record.asked_again,
        "requesters": list(record.requesters),
    }


def refused_from_record(data: Any, *, counter: int) -> RefusedPart:
    try:
        data = _record(data)
        scope, destination, profile = _where(data)
        return RefusedPart(
            _text(data["id"]),
            scope,
            destination,
            profile,
            part_from_record(data["part"]),
            _time(data["refused"]),
            data["asked_again"],
            _texts(data["requesters"]),
            counter,
        )
    except (KeyError, TypeError, ValueError):
        raise ValueError("not a refused part's record") from None


# --- the book ------------------------------------------------------------------------------------------------------

_Where = tuple[PartsScope, Destination, str]
_SetKey = tuple[PartsScope, Destination, str, frozenset[PartKey]]
_TallyKey = tuple[PartsScope, Destination, str, PartKey]


def _where_of(row: Card | Tally | RefusedPart) -> _Where:
    return (row.scope, row.destination, row.profile)


def _set_key(card: Card) -> _SetKey:
    return (card.scope, card.destination, card.profile, card.part_keys())


def _tally_key(where: _Where, part: NewPart) -> _TallyKey:
    return (*where, part.key())


def _next[Row: (Card, Tally, RefusedPart)](row: Row) -> Row:
    """``row`` at the write after the one it is at."""
    return replace(row, counter=row.counter + 1)


class CardBook:
    """The cards of a backend (``state.protocols.PartsBackend``), the tallies of their parts and the refused parts'
    records, read once and kept in memory: on a computer this process alone writes them. Every method waits on the
    backend in its own thread, its steps serialised by one lock. ``clock``: the time cards are opened, refused and
    approved at (aware); ``routing``: whom a scope's cards wait for, which also says who may decide them;
    ``shared_hour``: the new cards each requester opened in the hour on every process that opens their cards (a
    server's instances), weighed beside this book's own count (None: this book's alone, a computer's)."""

    def __init__(
        self,
        backend: PartsBackend,
        *,
        clock: Callable[[], datetime],
        limits: CardLimits = DEFAULT_LIMITS,
        routing: Routing = default_routing,
        shared_hour: SharedHour | None = None,
    ) -> None:
        self._backend = backend
        self._clock = clock
        self.limits = limits
        self._routing = routing
        self._shared_hour = shared_hour
        self._lock = asyncio.Lock()
        self._loaded = False
        self._cards: dict[str, Card] = {}
        self._sets: dict[_SetKey, str] = {}
        self._tallies: dict[_TallyKey, Tally] = {}
        self._refused: dict[_TallyKey, RefusedPart] = {}
        # What the next write carries: cards opened and ended, tallies counted in memory since they were written or
        # gone, refused parts' records kept or gone.
        self._opened: dict[str, Card] = {}
        self._ended: dict[str, Card] = {}
        self._dirty: set[_TallyKey] = set()
        self._tallies_gone: dict[str, Tally] = {}
        self._refused_put: dict[str, RefusedPart] = {}
        self._refused_gone: dict[str, RefusedPart] = {}
        # Kept across a reading again: when each card's counts were last written, and the cards each requester opened
        # (by card, in the last hour).
        self._written: dict[str, datetime] = {}
        # The backend's counter memory is known to hold everything up to (``reread``): the one the approvals were last
        # read at, moved by this book's own writes while each is the very next one (nothing another process wrote
        # between); None while it is not known.
        self.current_at: int | None = None
        self._openings: dict[str, dict[str, datetime]] = {}

    def __repr__(self) -> str:
        return f"CardBook(cards={len(self._cards)}, refused={len(self._refused)}, loaded={self._loaded})"

    def _now(self) -> datetime:
        now = self._clock()
        if not _aware(now):
            raise ValueError("a card's clock, with its zone")
        return now

    # --- memory -----------------------------------------------------------------------------------------------------

    def _forget(self) -> None:
        """What memory holds dropped, read again from the backend at the next call: after a write that failed, the
        backend's is what holds."""
        self._loaded = False
        for held in (
            self._cards,
            self._sets,
            self._tallies,
            self._refused,
            self._opened,
            self._ended,
            self._tallies_gone,
            self._refused_put,
            self._refused_gone,
        ):
            held.clear()
        self._dirty.clear()

    async def _ensure(self) -> None:
        if self._loaded:
            return
        kept = await self._backend.load_cards()
        self._forget()
        for card in sorted(kept.cards, key=lambda card: (card.opened, card.id)):
            if card.state != "waiting":
                continue
            if _set_key(card) in self._sets:  # a second card of one set: the first one stands
                self._ended[card.id] = _next(replace(card, state="dropped"))
                continue
            self._cards[card.id] = card
            self._sets[_set_key(card)] = card.id
            self._openings.setdefault(card.requester, {}).setdefault(card.id, card.opened)
        held = {_tally_key(_where_of(card), part) for card in self._cards.values() for part in card.parts}
        for tally in kept.tallies:
            key = _tally_key(_where_of(tally), tally.part)
            if key in held and key not in self._tallies:
                self._tallies[key] = tally
            else:  # a tally no card waiting holds: it goes at the next write
                self._tallies_gone[tally.id] = tally
        for record in sorted(kept.refused, key=lambda record: (record.refused, record.id)):
            key = _tally_key(_where_of(record), record.part)
            older = self._refused.get(key)
            if older is not None:
                self._refused_gone[older.id] = older
            self._refused[key] = record
        self._loaded = True

    def _lasts(self, record: RefusedPart, now: datetime) -> bool:
        """Whether ``record`` still refuses at ``now``: ``refused_days`` times 86,400 seconds from the refusal."""
        return now.astimezone(UTC) < days_after(record.refused, self.limits.refused_days)

    def _drop_refused(self, key: _TallyKey) -> None:
        """A refused part's record gone from memory, and from the backend at the next write: at the write after the
        one kept (a record not written yet goes with nothing to write)."""
        record = self._refused.pop(key)
        pending = self._refused_put.pop(record.id, None)
        if pending is None:
            self._refused_gone[record.id] = record
        elif pending.counter > 1:
            self._refused_gone[record.id] = replace(pending, counter=pending.counter - 1)

    def _waits(self, card: Card, now: datetime) -> bool:
        return card_waits(card, now, self.limits)

    def _expire(self, now: datetime) -> None:
        """The cards and the refused parts' records past their days: gone at the next write. A card past its days is
        dropped as a requester's oldest card is (its tallies with it), approving nothing; every read leaves it out
        until then."""
        for card in [card for card in self._cards.values() if not self._waits(card, now)]:
            self._end(card, "dropped")
        for key, record in list(self._refused.items()):
            if not self._lasts(record, now):
                self._drop_refused(key)

    def _holds(self, key: _TallyKey) -> bool:
        where, part_key = key[:3], key[3]
        return any(_where_of(card) == where and part_key in card.part_keys() for card in self._cards.values())

    def _meet(
        self, card: Card, requester: str, examples: Mapping[PartKey, str] | None, sent: Iterable[NewPart]
    ) -> None:
        """One request of ``requester`` carrying ``card``'s set (``sent``, its own parts): each part's tally counts it,
        in memory, with that request's example and, for a part the card shows no value of, its value's length."""
        lengths = {part.key(): part.length for part in sent if part.shown is None}
        for part in card.parts:
            key = _tally_key(_where_of(card), part)
            tally = self._tallies.get(key)
            if tally is None:
                taken = {held.id for held in self._tallies.values()} | set(self._tallies_gone)
                new = tally_id()
                while new in taken:
                    new = tally_id()
                tally = Tally(new, card.scope, card.destination, card.profile, part, (), 0, (), (), 0)
            value = examples.get(part.key()) if examples else None
            example = cut_example(part, value) if value is not None else None
            self._tallies[key] = tally.met(requester, example, lengths.get(part.key()))
            self._dirty.add(key)

    def _end(self, card: Card, state: CardState) -> dict[_TallyKey, Tally]:
        """``card`` ended (decided or dropped) in memory: its row goes at the next write, and so do the tallies no card
        still waiting holds, which are given back."""
        del self._cards[card.id]
        self._sets.pop(_set_key(card), None)
        self._written.pop(card.id, None)
        self._ended[card.id] = _next(replace(card, state=state))
        gone: dict[_TallyKey, Tally] = {}
        for part in card.parts:
            key = _tally_key(_where_of(card), part)
            if key in self._tallies and not self._holds(key):
                tally = self._tallies.pop(key)
                self._dirty.discard(key)
                gone[key] = tally
                if tally.counter:
                    self._tallies_gone[tally.id] = tally
        return gone

    def _bound_refused(self, scope: PartsScope) -> None:
        """A scope's refused parts' records within ``refused_most``: the oldest go first."""
        theirs = sorted(
            ((key, record) for key, record in self._refused.items() if record.scope == scope),
            key=lambda item: (item[1].refused, item[1].id),
        )
        for key, _record in theirs[: max(0, len(theirs) - self.limits.refused_most)]:
            self._drop_refused(key)

    async def _write(self, now: datetime, approvals: Sequence[ApprovedPart] = ()) -> None:
        """What memory holds that the backend does not, written in one transaction; memory read again should it fail."""
        change = CardsChange(
            now,
            cards=tuple(self._opened.values()),
            ended=tuple(self._ended.values()),
            tallies=tuple(_next(self._tallies[key]) for key in self._dirty if key in self._tallies),
            tallies_gone=tuple(_next(tally) for tally in self._tallies_gone.values()),
            refused=tuple(self._refused_put.values()),
            refused_gone=tuple(_next(record) for record in self._refused_gone.values()),
            approvals=tuple(approvals),
        )
        if change.empty():
            return
        try:
            counter = await self._backend.write_cards(change)
        except BaseException:
            self._forget()
            raise
        # Its own write, the very next after what memory holds: nothing another process wrote is missed by it, and a
        # reading again for this counter has nothing to read (its counts kept in memory stay).
        known = self.current_at
        self.current_at = counter if known is not None and counter == known + 1 else None
        for tally in change.tallies:
            self._tallies[_tally_key(_where_of(tally), tally.part)] = tally
        self._opened.clear()
        self._ended.clear()
        self._dirty.clear()
        self._tallies_gone.clear()
        self._refused_put.clear()
        self._refused_gone.clear()

    # --- blocked requests ---------------------------------------------------------------------------------------------

    async def blocked(
        self,
        parts: Iterable[NewPart],
        *,
        requester: str,
        scope: PartsScope,
        destination: Destination,
        profile: str,
        label: str,
        examples: Mapping[PartKey, str] | None = None,
    ) -> tuple[Blocked, str | None]:
        """A request of ``requester`` whose new ``parts`` wait (those no approval admits), for ``scope``,
        ``destination`` and ``profile``, its agent or profile ``label``: ``("refused", id)`` when one of its parts has
        a refused part's record that lasts (the first, in the request's order); ``("waiting", id)`` when its exact set
        joins the card that waits for it, or opens one; ``("limit", cause)`` when no card could be opened, past
        ``per_hour`` new cards of this requester in the hour (``hour``: this book's own, and on a server every
        instance's, ``shared_hour``), or with the scope full and no card of the requester's own to drop (``full``: never
        another requester's). ``examples``: the request's IDs and cache keys as sent, by part, of which a card keeps one
        example per requester cut to its prefix (``cut_example``), shown to that requester alone, and nothing else."""
        carried_parts = _carried_parts(parts)
        _places(scope, destination, profile)
        if not isinstance(requester, str) or not isinstance(label, str) or not 0 < len(label) <= LABEL_CHARS:
            raise ValueError("a blocked request's requester or label")
        async with self._lock:
            await self._ensure()
            now = self._now()
            self._expire(now)
            where = (scope, destination, profile)
            for part in carried_parts:
                record = self._refused.get(_tally_key(where, part))
                if record is not None and not record.asked_again and self._lasts(record, now):
                    return "refused", record.id
            joined = self._sets.get((*where, frozenset(part.key() for part in carried_parts)))
            if joined is not None:
                card = self._cards[joined]
                self._meet(card, requester, examples, carried_parts)
                last = self._written.get(card.id)
                if last is None or now < last or (now - last).total_seconds() >= self.limits.write_seconds:
                    await self._write(now)
                    self._written[card.id] = now
                return "waiting", card.id
            return await self._open(carried_parts, requester, where, label, examples, now)

    async def _open(
        self,
        parts: tuple[NewPart, ...],
        requester: str,
        where: _Where,
        label: str,
        examples: Mapping[PartKey, str] | None,
        now: datetime,
    ) -> tuple[Blocked, str | None]:
        for opener, opened in list(self._openings.items()):
            recent = {card: at for card, at in opened.items() if at > now - _HOUR}
            if recent:
                self._openings[opener] = recent
            else:
                del self._openings[opener]
        if len(self._openings.get(requester, {})) >= self.limits.per_hour:
            return "limit", "hour"
        scope = where[0]
        in_scope = [card for card in self._cards.values() if card.scope == scope]
        theirs = sorted((card for card in in_scope if card.requester == requester), key=lambda c: (c.opened, c.id))
        drop = theirs[0] if len(theirs) >= self.limits.per_requester else None
        most = self.limits.company if scope.kind == "company" else self.limits.per_scope
        if drop is None and len(in_scope) >= most:
            if not theirs:
                return "limit", "full"
            drop = theirs[0]
        # The hour on every process last, once a card is sure to open here: a slot is taken for no card this book
        # refuses on its own.
        shared = self._shared_hour
        slot: Slot = "uncounted"
        if shared is not None:
            slot = await shared.take(requester, self.limits.per_hour, _HOUR.total_seconds())
            if slot == "past":
                return "limit", "hour"
        new = card_id()
        while new in self._cards or new in self._ended:
            new = card_id()
        card = Card(new, *where, label, parts, now, 1, "waiting", requester)
        self._cards[card.id] = card
        self._sets[_set_key(card)] = card.id
        self._opened[card.id] = card
        self._meet(card, requester, examples, parts)
        if drop is not None:  # after the new card holds its parts: a tally both hold stays
            self._end(drop, "dropped")
        try:
            await self._write(now)
        except Exception:  # not opened: a slot counted is given back (a write cancelled may have been kept: it stays)
            if shared is not None and slot == "counted":
                await shared.give_back(requester)
            raise
        self._written[card.id] = now
        self._openings.setdefault(requester, {})[card.id] = now
        return "waiting", card.id

    async def reread(self, counter: int | None = None) -> None:
        """What memory holds read again from the backend at the next call, unless it holds everything up to
        ``counter`` already (its own write made it, ``current_at``): another process wrote it (a server's space, whose
        cards every instance writes, ``NewParts.refresh``). The counts memory holds and has not written yet are given
        up with it; when each card was last written, and the cards each requester opened in the last hour, are kept.
        From then on memory counts as holding ``counter``'s writes, which the next reading reads."""
        async with self._lock:
            if counter is not None and self.current_at is not None and counter <= self.current_at:
                return
            self._loaded = False
            self.current_at = counter

    async def flush(self) -> None:
        """The counts that wait in memory written now (the daemon's stop), and the cards and records past their days
        gone."""
        async with self._lock:
            await self._ensure()
            now = self._now()
            self._expire(now)
            await self._write(now)

    # --- what a viewer sees -------------------------------------------------------------------------------------------

    async def cards(self, *, viewer: str, history_on: bool) -> list[CardView]:
        """The cards that wait and that ``viewer``'s requests met, oldest first, each with only the parts their own
        requests met (the card's opener met them all) and a count of the others (§6). With ``history_on`` False, no
        value, shape, name, example or length: kinds and places only (Ruling R31: a short word's length nearly gives it
        away)."""
        async with self._lock:
            await self._ensure()
            views: list[CardView] = []
            for card in self._waiting_now():
                seen: list[PartView] = []
                for index, part in enumerate(card.parts):
                    tally = self._tallies.get(_tally_key(_where_of(card), part))
                    if viewer != card.requester and (tally is None or viewer not in tally.requesters):
                        continue
                    people = len(tally.requesters) if tally is not None else 0
                    # The viewer's own example alone: the part is keyed by its shape, others' IDs have it too.
                    example = tally.example_of(viewer) if tally is not None and part.kind in _ID_KINDS else None
                    # Ruling R27: of a part the card shows no value of, the length of the viewer's own value (the card
                    # keeps its opener's), never another's.
                    length: int | None = part.length
                    if part.shown is None:
                        length = tally.length_of(viewer) if tally is not None else None
                        if length is None and viewer == card.requester:
                            length = part.length
                    seen.append(
                        PartView(
                            index,
                            part.kind,
                            part.place,
                            part.holder,
                            part.leaf,
                            part.shown if history_on else None,
                            example if history_on else None,
                            length if history_on else None,
                            people,
                            tally.requests if tally is not None else 0,
                            people == 1,
                        )
                    )
                if seen:
                    views.append(
                        CardView(
                            card.id,
                            card.label,
                            card.destination.name,
                            card.scope.kind,
                            self._routing(card.scope),
                            tuple(seen),
                            len(card.parts) - len(seen),
                            card.opened,
                        )
                    )
            return views

    def _waiting_now(self) -> list[Card]:
        """The cards memory holds that still wait now, oldest first: one past its days, not dropped yet (its drop is
        written where the records past their days go, ``_expire``), is in no read."""
        now = self._now()
        return sorted(
            (card for card in self._cards.values() if self._waits(card, now)), key=lambda card: (card.opened, card.id)
        )

    async def waiting(self) -> dict[str, Card]:
        """The cards that wait now, by id: what a view's parts are read again by (``NewParts.shown_cards``). A card is
        immutable, and a view's ``PartView.index`` names its part in ``Card.parts``."""
        async with self._lock:
            await self._ensure()
            return {card.id: card for card in self._waiting_now()}

    async def count(self) -> int:
        """How many cards wait (`latet doctor`, through the daemon's health): a count, nothing of them."""
        async with self._lock:
            await self._ensure()
            return len(self._waiting_now())

    async def deciding(self) -> list[tuple[Card, tuple[Tally | None, ...]]]:
        """Every card that waits, oldest first, each with its parts' tallies in its parts' order (None where none is
        kept): what a decider's list is made from (the security team's, a key's controllers'), every part of each card,
        whoever met it. The client's text is in both: the caller shows kinds, places and counts alone."""
        async with self._lock:
            await self._ensure()
            return [
                (card, tuple(self._tallies.get(_tally_key(_where_of(card), part)) for part in card.parts))
                for card in self._waiting_now()
            ]

    @staticmethod
    def _met_by(record: RefusedPart, requester: str) -> bool:
        return requester in record.requesters or (record.scope.kind == "identity" and requester == record.scope.owner)

    async def refused_parts(self, *, viewer: str) -> list[RefusedPart]:
        """The refused parts' records that last and that ``viewer``'s requests met, oldest first."""
        async with self._lock:
            await self._ensure()
            now = self._now()
            return sorted(
                (
                    record
                    for record in self._refused.values()
                    if self._lasts(record, now) and self._met_by(record, viewer)
                ),
                key=lambda record: (record.refused, record.id),
            )

    # --- deciding -----------------------------------------------------------------------------------------------------

    def _may_decide(self, card: Card, decider: str, issuer: Issuer) -> None:
        waiting_for = self._routing(card.scope)
        if issuer not in _DECIDERS.get(waiting_for, frozenset()) or not may_issue(card.scope.kind, issuer):
            raise CardNotYours()
        if waiting_for == "you" and (card.scope.kind != "identity" or decider != card.scope.owner):
            raise CardNotYours()

    @staticmethod
    def _chosen(card: Card, parts: Sequence[int] | None) -> tuple[NewPart, ...]:
        if parts is None:
            return card.parts
        indices = list(parts)
        if (
            not indices
            or len(set(indices)) != len(indices)
            or any(type(index) is not int or not 0 <= index < len(card.parts) for index in indices)
        ):
            raise PartsChosen()
        return tuple(card.parts[index] for index in sorted(indices))

    @staticmethod
    def _wide(
        card: Card, chosen: tuple[NewPart, ...], any_text: Sequence[int] | None, approve: bool
    ) -> frozenset[PartKey]:
        """The parts of ``card`` a decision approves as any text (design §4a), by ``NewPart.key``: ``any_text``, indices
        of the card's parts among those it approves (``chosen``), each once, each a new member's leaf whose value is a
        string; None or none, no part. Raises ``AnyTextChosen`` for any other, and for a refusal that names some."""
        if any_text is None:
            return frozenset()
        if type(any_text) not in (list, tuple):
            raise AnyTextChosen()
        indices = list(any_text)
        if (indices and not approve) or len(set(indices)) != len(indices):
            raise AnyTextChosen()
        keys = {part.key() for part in chosen}
        wide: set[PartKey] = set()
        for index in indices:
            if type(index) is not int or not 0 <= index < len(card.parts):
                raise AnyTextChosen()
            part = card.parts[index]
            if part.key() not in keys or part.kind != "member" or part.leaf != "string":
                raise AnyTextChosen()
            wide.add(part.key())
        return frozenset(wide)

    @staticmethod
    def _covering(
        rows: Iterable[ApprovedPart],
        card: Card,
        part: NewPart,
        issuer: Issuer,
        now: datetime,
        requesters: Collection[str] = (),
        *,
        any_text: bool = False,
    ) -> ApprovedPart | None:
        """An approval in force that already admits ``part`` for ``card``'s scope, destination and profile, counted
        as one ``issuer`` makes would be: deciding it again makes no second one. A company's that one of the part's
        ``requesters`` refused for themselves admits them no more, so it covers nothing: the security team's new
        decision makes an approval of its own, which admits them again. ``any_text``: a decision of any text there
        (§4a), which only an approval of any text at that leaf covers (one of a value covers that value alone)."""
        if any_text:
            part = any_text_part(part)
        for row in rows:
            if (
                (row.any_text or not any_text)
                and row.scope == card.scope
                and row.destination == card.destination
                and row.profile == card.profile
                and row.state == "active"
                and row.granted <= now < row.ends
                and _ISSUER_CLASS.get(row.issuer, row.issuer) == _ISSUER_CLASS.get(issuer, issuer)
                and matches(row, part)
                and carried(row)
                and not row.refused_by.intersection(requesters)
            ):
                return row
        return None

    def _requesters_of(self, card: Card, part: NewPart) -> tuple[str, ...]:
        tally = self._tallies.get(_tally_key(_where_of(card), part))
        return tally.requesters if tally is not None else (card.requester,)

    def _tally_of(
        self, card: Card, part: NewPart, wide: Collection[PartKey] = (), approvals: Iterable[ApprovedPart] = ()
    ) -> Tally | None:
        """Who met ``part`` of ``card`` as a decision weighs them: its own tally, or, for a part it approves as any
        text (``wide``), every requester of its field (``field_tally``, Rulings R50 and R51): the cards that wait, the
        refused parts' records kept here and ``approvals``, the approvals kept."""
        if part.key() in wide:
            return field_tally(card, part, self._tallies.values(), self._refused.values(), approvals)
        return self._tallies.get(_tally_key(_where_of(card), part))

    def _allowed(
        self,
        card: Card,
        parts: Iterable[NewPart],
        allowed: Allowed | None,
        wide: Collection[PartKey] = (),
        approvals: Iterable[ApprovedPart] = (),
    ) -> None:
        if allowed is None:
            return
        held = tuple(approvals)
        for part in parts:
            if not allowed(card, part, self._tally_of(card, part, wide, held)):
                raise NotWithoutOthers()

    async def refused_records(self) -> list[RefusedPart]:
        """Every refused part's record that lasts, of every scope, oldest first: what a decider's list weighs a field's
        requesters by beside the tallies (``field_tally``). The client's text is in them: the caller shows none."""
        async with self._lock:
            await self._ensure()
            now = self._now()
            return sorted(
                (record for record in self._refused.values() if self._lasts(record, now)),
                key=lambda record: (record.refused, record.id),
            )

    async def decide(
        self,
        card_id: str,
        *,
        approve: bool,
        parts: Sequence[int] | None,
        decider: str,
        issuer: Issuer,
        recheck: Recheck,
        allowed: Allowed | None = None,
        any_text: Sequence[int] | None = None,
        weighing: Weighing | None = None,
    ) -> Decided:
        """Decide a card: approve or refuse its ``parts`` (indices of ``CardView.parts``; None, all of them). The card
        is decided either way, its sealed data gone; a part neither approved nor refused comes back on a card of its
        own at its next request. An approval first gives the parts to ``recheck``, which takes off each one a detector
        now stops (approved by nothing; its finding refuses its request); the approvals are made for the card's
        scope, destination and profile, issued by ``issuer`` and approved by ``decider``, each part once (one already
        approved names the approval in force), written with the card's end in one transaction, and a refused part's
        record of a part approved goes. A refusal keeps a record of each part for ``refused_days``. Every other card of
        the same scope, destination and profile whose every part is now approved or refused ends with it (Ruling R26):
        its next request can only pass or be refused. Who may decide is read again once the re-check is done, right
        before anything is written, so that a card routed elsewhere meanwhile (central approvals turned on) is not
        decided. ``allowed``: whether the decider may approve each part chosen, given its tally (Latet Enterprise's
        requesters' rule, which weighs beside the tally whom its record of who met each company field holds, whatever
        became of their cards, a dropped card's requester included), read before the re-check and again right before
        anything is written. ``any_text``: of the parts approved, those approved as any text there (design §4a: indices
        of new members' leaves whose value is a string), each approval keeping no value; who may decide is the same for
        them, and the requesters' rule weighs every requester of their field (``field_tally``: the approval reaches
        every value there; the cards that wait, the refused parts' records and the approvals kept there, Rulings R50
        and R51), whom the approval keeps as its requesters; the refused parts' records at that field go with it.
        ``weighing``: what the requesters' rule weighed of a part approved, which its approval keeps with its requesters
        (``ApprovedPart.weighed``); none given, an approval keeps none.

        Raises ``CardStale`` when the card no longer waits (decided, dropped, past its days, unknown, or written
        meanwhile), ``CardNotYours`` when ``decider`` and ``issuer`` are not whom it waits for (``NotWithoutOthers``
        for an approval of a part ``allowed`` refuses), ``ApprovalsFull`` past the scope's approvals, ``PartsChosen``
        (a ``ValueError``) for parts that are not the card's, ``AnyTextChosen`` (a ``ValueError``) for any text that is
        not among them or not a new field's string, or given with a refusal: nothing is written then."""
        async with self._lock:
            await self._ensure()
            # A card past its days is decided by nobody, and the tallies a decision weighs are those of cards that wait.
            self._expire(self._now())
            card = self._cards.get(card_id)
            if card is None:
                raise CardStale()
            self._may_decide(card, decider, issuer)
            chosen = self._chosen(card, parts)
            wide = self._wide(card, chosen, any_text, approve)
            if approve:
                # A field approved as any text is weighed by the approvals kept there too (Ruling R51).
                kept = (await self._backend.load())[0] if wide and allowed is not None else []
                self._allowed(card, chosen, allowed, wide, kept)
        clean: tuple[NewPart, ...] = ()
        if approve:
            passing = {part.key() for part in await recheck(card, chosen) if type(part) is NewPart}
            clean = tuple(part for part in chosen if part.key() in passing)
        async with self._lock:
            await self._ensure()
            now = self._now()
            self._expire(now)  # first: a card whose days ended while its parts were read again is decided by nobody
            # The same card, read again or not (a reading between the two steps makes another object of it).
            if self._cards.get(card_id) != card:
                raise CardStale()
            made: list[ApprovedPart] = []
            used: list[str] = []
            existing, _ = await self._backend.load()  # what the other cards are settled by, too
            if clean:
                for part in clean:
                    wide_part = part.key() in wide
                    tally = self._tally_of(card, part, wide, [*existing, *made])
                    whose = tally.requesters if tally is not None else (card.requester,)
                    covering = self._covering([*existing, *made], card, part, issuer, now, whose, any_text=wide_part)
                    if covering is not None:
                        used.append(covering.id)
                        continue
                    rows = approve_parts(
                        [part],
                        any_text=wide_part,
                        scope=card.scope,
                        destination=card.destination,
                        profile=card.profile,
                        issuer=issuer,
                        approver=decider,
                        requesters=whose,
                        now=now,
                        existing=[*existing, *made],
                        weighed=weighing(card, part, tally) if weighing is not None else None,
                    )
                    made += rows
                    used += [row.id for row in rows]
            # Ruling R26: whom the card waits for, read again after the re-check, with nothing awaited from here to
            # the write; and the requesters' rule, against the tallies as they are now.
            self._may_decide(card, decider, issuer)
            if approve:
                self._allowed(card, clean, allowed, wide, [*existing, *made])
            gone = self._end(card, "decided")
            if approve:
                for part in clean:  # a part approved is refused no more; approved as any text, no value at its field
                    key = _tally_key(_where_of(card), part)
                    if key in self._refused:
                        self._drop_refused(key)
                    if part.key() in wide:
                        for held in [one for one in self._refused if one[:3] == key[:3] and one[3][:4] == key[3][:4]]:
                            self._drop_refused(held)
            else:
                self._refuse(card, chosen, gone, now)
            self._settle(card, [*existing, *made], issuer, now)
            await self._write(now, made)
        if not approve or not clean:
            state: DecidedState = "refused"
        else:
            state = "approved" if len(clean) == len(card.parts) else "partly"
        return Decided(state, tuple(dict.fromkeys(used)))

    def _settle(self, card: Card, rows: Sequence[ApprovedPart], issuer: Issuer, now: datetime) -> None:
        """Ruling R26: every other card of ``card``'s scope, destination and profile whose every part an approval of
        ``rows`` now admits (counted as one ``issuer`` makes would be) or a refused part's record now refuses, ended
        with it: its next request can only pass or be refused."""
        where = _where_of(card)
        for other in sorted(self._cards.values(), key=lambda held: (held.opened, held.id)):
            if _where_of(other) != where:
                continue
            settled = True
            for part in other.parts:
                record = self._refused.get(_tally_key(where, part))
                if record is not None and not record.asked_again and self._lasts(record, now):
                    continue
                if self._covering(rows, other, part, issuer, now, self._requesters_of(other, part)) is None:
                    settled = False
                    break
            if settled:
                self._end(other, "decided")

    def _refuse(self, card: Card, parts: tuple[NewPart, ...], gone: Mapping[_TallyKey, Tally], now: datetime) -> None:
        for part in parts:
            key = _tally_key(_where_of(card), part)
            tally = gone.get(key) or self._tallies.get(key)
            if key in self._refused:  # asked again since: this refusal keeps a record of its own
                self._drop_refused(key)
            taken = {record.id for record in self._refused.values()} | set(self._refused_gone)
            new = refused_id()
            while new in taken:
                new = refused_id()
            requesters = tally.requesters if tally is not None else (card.requester,)
            record = RefusedPart(new, card.scope, card.destination, card.profile, part, now, False, requesters, 1)
            self._refused[key] = record
            self._refused_put[record.id] = record
        self._bound_refused(card.scope)

    async def ask_again(self, refused_id: str, *, requester: str) -> bool:
        """A refused part asked about again by ``requester``, once per record: True when this lifts it (its next
        request opens a card, which, under central approvals, goes to the security team); False when no record of
        that id lasts, or it was asked about already. Raises ``CardNotYours`` for a requester whose requests never
        met it."""
        async with self._lock:
            await self._ensure()
            now = self._now()
            self._expire(now)
            found = next(((key, row) for key, row in self._refused.items() if row.id == refused_id), None)
            if found is None:
                return False
            key, record = found
            if not self._met_by(record, requester):
                raise CardNotYours()
            if record.asked_again:
                return False
            lifted = _next(replace(record, asked_again=True))
            self._refused[key] = lifted
            self._refused_put[lifted.id] = lifted
            await self._write(now)
            return True
