"""What an identity's requests carried that Latet does not know yet, on a server (``notes/unknown-values-design.md`` §3
to §7): the cards that wait, their parts' tallies, the refused parts' records and the approved new parts of one
identity's space, in PostgreSQL (``PgParts``, the server's ``state.protocols.PartsBackend``), read by the space's
``gateway.parts_service.NewParts`` as a computer's are by ``state.local.LocalParts``.

Each row is sealed whole with the identity's root key (``Sealer(root_key, b"new-parts")``: it holds the client's text, a
value, a member's name, an ID's example, the place it was met at), bound to its scope, its id and the counter it was
written at; ``new_part_card_counters`` keeps, sealed, the highest counter written for each row, so that a row written
back below it is never read, nor one no counter row names (a decided card's counter row is kept 30 days, its row gone;
any other row's goes with it). What is there and does not open (another root key's, changed by hand, another version's
record, one whose clear state or end is not its sealed one) counts for nothing: it grants nothing and waits for nobody.

Every write takes the identity's counter of ``change_counters`` (owner ``<id>:parts``, ``parts_owner``) first, locked
until it commits, and moves it once it changed something: writes of one identity on any instance are one at a time, each
reads what the one before it wrote (an approval's room is counted inside its own write, so two decisions made from one
listing never pass the bound together), and every instance finds the counter ahead of what it read
(``spaces.Spaces.exceptions_fresh``, with the database's clock), reading the approvals and cards again before the next
request or frame is judged. Its own times are the database's (``clock_timestamp()``): a renewal is granted, and a revoke
ends an approval, at the database's time, never an instance's. The space's ``NewParts`` reads the database's clock as it
was last read (``DatabaseClock``), carried on by this machine's monotonic clock, never its wall clock.

On a server, every approval written (a card's, a renewal) and every revoke writes an entry of the administration log
in its transaction (``approval.new_part``, ``approval.new_part.revoked``): the approval's id, its kind, its place (not a
new member's: its place is its name, the client's), its destination's name, its profile, its scope's kind, its issuer
and the decision, never a value; its actor always the one its caller names, never read from the approval's scope: a
card's approver (the person, or the administration's token, ``admin:<id>``), whoever renews or revokes it
(``set_state`` and ``renew`` refuse a revoke or a renewal that names nobody). An approval a release declares
(``declare``, ``gateway.declared_parts``) writes ``approval.new_part.declared``, its actor Latet itself (``server``),
the release that declared it named. A write made for the administration (``guarded``) checks its token's row first in
its transaction, and again before its entries.

Who calls: the event loop, awaiting each method; the work runs in this module's threads (``PARTS_THREADS``), never the
event loop's, nor the default executor, which the spaces' builds hold. The administration's list and counts
(``administration_cards``, ``waiting_counts``) run in its own threads."""

from __future__ import annotations

import asyncio
import contextvars
import functools
import json
import logging
import re
import time
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, Literal

from latet.gateway import declared_parts
from latet.gateway.approved_parts import (
    APPROVAL_DAYS,
    ApprovedPart,
    PartsScope,
    PartState,
    end_at,
    from_record,
    issued_counts,
    room,
    to_record,
)
from latet.gateway.cards import (
    DEFAULT_LIMITS,
    Card,
    CardsChange,
    CardsKept,
    CardStale,
    RefusedPart,
    Tally,
    card_from_record,
    card_record,
    refused_from_record,
    refused_record,
    scope_text,
    tally_from_record,
    tally_record,
)
from latet.gateway.declared_parts import Declared, declared_at, declaring
from latet.gateway.profile_ids import profile_label
from latet.server.sealing import Sealer

if TYPE_CHECKING:
    from latet.server.app import Server
    from latet.server.db import Database

log = logging.getLogger(__name__)

PARTS_THREADS = 4  # the threads the spaces' new parts are read and written in, on each instance
_THREADS = ThreadPoolExecutor(PARTS_THREADS, thread_name_prefix="latet-parts")
ENDED_KEPT = timedelta(days=30)  # a decided or dropped card's counter row is kept this long
_LASTS = timedelta(days=APPROVAL_DAYS)
# A renewal's end as the space's clock (the database's, as last read, carried on) reads it may be a moment past the
# database's own time in the renewal's transaction: cut to it within this much, refused beyond.
_RENEW_SLACK = timedelta(minutes=1)
CARD_ID: Final = re.compile(r"c[0-9a-f]{10}")  # a card's id, as ``cards.card_id`` makes them
APPROVED: Final = "approval.new_part"
REVOKED: Final = "approval.new_part.revoked"
DECLARED_PART: Final = "approval.new_part.declared"  # a release declared what it approved: it grants nothing now

Kind = Literal["card", "tally", "refused", "approval"]
# What a write's audit hook is given: the transaction's connection, the entry's actor, its action and its details.
Audit = Callable[[Any, str, str, Mapping[str, Any]], None]

_SELECT: Final[dict[str, str]] = {
    "card": "SELECT card, counter, data FROM new_part_cards WHERE identity = %s",
    "tally": "SELECT tally, counter, data FROM new_part_tally WHERE identity = %s",
    "refused": "SELECT refused, counter, data FROM refused_parts WHERE identity = %s",
    "approval": "SELECT approval, counter, data, state, ends FROM approved_parts WHERE identity = %s",
}
_DELETE: Final[dict[str, str]] = {
    "card": "DELETE FROM new_part_cards WHERE identity = %s AND card = %s",
    "tally": "DELETE FROM new_part_tally WHERE identity = %s AND tally = %s",
    "refused": "DELETE FROM refused_parts WHERE identity = %s AND refused = %s",
    "approval": "DELETE FROM approved_parts WHERE identity = %s AND approval = %s",
}
_PUT: Final[dict[str, str]] = {
    "card": (
        "INSERT INTO new_part_cards (identity, card, counter, state, data, opened)"
        " VALUES (%s, %s, %s, 'waiting', %s, %s)"
        " ON CONFLICT (identity, card) DO UPDATE SET counter = EXCLUDED.counter, state = EXCLUDED.state,"
        " data = EXCLUDED.data, opened = EXCLUDED.opened"
    ),
    "tally": (
        "INSERT INTO new_part_tally (identity, tally, counter, data) VALUES (%s, %s, %s, %s)"
        " ON CONFLICT (identity, tally) DO UPDATE SET counter = EXCLUDED.counter, data = EXCLUDED.data"
    ),
    "refused": (
        "INSERT INTO refused_parts (identity, refused, counter, data, ends) VALUES (%s, %s, %s, %s, %s)"
        " ON CONFLICT (identity, refused) DO UPDATE SET counter = EXCLUDED.counter, data = EXCLUDED.data,"
        " ends = EXCLUDED.ends"
    ),
    "approval": (
        "INSERT INTO approved_parts (identity, approval, counter, data, state, ends) VALUES (%s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (identity, approval) DO UPDATE SET counter = EXCLUDED.counter, data = EXCLUDED.data,"
        " state = EXCLUDED.state, ends = EXCLUDED.ends"
    ),
}
_COUNTERS: Final = "SELECT id, counter, ended IS NOT NULL, data FROM new_part_card_counters WHERE identity = %s"
_COUNTER_PUT: Final = (
    "INSERT INTO new_part_card_counters (identity, id, counter, ended, data) VALUES (%s, %s, %s, %s, %s)"
    " ON CONFLICT (identity, id) DO UPDATE SET counter = EXCLUDED.counter, ended = EXCLUDED.ended, data = EXCLUDED.data"
)
_COUNTER_GONE: Final = "DELETE FROM new_part_card_counters WHERE identity = %s AND id = %s"
_COUNTERS_ENDED: Final = "DELETE FROM new_part_card_counters WHERE identity = %s AND ended IS NOT NULL AND ended <= %s"
# The identity's counter, taken first in every write and locked until it commits (made at 0 by its first write), with
# the database's time; moved by one once the write changed something.
_LOCK: Final = (
    "INSERT INTO change_counters (owner, counter) VALUES (%s, 0) ON CONFLICT (owner)"
    " DO UPDATE SET counter = change_counters.counter RETURNING counter, clock_timestamp()"
)
_BUMP: Final = "UPDATE change_counters SET counter = counter + 1 WHERE owner = %s RETURNING counter"
_COUNTED: Final = "SELECT COALESCE((SELECT counter FROM change_counters WHERE owner = %s), 0), clock_timestamp()"
# The cards that wait on the server, by whose they are (an API key's go to its controllers or the administration):
# their rows and their counter rows in clear alone, nothing opened.
_WAITING: Final = (
    "SELECT c.identity, i.kind = 'key', count(*) FROM new_part_cards c"
    " JOIN identities i ON i.id = c.identity"
    " JOIN new_part_card_counters k ON k.identity = c.identity AND k.id = c.card AND k.counter = c.counter"
    " WHERE c.state = 'waiting' AND k.ended IS NULL GROUP BY c.identity, i.kind"
)
_HOLDING: Final = (
    "SELECT DISTINCT c.identity FROM new_part_cards c JOIN identities i ON i.id = c.identity"
    " WHERE i.kind = 'key' AND (%s::text IS NULL OR c.identity = %s) ORDER BY c.identity"
)
# The API keys whose approvals are kept (one key's alone, when given), and the key whose approval an id is.
_APPROVING: Final = (
    "SELECT DISTINCT a.identity FROM approved_parts a JOIN identities i ON i.id = a.identity"
    " WHERE i.kind = 'key' AND (%s::text IS NULL OR a.identity = %s) ORDER BY a.identity"
)
_APPROVER: Final = (
    "SELECT a.identity FROM approved_parts a JOIN identities i ON i.id = a.identity"
    " WHERE a.approval = %s AND i.kind = 'key' ORDER BY a.identity"
)
APPROVAL_ID: Final = re.compile(r"a[0-9a-f]{10}")  # an approval's id, as ``approved_parts.approval_id`` makes them


@dataclass(frozen=True, slots=True)
class Statements:
    """What one store of new parts runs, by kind of row where it differs (``select``, ``delete``, ``put``), each given
    the store's key first (``SealedParts.key``: an identity's id; nothing for the company's); and its counter's: taken
    and locked (``lock``, which answers it and the database's time), moved (``bump``) and read (``counted``), each
    given ``SealedParts.lock_key``."""

    select: Mapping[str, str]
    delete: Mapping[str, str]
    put: Mapping[str, str]
    counters: str
    counter_put: str
    counter_gone: str
    counters_ended: str
    counter_ids: str
    lock: str
    bump: str
    counted: str


SPACE: Final = Statements(
    _SELECT, _DELETE, _PUT, _COUNTERS, _COUNTER_PUT, _COUNTER_GONE, _COUNTERS_ENDED,
    "SELECT id FROM new_part_card_counters WHERE identity = %s", _LOCK, _BUMP, _COUNTED,
)  # fmt: skip
_HOLDER: Final = (
    "SELECT c.identity FROM new_part_cards c JOIN identities i ON i.id = c.identity"
    " WHERE c.card = %s AND i.kind = 'key' ORDER BY c.identity"
)


def _one(conn: Any, statement: str, params: tuple[Any, ...]) -> tuple[Any, ...]:
    """The one row ``statement`` answers; an ``OSError`` where it answers none (the database's failure)."""
    row = conn.execute(statement, params).fetchone()
    if row is None:
        raise OSError("the database answered no row")
    return tuple(row)


def parts_owner(identity_id: str) -> str:
    """Whose row of ``change_counters`` counts the writes of an identity's new parts: its cards, tallies, refused parts'
    records and approvals (its vault's is its own id, its settings' ``<id>:settings``)."""
    return f"{identity_id}:parts"


class DatabaseClock:
    """PostgreSQL's clock as this instance last read it (``seen``: each request's freshness read, each read and write of
    the new parts), carried on by this machine's monotonic clock: what a space's cards are opened, refused and decided
    at, never this instance's wall clock, which may be off. It reads at most a round trip early: a time it gives was the
    database's already."""

    def __init__(self, now: datetime) -> None:
        if now.utcoffset() is None:
            raise ValueError("the database's time, with its zone")
        self._read = (now, time.monotonic())

    def seen(self, now: datetime) -> None:
        """The database's time, read now."""
        if isinstance(now, datetime) and now.utcoffset() is not None:
            self._read = (
                now,
                time.monotonic(),
            )  # one assignment: a reader on another thread sees one pair or the other

    def __call__(self) -> datetime:
        at, read = self._read
        return at + timedelta(seconds=max(0.0, time.monotonic() - read))


_GUARD: contextvars.ContextVar[Callable[[Any], object] | None] = contextvars.ContextVar(
    "latet_parts_guard", default=None
)


@contextmanager
def guarded(check: Callable[[Any], object]) -> Iterator[None]:
    """While it lasts, every write of new parts this task makes calls ``check`` with its transaction's connection,
    first, before any row is taken, and again before its entries of the administration log (the administration's
    decision: its token's row held, ``admin.holding``): what ``check`` raises rolls the write back, nothing written."""
    token = _GUARD.set(check)
    try:
        yield
    finally:
        _GUARD.reset(token)


@contextmanager
def unguarded() -> Iterator[None]:
    """While it lasts, no write of new parts this task makes (nor any task it starts: a space it builds) is weighed by a
    ``guarded`` check given around it: what a decision does on behalf of someone else than its decider (a part read
    again in its opener's space) writes as that space writes, never under the decider's check."""
    token = _GUARD.set(None)
    try:
        yield
    finally:
        _GUARD.reset(token)


class _RowStale(Exception):
    """A row not at the write it was read at, or ended: nothing written."""


@dataclass(frozen=True, slots=True, repr=False)
class _Row:
    """A row one write keeps (``text``, its JSON, sealed there) or deletes (None): of ``kind``, ``id``, at
    ``counter``, one past the one kept (1 for a new row); ``clear``, its columns in clear after its data (a card's
    opening, a refused part's end, an approval's state and end; first, in the company's store, whose identity's it is);
    ``scope``, whose it is (None where it is not known: a card ended by its id alone). Its text is the client's: its
    repr names its kind, id and counter alone."""

    kind: Kind
    id: str
    counter: int
    text: str | None
    clear: tuple[Any, ...] = ()
    scope: PartsScope | None = None

    def __repr__(self) -> str:
        return f"_Row(kind={self.kind!r}, id={self.id!r}, counter={self.counter}, kept={self.text is not None})"


@dataclass
class _Done:
    """What a write's work did: whether it changed a row, and the entries of the administration log it writes last
    (each with the scope of the approval it is of)."""

    changed: bool = False
    entries: list[tuple[str, str, dict[str, Any], PartsScope]] = field(default_factory=list)


def logged(row: ApprovedPart, decision: str) -> dict[str, Any]:
    """An approval's entry in the administration log (design §4): its id, its kind, its place (not a new member's,
    whose place is its name, the client's), its destination's name, its profile, its scope's kind, its issuer and the
    ``decision`` (``approve``, ``renew``, ``revoke``, ``declare``), and ``any_text`` for one that lets any text through
    at its place (design §4a); never a value, an ID's shape or a model's name."""
    part = row.part
    details: dict[str, Any] = {"approval": row.id, "kind": part.kind}
    if part.kind != "member":
        details["place"] = part.place
    if row.any_text:
        details["any_text"] = True
    details.update(
        destination=row.destination.name,
        profile=row.profile,
        scope=row.scope.kind,
        issuer=row.issuer,
        decision=decision,
    )
    return details


class SealedParts:
    """New parts in PostgreSQL, sealed and bound to their counters (the module's words), as one store keeps them: an
    identity's (``PgParts``) or, with Latet Enterprise, the company's (``ee.new_parts.CompanyParts``). ``statements``:
    what it runs; ``key``: what each of them is given first (an identity's id; nothing for the company's), and
    ``lock_key`` its counter's; ``_sealer`` and ``_scope``: what its rows are sealed with and bound to beside their id
    and counter (an identity's scope; the company's own word); ``clock``, the ``DatabaseClock`` told the database's time
    at each read and write. The rows it reads are of the scopes it keeps (``fits``), each where its row says
    (``owned``)."""

    statements: Statements = SPACE
    _db: Database
    _sealer: Any
    _scope: str
    key: tuple[Any, ...]
    lock_key: tuple[Any, ...]
    clock: DatabaseClock | None
    identity: str

    def fits(self, scope: PartsScope) -> bool:
        """Whether a row of ``scope`` is one this store keeps."""
        raise NotImplementedError

    def owned(self, scope: PartsScope, clear: Sequence[Any]) -> bool:
        """Whether a row of ``scope`` read with ``clear`` (its columns in clear) is where its row says: always, in a
        store whose rows are all of one identity's."""
        return True

    def clear_of(self, scope: PartsScope | None, *columns: Any) -> tuple[Any, ...]:
        """A row's columns in clear, as its ``put`` takes them after its data."""
        return columns

    def counter_params(self, row: _Row, ended: datetime | None, sealed: bytes) -> tuple[Any, ...]:
        """What ``counter_put`` is given for ``row``'s counter row."""
        return (*self.key, row.id, row.counter, ended, sealed)

    def record(self, conn: Any, actor: str, action: str, details: Mapping[str, Any], scope: PartsScope) -> None:
        """An entry of the administration log, in the write's transaction (the store's ``audit``, None: none)."""
        raise NotImplementedError

    # --- the protocol -----------------------------------------------------------------------------------------------

    async def _off_loop[T](self, work: Callable[..., T], *args: Any) -> T:
        """``work(*args, guard)`` in this module's threads, ``guard`` this task's (``guarded``), read here."""
        guard = _GUARD.get()
        return await asyncio.get_running_loop().run_in_executor(_THREADS, functools.partial(work, *args, guard))

    async def load(self) -> tuple[list[ApprovedPart], int]:
        return await self._off_loop(self._load)

    async def load_cards(self) -> CardsKept:
        return await self._off_loop(self._load_cards)

    async def write_approvals(self, rows: Sequence[ApprovedPart], *, card: str | None = None) -> int:
        return await self._off_loop(self._write_approvals, tuple(rows), card)

    async def write_cards(self, change: CardsChange) -> int:
        return await self._off_loop(self._write_cards, change)

    async def set_state(self, id: str, state: PartState, *, actor: str | None = None) -> int | None:
        if state == "declared":
            raise ValueError("an approval is declared by a release alone (declare)")
        if state == "revoked" and not actor:
            raise ValueError("a revoke names who made it, for the administration log")
        return await self._off_loop(self._set_state, id, state, actor or "")

    async def declare(self, declared: Collection[Declared], *, actor: str | None = None) -> int:
        if not actor:
            raise ValueError("a declaration names who made it, for the administration log")
        return await self._off_loop(self._declare, tuple(declared), actor)

    async def prune(self, before: datetime) -> int:
        return await self._off_loop(self._prune, before)

    async def refuse_for(self, id: str, person: str) -> int | None:
        return await self._off_loop(self._refuse_for, id, person)

    async def renew(self, id: str, ends: datetime, *, actor: str | None = None) -> int | None:
        if ends.utcoffset() is None:
            raise ValueError("an approval's end, with its zone")
        if not actor:
            raise ValueError("a renewal names who made it, for the administration log")
        return await self._off_loop(self._renew, id, ends, actor)

    # --- reading ----------------------------------------------------------------------------------------------------

    def _row_aad(self, kind: Kind, row_id: str, counter: int) -> str:
        return f"new-parts:{kind}:{self._scope}:{row_id}:{counter}"

    def _counter_aad(self, row_id: str) -> str:
        return f"new-parts-counter:{self._scope}:{row_id}"

    def _seen(self, now: Any) -> None:
        if self.clock is not None:
            self.clock.seen(now)

    @contextmanager
    def _reading(self) -> Iterator[Any]:
        """A transaction that reads at one moment (REPEATABLE READ): another instance's write between two of its
        statements tears nothing."""
        with self._db.transaction() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            yield conn

    def _counters(self, conn: Any) -> dict[str, tuple[int, bool]]:
        """Each counter row of the identity that opens and agrees with itself (its clear counter and end the sealed
        ones), by id: its counter and whether its row ended. One that does not names nothing."""
        kept: dict[str, tuple[int, bool]] = {}
        for row_id, counter, ended, data in conn.execute(self.statements.counters, self.key).fetchall():
            try:
                sealed = self._sealer.open_json(bytes(data), self._counter_aad(row_id))
            except Exception:  # sealed with another root key, or its bytes another row's: it names nothing
                sealed = None
            if (
                not isinstance(sealed, dict)
                or type(sealed.get("counter")) is not int
                or sealed["counter"] != counter
                or sealed.get("ended") is not bool(ended)
            ):
                continue
            kept[str(row_id)] = (int(counter), bool(ended))
        return kept

    def _opened(self, conn: Any, counters: Mapping[str, tuple[int, bool]], kind: Kind) -> list[tuple[str, int, Any]]:
        """The rows of ``kind`` a counter row names at the counter they hold and that open: their id, counter, and their
        JSON read with the columns they keep in clear. Any other is left out, and counted in the log."""
        found: list[tuple[str, int, Any]] = []
        others = 0
        for row in conn.execute(self.statements.select[kind], self.key).fetchall():
            row_id, counter, data, *clear = row
            live = counters.get(row_id)
            if live is None or live[1] or live[0] != counter:
                others += 1
                continue
            try:
                found.append(
                    (
                        row_id,
                        int(counter),
                        (json.loads(self._sealer.open(bytes(data), self._row_aad(kind, row_id, counter))), clear),
                    )
                )
            except Exception:  # sealed with another root key, or its bytes another row's
                others += 1
        if others:
            log.warning("%d new parts' rows of %s kept cannot be read: they count for nothing", others, self.identity)
        return found

    def _approvals(self, opened: Sequence[tuple[str, int, Any]]) -> dict[str, ApprovedPart]:
        """The approvals among ``opened`` that are records this version reads, of this space's scope, under their own
        id, their clear state and end their sealed ones; any other grants nothing."""
        rows: dict[str, ApprovedPart] = {}
        unread = 0
        for row_id, _counter, (data, clear) in opened:
            try:
                row = from_record(data)
            except ValueError:
                unread += 1
                continue
            state, ends = clear[:2]
            if (
                row.id != row_id
                or not self.fits(row.scope)
                or not self.owned(row.scope, clear[2:])
                or (row.state != state or row.ends != ends)
            ):
                unread += 1
                continue
            rows[row_id] = row
        if unread:
            log.warning("%d approved new parts of %s are not ones this version reads: they grant nothing", unread,
                        self.identity)  # fmt: skip
        return rows

    def _load(self, guard: Any = None) -> tuple[list[ApprovedPart], int]:
        del guard  # a read takes no token's row
        with self._reading() as conn:
            counter, now = _one(conn, self.statements.counted, self.lock_key)
            approvals = self._approvals(self._opened(conn, self._counters(conn), "approval"))
        self._seen(now)
        return sorted(approvals.values(), key=lambda row: row.id), int(counter)

    def kept_approvals(self) -> tuple[list[ApprovedPart], datetime]:
        """The approvals kept that are records this version reads, and the database's time they were read at, at one
        moment (in the caller's thread: the administration's list)."""
        with self._reading() as conn:
            (now,) = _one(conn, "SELECT clock_timestamp()", ())
            approvals = self._approvals(self._opened(conn, self._counters(conn), "approval"))
        self._seen(now)
        return sorted(approvals.values(), key=lambda row: row.id), now

    def kept_cards(self) -> CardsKept:
        """The cards, tallies and refused parts kept that are records this version reads, each under the id and the
        scope its row names, read at one moment (in the caller's thread: the administration's list)."""
        return self._load_cards()

    def _load_cards(self, guard: Any = None) -> CardsKept:
        del guard
        with self._reading() as conn:
            (now,) = _one(conn, "SELECT clock_timestamp()", ())
            counters = self._counters(conn)
            found = {kind: self._opened(conn, counters, kind) for kind in ("card", "tally", "refused")}
        self._seen(now)
        unread = 0

        def read(kind: Kind, parse: Callable[..., Any]) -> tuple[Any, ...]:
            nonlocal unread
            rows = []
            for row_id, counter, (data, clear) in found[kind]:
                try:
                    row = parse(data, counter=counter)
                except ValueError:
                    unread += 1
                    continue
                if row.id != row_id or not self.fits(row.scope) or not self.owned(row.scope, clear[-1:]):
                    unread += 1
                    continue
                rows.append(row)
            return tuple(sorted(rows, key=lambda row: row.id))

        kept = CardsKept(
            read("card", card_from_record), read("tally", tally_from_record), read("refused", refused_from_record)
        )
        if unread:
            log.warning("%d cards, tallies or refused parts of %s are not ones this version reads", unread,
                        self.identity)  # fmt: skip
        return kept

    # --- writing ----------------------------------------------------------------------------------------------------

    def _sealed(self, row: _Row) -> bytes:
        assert row.text is not None
        return self._sealer.seal(row.text.encode(), self._row_aad(row.kind, row.id, row.counter))

    def _put(self, conn: Any, row: _Row, counters: dict[str, tuple[int, bool]], now: datetime) -> None:
        """``row`` kept at its counter, or gone: a card's counter row ended at ``now`` (kept 30 days), any other's with
        it. Raises ``_RowStale`` for a row not at the write it was read at, or ended."""
        live = counters.get(row.id)
        kept = 0 if live is None else live[0]
        if (live is not None and live[1]) or row.counter != kept + 1:
            raise _RowStale()
        if row.text is None:
            conn.execute(self.statements.delete[row.kind], (*self.key, row.id))
            if row.kind != "card":
                conn.execute(self.statements.counter_gone, (*self.key, row.id))
                counters.pop(row.id, None)
                return
            ended: datetime | None = now
        else:
            conn.execute(self.statements.put[row.kind], (*self.key, row.id, row.counter, self._sealed(row), *row.clear))
            ended = None
        sealed = self._sealer.seal_json({"counter": row.counter, "ended": ended is not None}, self._counter_aad(row.id))
        conn.execute(self.statements.counter_put, self.counter_params(row, ended, sealed))
        counters[row.id] = (row.counter, ended is not None)

    def _sweep(self, conn: Any, counters: Mapping[str, tuple[int, bool]], now: datetime) -> None:
        """What could never be read again goes: a row no counter row names at its counter (written back, or left by a
        write that ended it), a counter row that does not read; then the ends 30 days old."""
        for kind in ("card", "tally", "refused", "approval"):
            for row in conn.execute(self.statements.select[kind], self.key).fetchall():
                row_id, counter = row[0], row[1]
                live = counters.get(row_id)
                if live is None or live[1] or live[0] != counter:
                    conn.execute(self.statements.delete[kind], (*self.key, row_id))
        for (row_id,) in conn.execute(self.statements.counter_ids, self.key).fetchall():
            if row_id not in counters:
                conn.execute(self.statements.counter_gone, (*self.key, row_id))
        conn.execute(self.statements.counters_ended, (*self.key, now - ENDED_KEPT))

    def _written(self, work: Callable[[Any, datetime, dict[str, tuple[int, bool]]], _Done], guard: Any) -> int:
        """One write, in one transaction (the module's words): ``guard`` first, the identity's counter locked, ``work``
        given the connection, the database's time and the counter rows that read; what it changed swept and counted,
        then its entries, last. The counter after it."""
        with self._db.transaction() as conn:
            if guard is not None:
                guard(conn)
            counter, now = _one(conn, self.statements.lock, self.lock_key)
            counters = self._counters(conn)
            done = work(conn, now, counters)
            if done.changed:
                self._sweep(conn, counters, now)
                (counter,) = _one(conn, self.statements.bump, self.lock_key)
            if done.entries:
                if guard is not None:  # its token's day judged again, before the entries written last
                    guard(conn)
                for actor, action, details, scope in done.entries:
                    self.record(conn, actor, action, details, scope)
        self._seen(now)
        return int(counter)

    def _approval_row(self, row: ApprovedPart, counter: int) -> _Row:
        text = json.dumps(to_record(row), ensure_ascii=False)
        return _Row("approval", row.id, counter, text, self.clear_of(row.scope, row.state, row.ends), row.scope)

    def _add(
        self,
        conn: Any,
        made: Sequence[ApprovedPart],
        counters: dict[str, tuple[int, bool]],
        now: datetime,
        done: _Done,
    ) -> None:
        """New approvals kept, counted against their bound as this transaction reads the approvals kept (two decisions
        made from one listing at once wait for each other here, the second counting the first's): an id kept already,
        or one of another scope, raises ``ValueError``, and approvals past their bound ``ApprovalsFull``."""
        if not made:
            return
        if len({row.id for row in made}) != len(made) or any(row.id in counters for row in made):
            raise ValueError("an approval of that id is kept already")
        if not all(self.fits(row.scope) for row in made):
            raise ValueError("an approval of another scope")
        kept = list(self._approvals(self._opened(conn, counters, "approval")).values())
        granted = min(row.granted for row in made)
        for scope in dict.fromkeys(row.scope for row in made):
            room(sum(1 for row in made if row.scope == scope), scope=scope, existing=kept, now=granted)
        for row in made:
            self._put(conn, self._approval_row(row, 1), counters, now)
            done.entries.append((row.approver, APPROVED, logged(row, "approve"), row.scope))
        done.changed = True

    def _write_approvals(self, made: tuple[ApprovedPart, ...], card: str | None, guard: Any) -> int:
        def work(conn: Any, now: datetime, counters: dict[str, tuple[int, bool]]) -> _Done:
            done = _Done()
            live = counters.get(card) if card is not None else None
            if (
                card is not None and live is not None and not live[1]
            ):  # the card they decide, at the write after its own
                self._put(conn, _Row("card", card, live[0] + 1, None), counters, now)
                done.changed = True
            self._add(conn, made, counters, now, done)
            return done

        return self._written(work, guard)

    def _card_rows(self, change: CardsChange) -> list[_Row]:
        refused_days = timedelta(days=DEFAULT_LIMITS.refused_days)

        def card(row: Card) -> _Row:
            text = json.dumps(card_record(row), ensure_ascii=False)
            return _Row("card", row.id, row.counter, text, self.clear_of(row.scope, row.opened), row.scope)

        def tally(row: Tally) -> _Row:
            text = json.dumps(tally_record(row), ensure_ascii=False)
            return _Row("tally", row.id, row.counter, text, self.clear_of(row.scope), row.scope)

        def refused(row: RefusedPart) -> _Row:
            text = json.dumps(refused_record(row), ensure_ascii=False)
            ends = row.refused + refused_days
            return _Row("refused", row.id, row.counter, text, self.clear_of(row.scope, ends), row.scope)

        def gone(kind: Kind, row: Card | Tally | RefusedPart) -> _Row:
            return _Row(kind, row.id, row.counter, None, scope=row.scope)

        rows = [
            *(card(row) for row in change.cards),
            *(gone("card", row) for row in change.ended),
            *(tally(row) for row in change.tallies),
            *(gone("tally", row) for row in change.tallies_gone),
            *(refused(row) for row in change.refused),
            *(gone("refused", row) for row in change.refused_gone),
        ]
        every = [*change.cards, *change.ended, *change.tallies, *change.tallies_gone, *change.refused,
                 *change.refused_gone]  # fmt: skip
        if len({row.id for row in rows}) != len(rows) or not all(self.fits(row.scope) for row in every):
            raise ValueError("each row once, of this space's scope")
        return rows

    def _write_cards(self, change: CardsChange, guard: Any) -> int:
        rows = self._card_rows(change)

        def work(conn: Any, now: datetime, counters: dict[str, tuple[int, bool]]) -> _Done:
            done = _Done(changed=bool(rows))
            for row in rows:
                self._put(conn, row, counters, now)
            self._add(conn, change.approvals, counters, now, done)
            return done

        try:
            return self._written(work, guard)
        except _RowStale:
            raise CardStale() from None

    def _change(
        self,
        approval: str,
        change: Callable[[ApprovedPart, datetime], ApprovedPart],
        entry: Callable[[ApprovedPart, ApprovedPart], tuple[str, str, dict[str, Any]] | None],
        guard: Any,
    ) -> int | None:
        """One approval changed by ``change`` (given it and the database's time) and its entry made by ``entry``: the
        counter after it (as it was where nothing changed), None where no approval of that id is kept."""
        found = False

        def work(conn: Any, now: datetime, counters: dict[str, tuple[int, bool]]) -> _Done:
            nonlocal found
            done = _Done()
            row = self._approvals(self._opened(conn, counters, "approval")).get(approval)
            if row is None:
                return done
            found = True
            changed = change(row, now)
            if changed == row:
                return done
            self._put(conn, self._approval_row(changed, counters[approval][0] + 1), counters, now)
            done.changed = True
            if (said := entry(row, changed)) is not None:
                done.entries.append((*said, row.scope))
            return done

        try:
            counter = self._written(work, guard)
        except _RowStale:  # read in this very transaction, under the identity's counter: never another's write
            raise ValueError("an approval not at the write it was read at") from None
        return counter if found else None

    def _set_state(self, approval: str, state: PartState, actor: str, guard: Any) -> int | None:
        def moved(row: ApprovedPart, now: datetime) -> ApprovedPart:
            if row.state == "revoked" and state != "revoked":
                raise ValueError("a revoked approval stays revoked")
            if state == "revoked" and row.state != "revoked":  # it ends now, by the database's clock
                return replace(row, state=state, ends=end_at(row, now))
            return replace(row, state=state)

        def entry(before: ApprovedPart, after: ApprovedPart) -> tuple[str, str, dict[str, Any]] | None:
            if after.state == "revoked" and before.state != "revoked":
                return (actor, REVOKED, logged(after, "revoke"))  # whoever revoked it, as the caller names them
            return None

        return self._change(approval, moved, entry, guard)

    def _declare(self, declared: tuple[Declared, ...], actor: str, guard: Any) -> int:
        """Each approval a release declares moved in one write, read in it under the store's counter: another
        instance's declaration of the same release, made at once, waits for this one's and finds nothing left to move.
        An entry for each, its actor ``actor`` and the release that declared it beside its kind and place."""

        def work(conn: Any, now: datetime, counters: dict[str, tuple[int, bool]]) -> _Done:
            done = _Done()
            for row in self._approvals(self._opened(conn, counters, "approval")).values():
                entry = declaring(row, declared)
                if entry is None:
                    continue
                moved = declared_at(row, now)
                self._put(conn, self._approval_row(moved, counters[row.id][0] + 1), counters, now)
                done.changed = True
                details = {**logged(moved, "declare"), "since": entry.since}
                done.entries.append((actor, DECLARED_PART, details, row.scope))
            return done

        try:
            return self._written(work, guard)
        except _RowStale:  # read in this very transaction, under the store's counter: never another's write
            raise ValueError("an approval not at the write it was read at") from None

    def _refuse_for(self, approval: str, person: str, guard: Any) -> int | None:
        return self._change(
            approval, lambda row, _now: replace(row, refused_by=row.refused_by | {person}), lambda *_: None, guard
        )

    def _renew(self, approval: str, ends: datetime, actor: str, guard: Any) -> int | None:
        def renewed(row: ApprovedPart, now: datetime) -> ApprovedPart:
            # Granted anew at the database's time, never one the caller gives (Ruling R25): its days run from it.
            if ends > now + _LASTS + _RENEW_SLACK:
                raise ValueError("an approval is renewed for 90 days at most from now")
            return replace(row, granted=now, ends=max(now, min(ends, now + _LASTS)))

        def entry(_before: ApprovedPart, after: ApprovedPart) -> tuple[str, str, dict[str, Any]]:
            return (actor, APPROVED, logged(after, "renew"))

        return self._change(approval, renewed, entry, guard)

    def _prune(self, before: datetime, guard: Any) -> int:
        def work(conn: Any, now: datetime, counters: dict[str, tuple[int, bool]]) -> _Done:
            done = _Done()
            for row in self._approvals(self._opened(conn, counters, "approval")).values():
                if row.ends < before:
                    gone = _Row("approval", row.id, counters[row.id][0] + 1, None, scope=row.scope)
                    self._put(conn, gone, counters, now)
                    done.changed = True
            return done

        return self._written(work, guard)


class PgParts(SealedParts):
    """One identity's new parts in PostgreSQL (the module's words): ``kind``, the kind of scope its rows are of (a
    person's ``identity``, an API key's ``key``); ``clock``, the space's ``DatabaseClock``, told the database's time at
    each read and write; ``audit``, what writes an entry of the administration log in a write's transaction (None: no
    entry, a test's)."""

    def __init__(
        self,
        db: Database,
        identity_id: str,
        root_key: bytes,
        *,
        kind: Literal["identity", "key"],
        clock: DatabaseClock | None = None,
        audit: Audit | None = None,
    ) -> None:
        self._db = db
        self.identity = identity_id
        self.scope = PartsScope(kind, identity_id)
        self._scope = scope_text(self.scope)
        self._sealer = Sealer(root_key, b"new-parts")
        self.clock = clock
        self._audit = audit
        self.key = (identity_id,)
        self.lock_key = (parts_owner(identity_id),)

    def __repr__(self) -> str:
        return f"PgParts(identity={self.identity!r}, kind={self.scope.kind!r})"

    def fits(self, scope: PartsScope) -> bool:
        return scope == self.scope

    def record(self, conn: Any, actor: str, action: str, details: Mapping[str, Any], scope: PartsScope) -> None:
        if self._audit is not None:
            self._audit(conn, actor, action, details)


# --- the administration's view ------------------------------------------------------------------------------------


def waiting_counts(db: Database, route: Callable[[str], str] = lambda key: "administration") -> dict[str, int]:
    """How many cards wait on the server (``waiting``), and of them how many an API key's that the administration
    decides (``administration``) and that the people who control the key decide (``controllers``), as ``route`` says
    of each key by its id (``Edition.parts_go_to``: the Community Edition's, the administration); counts of rows in
    clear, nothing opened. A key whose cards go elsewhere now (the security team) counts in neither."""
    with db.connection() as conn:
        rows = conn.execute(_WAITING).fetchall()
    counts = {"waiting": 0, "administration": 0, "controllers": 0}
    for identity, key, count in rows:
        counts["waiting"] += int(count)
        if key and (whom := route(str(identity))) in ("administration", "controllers"):
            counts[whom] += int(count)
    return counts


def card_holder(db: Database, card: str) -> list[str]:
    """The API keys whose space holds a card of that id (one, but where two ids met by chance)."""
    with db.connection() as conn:
        return [str(row[0]) for row in conn.execute(_HOLDER, (card,)).fetchall()]


def _administration_view(card: Card, tallies: Mapping[tuple[Any, ...], Tally]) -> dict[str, Any]:
    """A key's card as the administration sees it (design §6): its id, its key, its destination's name, its profile in
    Latet's words, when it was opened, and each part's index, kind, place (none for a new member: its place is its
    name), holder, leaf and counts; never a value, a shape, an example, a length or a member's name."""
    parts = []
    for index, part in enumerate(card.parts):
        tally = tallies.get((card.destination, card.profile, part.key()))
        people = len(tally.requesters) if tally is not None else 0
        parts.append(
            {
                "index": index,
                "kind": part.kind,
                "place": None if part.kind == "member" else part.place,
                "holder": part.holder,
                "leaf": part.leaf,
                "people": people,
                "requests": tally.requests if tally is not None else 0,
                "alone": people == 1,
            }
        )
    return {
        "id": card.id,
        "key": card.scope.owner,
        "destination": card.destination.name,
        "profile_label": profile_label(card.profile),
        "waiting_for": "administration",
        "opened": card.opened.isoformat(),
        "parts": parts,
    }


def approval_holder(db: Database, approval: str) -> list[str]:
    """The API keys that hold an approval of that id (one, but where two ids met by chance); a person's is none."""
    with db.connection() as conn:
        return [str(row[0]) for row in conn.execute(_APPROVER, (approval,)).fetchall()]


def _approved_view(row: ApprovedPart, now: datetime, *, company_counts: bool = False) -> dict[str, Any]:
    """A key's approval as the administration lists it (design §6): its id, its key, its kind, its place (none for a
    new member: its place is its name), holder and leaf, its destination's name and profile in Latet's words, who
    issued it, when, until when, its state now by the database's clock, how many requesters met it, and whether it lets
    any text through at its place (design §4a); never a value, a shape, a model's name or a member's name.
    ``company_counts``: whether Latet Enterprise's approvals apply now (its license's state), by which one its key's
    controllers or the security team issued counts. One this release declares (``declared_parts``) is said ``declared``
    though its key's space has not moved it yet."""
    from latet.api.rest import _ISSUED_BY, _approval_state  # here: the dashboard's words for the same states

    part = row.part
    # A key's own approvals count by who issued them (the administration's always; its cards go to the administration
    # or to Latet Enterprise's deciders, so one a person issued in its space grants nothing; the controllers' and the
    # security team's while the company's approvals apply).
    grants = issued_counts(row, row.scope.owner, own_counts=False, company_counts=company_counts)
    # One this release declares, of a key whose space has not read its approvals since (its first read moves it): said
    # as that read will make it, now known to Latet.
    declared = declaring(row, declared_parts.DECLARED) is not None
    state = "declared" if declared else _approval_state(row, row.scope.owner, now, grants)
    return {
        "id": row.id,
        "key": row.scope.owner,
        "kind": part.kind,
        "place": None if part.kind == "member" else part.place,
        "holder": part.holder,
        "leaf": part.leaf,
        "destination": row.destination.name,
        "profile_label": profile_label(row.profile),
        "issued_by": _ISSUED_BY[row.issuer],
        "granted": row.granted.isoformat(),
        "ends": row.ends.isoformat(),
        "state": state,
        "requesters": len(row.requesters),
        "any_text": row.any_text,
    }


def administration_approvals(server: Server, key: str | None = None) -> list[dict[str, Any]]:
    """In the administration's threads: the API keys' approved new parts (``key``: that key's alone), newest first, as
    ``_approved_view`` shows them, read from PostgreSQL with each key's root key."""
    from latet.server.master import root_key

    with server.db.connection() as conn:
        holders = [str(row[0]) for row in conn.execute(_APPROVING, (key, key)).fetchall()]
    shown: list[tuple[datetime, str, dict[str, Any]]] = []
    company_counts = server.edition.company_parts_apply()
    for identity in holders:
        store = PgParts(
            server.db, identity, root_key(server.db, server.master, identity, clock=server.clock), kind="key"
        )
        rows, now = store.kept_approvals()
        shown += [(row.granted, row.id, _approved_view(row, now, company_counts=company_counts)) for row in rows]
    return [view for _granted, _id, view in sorted(shown, key=lambda item: (item[0], item[1]), reverse=True)]


def administration_cards(server: Server, key: str | None = None) -> list[dict[str, Any]]:
    """In the administration's threads: the cards that wait for it, an API key's (``key``: that key's alone) whose
    cards go to the administration now (``Edition.parts_go_to``: with Latet Enterprise, a key with controllers sends
    them to its controllers, and under central approvals to the security team), oldest first, as
    ``_administration_view`` shows them, read from PostgreSQL with each key's root key (a card a key's space holds in
    memory and has not written yet is not there)."""
    from latet.server.master import root_key

    with server.db.connection() as conn:
        holders = [str(row[0]) for row in conn.execute(_HOLDING, (key, key)).fetchall()]
    shown: list[tuple[datetime, str, dict[str, Any]]] = []
    for identity in holders:
        found = server.identities.get(identity)
        if found is None or server.edition.parts_go_to(found.ref()) != "administration":
            continue
        store = PgParts(
            server.db, identity, root_key(server.db, server.master, identity, clock=server.clock), kind="key"
        )
        kept = store.kept_cards()
        tallies = {(tally.destination, tally.profile, tally.part.key()): tally for tally in kept.tallies}
        for card in kept.cards:
            shown.append((card.opened, card.id, _administration_view(card, tallies)))
    return [view for _opened, _id, view in sorted(shown, key=lambda item: (item[0], item[1]))]
