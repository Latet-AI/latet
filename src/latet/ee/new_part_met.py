"""Who met each company field, kept 30 days (Latet Enterprise, 0.17.0: ``notes/company-met-record-design.md`` §5 and
its addendum): for every request a server with the company's book holds back, and every request it lets through by an
approval of the requester's own scope (the addendum's A.3: a company approval's parts are not recorded), a row per
requester and new part in PostgreSQL (migration 701), or, past the requester's bound of those, a row per requester and
field (migration 702), so that the requesters' rule (``ee.new_parts.may_approve``) counts everyone who met a part in the
last 30 days, whatever became of their card (waiting, decided, refused, dropped), even where no card was opened, and
even where their own approval let them send it.

A value row holds nothing in clear but keyed hashes, the version of the master key they were made with, and the
database's time of its last meeting: ``who``, a hash of the requester's id (an identity's or an API key's); ``value``,
of the scope, destination and request profile the part was met for with the whole part (``NewPart.key``); ``field``, of
the same with the part's field (the first four of its key, what ``field_tally`` compares). Its ``data``, sealed with the
master key (purpose ``PURPOSE``) and bound to those three hashes and the version, so that it opens nowhere else, holds
the requester's id and, for an API key, the people who controlled it at any of its meetings (``behind``: it only grows
while the row lives). A field row (``ee_new_part_met_field``) is the same without the value: its ``who`` and ``field``,
its data bound to both and the version; it says that the requester met some value of that field. A row of either kind
counts while its last meeting is within ``WINDOW`` of the database's time: 30 days at least after it. A lookup hashes
what it asks with every version of the master key the sealer holds, so that a version added never makes the record
forget (spec §5.6). ``ee_new_part_met_full`` keeps, the same way, each requester whose record is closed, and
``ee_new_part_met_reopened`` each requester whose record was reopened, with when (under the first version alone).

The record keeps two levels per requester (addendum A.2). ``BOUND`` live value rows at most: past them, a new part
writes or moves the requester's row of its field instead, which counts them as having met every value of that field at
that place. ``BOUND`` live field rows at most too: past that bound, a field writes no row, and closes their record
instead (made, with an entry ``MET_FULL`` in the administration log, where none lasts under any version of the master
key held; moved, at most once a day, where one does), which counts them as having met every part while it lasts (spec
§5.3). For a part met by its value, that is only past the value bound too; a part met by its field alone (``fields``, as
any text) goes to the field rows whatever the value rows hold, so that a record whose field rows are full closes however
few value rows it has. So nobody pushes out their own trace with made-up fields, nor meets anything unrecorded once past
the bounds. A field row and a closed record only find the decider among a part's requesters: they never make anyone an
other. The writes of one requester wait for each other (a lock of the database's per requester, taken under the first
version of the master key, which every sealer holds), so that two instances at once neither double a row, nor close a
record twice, nor pass a bound; only an instance that does not hold a newer version yet cannot count the rows made under
it. Each instance remembers the values and fields it wrote (``REMEMBERED`` at most, the oldest forgotten first, and the
bound's of each of one request at most), and writes one again only a day after, or when someone new stands behind the
key; and, once an hour at most, after a write, sweeps what lapsed of everyone (spec §5.6), in a thread of its own that
the meeting never awaits, one sweep at a time.

The administration reopens a requester's record (`latet server approvals reopen`, the addendum's A.4: ``reopen_in``),
under the same lock per requester, so that no meeting in flight moves it back: each of their closed records ends
``REOPENED`` later at the latest, under every version of the master key held, and the time of the reopen is kept
(``ee_new_part_met_reopened``, migration 703, swept 31 days after) under the first version, its who and its seal, which
every sealer holds, so that every instance counts from it while the instances take a new version. From then, each bound
counts only the rows whose last meeting is at or after the reopen, under a hard cap of ``HARD_TIMES`` the bound counted
over the window, whatever the reopens; rows met before still count for the rule until they lapse, and a record that
closes again, even within ``REOPENED``, says so again. A reopen made on an instance that does not hold a newer version
yet cuts only the closed records it can find: one made under the newer version lasts as it was, the record closed,
until it ends or an instance that holds that version reopens it.

Nothing of a row is ever shown: only the rule reads it, as a yes or a no. What this module logs is counts and an
exception's type alone; no exception it raises names a value, a field, a place, a profile or a requester's id.

A request let through writes too, but off the requests' hot path (the addendum's A.3, which amends the anti-goal that
only blocked requests write): a person's meeting this instance remembers whole asks nothing of the database nor of a
thread (``_ON_THE_LOOP`` distinct parts and fields at most: the memory of a larger one is read in a thread, which
writes nothing then); who controls a key is read with no transaction of the record's, and kept
``CONTROLLERS_SECONDS``, taken again in the requester's turn however long it waited, to find what this instance wrote
with all of them behind the key; a write happens only for a pair that is new, a day old, or whose ``behind`` grows, and
joins them with who controls the key as its own transaction finds them, as a blocked request's write reads them, so
that every row written names everyone behind the key then (someone who controlled it for less than
``CONTROLLERS_SECONDS``, during passing requests whose every pair this instance remembered, may be missing). One
requester's meetings, blocked or passing, run one at a time on an instance (their turn), so that a flood waits behind
itself, the passing ones in a pool of threads of their own, so that it never delays another requester's answer nor
their sending. Nothing bounds the wait: a request is sent once its meeting is written (or failed), since a bound would
let a decider who stalls the record send unrecorded.

The record's write transactions, the blocked meetings', the passing ones' and the sweep's, and a passing request's read
of who controls a key, together hold ``connections`` of the database's pool at once at most on an instance
(``write_connections``: a third of the pool past two, one at least), each waiting in its thread for one of them, never
on the event loop, and holding it for its transaction or its read alone; its reads have two threads of their own. So the
record never holds more than ``connections`` and two, and never takes the connections every request's own reads need,
however slow the database.

Who calls: ``meet`` from the event loop (every blocked request of every space, before it is answered:
``gateway.parts_service.NewParts.blocked``, through the company's ``NewParts.met``, one record per instance made by
``make_new_part_met``): a person's pairs and fields this instance remembers are left there, and what is left written
in this module's threads for meetings; ``passed`` from the event loop (every request of every space an approval of the
requester's own lets through, before it is sent: ``gateway.parts_service.NewParts.passed``), what is left written in
this module's threads for passing requests; ``meet_now`` from a thread; ``found`` from the event loop, its read in this
module's threads for reads, which never wait behind a meeting; ``found_in`` from a thread, in the caller's
transaction; ``reopen_in`` from a thread, in the caller's transaction (``ee.approvals_api.ApprovalsApi.reopen``'s
change, which writes its entry ``MET_REOPENED`` after it)."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import functools
import json
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import AsyncIterator, Callable, Collection, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, ClassVar, Final, Literal

from cryptography.exceptions import InvalidTag

from latet.gateway.approved_parts import Destination, PartsScope
from latet.gateway.cards import Tally, scope_text
from latet.gateway.new_parts import NewPart
from latet.logline import Paced
from latet.server.space_parts import one_row
from latet.waiting import shielded

if TYPE_CHECKING:
    from latet.ee.edition import EnterpriseEdition
    from latet.server.app import Server
    from latet.server.db import Database
    from latet.server.sealing import Sealer

log = logging.getLogger(__name__)

PURPOSE: Final = b"new-part-met"  # the keyed hashes' and the seals' purpose, apart from new-parts'
WINDOW: Final = timedelta(days=31)  # how long a row counts after its last meeting: 30 days at least, as the docs say
WINDOW_SECONDS: Final = WINDOW.total_seconds()  # the same, as the statements are given it: elapsed time, never days
BOUND: Final = 1024  # the live value rows a requester has at most, and the live field rows (spec §5.3, addendum A.2)
REWRITE_SECONDS: Final = 86_400.0  # a known pair is written again a day after it last was, or when its behind grows
MET_FULL: Final = "approval.new_part.met_full"  # the administration log's entry when a requester's record closes
# A reopened record's closed record ends this long after the reopen at the latest (addendum A.4): a day for the
# instances' memory of what they wrote, which leaves a meeting for up to a day, and an hour between the database's clock
# and each instance's.
REOPENED: Final = timedelta(hours=25)
MET_REOPENED: Final = "approval.new_part.met_reopened"  # the administration log's entry of a reopen (the route's)
# The hard cap, in bounds (addendum A.4): the live value rows, and the live field rows, a requester has at most whatever
# the reopens are HARD_TIMES times their bound (``_Live.room``), HARD with the bound of the docs.
HARD_TIMES: Final = 2
HARD: Final = HARD_TIMES * BOUND
REMEMBERED: Final = 16_384  # the values and fields an instance remembers having written, at most
SWEEP_SECONDS: Final = 3_600.0  # an instance sweeps what lapsed of everyone at most once an hour
CONTROLLERS_SECONDS: Final = 5.0  # how long a key's controllers are kept for its passing requests (addendum A.3)
CONTROLLERS_KEPT: Final = 4_096  # the keys whose controllers are kept at once, at most, the oldest forgotten first
# The record's write transactions an instance holds at once at most where it is not told the server's pool
# (``write_connections``): two, as of a pool of ten connections.
CONNECTIONS: Final = 2
# A closed record lasts WINDOW and a day after a meeting past the bound, and is moved there when it ends within WINDOW
# of one: the memory leaves a pair for up to a day, so a part met past the bound still counts 30 days after its last
# meeting, whichever of its meetings were written.
_DAY: Final = timedelta(days=1)
# The rounds of one write at most: the first moves and makes; a second moves what a writer outside the requester's lock
# (none of this module's, which all take it) made meanwhile.
_ROUNDS: Final = 8
_NOBODY: Final[frozenset[str]] = frozenset()  # who stands behind a person: nobody

# The threads of the writes: each write transaction holds a connection only within its record's bound of them
# (``NewPartMet``'s ``connections``), which the meetings', the passing requests' (their reads of who controls a key
# too) and the sweeps' share.
_WRITES = ThreadPoolExecutor(2, thread_name_prefix="latet-new-part-met")  # the meetings', which wait on each other
_READS = ThreadPoolExecutor(2, thread_name_prefix="latet-new-part-met-read")  # the deciders', never behind a meeting
_SWEEPS = ThreadPoolExecutor(1, thread_name_prefix="latet-new-part-met-sweep")  # the sweeps', which no meeting awaits
# The passing requests' (addendum A.3), beside the blocked ones': one requester's meetings take one thread at a time.
_PASSING = ThreadPoolExecutor(4, thread_name_prefix="latet-new-part-met-pass")
# The distinct parts and fields of a person's meeting (and of a key's passing one, its controllers kept) whose memory is
# read on the event loop at most (as many as a card holds, ``gateway.parts_service.PARTS_MOST``): the keyed hashes of a
# larger request are made in the threads.
_ON_THE_LOOP: Final = 64
_SNAPSHOT: Final = "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
_NOW: Final = "SELECT clock_timestamp()"
# The writes of one requester wait for each other until the first commits: their rows are read, counted and written
# by one transaction at a time, on every instance.
_LOCK: Final = "SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 0))"
# The rows of a requester past the window (their who under each version of the master key held), which count for
# nothing; a row another transaction holds (the sweep's) is left to it, never waited for. Value rows, then field rows.
_LAPSED: Final = (
    "WITH lapsed AS (SELECT who, value FROM ee_new_part_met WHERE who = ANY(%s) AND last < %s FOR UPDATE SKIP LOCKED)"
    " DELETE FROM ee_new_part_met AS kept USING lapsed WHERE kept.who = lapsed.who AND kept.value = lapsed.value"
)
_FIELD_LAPSED: Final = (
    "WITH lapsed AS (SELECT who, field FROM ee_new_part_met_field WHERE who = ANY(%s) AND last < %s"
    " FOR UPDATE SKIP LOCKED)"
    " DELETE FROM ee_new_part_met_field AS kept USING lapsed WHERE kept.who = lapsed.who AND kept.field = lapsed.field"
)
# A requester's live rows of each kind: all of them, and those met at or after their last reopen (addendum A.4).
_LIVE: Final = (
    "SELECT count(*), count(*) FILTER (WHERE last >= %s) FROM ee_new_part_met WHERE who = ANY(%s) AND last >= %s"
)
_FIELD_LIVE: Final = (
    "SELECT count(*), count(*) FILTER (WHERE last >= %s) FROM ee_new_part_met_field WHERE who = ANY(%s) AND last >= %s"
)
# The live rows of one requester's pairs already met, locked in the order of their values until the write commits, each
# with its last meeting. A row past the window is not one: it is never moved, and so never revived with what it held.
_LOCKED: Final = (
    "SELECT value, data, last FROM ee_new_part_met WHERE who = %s AND value = ANY(%s) AND last >= %s"
    " ORDER BY value FOR UPDATE"
)
_MOVED: Final = (
    "UPDATE ee_new_part_met SET last = GREATEST(last, %s), field = %s, version = %s, data = %s"
    " WHERE who = %s AND value = %s"
)
# The pairs not met yet, in one statement, in the order given (that of their values). A live row another transaction
# made meanwhile is left, and moved instead; a row past the window is made anew in its place, holding nothing of before.
_MADE: Final = (
    "INSERT INTO ee_new_part_met AS kept (who, value, field, version, last, data)"
    " SELECT %s, made.value, made.field, %s, %s, made.data"
    " FROM unnest(%s::bytea[], %s::bytea[], %s::bytea[]) WITH ORDINALITY AS made (value, field, data, n)"
    " ORDER BY made.n"
    " ON CONFLICT (who, value) DO UPDATE SET field = excluded.field, version = excluded.version,"
    " last = excluded.last, data = excluded.data WHERE kept.last < %s"
    " RETURNING value"
)
# The same three for one requester's field rows (addendum A.2): those met already, locked in the order of their fields;
# their move; the fields not met yet, made in one statement in the order given.
_FIELD_LOCKED: Final = (
    "SELECT field, data, last FROM ee_new_part_met_field WHERE who = %s AND field = ANY(%s) AND last >= %s"
    " ORDER BY field FOR UPDATE"
)
_FIELD_MOVED: Final = (
    "UPDATE ee_new_part_met_field SET last = GREATEST(last, %s), version = %s, data = %s WHERE who = %s AND field = %s"
)
_FIELD_MADE: Final = (
    "INSERT INTO ee_new_part_met_field AS kept (who, field, version, last, data)"
    " SELECT %s, made.field, %s, %s, made.data"
    " FROM unnest(%s::bytea[], %s::bytea[]) WITH ORDINALITY AS made (field, data, n)"
    " ORDER BY made.n"
    " ON CONFLICT (who, field) DO UPDATE SET version = excluded.version, last = excluded.last, data = excluded.data"
    " WHERE kept.last < %s"
    " RETURNING field"
)
# The requester's closed records, their who under each version of the master key held, locked in the order of the whos.
_FULL: Final = "SELECT who, until, version, data FROM ee_new_part_met_full WHERE who = ANY(%s) ORDER BY who FOR UPDATE"
_FULL_MADE: Final = (
    "INSERT INTO ee_new_part_met_full (who, version, until, data) VALUES (%s, %s, %s, %s)"
    " ON CONFLICT (who) DO UPDATE SET version = excluded.version, until = excluded.until, data = excluded.data"
)
_FULL_OLDER: Final = "DELETE FROM ee_new_part_met_full WHERE who = ANY(%s)"
# A reopen (addendum A.4): each closed record of the requester that ends later than the reopen's end ends then, under
# every version of the master key held; the requester's reopen, read and written under the first version (its who and
# its seal), which every sealer holds, so that every instance reads it while the instances take a new version.
_CUT: Final = "UPDATE ee_new_part_met_full SET until = %s WHERE who = ANY(%s) AND until > %s"
_REOPENS: Final = "SELECT version, at, data FROM ee_new_part_met_reopened WHERE who = %s"
_REOPEN_MADE: Final = (
    "INSERT INTO ee_new_part_met_reopened (who, version, at, data) VALUES (%s, 1, %s, %s)"
    " ON CONFLICT (who) DO UPDATE SET version = excluded.version, at = excluded.at, data = excluded.data"
)
# The sweep: every row past the window, every closed record that ended and every reopen past the window, of everyone,
# but those another transaction holds (a requester's own write), which are its to delete or the next sweep's.
_SWEPT: Final = (
    "WITH lapsed AS (SELECT who, value FROM ee_new_part_met WHERE last < %s FOR UPDATE SKIP LOCKED)"
    " DELETE FROM ee_new_part_met AS kept USING lapsed WHERE kept.who = lapsed.who AND kept.value = lapsed.value"
)
_FIELD_SWEPT: Final = (
    "WITH lapsed AS (SELECT who, field FROM ee_new_part_met_field WHERE last < %s FOR UPDATE SKIP LOCKED)"
    " DELETE FROM ee_new_part_met_field AS kept USING lapsed WHERE kept.who = lapsed.who AND kept.field = lapsed.field"
)
_SWEPT_FULL: Final = (
    "WITH ended AS (SELECT who FROM ee_new_part_met_full WHERE until <= %s FOR UPDATE SKIP LOCKED)"
    " DELETE FROM ee_new_part_met_full AS kept USING ended WHERE kept.who = ended.who"
)
_SWEPT_REOPENS: Final = (
    "WITH ended AS (SELECT who FROM ee_new_part_met_reopened WHERE at < %s FOR UPDATE SKIP LOCKED)"
    " DELETE FROM ee_new_part_met_reopened AS kept USING ended WHERE kept.who = ended.who"
)
# The window in elapsed seconds (``WINDOW_SECONDS``), never in days: an interval of days is added in the session's zone,
# which the server does not pin, an hour off across a change of its clocks.
_FOUND: Final = (
    "SELECT who, value, field, version, data FROM ee_new_part_met"
    " WHERE (value = ANY(%s) OR field = ANY(%s)) AND last >= clock_timestamp() - make_interval(secs => %s)"
)
_FIELD_FOUND: Final = (
    "SELECT who, field, version, data FROM ee_new_part_met_field"
    " WHERE field = ANY(%s) AND last >= clock_timestamp() - make_interval(secs => %s)"
)
_CLOSED: Final = "SELECT who, version, data FROM ee_new_part_met_full WHERE until > clock_timestamp()"


@dataclass(frozen=True, slots=True, repr=False)
class Met:
    """Who met one part, as the record says: each requester with the people who stood behind it when it met the part
    (``behind``: empty for a person); every closed record that lasts, each requester with theirs, which counts as having
    met every part (spec §5.3); and each requester the record keeps by the part's field alone (``fields``: past their
    bound of values, they met some value of that field at the part's place), with theirs, which counts as having met
    every value of it (addendum A.2). A closed record and a field row only find the decider: they make nobody an other.
    Its repr counts them and names none."""

    requesters: Mapping[str, frozenset[str]]
    closed: Mapping[str, frozenset[str]]
    fields: Mapping[str, frozenset[str]] = dataclasses.field(default_factory=dict)

    EMPTY: ClassVar[Met]  # nobody met it, and no record is closed

    def __repr__(self) -> str:
        return f"Met(requesters={len(self.requesters)}, closed={len(self.closed)}, fields={len(self.fields)})"


Met.EMPTY = Met({}, {})


@dataclass(frozen=True, slots=True, repr=False)
class MetPlace:
    """A part the record is asked about, where it was met: in ``scope``, for ``destination`` and the request profile
    ``profile``; by its value, or, ``wide``, by its field (every value of it: a part decided as any text). Its repr
    names its scope's kind and the part's (which names no value), never the place or the profile."""

    scope: PartsScope
    destination: Destination
    profile: str
    part: NewPart
    wide: bool = False

    def key(self) -> tuple[Any, ...]:
        """What it is found under in a ``MetFound``: the same part (its field alone, ``wide``) at the same place."""
        part = self.part.key()
        return (*_where(self.scope, self.destination, self.profile), part[:4] if self.wide else part, self.wide)

    def field_key(self) -> tuple[Any, ...]:
        """What its field is found under in a ``MetFound``'s ``fields``: the part's field at the same place, whether it
        is asked by its value or ``wide``."""
        return (*_where(self.scope, self.destination, self.profile), self.part.key()[:4])

    def __repr__(self) -> str:
        return f"MetPlace(scope={self.scope.kind!r}, part={self.part!r}, wide={self.wide!r})"


@dataclass(frozen=True, slots=True, repr=False)
class MetFound:
    """What one read of the record found: for each place asked that someone met (by ``MetPlace.key``), its requesters
    with their ``behind``; every closed record that lasts; and for the field of each place asked that the record keeps
    for someone by the field alone (by ``MetPlace.field_key``), those requesters with theirs. Its repr counts them and
    names none."""

    found: Mapping[tuple[Any, ...], Mapping[str, frozenset[str]]]
    closed: Mapping[str, frozenset[str]]
    fields: Mapping[tuple[Any, ...], Mapping[str, frozenset[str]]] = dataclasses.field(default_factory=dict)

    def met(self, place: MetPlace) -> Met:
        """Who met ``place``, with every closed record and whom the record keeps by its field alone."""
        return Met(self.found.get(place.key(), {}), self.closed, self.fields.get(place.field_key(), {}))

    def of_tally(self, tally: Tally) -> Met:
        """Who met the part of ``tally``, at the tally's own place, by its value."""
        return self.met(MetPlace(tally.scope, tally.destination, tally.profile, tally.part))

    def requesters(self) -> frozenset[str]:
        """Every requester it holds, those of a closed record and of a field row too."""
        every = set(self.closed)
        for whom in (*self.found.values(), *self.fields.values()):
            every.update(whom)
        return frozenset(every)

    def __repr__(self) -> str:
        return f"MetFound(places={len(self.found)}, closed={len(self.closed)}, fields={len(self.fields)})"


def _where(scope: PartsScope, destination: Destination, profile: str) -> tuple[str, str, str, str]:
    """Where a part was met, as its hashes take it: the scope as ``scope_text`` writes it, the destination's name and
    origin, the request profile."""
    return (scope_text(scope), destination.name, destination.origin, profile)


def _aad(who: bytes, value: bytes, field: bytes, version: int) -> str:
    """What a row's data is sealed with: its who, value, field and version."""
    return f"new-part-met:{who.hex()}:{value.hex()}:{field.hex()}:{version}"


def _field_aad(who: bytes, field: bytes, version: int) -> str:
    """What a field row's data is sealed with: its who, field and version."""
    return f"new-part-met-field:{who.hex()}:{field.hex()}:{version}"


def _closed_aad(who: bytes, version: int) -> str:
    """What a closed record's data is sealed with: its who and version."""
    return f"new-part-met-full:{who.hex()}:{version}"


def _reopened_aad(who: bytes, version: int) -> str:
    """What a reopen's data is sealed with: its who and version."""
    return f"new-part-met-reopened:{who.hex()}:{version}"


def _now(conn: Any) -> datetime:
    """The database's time, read in ``conn``'s transaction, in UTC: psycopg gives it in the session's zone, where adding
    ``WINDOW`` or a day would add wall time, an hour off across a change of that zone's clocks."""
    [now] = one_row(conn, _NOW, ())
    return now.astimezone(UTC)


def _lock_name(whos: Sequence[bytes]) -> str:
    """The requester's lock, which each of their writes and each reopen of their record take: named by their who under
    the first version of the master key (``whos``' first), which every sealer holds."""
    return f"latet:new-part-met:{whos[0].hex()}"


def write_connections(pool: int) -> int:
    """The record's write transactions (and passing requests' reads of who controls a key) an instance holds at once
    at most, of a pool of ``pool`` connections to PostgreSQL (the setting ``database_pool``): a third of those past
    two, one at least (2 of 10, 1 of 4), so that its writes, beside its two reads, leave the requests' own reads the
    most of the pool however slow the database."""
    return max(1, (pool - 2) // 3)


def _counted(conn: Any, whos: Sequence[bytes], cutoff: datetime, reopened: datetime | None) -> tuple[_Live, _Live]:
    """A requester's live value rows and live field rows (their who under each version of the master key held,
    ``whos``; ``cutoff``, the window's start), each counted whole and since their last reopen (``reopened``, where it
    is within the window)."""
    since = cutoff if reopened is None else max(cutoff, reopened)
    values, values_since = one_row(conn, _LIVE, (since, list(whos), cutoff))
    fields, fields_since = one_row(conn, _FIELD_LIVE, (since, list(whos), cutoff))
    return _Live(values, values_since, since), _Live(fields, fields_since, since)


@dataclass(frozen=True, slots=True)
class Reopened:
    """What a reopen did (``NewPartMet.reopen_in``): when the requester's closed record was to end before it (the
    latest under every version of the master key; None where none lasted); how many live rows they hold, value rows and
    field rows, which still count for the rule until they lapse; and how many new values and new fields they may meet
    from it before their record closes again (each kind's room: its bound, less what the hard cap leaves of it)."""

    until: datetime | None
    rows: int
    new_values: int
    new_fields: int


@dataclass(slots=True)
class _Live:
    """A requester's live rows of one kind (value rows, or field rows) as one write counts them: all of them
    (``rows``), and those met at or after ``since`` (``fresh``), their last reopen where one is within the window, else
    the window's start (addendum A.4)."""

    rows: int
    fresh: int
    since: datetime

    def room(self, bound: int) -> int:
        """How many rows of this kind may be made now: the bound counted from the reopen, under the hard cap of
        ``HARD_TIMES`` the bound counted over the window, whatever the reopens."""
        return min(bound - self.fresh, HARD_TIMES * bound - self.rows)

    def moved(self, last: datetime) -> None:
        """A live row met before, moved now: one more met since the reopen where its last meeting was before it."""
        if last < self.since:
            self.fresh += 1

    def made(self, count: int) -> None:
        self.rows += count
        self.fresh += count


@dataclass(slots=True)
class _Turn:
    """One requester's meetings on an instance, blocked or passing, taken one at a time: the lock each takes, and how
    many hold it or wait for it (the turn is dropped once none does)."""

    lock: asyncio.Lock = dataclasses.field(default_factory=asyncio.Lock)
    waiting: int = 0


async def _threaded[T](pool: ThreadPoolExecutor, call: Callable[..., T], *args: Any) -> T:
    """``call(*args)`` in ``pool``, awaited until it ends. Should the request that awaits it go meanwhile (cancelled,
    once or more), the wait goes on until the thread is done, so that the requester's turn it holds passes only then,
    and the first cancellation is raised; what the thread raised then is logged by its type alone (``shielded``, not
    ``asyncio.shield``, whose Python 3.14 logs it whole: its text and traceback)."""
    future = asyncio.get_running_loop().run_in_executor(pool, call, *args)
    try:
        return await shielded(future)
    except asyncio.CancelledError:
        while not future.done():
            with contextlib.suppress(asyncio.CancelledError):  # cancelled again: the turn still waits for the thread
                await asyncio.wait({future})
        if not future.cancelled() and (failed := future.exception()) is not None:
            log.warning("the record of who met a new part could not be written (%s)", type(failed).__name__)
        raise


class NewPartMet:
    """The record (the module's words) over ``db``: ``sealer``, the master key's for ``PURPOSE``; ``controlling``,
    the enabled people who control an API key as the write's transaction finds them (``People.controlling``, given the
    key's id and the connection); ``controlling_now``, the same read with no transaction of the record's, for a passing
    request (``People.controlling`` given the key's id alone; None: ``controlling`` in a transaction of its own);
    ``audit``, what writes ``MET_FULL`` for a requester in a write's transaction, given the connection and the
    requester's id; ``bound``, the live value rows a requester has at most, and the live field rows (since their last
    reopen, ``HARD_TIMES`` it at most whatever the reopens); ``connections``, the write transactions it holds at once
    at most, its meetings', blocked or passing, its sweep's and its passing requests' reads of ``controlling_now``
    together (``write_connections`` of the server's pool; 1 at least); and ``monotonic``, the clock of what this
    instance remembers having written, of the controllers it keeps, and of its sweep."""

    def __init__(
        self,
        db: Database,
        sealer: Sealer,
        *,
        controlling: Callable[[str, Any], Collection[str]],
        audit: Callable[[Any, str], None],
        controlling_now: Callable[[str], Collection[str]] | None = None,
        bound: int = BOUND,
        connections: int = CONNECTIONS,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if connections < 1:
            raise ValueError("the record's writes need one connection at least")
        self._db = db
        self._sealer = sealer
        self._controlling = controlling
        self._controlling_now = controlling_now
        self._audit = audit
        self._bound = bound
        self._connections = connections
        # Taken around each write transaction and each read of who controls a key for a passing request, in its
        # thread, never on the event loop, and only for that transaction or read: no wait of it is bounded.
        self._writing = threading.BoundedSemaphore(connections)
        self._monotonic = monotonic
        self._lock = threading.Lock()  # the memory's, the controllers' and the sweep's: meetings run in several threads
        # Each value and field this instance wrote, by requester and the value's or the field's hash: when
        # (``monotonic``), and who stood behind the requester then. The oldest written first; at most ``REMEMBERED``.
        self._remembered: OrderedDict[tuple[str, bytes], tuple[float, frozenset[str]]] = OrderedDict()
        # Who controls each API key, as a passing request of it last read them, and when (``monotonic``, before the
        # read): kept ``CONTROLLERS_SECONDS``. The oldest read first; at most ``CONTROLLERS_KEPT``.
        self._controllers: OrderedDict[str, tuple[float, frozenset[str]]] = OrderedDict()
        # Each requester's turn among their meetings on this instance, blocked or passing, while one holds it or waits
        # for it: on the event loop alone.
        self._turns: dict[str, _Turn] = {}
        self._swept: float | None = None  # when this instance last swept (``monotonic``); None: not yet
        self._sweeping = False  # whether a sweep of this instance's was asked for and has not ended
        self._unopened = Paced()  # reads that found rows that do not open, said once a minute

    def __repr__(self) -> str:
        return "NewPartMet()"

    # --- writing ----------------------------------------------------------------------------------------------------

    async def meet(
        self,
        parts: Sequence[NewPart],
        *,
        requester: str,
        kind: Literal["identity", "key"],
        scope: PartsScope,
        destination: Destination,
        profile: str,
        fields: Sequence[NewPart] = (),
    ) -> None:
        """``meet_now``, its write in this module's threads for meetings, never the event loop's. A person's values and
        fields this instance wrote within ``REWRITE_SECONDS`` are left on the event loop's side (``_unwritten``, under
        the memory's lock), for a meeting of ``_ON_THE_LOOP`` distinct parts and fields at most: one whose every pair
        and field is remembered returns without waiting for a turn or a thread, and one with some left gives those
        alone to the threads. A key's meeting goes to them whole (who controls the key is read in its write), and so
        does a larger one. Each waits for the requester's turn first, the one their passing meetings take too, so that
        one requester's meetings run one at a time on this instance and their flood holds one of the meetings' threads
        at most, never another requester's answer; a person's is checked again in it (a meeting before in the turn may
        have written it). The turn passes once the thread ends, even where the request went meanwhile. Never raises: a
        write that fails is lost, and logged by its exception's type alone (spec §5.7), whatever its words."""
        try:
            if kind not in ("identity", "key"):
                raise ValueError("a requester is an identity or an API key")
            keys = dict.fromkeys(part.key() for part in parts)
            fielded = dict.fromkeys(part.key()[:4] for part in fields)
            if kind == "identity" and len(keys) + len(fielded) <= _ON_THE_LOOP:
                where = (scope, destination, profile)
                if self._left(requester, keys, fielded, where, _NOBODY) is None:
                    return
                async with self._turn(requester):
                    left = self._left(requester, keys, fielded, where, _NOBODY)  # checked again in the turn
                    if left is not None:
                        await _threaded(_WRITES, functools.partial(self._write, requester, kind, *left))
                return
            call = functools.partial(
                self.meet_now,
                tuple(parts),
                requester=requester,
                kind=kind,
                scope=scope,
                destination=destination,
                profile=profile,
                fields=tuple(fields),
            )
            async with self._turn(requester):
                await _threaded(_WRITES, call)
        except Exception as exc:  # the database, the sealer, or who controls a key: the request is answered as it is
            log.warning("the record of who met a new part could not be written (%s)", type(exc).__name__)

    def meet_now(
        self,
        parts: Sequence[NewPart],
        *,
        requester: str,
        kind: Literal["identity", "key"],
        scope: PartsScope,
        destination: Destination,
        profile: str,
        fields: Sequence[NewPart] = (),
    ) -> None:
        """That ``requester`` (an identity's id, or an API key's: ``kind``) met each of ``parts`` (each distinct part
        once, by its key), and some value of the field of each of ``fields`` (each distinct field once, by the field
        alone: a field row, never a value row, as a part let through as any text is recorded, addendum A.3), in
        ``scope``, for ``destination`` and the request profile ``profile``, written at once in one transaction of its
        own, which moves no version of ``ee_new_parts_state``: no instance reads anything again for it. A value or a
        field this instance wrote less than ``REWRITE_SECONDS`` ago, with everyone who stands behind the key now, is
        left (a person's meeting of only such asks nothing of the database). The requester's value rows and field rows
        past the window are deleted, and their live rows of each counted, whole and since their last reopen (addendum
        A.4). Each pair met before has its last meeting moved to the database's time (never back) and its data sealed
        again, ``behind`` joined with whoever controls the key now (none for a person); each pair not met yet is made
        under the current version of the master key while the requester's live value rows met since their last reopen
        (all of them, where none is within the window) are fewer than the bound, and all of them fewer than
        ``HARD_TIMES`` it. Past it, the pairs left are met by their field instead, with ``fields`` (addendum A.2):
        each field row met before is moved the same way, unless this instance wrote it within ``REWRITE_SECONDS`` with
        everyone behind the key now (so that it moves once a day); each not met yet is made while the requester's live
        field rows are within the same bounds. Past the field bound (for the parts met by their value, only past the
        value bound too), the requester's record is closed instead (spec §5.3, ``_closed``). The writes of one
        requester wait for each other, on every instance and under every version of the master key (the lock is taken
        under its first version, which every sealer holds). Once the write has committed, and once an hour at most, a
        sweep of what lapsed of everyone is asked of a thread of its own, never waited for (``_sweep``). Raises what
        the write's database, the sealer or ``controlling`` raise, never in words of the client's."""
        if kind not in ("identity", "key"):
            raise ValueError("a requester is an identity or an API key")
        version, at = self._sealer.version, self._monotonic()
        pairs = self._pairs(dict.fromkeys(part.key() for part in parts), scope, destination, profile, version)
        given = self._field_hashes(
            dict.fromkeys(part.key()[:4] for part in fields), scope, destination, profile, version
        )
        if kind == "identity":
            pairs, given = self._unwritten(requester, pairs, given, _NOBODY, at)
        if pairs or given:
            self._write(requester, kind, pairs, given, version, at)

    async def passed(
        self,
        values: Sequence[NewPart],
        fields: Sequence[NewPart],
        *,
        requester: str,
        kind: Literal["identity", "key"],
        scope: PartsScope,
        destination: Destination,
        profile: str,
    ) -> None:
        """That ``requester`` (an identity's id, or an API key's: ``kind``), in a request an approval of their own lets
        through (the addendum's A.3), met each of ``values`` by its value and some value of the field of each of
        ``fields`` (parts let through as any text), in ``scope``, for ``destination`` and ``profile``: written as
        ``meet_now`` writes them, off the requests' hot path, before the request is sent
        (``state.protocols.MetRecord``).

        A person's values and fields this instance wrote within ``REWRITE_SECONDS`` are left on the event loop's side,
        for a meeting of ``_ON_THE_LOOP`` distinct parts and fields at most: one whose every one is remembered returns
        without a thread or the database. A key's are left the same way with whoever controls it, as this instance last
        read them within ``CONTROLLERS_SECONDS``, taken again once the requester's turn comes (it may come later);
        where it did not, they are read again with no transaction of the record's (``controlling_now``), in this
        module's threads for passing requests. What is left is written there too, given who stands behind the requester,
        which a key's write joins with who controls it as its own transaction finds them (``_write``), one meeting of a
        requester at a time on this instance, blocked or passing (their turn: a flood waits behind itself), and a larger
        meeting is handled there whole. Nothing bounds the wait. Never raises: a write that fails is lost, and logged by
        its exception's type alone (spec §5.7), whatever its words; the request is sent as it would be."""
        try:
            if kind not in ("identity", "key"):
                raise ValueError("a requester is an identity or an API key")
            keys = dict.fromkeys(part.key() for part in values)
            fielded = dict.fromkeys(part.key()[:4] for part in fields)
            if not keys and not fielded:
                return
            where = (scope, destination, profile)
            small = len(keys) + len(fielded) <= _ON_THE_LOOP
            behind = _NOBODY if kind == "identity" else self._controllers_kept(requester)
            if small and behind is not None and self._left(requester, keys, fielded, where, behind) is None:
                return
            async with self._turn(requester):
                # A key's taken again in the turn, however long it waited for it, so that what this instance remembers
                # is checked against controllers no older than CONTROLLERS_SECONDS (a pair remembered with fewer of
                # them is written again); read once in it where they are not, so that a flood of one key's requests
                # reads them once. The write joins them with those its own transaction finds once it holds the
                # requester's lock, however long the threads, the bound of connections or the lock kept it waiting,
                # so that every row it writes names everyone who controls the key then.
                standing = _NOBODY if kind == "identity" else self._controllers_kept(requester)
                if standing is None:
                    standing = await _threaded(_PASSING, self._controllers_now, requester)
                if small:  # checked again: a meeting before in the turn may have written it
                    left = self._left(requester, keys, fielded, where, standing)
                    if left is None:
                        return
                    call = functools.partial(self._write, requester, kind, *left, controllers=standing)
                else:
                    call = functools.partial(self._passed_now, requester, kind, keys, fielded, where, standing)
                await _threaded(_PASSING, call)
        except Exception as exc:  # the database, the sealer, or who controls a key: the request is sent as it is
            log.warning("the record of who met a new part could not be written (%s)", type(exc).__name__)

    def _left(
        self,
        requester: str,
        keys: Collection[tuple[Any, ...]],
        fielded: Collection[tuple[Any, ...]],
        where: tuple[PartsScope, Destination, str],
        behind: frozenset[str],
    ) -> tuple[dict[bytes, bytes], list[bytes], int, float] | None:
        """Of the parts of ``keys`` and the fields of ``fielded`` met at ``where`` (its scope, destination and profile),
        those this instance did not write for ``requester`` within ``REWRITE_SECONDS`` with everyone of ``behind``
        behind it then (``_unwritten``), hashed under the current version of the master key: the pairs, the fields, the
        version and the time they are written by. None where none is left."""
        version, at = self._sealer.version, self._monotonic()
        pairs, given = self._unwritten(
            requester,
            self._pairs(keys, *where, version),
            self._field_hashes(fielded, *where, version),
            behind,
            at,
        )
        return (pairs, given, version, at) if pairs or given else None

    def _passed_now(
        self,
        requester: str,
        kind: Literal["identity", "key"],
        keys: Collection[tuple[Any, ...]],
        fielded: Collection[tuple[Any, ...]],
        where: tuple[PartsScope, Destination, str],
        behind: frozenset[str],
    ) -> None:
        """In a thread: a passing meeting too large for the event loop (``passed``), what this instance does not
        remember written, ``behind`` given."""
        left = self._left(requester, keys, fielded, where, behind)
        if left is not None:
            self._write(requester, kind, *left, controllers=behind)

    @contextlib.asynccontextmanager
    async def _turn(self, requester: str) -> AsyncIterator[None]:
        """``requester``'s turn among their meetings on this instance, blocked (``meet``) or passing (``passed``), on
        the event loop: one at a time, in the order they asked for it, so that one requester's flood holds one of the
        record's threads at most. The turn is dropped once nobody holds it or waits for it."""
        turn = self._turns.get(requester)
        if turn is None:
            turn = self._turns[requester] = _Turn()
        turn.waiting += 1
        try:
            async with turn.lock:
                yield
        finally:
            turn.waiting -= 1
            if not turn.waiting and self._turns.get(requester) is turn:
                del self._turns[requester]

    def _controllers_kept(self, key: str) -> frozenset[str] | None:
        """Who controls the API key ``key``, as this instance last read them for a passing request, less than
        ``CONTROLLERS_SECONDS`` ago; None where it did not."""
        at = self._monotonic()
        with self._lock:
            kept = self._controllers.get(key)
        return kept[1] if kept is not None and at - kept[0] < CONTROLLERS_SECONDS else None

    def _controllers_now(self, key: str) -> frozenset[str]:
        """In a thread: who controls the API key ``key`` now, read with no transaction of the record's
        (``controlling_now``; without it, ``controlling`` in a transaction of its own), holding one of the record's
        ``connections`` for that read alone (waited for in this thread first), and kept for ``CONTROLLERS_SECONDS`` from
        before the wait, the oldest key forgotten past ``CONTROLLERS_KEPT``."""
        at = self._monotonic()
        with self._writing:  # the record's bound: never more connections than it and its two reads
            if self._controlling_now is not None:
                found = frozenset(self._controlling_now(key))
            else:
                with self._db.transaction() as conn:
                    found = frozenset(self._controlling(key, conn))
        with self._lock:
            self._controllers[key] = (at, found)
            self._controllers.move_to_end(key)
            while len(self._controllers) > CONTROLLERS_KEPT:
                self._controllers.popitem(last=False)
        return found

    def _pairs(
        self, keys: Collection[tuple[Any, ...]], scope: PartsScope, destination: Destination, profile: str, version: int
    ) -> dict[bytes, bytes]:
        """Each part of ``keys`` (``NewPart.key``) met in ``scope``, for ``destination`` and ``profile``: its value's
        keyed hash under the master key's ``version``, and its field's."""
        where = _where(scope, destination, profile)
        return {
            self._hash(version, "value", *where, *key): self._hash(version, "field", *where, *key[:4]) for key in keys
        }

    def _field_hashes(
        self,
        fields: Collection[tuple[Any, ...]],
        scope: PartsScope,
        destination: Destination,
        profile: str,
        version: int,
    ) -> list[bytes]:
        """Each field of ``fields`` (the first four of ``NewPart.key``) met in ``scope``, for ``destination`` and
        ``profile``: its keyed hash under the master key's ``version``, as ``_pairs`` makes a part's field's."""
        where = _where(scope, destination, profile)
        return [self._hash(version, "field", *where, *field) for field in fields]

    def _write(
        self,
        requester: str,
        kind: Literal["identity", "key"],
        pairs: Mapping[bytes, bytes],
        fields: Collection[bytes],
        version: int,
        at: float,
        *,
        controllers: frozenset[str] | None = None,
    ) -> None:
        """``pairs`` (``_pairs``) and ``fields`` (``_field_hashes``), under ``version``, written for ``requester`` in a
        transaction of its own, as ``meet_now`` says, a key's left where this instance remembers them with everyone
        behind it now; then the sweep, where one is due. The transaction holds one of the record's ``connections``,
        waited for in this thread first. ``controllers``: who stands behind the requester, given (a passing request's,
        ``passed``, which left what this instance remembers with them already): for a key, joined with who controls it
        as the transaction finds them once it holds the requester's lock, so that every row it writes names everyone
        who controls the key then, however long the write waited (one indexed read for each write, which the memory
        keeps rare). What it wrote is remembered, each value and field with when it was written (by its row, its
        field's row, or the closed record), except that a value met by a field row this instance wrote within a day,
        and so left where it is, is remembered with when that field row was written: so that every meeting the memory
        leaves is still within 30 days of a row's last meeting."""
        who = self._hash(version, "who", requester)
        behind: frozenset[str] = _NOBODY if controllers is None else controllers
        whos = [self._hash(held, "who", requester) for held in range(1, version + 1)]  # the first version's first
        left: dict[bytes, bytes] = {}  # the pairs past the bound of values
        held: dict[bytes, tuple[float, frozenset[str]]] = {}  # the fields of those this instance wrote within a day
        due: list[bytes] = []  # the fields written, or past the bound of fields
        with self._writing, self._db.transaction() as conn:
            if kind == "key" and controllers is None:
                behind = frozenset(self._controlling(requester, conn))
                pairs, fields = self._unwritten(requester, pairs, fields, behind, at)
            if pairs or fields:
                conn.execute(_LOCK, (_lock_name(whos),))
                if kind == "key" and controllers is not None:  # a passing request's, as this instance kept them
                    behind = behind | frozenset(self._controlling(requester, conn))
                now = _now(conn)
                cutoff = now - WINDOW
                conn.execute(_LAPSED, (whos, cutoff))
                conn.execute(_FIELD_LAPSED, (whos, cutoff))
                reopened = self._reopened(conn, whos, requester)
                values_live, fields_live = _counted(conn, whos, cutoff, reopened)
                left = self._written(conn, who, requester, behind, pairs, version, now, values_live)
                held = self._recalled(requester, {*left.values(), *fields}, behind, at)
                due = sorted({*left.values(), *fields} - held.keys())
                if self._fields_written(conn, who, requester, behind, due, version, now, fields_live):
                    self._closed(conn, whos, requester, behind, version, now, reopened)
        if pairs or fields:
            done = (at, behind)
            values = {value: held.get(left[value], done) if value in left else done for value in pairs}
            self._remember(requester, values, dict.fromkeys(due, done))
        self._sweep(at)

    def _written(
        self,
        conn: Any,
        who: bytes,
        requester: str,
        behind: frozenset[str],
        pairs: Mapping[bytes, bytes],
        version: int,
        now: datetime,
        live: _Live,
    ) -> dict[bytes, bytes]:
        """Each of ``pairs`` (a value's hash, its field's) of ``who`` written in ``conn``'s transaction as a value row,
        the requester's live value rows counted by ``live``: a live row met before (locked) moved, counted as met since
        the reopen once moved; a pair not met yet made, in the order of the values, while there is room
        (``_Live.room``: the bound counted from the reopen, under the hard cap). The pairs left past it. A live row
        another transaction made meanwhile is left by the insert, which waits for that transaction to commit, and is
        moved in the next round: one row per pair whoever writes it, its last meeting the later. Raises RuntimeError
        where pairs are still left after ``_ROUNDS`` rounds."""
        cutoff = now - WINDOW
        left = dict(sorted(pairs.items()))
        for _ in range(_ROUNDS):
            if not left:
                return left
            moved: list[tuple[Any, ...]] = []
            for kept, data, last in conn.execute(_LOCKED, (who, list(left), cutoff)).fetchall():
                value = bytes(kept)
                field = left.pop(value)
                live.moved(last)
                aad = _aad(who, value, field, version)
                moved.append((now, field, version, self._resealed(requester, behind, data, aad), who, value))
            if moved:
                with conn.cursor() as cursor:
                    cursor.executemany(_MOVED, moved)
            room = live.room(self._bound)
            if not left or room <= 0:
                return left
            values = list(left)[:room]
            fields = [left[value] for value in values]
            sealed = [
                self._sealed(requester, behind, _aad(who, value, field, version))
                for value, field in zip(values, fields, strict=True)
            ]
            made = conn.execute(_MADE, (who, version, now, values, fields, sealed, cutoff)).fetchall()
            live.made(len(made))
            for (value,) in made:
                del left[bytes(value)]
        if left:  # rows another transaction kept making and deleting: never a spin of a thread the requests wait on
            raise RuntimeError("the rows of one requester kept changing while they were written")
        return left

    def _fields_written(
        self,
        conn: Any,
        who: bytes,
        requester: str,
        behind: frozenset[str],
        fields: Sequence[bytes],
        version: int,
        now: datetime,
        live: _Live,
    ) -> bool:
        """Each of ``fields`` (a field's hash) of ``who`` written in ``conn``'s transaction as a field row (addendum
        A.2), the requester's live field rows counted by ``live``, as ``_written`` writes value rows: a live row met
        before (locked) moved, its ``behind`` joined; a field not met yet made, in the order of the fields, while there
        is room (``_Live.room``). Whether some field was left past it. Raises RuntimeError where fields are still left
        after ``_ROUNDS`` rounds."""
        cutoff = now - WINDOW
        left = dict.fromkeys(sorted(fields))
        for _ in range(_ROUNDS):
            if not left:
                return False
            moved: list[tuple[Any, ...]] = []
            for kept, data, last in conn.execute(_FIELD_LOCKED, (who, list(left), cutoff)).fetchall():
                field = bytes(kept)
                del left[field]
                live.moved(last)
                aad = _field_aad(who, field, version)
                moved.append((now, version, self._resealed(requester, behind, data, aad), who, field))
            if moved:
                with conn.cursor() as cursor:
                    cursor.executemany(_FIELD_MOVED, moved)
            room = live.room(self._bound)
            if not left or room <= 0:
                return bool(left)
            made_now = list(left)[:room]
            sealed = [self._sealed(requester, behind, _field_aad(who, field, version)) for field in made_now]
            made = conn.execute(_FIELD_MADE, (who, version, now, made_now, sealed, cutoff)).fetchall()
            live.made(len(made))
            for (field,) in made:
                del left[bytes(field)]
        if left:  # rows another transaction kept making and deleting: never a spin of a thread the requests wait on
            raise RuntimeError("the rows of one requester kept changing while they were written")
        return False

    def _closed(
        self,
        conn: Any,
        whos: Sequence[bytes],
        requester: str,
        behind: frozenset[str],
        version: int,
        now: datetime,
        reopened: datetime | None,
    ) -> None:
        """The requester's record closed in ``conn``'s transaction (spec §5.3), its closed records read under their who
        with each version of the master key held (``whos``, the current one last). Where none lasts: made under the
        current version, ending ``WINDOW`` and a day after ``now``, with its entry in the administration log (written
        last, as the log asks). Where one lasts but ends within ``REOPENED`` of the requester's last reopen
        (``reopened``: cut by it, and not closed since, addendum A.4): closed again the same way, its entry written
        anew, its ``behind`` kept. Where one lasts otherwise: moved there where it ends within ``WINDOW`` of ``now``,
        its ``behind`` joined with ``behind``, and written again under the current version where it was another's (the
        older one deleted), with no entry more. Any that ended goes with it."""
        who, until = whos[-1], now + WINDOW + _DAY
        found = conn.execute(_FULL, (list(whos),)).fetchall()
        lasting = [(bytes(kept), ends, kept_version, data) for kept, ends, kept_version, data in found if ends > now]
        older = [bytes(kept) for kept, *_ in found if bytes(kept) != who]
        ends = max((record[1] for record in lasting), default=now)
        held: set[str] = set()
        whole = True  # every record that lasts opened where it is, and is the requester's
        for kept, _, kept_version, data in lasting:
            had = self._opened(data, _closed_aad(kept, kept_version))
            if had is None or had[0] != requester:
                whole = False
            else:
                held.update(had[1])
        if not lasting or (reopened is not None and ends <= reopened + REOPENED):
            # None lasts (none, or ones that ended: the sweep's to delete otherwise), or the reopen cut the one that
            # does: made, and said.
            if older:
                conn.execute(_FULL_OLDER, (older,))
            sealed = self._sealed(requester, behind | held, _closed_aad(who, version))
            conn.execute(_FULL_MADE, (who, version, until, sealed))
            self._audit(conn, requester)
            return
        moved = ends < now + WINDOW
        if moved or older or not whole or not behind <= held:
            if older:
                conn.execute(_FULL_OLDER, (older,))
            sealed = self._sealed(requester, behind | held, _closed_aad(who, version))
            conn.execute(_FULL_MADE, (who, version, until if moved else ends, sealed))

    # --- reopening --------------------------------------------------------------------------------------------------

    def reopen_in(self, conn: Any, requester: str) -> Reopened | None:
        """``requester``'s record reopened in ``conn``'s transaction (the caller's: `latet server approvals reopen`'s
        change, which writes ``MET_REOPENED`` after it; addendum A.4), under the requester's lock, which each of their
        writes takes, so that no meeting in flight moves the record back: a write that holds it commits first, and one
        that comes after reads the reopen. Where neither a closed record of theirs lasts (under any version of the
        master key held) nor a bound is reached since their last reopen: None, and nothing written. Otherwise each of
        their closed records that ends later than ``REOPENED`` from now ends then, and the time of the reopen is written
        under the first version of the master key (its who and its seal), which every sealer holds, so that an instance
        that does not hold a newer version yet counts from it too, and closes the record again, said, rather than move
        the record it cut back unsaid. From then, each bound counts only the rows met at or after it, under the hard cap
        of ``HARD_TIMES`` the bound. Answers when their closed record was to end (the latest; None where none lasted),
        how many live rows they hold, value rows and field rows, which still count for the rule until they lapse, and
        each kind's room from now (the bound, less what the hard cap leaves of it).

        While the instances take a new version of the master key, one that does not hold it yet finds only the closed
        records made under the versions it holds: a reopen it makes leaves one made under the newer version as it was,
        which keeps the record closed (never open) until it ends, or until an instance that holds that version reopens
        it again. Where the lasting record and the rows that reached a bound are all under the newer version, it
        answers that there is nothing to reopen (None), and the reopen is to be asked again of an instance that holds
        that version. Raises what the database or the sealer raise, never in words of the client's."""
        version = self._sealer.version
        whos = [self._hash(held, "who", requester) for held in range(1, version + 1)]  # the first version's first
        conn.execute(_LOCK, (_lock_name(whos),))
        now = _now(conn)
        values, fields = _counted(conn, whos, now - WINDOW, self._reopened(conn, whos, requester))
        lasting: list[datetime] = [ends for _, ends, _, _ in conn.execute(_FULL, (whos,)).fetchall() if ends > now]
        if not lasting and values.fresh < self._bound and fields.fresh < self._bound:
            return None
        until = now + REOPENED
        conn.execute(_CUT, (until, whos, until))
        first = whos[0]
        sealed = self._sealer.seal_json({"requester": requester, "behind": []}, _reopened_aad(first, 1), version=1)
        conn.execute(_REOPEN_MADE, (first, now, sealed))
        values.fresh = fields.fresh = 0  # met since this reopen: none yet
        rows, rooms = values.rows + fields.rows, (max(0, values.room(self._bound)), max(0, fields.room(self._bound)))
        return Reopened(max(lasting, default=None), rows, *rooms)

    def _reopened(self, conn: Any, whos: Sequence[bytes], requester: str) -> datetime | None:
        """The requester's last reopen, read in ``conn``'s transaction under their who with the first version of the
        master key (``whos``' first), where its data opens there, to the requester's; None otherwise. One that does not
        open counts for nothing: the bounds then count every live row, the stricter reading."""
        found = conn.execute(_REOPENS, (whos[0],)).fetchone()
        if found is None:
            return None
        kept_version, at, data = found
        had = self._opened(data, _reopened_aad(whos[0], kept_version))
        return at.astimezone(UTC) if had is not None and had[0] == requester else None  # UTC, as ``_now`` gives it

    # --- what this instance remembers, and its sweep ----------------------------------------------------------------

    def _recalled(
        self, requester: str, hashes: Collection[bytes], behind: frozenset[str], at: float
    ) -> dict[bytes, tuple[float, frozenset[str]]]:
        """Those of ``hashes`` (a value's or a field's) this instance wrote for ``requester`` within ``REWRITE_SECONDS``
        of ``at`` with everyone of ``behind`` behind it then: each with when it was written, and who stood behind it."""
        with self._lock:
            remembered = {one: self._remembered.get((requester, one)) for one in hashes}
        return {
            one: was
            for one, was in remembered.items()
            if was is not None and at - was[0] < REWRITE_SECONDS and behind <= was[1]
        }

    def _unwritten(
        self,
        requester: str,
        pairs: Mapping[bytes, bytes],
        fields: Collection[bytes],
        behind: frozenset[str],
        at: float,
    ) -> tuple[dict[bytes, bytes], list[bytes]]:
        """Those of ``pairs`` (by their value) and of ``fields`` this instance did not write for ``requester`` within
        ``REWRITE_SECONDS`` of ``at`` with everyone of ``behind`` behind it then (``_recalled``)."""
        recalled = self._recalled(requester, (*pairs, *fields), behind, at)
        return (
            {value: field for value, field in pairs.items() if value not in recalled},
            [field for field in fields if field not in recalled],
        )

    def _remember(
        self,
        requester: str,
        values: Mapping[bytes, tuple[float, frozenset[str]]],
        fields: Mapping[bytes, tuple[float, frozenset[str]]],
    ) -> None:
        """That this instance wrote ``values`` and ``fields`` (each hash with when, and who stood behind the key then)
        for ``requester``: the bound's first of each at most, those written first (in the order of their hashes, as
        ``_written`` and ``_fields_written`` write them), so that one request of thousands of parts never pushes more
        than that out of the memory of everyone's; each made the newest, and the oldest forgotten past
        ``REMEMBERED``."""
        chosen = [(one, written[one]) for written in (values, fields) for one in sorted(written)[: self._bound]]
        with self._lock:  # sorted before: a person's passing request takes this lock on the event loop
            for one, when in chosen:
                self._remembered[(requester, one)] = when
                self._remembered.move_to_end((requester, one))
            while len(self._remembered) > REMEMBERED:
                self._remembered.popitem(last=False)

    def _sweep(self, at: float) -> None:
        """Once every ``SWEEP_SECONDS`` at most (by ``at``), the sweep (``_swept_now``) asked of a thread of its own and
        never waited for, so that neither the meeting that asks it nor the request it answers waits for it to end
        (while it runs it holds one of the record's ``connections``, as a write does); none while one of this
        instance's has not ended. Never raises: one that cannot be asked for is logged by its exception's type alone,
        and the next is due an hour later."""
        with self._lock:
            if self._sweeping or (self._swept is not None and at - self._swept < SWEEP_SECONDS):
                return
            self._swept, self._sweeping = at, True
        try:
            _SWEEPS.submit(self._swept_now)
        except Exception as exc:  # the interpreter shutting down
            with self._lock:
                self._sweeping = False
            log.warning("the sweep of the record of who met a new part failed (%s)", type(exc).__name__)

    def _swept_now(self) -> None:
        """In a transaction of its own, which holds one of the record's ``connections`` as a write does: every row past
        the window, value rows and field rows, every closed record that ended, and every reopen past the window
        (addendum A.4), of everyone, deleted. It waits for no row another transaction holds, so that it is never part
        of a deadlock: that row is its holder's to delete, or the next sweep's. Never raises: one that fails is logged
        by its exception's type alone, and the next is due an hour after it was asked for."""
        try:
            with self._writing, self._db.transaction() as conn:
                now = _now(conn)
                conn.execute(_SWEPT, (now - WINDOW,))
                conn.execute(_FIELD_SWEPT, (now - WINDOW,))
                conn.execute(_SWEPT_FULL, (now,))
                conn.execute(_SWEPT_REOPENS, (now - WINDOW,))
        except Exception as exc:  # a timeout on a large backlog, the database gone: the meeting is written already
            log.warning("the sweep of the record of who met a new part failed (%s)", type(exc).__name__)
        finally:
            with self._lock:
                self._sweeping = False

    # --- reading ----------------------------------------------------------------------------------------------------

    async def found(self, places: Collection[MetPlace]) -> MetFound:
        """``found_in``, in a transaction of its own that reads at one moment and writes nothing (REPEATABLE READ, READ
        ONLY), in this module's threads for reads (never behind a meeting), never the event loop's."""
        asked = tuple(places)
        return await asyncio.get_running_loop().run_in_executor(_READS, self._found, asked)

    def _found(self, places: Sequence[MetPlace]) -> MetFound:
        with self._db.transaction() as conn:
            conn.execute(_SNAPSHOT)
            return self.found_in(conn, places)

    def found_in(self, conn: Any, places: Collection[MetPlace]) -> MetFound:
        """What the record holds of ``places``, read in ``conn``'s transaction, in three statements whatever their
        number: who met each place asked by its value (the value rows of that value) or ``wide`` (the value rows of that
        field, any value of it), of the rows whose last meeting is within ``WINDOW``; whom it keeps by the field of each
        place, asked by its value or ``wide`` alike (the field rows of that field: past their bound of values, they met
        some value of it, addendum A.2), of the same window; and every closed record that lasts. Each place is hashed
        with every version of the master key the sealer holds, all the versions a live row can name and open (spec
        §5.6). A row whose data does not open where it is (moved from another row, changed by hand, another master
        key's) counts for nothing, and is counted in the log, once a minute at most."""
        asked: dict[tuple[bytes, int], tuple[Any, ...]] = {}  # a value's hash and version: the place asked by it
        wide: dict[tuple[bytes, int], tuple[Any, ...]] = {}  # a field's hash and version: the place asked by it
        fielded: dict[tuple[bytes, int], tuple[Any, ...]] = {}  # a field's hash and version: the field asked by it
        for place in {place.key(): place for place in places}.values():
            where, part = _where(place.scope, place.destination, place.profile), place.part.key()
            for version in range(1, self._sealer.version + 1):
                field = self._hash(version, "field", *where, *part[:4])
                fielded[(field, version)] = place.field_key()
                if place.wide:
                    wide[(field, version)] = place.key()
                else:
                    asked[(self._hash(version, "value", *where, *part), version)] = place.key()
        found: dict[tuple[Any, ...], dict[str, set[str]]] = {}
        unread = 0
        if asked or wide:
            values, fields = [value for value, _ in asked], [field for field, _ in wide]
            for row in conn.execute(_FOUND, (values, fields, WINDOW_SECONDS)).fetchall():
                who, value, field, version, data = bytes(row[0]), bytes(row[1]), bytes(row[2]), row[3], row[4]
                keys = [key for key in (asked.get((value, version)), wide.get((field, version))) if key is not None]
                opened = self._opened(data, _aad(who, value, field, version)) if keys else None
                if opened is None:  # a hash of another version than the row names, or data of another row
                    unread += 1
                    continue
                requester, behind = opened
                for key in keys:
                    found.setdefault(key, {}).setdefault(requester, set()).update(behind)
        by_field: dict[tuple[Any, ...], dict[str, set[str]]] = {}
        if fielded:
            for row in conn.execute(_FIELD_FOUND, ([field for field, _ in fielded], WINDOW_SECONDS)).fetchall():
                who, field, version, data = bytes(row[0]), bytes(row[1]), row[2], row[3]
                key = fielded.get((field, version))
                opened = self._opened(data, _field_aad(who, field, version)) if key is not None else None
                if key is None or opened is None:  # a hash of another version than the row names, or another's data
                    unread += 1
                    continue
                by_field.setdefault(key, {}).setdefault(opened[0], set()).update(opened[1])
        closed: dict[str, set[str]] = {}
        for who, version, data in conn.execute(_CLOSED).fetchall():
            opened = self._opened(data, _closed_aad(bytes(who), version))
            if opened is None:
                unread += 1
                continue
            closed.setdefault(opened[0], set()).update(opened[1])
        if unread and (reads := self._unopened.due()):
            log.warning(
                "%d rows of the record of who met a new part cannot be read: they count for nothing%s",
                unread,
                f" ({reads} reads found such rows since the line before)" if reads > 1 else "",
            )
        return MetFound(
            {key: {one: frozenset(behind) for one, behind in whom.items()} for key, whom in found.items()},
            {one: frozenset(behind) for one, behind in closed.items()},
            {key: {one: frozenset(behind) for one, behind in whom.items()} for key, whom in by_field.items()},
        )

    # --- hashes and seals -------------------------------------------------------------------------------------------

    def _hash(self, version: int, *text: str) -> bytes:
        """The keyed hash, under the master key's ``version``, of ``text`` as compact JSON: who is ``["who", <id>]``,
        a value ``["value", <where>, <the part's key>]``, a field ``["field", <where>, <the first four of it>]``."""
        return self._sealer.keyed_at(json.dumps(text, ensure_ascii=False, separators=(",", ":")), version)

    def _sealed(self, requester: str, behind: Collection[str], aad: str) -> bytes:
        return self._sealer.seal_json({"requester": requester, "behind": sorted(behind)}, aad)

    def _resealed(self, requester: str, behind: frozenset[str], data: Any, aad: str) -> bytes:
        """A row met before, its ``data`` sealed again where it is: ``behind`` joined with whoever stood behind it,
        where it opens to the requester's; ``behind`` alone (what is known now) where it does not."""
        had = self._opened(data, aad)
        return self._sealed(requester, (behind | had[1]) if had is not None and had[0] == requester else behind, aad)

    def _opened(self, data: Any, aad: str) -> tuple[str, frozenset[str]] | None:
        """A row's requester and ``behind``, its data opened where it is; None where it does not open, or opens to
        anything else."""
        try:
            sealed = self._sealer.open_json(bytes(data), aad)
        except (InvalidTag, ValueError):  # another row's data, changed by hand, another key's, a version not held
            return None
        if not isinstance(sealed, dict):
            return None
        requester, behind = sealed.get("requester"), sealed.get("behind")
        if not isinstance(requester, str) or not requester or not isinstance(behind, list):
            return None
        if not all(isinstance(one, str) and one for one in behind):
            return None
        return requester, frozenset(behind)


def make_new_part_met(edition: EnterpriseEdition, server: Server) -> NewPartMet:
    """The record on this instance, one for every space (the company's ``NewParts.met``, which each space's blocked
    requests write, ``gateway.parts_service.NewParts.blocked``, and those an approval of the requester's own lets
    through, ``NewParts.passed``): over the server's database, its write transactions and its passing requests' reads
    of who controls a key ``write_connections`` of the server's pool at once at most (the setting ``database_pool``),
    sealed and hashed with the master key for
    ``PURPOSE``, who controls an API key read by the edition's people (``People.controlling``) in the write's
    transaction, and, for a passing request, with a connection of its own too, and a closed record's ``MET_FULL`` entry
    written in the server's administration log, in the write's transaction, its actor the server, its target the
    requester, no details. Nothing here reads a store. Raises ValueError for an edition without people (one that is not
    a server's)."""
    people = edition.people
    if people is None:
        raise ValueError("the record of who met each company field is a server's, with its people")

    def controlling(key_id: str, conn: Any) -> Collection[str]:
        return people.controlling(key_id, conn=conn)

    def controlling_now(key_id: str) -> Collection[str]:
        return people.controlling(key_id)

    def audit(conn: Any, requester: str) -> None:
        server.audit.record("server", MET_FULL, requester, {}, conn=conn)

    return NewPartMet(
        server.db,
        server.master.sealer(PURPOSE),
        controlling=controlling,
        controlling_now=controlling_now,
        audit=audit,
        connections=write_connections(server.settings.database_pool),
    )
