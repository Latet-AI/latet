"""A launch's operation whose end nobody learned (Valkey's reply lost, its instance gone midway), and what any
instance's sweep does about it once its time is past."""

import asyncio
import base64
import threading
from contextlib import closing, suppress
from dataclasses import replace
from types import SimpleNamespace
from typing import cast

import pytest

from latet.gateway.launch_keys import LaunchRefused
from latet.server import launches as server_launches
from latet.server.db import Database
from latet.server.launch_binding import Binding, RemoteResult, binding_key
from latet.server.launch_mutations import LAUNCH_MUTATION, LaunchMutations
from latet.server.launch_open import ProtectedLaunchOpen
from latet.server.launch_records import LaunchUnavailable, Operation, Reason, State, check_launch_registry
from latet.server.launch_sweep import LaunchSweep
from latet.server.launches import LaunchAuthority, LaunchCapacity
from latet.server.spaces import Spaces

from . import test_launch_authority_core as core
from .conftest import identity_in
from .support import DATABASE

owned_launch_namespaces = core.owned_launch_namespaces
launch_bootstrap_db = core.launch_bootstrap_db
protected_core = core.protected_core

pytestmark = pytest.mark.server
_ISSUER, _FOREIGN = core._ISSUER, core._FOREIGN
_SECOND = 1_000_000
_MARGIN = 5 * 60 * _SECOND  # the owner's decision of 2027-01-01
_BINDING = Binding("/workspace/project", "/workspace", "a" * 12, "client", "posix")
_KINDS = [Operation.OPEN, Operation.HOLD, Operation.REFRESH, Operation.RECOVER, Operation.DELETE]


def _key(n):
    return b"latet_lk_" + base64.urlsafe_b64encode(bytes([n]) * 32).rstrip(b"=")


def _id(n):
    return bytes([n]) * 16


def _open(authority, codec, issuer, n):
    key = _key(n)
    return authority.reserve_open(issuer, authority.locator(key), _id(n), _BINDING, codec.verifier(key), codec)


def _admitted(authority, codec, issuer, n, kind):
    """A launch of ``issuer`` with an operation of ``kind`` admitted and not sent yet."""
    opened = _open(authority, codec, issuer, n)
    if kind == Operation.OPEN:
        return opened
    core._sent(authority, opened)
    if kind == Operation.DELETE:
        assert authority.terminal(issuer, opened.ticket.locator, 0)
        cleanup = authority.reserve_cleanup(issuer, opened.ticket.locator)
        assert cleanup is not None
        return cleanup
    held = core._sent(authority, authority.reserve_hold(issuer, _id(n), 0, codec))
    if kind == Operation.HOLD:
        return authority.reserve_hold(issuer, _id(n), 1, codec)
    if kind == Operation.REFRESH:
        return authority.reserve_refresh(held, codec)
    recovered, _binding = authority.recover_current(
        issuer, opened.ticket.locator, _id(n), opened.ticket.epoch, 0, _BINDING, codec.verifier(_key(n)), codec
    )
    return recovered


def _in_doubt(monkeypatch, bus, authority, codec, issuer, n, kind):
    """The same, sent, its reply from Valkey lost."""
    publication = _admitted(authority, codec, issuer, n, kind)
    key = binding_key(bus, publication.ticket.epoch, publication.ticket.locator)
    with monkeypatch.context() as fault:
        command = b"DEL" if kind == Operation.DELETE else b"SET"
        counts = core._mutating_wire(fault, bus, key, command, lose=True)
        completion = authority.submit(publication)
    assert counts == {"sent": 1, "lost": 1}
    assert completion.wire.remote == RemoteResult.UNKNOWN and not completion.settled
    return publication


def _row(authority, n):
    row, _now = authority._snapshot(authority.locator(_key(n)))
    return row


def _past(authority, n, microseconds):
    """The launch's deadline moved to ``microseconds`` ago by PostgreSQL's clock, signed as the server signs it."""
    locator = authority.locator(_key(n))
    issuer = _row(authority, n).issuer

    def move(conn, _registry, _retry):
        _counter, row = authority._locked(conn, locator, issuer)
        authority._save(conn, replace(row, deadline_us=server_launches._now(conn) - microseconds))

    authority._transaction(move)


def _counts(db, master):
    """The registry's entries and bindings, once the start's own census found both counters equal to the rows."""
    check_launch_registry(db, master)
    registry, _keys = core._registry(db, master)
    return registry.entries, registry.bindings


def _spaces(ledger):
    return cast(
        Spaces,
        SimpleNamespace(
            _launch_mutations=ledger, launch_fits=lambda: True, launch_background_fits=lambda _issuer: True
        ),
    )


async def _beats(authority, sweep=None, *, count=1):
    """``count`` beats of an instance's sweep, each one's work done before the next."""
    sweep, ledger = sweep or LaunchSweep(), LaunchMutations()
    async with asyncio.timeout(30):
        for _ in range(count):
            sweep.tick(authority, _spaces(ledger))
            if (ticket := sweep._active) is not None:
                await ticket.wait()
        await ledger.drain()


@pytest.fixture
def another(protected_core):
    """Another instance of the server: its own connections, and its own owner of operations."""
    db, bus, _authority, _codec, master = protected_core
    with (
        closing(Database(DATABASE, schema=db.schema, min_size=0, max_size=1)) as other_db,
        core._bus(bus.prefix) as other_bus,
    ):
        yield LaunchAuthority(other_db, other_bus, master)


@pytest.mark.parametrize("kind", _KINDS, ids=lambda kind: kind.name.lower())
async def test_an_operation_in_doubt_is_settled_as_expired_five_minutes_past_its_deadline_by_any_instance(
    protected_core, another, monkeypatch, kind
):
    """Before that moment nothing changes; from then on the launch is ended, and its binding and its place in both
    counters are free, so that its identity can launch again."""
    db, bus, authority, codec, master = protected_core
    monkeypatch.setattr(server_launches, "IDENTITY_LIVE", 1)
    _in_doubt(monkeypatch, bus, authority, codec, _ISSUER, 1, kind)
    _past(authority, 1, _MARGIN - 20 * _SECOND)
    before = _row(authority, 1)
    await _beats(another, count=2)
    assert _row(authority, 1) == before and _counts(db, master) == (1, 1)
    with pytest.raises(LaunchCapacity):
        _open(authority, codec, _ISSUER, 2)

    _past(authority, 1, _MARGIN)
    await _beats(another)
    after = _row(authority, 1)
    assert after.state == State.TERMINAL and after.op_kind == Operation.NONE and not after.binding_reserved
    assert after.published_token is None and after.published_blob_digest is None
    # One that had ended keeps its reason: what is in doubt is its clean-up.
    assert after.terminal_reason == (Reason.ENDED if kind == Operation.DELETE else Reason.EXPIRED)
    assert _counts(db, master) == (1, 0)
    core._sent(authority, _open(authority, codec, _ISSUER, 2))
    assert _counts(db, master) == (2, 1)


@pytest.mark.parametrize("kind", [Operation.OPEN, Operation.HOLD, Operation.REFRESH, Operation.RECOVER],
                         ids=lambda kind: kind.name.lower())  # fmt: skip
async def test_a_set_that_reaches_valkey_after_the_settlement_revives_nothing(protected_core, another, kind):
    """The owner stopped between its reservation and its SET (a suspended machine), and sends it after another instance
    settled the launch: Valkey keeps the record, and no instance decides, holds, recovers or settles it as live."""
    db, bus, authority, codec, master = protected_core
    publication = _admitted(authority, codec, _ISSUER, 1, kind)
    ticket = publication.ticket
    key = binding_key(bus, ticket.epoch, ticket.locator)
    _past(authority, 1, _MARGIN)
    await _beats(another)
    settled = _row(authority, 1)
    assert settled.state == State.TERMINAL and not settled.binding_reserved
    bus.client.delete(key)

    late = authority.submit(publication)
    assert late.wire.remote == RemoteResult.SET and bus.client.strlen(key) > 0  # the record is there
    assert not late.settled and late.receipt is None and not late.published
    reconciled = authority.reconcile_completion(late)
    assert reconciled.settled and reconciled.receipt is None and not reconciled.published

    for instance in (authority, another):
        decided = instance.decide(_ISSUER, ticket.locator, codec.verifier(_key(1)), codec)
        assert decided.state == "ended" and decided.receipt is None
        for generation in (ticket.base, ticket.target):
            with pytest.raises(LaunchUnavailable):
                instance.reserve_hold(_ISSUER, _id(1), generation, codec)
        with pytest.raises(LaunchUnavailable):
            instance.recover_current(
                _ISSUER, ticket.locator, _id(1), ticket.epoch, 0, _BINDING, codec.verifier(_key(1)), codec
            )
    assert _row(authority, 1) == settled and _counts(db, master) == (1, 0)


async def test_an_open_that_comes_back_after_its_settlement_is_refused_as_unavailable(
    protected_core, another, monkeypatch
):
    """What the client reads: the one refusal of a launch that could not be opened, and never a key."""
    db, _bus, authority, codec, master = protected_core
    reserve = LaunchAuthority.reserve_open

    def held_up(self, *arguments):
        publication = reserve(self, *arguments)
        row, _now = self._snapshot(publication.ticket.locator)
        assert row is not None

        def move(conn, _registry, _retry):
            self._save(conn, replace(row, deadline_us=server_launches._now(conn) - _MARGIN))

        self._transaction(move)
        asyncio.run(_beats(another))  # the other instance sweeps while this one is stopped
        return publication

    monkeypatch.setattr(LaunchAuthority, "reserve_open", held_up)
    runtime = SimpleNamespace(config=SimpleNamespace(projects=[]))
    controls = ProtectedLaunchOpen(authority, codec, _ISSUER, lambda: runtime)  # type: ignore[arg-type]
    ledger = LaunchMutations()
    ticket = ledger.reserve(lambda: True)
    assert ticket is not None and ticket.attach(_ISSUER, lambda _added: None)

    async def read(_fields):
        return {"folder": "/workspace/project", "root": "/workspace", "flavor": "posix"}

    async with asyncio.timeout(30):
        with pytest.raises(LaunchRefused) as refused:
            await controls.open({LAUNCH_MUTATION: ticket}, read)
        assert refused.value.code == "launch-unavailable"
        ticket.end_ingress()
        await ledger.drain()
    assert _counts(db, master) == (1, 0)


async def test_two_instances_that_sweep_at_once_settle_each_launch_once(protected_core, monkeypatch):
    """Both read the same page before either settles it: each launch's binding leaves the counters once."""
    db, bus, authority, codec, master = protected_core
    identity_in(db, _FOREIGN)
    for n, issuer in ((1, _ISSUER), (2, _ISSUER), (3, _FOREIGN)):
        _in_doubt(monkeypatch, bus, authority, codec, issuer, n, Operation.OPEN)
        _past(authority, n, _MARGIN)
    core._sent(authority, _open(authority, codec, _ISSUER, 4))  # a live binding, which neither may free
    assert _counts(db, master) == (4, 4)
    bus.client.delete(*set(bus.client.scan_iter(match=bus.prefix + "*", count=100)))  # the fixture admits two
    both = threading.Barrier(2)

    class _AtOnce(LaunchAuthority):
        __slots__ = ()

        def overdue(self, cursor, limit):
            page = super().overdue(cursor, limit)
            both.wait(timeout=10)
            assert len(page) == 3
            return page

    with (
        closing(Database(DATABASE, schema=db.schema, min_size=0, max_size=1)) as first_db,
        closing(Database(DATABASE, schema=db.schema, min_size=0, max_size=1)) as second_db,
        core._bus(bus.prefix) as first_bus,
        core._bus(bus.prefix) as second_bus,
    ):
        await asyncio.gather(
            _beats(_AtOnce(first_db, first_bus, master)), _beats(_AtOnce(second_db, second_bus, master))
        )
    assert _counts(db, master) == (4, 1)
    with db.connection() as conn:
        rows = conn.execute("SELECT issuer, entries, bindings FROM launch_identity ORDER BY issuer").fetchall()
    assert rows == [(_ISSUER, 3, 1), (_FOREIGN, 1, 0)]
    assert _row(authority, 4).binding_reserved


@pytest.mark.parametrize("finished", [False, True], ids=["in-doubt", "finished"])
async def test_two_instances_that_settle_launches_of_two_identities_at_once_count_both(
    protected_core, monkeypatch, finished
):
    """Each identity has a count of its own, and both are in the server's: whoever comes second reads it after the first
    wrote it. Here each instance, once it has read the counts, waits for the other to have read them too, which it
    cannot while the first has not ended."""
    db, bus, authority, codec, master = protected_core
    identity_in(db, _FOREIGN)
    for n, issuer in ((1, _ISSUER), (2, _FOREIGN)):
        if finished:
            core._ended(authority, codec, issuer, n)
        else:
            _in_doubt(monkeypatch, bus, authority, codec, issuer, n, Operation.OPEN)
        _past(authority, n, server_launches.FINISHED_US)
    assert _counts(db, master) == ((2, 0) if finished else (2, 2))
    both = threading.Barrier(2)

    class _AtOnce(LaunchAuthority):
        __slots__ = ()

        def _locked(self, conn, locator, issuer):
            with suppress(threading.BrokenBarrierError):
                both.wait(timeout=1)
            return super()._locked(conn, locator, issuer)

    with (
        closing(Database(DATABASE, schema=db.schema, min_size=0, max_size=1)) as first_db,
        closing(Database(DATABASE, schema=db.schema, min_size=0, max_size=1)) as second_db,
        core._bus(bus.prefix) as other_bus,
    ):
        settled = await asyncio.gather(
            asyncio.to_thread(_AtOnce(first_db, other_bus, master).settle, _ISSUER, authority.locator(_key(1))),
            asyncio.to_thread(_AtOnce(second_db, other_bus, master).settle, _FOREIGN, authority.locator(_key(2))),
        )
    assert settled == [True, True]
    assert _counts(db, master) == ((0, 0) if finished else (2, 0))


def test_a_launch_that_is_not_past_its_time_is_not_settled(protected_core, another):
    """Asked of the row itself, in the settlement's own transaction, whatever the list read before it said."""
    _db, _bus, authority, codec, _master = protected_core
    locator = authority.locator(_key(1))
    core._sent(authority, _open(authority, codec, _ISSUER, 1))
    held = core._sent(authority, authority.reserve_hold(_ISSUER, _id(1), 0, codec))
    before = _row(authority, 1)
    assert not another.settle(_ISSUER, locator) and _row(authority, 1) == before
    refresh = authority.reserve_refresh(held, codec)
    before = _row(authority, 1)
    assert before.op_kind == Operation.REFRESH
    assert not another.settle(_ISSUER, locator) and _row(authority, 1) == before
    core._sent(authority, refresh)
    assert authority.decide(_ISSUER, locator, codec.verifier(_key(1)), codec).state == "live"


async def test_a_row_that_does_not_prove_itself_does_not_keep_the_others_in_doubt(protected_core, another, monkeypatch):
    """One changed by hand is refused, said by its type, and left as it is; the next beats settle the ones after it."""
    db, bus, authority, codec, _master = protected_core
    for n in (1, 2):
        _in_doubt(monkeypatch, bus, authority, codec, _ISSUER, n, Operation.OPEN)
        _past(authority, n, _MARGIN)
    first, second = sorted((1, 2), key=lambda n: authority.locator(_key(n)))
    with db.connection() as conn:
        edit = "UPDATE launch_entry SET revision = revision + 1 WHERE locator = %s RETURNING op_kind"
        assert conn.execute(edit, (authority.locator(_key(first)),)).fetchone() == (Operation.OPEN,)
    await _beats(another, count=3)
    assert not _row(authority, second).binding_reserved
    with db.connection() as conn:
        left = conn.execute("SELECT locator FROM launch_entry WHERE op_kind <> 0").fetchall()
    assert left == [(authority.locator(_key(first)),)]
