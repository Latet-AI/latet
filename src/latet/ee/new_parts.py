"""One approval for every person (Latet Enterprise, 0.16.0: ``notes/unknown-values-design.md`` §4): the company's cards
of what requests carry that Latet does not know yet, their tallies, the refused parts' records and the company's
approved new parts, in PostgreSQL (``CompanyParts``, a ``state.protocols.PartsBackend``), read by one ``NewParts`` for
every space of an instance (``make_company_parts``, ``Edition.company_parts``).

Under central approvals (`latet server approvals set --changes security`, or a floor of `exceptions: company`), a
request to a built-in or shared destination opens or joins the company's card, which the security team decides
(``Role.SECURITY``'s ``approvals.decide``, ``ee.new_parts_api``); its approval applies to every person and API key of
the server for that destination (its name and its origin together) and request profile, never to a destination of a
person's own, whose card the security team decides for that person alone (a row of their own scope, kept here too). A
decider among a part's requesters (they met it, or a key they control did) approves it only when two others, none of
their keys, met it too (``may_approve``). A person refuses a company approval for themselves; the security team alone
revokes it for everyone.

Each row is sealed whole with the master key (``server.master.sealer(b"new-parts")``: it holds the client's text),
bound to its id and the counter it was written at, its highest counter kept sealed in ``ee_new_part_counters`` (a row
written back below it is never read), and, in clear, whose own it is (an identity's id, which goes with it, or none:
the company's). Every write takes ``ee_new_parts_state``'s one row ``FOR UPDATE`` first and moves its version once it
changed something, as ``ee_terms_state`` is moved: the spaces' freshness read takes it with the database's clock
(``Spaces.exceptions_fresh``), so that a decision or a revoke on one instance decides the next request and frame on
every other, and a change that narrows moves the content epoch of every space built on the instance that reads it. Its
times are the database's. Every approval and revoke writes ``approval.new_part`` or ``approval.new_part.revoked`` in its
transaction, and every approval a release declares ``approval.new_part.declared`` (``gateway.declared_parts``: moved
once, however many instances start that release at once), by kinds and places alone (never a value, nor a member's
name)."""

from __future__ import annotations

import asyncio
import functools
import logging
from collections.abc import Collection, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final

from latet.gateway.approved_parts import PartsScope
from latet.gateway.cards import Card, RefusedPart, Tally
from latet.gateway.new_parts import NewPart
from latet.server.identities import IDENTITY_ID
from latet.server.space_parts import DatabaseClock, SealedParts, Statements, _one, _Row, unguarded

if TYPE_CHECKING:
    from latet.ee.edition import EnterpriseEdition
    from latet.gateway.parts_service import NewParts
    from latet.server.app import Server
    from latet.server.db import Database

log = logging.getLogger(__name__)

# A card none of the security team may approve (each met it, or a key of theirs did), as the deciders' list says it:
# a code, which the dashboard words (Task 15).
NOBODY_MAY: Final = "nobody-may"
# What the spaces' freshness read takes with the database's clock (``Spaces.exceptions_fresh``).
VERSION: Final = "COALESCE((SELECT version FROM ee_new_parts_state WHERE id = 1), 0)"
_THREADS = ThreadPoolExecutor(2, thread_name_prefix="latet-company-parts")  # the identities read for a re-check

STATEMENTS: Final = Statements(
    select={
        "card": "SELECT card, counter, data, owner FROM ee_new_part_cards",
        "tally": "SELECT tally, counter, data, owner FROM ee_new_part_tally",
        "refused": "SELECT refused, counter, data, owner FROM ee_refused_parts",
        "approval": "SELECT approval, counter, data, state, ends, owner FROM ee_approved_parts",
    },
    delete={
        "card": "DELETE FROM ee_new_part_cards WHERE card = %s",
        "tally": "DELETE FROM ee_new_part_tally WHERE tally = %s",
        "refused": "DELETE FROM ee_refused_parts WHERE refused = %s",
        "approval": "DELETE FROM ee_approved_parts WHERE approval = %s",
    },
    put={
        "card": (
            "INSERT INTO ee_new_part_cards (card, counter, state, data, owner, opened)"
            " VALUES (%s, %s, 'waiting', %s, %s, %s)"
            " ON CONFLICT (card) DO UPDATE SET counter = EXCLUDED.counter, state = EXCLUDED.state,"
            " data = EXCLUDED.data, owner = EXCLUDED.owner, opened = EXCLUDED.opened"
        ),
        "tally": (
            "INSERT INTO ee_new_part_tally (tally, counter, data, owner) VALUES (%s, %s, %s, %s)"
            " ON CONFLICT (tally) DO UPDATE SET counter = EXCLUDED.counter, data = EXCLUDED.data,"
            " owner = EXCLUDED.owner"
        ),
        "refused": (
            "INSERT INTO ee_refused_parts (refused, counter, data, owner, ends) VALUES (%s, %s, %s, %s, %s)"
            " ON CONFLICT (refused) DO UPDATE SET counter = EXCLUDED.counter, data = EXCLUDED.data,"
            " owner = EXCLUDED.owner, ends = EXCLUDED.ends"
        ),
        "approval": (
            "INSERT INTO ee_approved_parts (approval, counter, data, owner, state, ends)"
            " VALUES (%s, %s, %s, %s, %s, %s)"
            " ON CONFLICT (approval) DO UPDATE SET counter = EXCLUDED.counter, data = EXCLUDED.data,"
            " owner = EXCLUDED.owner, state = EXCLUDED.state, ends = EXCLUDED.ends"
        ),
    },
    counters="SELECT id, counter, ended IS NOT NULL, data FROM ee_new_part_counters",
    counter_put=(
        "INSERT INTO ee_new_part_counters (id, owner, counter, ended, data) VALUES (%s, %s, %s, %s, %s)"
        " ON CONFLICT (id) DO UPDATE SET owner = EXCLUDED.owner, counter = EXCLUDED.counter, ended = EXCLUDED.ended,"
        " data = EXCLUDED.data"
    ),
    counter_gone="DELETE FROM ee_new_part_counters WHERE id = %s",
    counters_ended="DELETE FROM ee_new_part_counters WHERE ended IS NOT NULL AND ended <= %s",
    counter_ids="SELECT id FROM ee_new_part_counters",
    # The one row every write takes first, locked until it commits, with the database's time; moved once it changed.
    lock="SELECT version, clock_timestamp() FROM ee_new_parts_state WHERE id = 1 FOR UPDATE",
    bump="UPDATE ee_new_parts_state SET version = version + 1 WHERE id = 1 RETURNING version",
    counted="SELECT version, clock_timestamp() FROM ee_new_parts_state WHERE id = 1",
)


def may_approve(
    decider: str,
    tally: Tally | None,
    controlled: Collection[str],
    people: Mapping[str, frozenset[str]] | None = None,
) -> bool:
    """The requesters' rule (design §4, review I-2): whether ``decider`` may approve a part whose ``tally`` says who
    met it, ``controlled`` the API keys the decider controls. It counts independent people: ``people`` says who each
    requester stands for (a person themselves; an API key the people who control it, itself where nobody does; a
    requester it does not name, itself), so that a key and its own controller, or two keys of one person, are one
    requester. A decider who is not among its requesters may (neither they nor a key of theirs met it); one who is,
    only when at least two other people, none standing for a key the decider controls, met it too: a new agent version
    meets many people at once, a part made up by one person meets only them. A part no tally is kept of says nobody met
    it: nobody may."""
    if tally is None:
        return False
    named = people or {}

    def theirs(requester: str) -> bool:
        return requester == decider or requester in controlled or decider in named.get(requester, frozenset())

    requesters = tally.requesters
    if not any(theirs(one) for one in requesters):
        return True
    others: set[str] = set()
    for one in requesters:
        if not theirs(one):
            others |= named.get(one, frozenset({one}))
    others.discard(decider)
    return len(others) >= 2


def _owner(scope: PartsScope | None) -> str | None:
    """Whose own a row is, as its column says: an identity's id, or none (the company's, or not known)."""
    return None if scope is None or scope.kind == "company" else scope.owner


class CompanyParts(SealedParts):
    """The company's new parts in PostgreSQL (the module's words): ``sealer``, the master key's for ``new-parts``;
    ``clock``, the company's ``DatabaseClock``; ``audit``, what writes an entry of the administration log in a write's
    transaction, given its target (the identity whose own an approval is; none for the company's)."""

    statements = STATEMENTS
    version = VERSION  # what the spaces' freshness read takes of it (``Spaces.exceptions_fresh``)

    def __init__(self, db: Database, sealer: Any, *, clock: DatabaseClock | None = None, audit: Any = None) -> None:
        self._db = db
        self._sealer = sealer
        self._scope = "company"  # what each row is bound to beside its id and counter: the scope inside is sealed
        self.identity = "the company"  # what the log says of rows that do not read
        self.clock = clock
        self._audit = audit
        self.key = ()
        self.lock_key = ()

    def __repr__(self) -> str:
        return "CompanyParts()"

    def fits(self, scope: PartsScope) -> bool:
        """The company's own rows, and a person's or a key's that its security team decides (a destination of their
        own, Task 14)."""
        return scope.kind == "company" or bool(IDENTITY_ID.fullmatch(scope.owner))

    def owned(self, scope: PartsScope, clear: Sequence[Any]) -> bool:
        return len(clear) == 1 and clear[0] == _owner(scope)

    def clear_of(self, scope: PartsScope | None, *columns: Any) -> tuple[Any, ...]:
        return (_owner(scope), *columns)

    def counter_params(self, row: _Row, ended: datetime | None, sealed: bytes) -> tuple[Any, ...]:
        return (row.id, _owner(row.scope), row.counter, ended, sealed)

    def record(self, conn: Any, actor: str, action: str, details: Mapping[str, Any], scope: PartsScope) -> None:
        if self._audit is not None:
            self._audit(conn, actor, action, details, _owner(scope))

    def drop_pending(self, conn: Any | None = None) -> int:
        """Every card that waits for the security team dropped, with its tallies (central approvals turned off, the
        license still valid: design §4, builder check 9), in one write that moves the version: each person's next
        blocked request opens their own. The company's approvals and refused parts' records stay. Given ``conn``, in
        the caller's transaction (the change of who decides). How many cards were dropped."""
        if conn is not None:
            return self._dropped(conn)
        with self._db.transaction() as own:
            return self._dropped(own)

    def _dropped(self, conn: Any) -> int:
        _version, now = _one(conn, self.statements.lock, self.lock_key)
        counters = self._counters(conn)
        dropped = 0
        for kind in ("card", "tally"):
            for row_id, counter, (_data, clear) in self._opened(conn, counters, kind):
                owner = clear[-1] if clear else None
                scope = PartsScope("company", "") if owner is None else PartsScope("identity", str(owner))
                self._put(conn, _Row(kind, row_id, counter + 1, None, scope=scope), counters, now)
                dropped += kind == "card"
        if dropped:
            self._sweep(conn, counters, now)
            _one(conn, self.statements.bump, self.lock_key)
        self._seen(now)
        return dropped


def company_recheck(server: Server) -> Any:
    """The company's ``recheck``: a card's parts read again with every detector by the rules and vault of whoever
    opened it (a refused part's record, of the first of its requesters whose space this instance can build), in that
    space's engine (``parts_service.detectors_recheck``); none passes where no such space can be built (a requester
    removed or disabled): a part nobody's detectors read is never approved."""
    from latet.gateway.parts_service import detectors_recheck

    async def recheck(record: Card | RefusedPart, parts: tuple[NewPart, ...]) -> Collection[NewPart]:
        whose = (record.requester,) if isinstance(record, Card) else record.requesters
        loop = asyncio.get_running_loop()
        # Read in the opener's space, as it writes (a space it builds, and what that starts): never under the check a
        # decision put around its own writes (``space_parts.guarded``).
        with unguarded():
            for identity_id in whose:
                if not identity_id:
                    continue
                identity = await loop.run_in_executor(_THREADS, server.identities.current, identity_id)
                if identity is None or identity.disabled:
                    continue
                try:
                    runtime = await server.spaces.runtime(identity)
                except Exception as exc:  # by its type: the next requester's space is tried
                    log.warning("a space could not be built to read a company card again (%s)", type(exc).__name__)
                    continue
                return await detectors_recheck(runtime.mediator)(record, parts)
        return ()

    return recheck


def _logged(server: Server, conn: Any, actor: str, action: str, details: Mapping[str, Any], target: str | None) -> None:
    """A company's approval made or revoked, in the administration log, in its write's transaction: its actor whoever
    decided (a person of the security team), its target the identity whose own it is (none for the company's)."""
    server.audit.record(actor, action, target, dict(details), conn=conn)


def make_company_parts(edition: EnterpriseEdition, server: Server) -> NewParts:
    """The company's cards and approvals of new parts on this instance, one for every space: over ``CompanyParts``, on
    the database's clock (as last read: the first read sets it, before anything is judged by it), every card waiting
    for the security team, each part re-checked by its opener's rules (``company_recheck``), a narrowing moving the
    content epoch of the spaces built here that it reaches (``Spaces.parts_narrowed``: every space for a company's, the
    owner's for one of theirs, whoever refused one for themselves). Whether its approvals apply is each space's to
    weigh (its ``Routed``, read in its worker thread): the requests are judged by the space's ``NewParts``, which looks
    them up here, so none of its own reads say they do. Nothing here reads a store."""
    from latet.gateway.parts_service import NewParts

    clock = DatabaseClock(datetime.now(UTC))
    store = CompanyParts(
        server.db, server.master.sealer(b"new-parts"), clock=clock, audit=functools.partial(_logged, server)
    )
    return NewParts(
        store,
        clock=clock,
        changed=lambda: server.spaces.parts_narrowed(),
        reached=lambda whom: server.spaces.parts_narrowed(whom),
        routing=lambda _requester: "security",
        company_counts=lambda: False,
        recheck=company_recheck(server),
    )
