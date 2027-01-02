"""A launch that ended without its agent's exit confirmed (a closed terminal, a computer that slept past its deadline):
its entry is kept a day, then goes, and its key is refused before and after."""

import asyncio
import socket
import threading
from contextlib import closing
from dataclasses import replace

import httpx
import pytest

from latet.config import Config, ProjectEntry
from latet.launch_session import LaunchControlUnavailable, LaunchSession
from latet.launch_transport import LaunchWire
from latet.server import launches as server_launches
from latet.server.app import create_server_app
from latet.server.db import Database
from latet.server.launch_records import Operation, Reason, State
from latet.server.launches import LaunchAuthority, LaunchCapacity
from latet.server.master import root_key
from latet.server.space_settings import PgSettings
from latet.server.tokens import route_key

from ..waiting import until
from . import test_launch_authority_core as core
from . import test_launch_doubt as doubt
from .conftest import identity_in
from .support import DATABASE, close_test_server, open_test_server
from .test_two_instances import _on_uvicorn

owned_launch_namespaces = core.owned_launch_namespaces
launch_bootstrap_db = core.launch_bootstrap_db
protected_core = core.protected_core
another = doubt.another

pytestmark = pytest.mark.server
_ISSUER, _FOREIGN = core._ISSUER, core._FOREIGN
_SECOND = 1_000_000
_DAY = 24 * 3600 * _SECOND  # the owner's decision of 2027-01-01, as on a computer


async def test_a_finished_launch_leaves_its_entry_a_day_after_its_end(protected_core, another, monkeypatch):
    """For the server and for its identity, which can launch again at its cap of entries; its key is refused all along."""
    db, _bus, authority, codec, master = protected_core
    identity_in(db, _FOREIGN)
    monkeypatch.setattr(server_launches, "IDENTITY_ENTRIES", 1)
    key = doubt._key(1)

    def decided():
        return authority.decide(_ISSUER, authority.locator(key), codec.verifier(key), codec).state

    core._ended(authority, codec, _ISSUER, 1)
    core._ended(authority, codec, _FOREIGN, 2)
    doubt._past(authority, 1, _DAY - 20 * _SECOND)
    await doubt._beats(another, count=2)
    assert doubt._counts(db, master) == (2, 0) and decided() == "ended"
    with pytest.raises(LaunchCapacity):
        doubt._open(authority, codec, _ISSUER, 3)

    doubt._past(authority, 1, _DAY)
    await doubt._beats(another)
    assert doubt._row(authority, 1) is None and decided() == "ended"
    assert doubt._counts(db, master) == (1, 0) and doubt._row(authority, 2) is not None
    core._sent(authority, doubt._open(authority, codec, _ISSUER, 3))
    assert doubt._counts(db, master) == (2, 1)


@pytest.mark.parametrize("left", ["expired", "in-doubt"])
async def test_the_day_is_counted_from_the_end_and_not_from_an_older_deadline(protected_core, another, left):
    """A server stopped for three days finds a launch whose deadline passed then, and ends it now: its key is refused
    for a day from now, whether the launch had only expired or its last operation was in doubt."""
    db, _bus, authority, codec, master = protected_core
    opened = doubt._open(authority, codec, _ISSUER, 1)
    if left == "expired":
        core._sent(authority, opened)
    doubt._past(authority, 1, 3 * _DAY)
    await doubt._beats(another, count=6)
    row = doubt._row(authority, 1)
    assert row is not None and row.state == State.TERMINAL and row.terminal_reason == Reason.EXPIRED
    assert row.op_kind == Operation.NONE and not row.binding_reserved
    assert doubt._counts(db, master) == (1, 0)
    doubt._past(authority, 1, _DAY)
    await doubt._beats(another)
    assert doubt._row(authority, 1) is None and doubt._counts(db, master) == (0, 0)


@pytest.mark.parametrize("kind", [Operation.REFRESH, Operation.DELETE], ids=lambda kind: kind.name.lower())
async def test_a_launch_settled_with_its_exit_confirmed_leaves_no_entry(protected_core, another, monkeypatch, kind):
    """Its agent ended while its last operation was in doubt: the exit is in the row, and the settlement is the last
    thing the entry waited for."""
    db, bus, authority, codec, master = protected_core
    doubt._in_doubt(monkeypatch, bus, authority, codec, _ISSUER, 1, kind)
    target = authority.terminal_control(_ISSUER, doubt._id(1), exit_confirmed=True)
    assert target is not None and target.has_operation
    doubt._past(authority, 1, doubt._MARGIN - 20 * _SECOND)
    await doubt._beats(another, count=2)
    assert doubt._counts(db, master) == (1, 1)
    doubt._past(authority, 1, doubt._MARGIN)
    await doubt._beats(another)
    assert doubt._row(authority, 1) is None and doubt._counts(db, master) == (0, 0)


async def test_a_finished_launch_with_its_exit_confirmed_does_not_wait_its_day(protected_core, another):
    """The instance that was to retire it stopped after the binding's end, and another finds it."""
    db, _bus, authority, codec, master = protected_core
    core._ended(authority, codec, _ISSUER, 1)
    core._ended(authority, codec, _ISSUER, 2)
    assert authority.terminal_control(_ISSUER, doubt._id(1), exit_confirmed=True) is not None
    await doubt._beats(another)
    assert doubt._row(authority, 1) is None and doubt._row(authority, 2) is not None
    assert doubt._counts(db, master) == (1, 0)


async def test_two_instances_that_sweep_at_once_retire_each_launch_once(protected_core):
    """Both read the same page before either retires it: each launch leaves the counters once, and an identity left
    with none leaves with its last."""
    db, bus, authority, codec, master = protected_core
    identity_in(db, _FOREIGN)
    for n, issuer in ((1, _ISSUER), (2, _ISSUER), (3, _FOREIGN)):
        core._ended(authority, codec, issuer, n)
        doubt._past(authority, n, _DAY)
    core._sent(authority, doubt._open(authority, codec, _ISSUER, 4))
    assert doubt._counts(db, master) == (4, 1)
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
            doubt._beats(_AtOnce(first_db, first_bus, master)), doubt._beats(_AtOnce(second_db, second_bus, master))
        )
    assert doubt._counts(db, master) == (1, 1)
    with db.connection() as conn:
        rows = conn.execute("SELECT issuer, entries, bindings FROM launch_identity").fetchall()
    assert rows == [(_ISSUER, 1, 1)]


class _Child:
    """The agent a launcher started, still running until ``code``."""

    code: int | None = None

    def poll(self):
        return self.code


@pytest.fixture
def served(schema, prefix):
    """An instance whose address is a port of 127.0.0.1, and that port's socket."""
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        server = open_test_server(schema, prefix, url=f"http://127.0.0.1:{sock.getsockname()[1]}")
        try:
            yield server, sock
        finally:
            close_test_server(server)


def test_an_agent_left_running_stays_refused_and_the_next_start_opens_another_launch(served, default_upstream):
    """The launcher's own client against a server on a port. A computer slept past its launch's deadline: its agent's
    requests are refused, a day later too; the running launcher never opens a launch in place of the one its agent holds
    the key of, and the next start of the agent opens its own."""
    server, sock = served
    root = "/client/work"
    server.shared.set(Config(ocr="off", ner="off"), actor="server")
    identity, token = server.identities.add_key("a launcher's identity")
    settings = PgSettings(
        server.db, server.shared, identity.id, root_key(server.db, server.master, identity.id, clock=server.clock),
        kind="key",
    )  # fmt: skip
    config = settings.prepare(settings.load().model_copy(update={"projects": [ProjectEntry(path=root)]}))
    settings.save(config)
    settings.save_reviewed(config)
    authority = server.launch_authority
    registration = {"folder": root, "root": root, "flavor": "posix"}

    def deadline(owner, microseconds):
        """``owner``'s launch, its deadline moved to ``microseconds`` ago, and the sweep's next beats."""
        locator = authority.locator(owner.key.encode("ascii"))

        def move(conn, _registry, _retry):
            _counter, row = authority._locked(conn, locator, identity.id)
            authority._save(conn, replace(row, deadline_us=server_launches._now(conn) - microseconds))

        authority._transaction(move)
        asyncio.run(doubt._beats(authority, count=2))  # one finds it, the next ends it
        return authority._snapshot(locator)[0]

    def entries():
        with server.db.connection() as conn:
            return conn.execute("SELECT entries FROM launch_registry").fetchone()[0]

    with _on_uvicorn(create_server_app(server), sock) as port:
        base = f"http://127.0.0.1:{port}/u/{route_key(token)}"

        def start():
            wire = LaunchWire(base, token, None, lambda: None)
            owner = LaunchSession.open(wire.call, wire.hold, registration, wire.interrupt)
            assert owner is not None
            owner.bind_child(child := _Child())
            return owner, child

        def asked(owner):
            body = {"model": "gpt-4o", "messages": [{"role": "user", "content": "hello"}]}
            headers = {"authorization": "Bearer sk-test", "x-latet-launch-key": owner.key}
            answer = httpx.post(f"{base}/openai/v1/chat/completions", json=body, headers=headers, trust_env=False)
            return answer.status_code

        ping = f"{base}/_latet/engine/v1/ping"
        until(lambda: httpx.get(ping, headers={"x-latet-token": token}, trust_env=False).status_code == 200, seconds=20)
        first, agent = start()
        assert asked(first) == 200
        ended = deadline(first, _SECOND)
        assert ended.state == State.TERMINAL and not ended.binding_reserved
        assert asked(first) == 400
        with pytest.raises(LaunchControlUnavailable):
            first.reconnect()

        assert deadline(first, _DAY) is None and entries() == 0
        assert asked(first) == 400
        with pytest.raises(LaunchControlUnavailable) as unknown:
            first.reconnect()
        assert unknown.value.code == "launch-unavailable" and entries() == 0

        second, later = start()
        assert second.launch_id != first.launch_id and second.key != first.key and entries() == 1
        assert asked(second) == 200
        for owner, child, retired in ((first, agent, False), (second, later, True)):
            child.code = 0
            owner.mark_terminal()
            owner.close_hold()
            assert owner.finish() is retired  # the first had nothing left to retire
        assert entries() == 0
