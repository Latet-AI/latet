"""An agent that ends by itself: its launcher closes the hold and sends the exit at once, while an instance still ends
the hold. The exit is confirmed and the launch leaves no entry, in whichever order the two meet, on one instance or on
two; an exit that cannot be confirmed in time is refused, and nothing else is let in by it."""

import asyncio
import os
import secrets
import socket
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from types import SimpleNamespace

import httpx
import pytest

from latet.config import Config, ProjectEntry
from latet.launch_session import LaunchControlUnavailable, LaunchSession, run_owned
from latet.launch_transport import LaunchWire
from latet.server import launch_lifecycle
from latet.server import launches as server_launches
from latet.server.app import create_server_app
from latet.server.launch_binding import RemoteResult, WireResult
from latet.server.launch_mutations import MUTATION_BYTES
from latet.server.launch_records import Operation, State
from latet.server.launches import LaunchAuthority
from latet.server.master import root_key
from latet.server.space_settings import PgSettings
from latet.server.tokens import route_key

from ..waiting import until
from . import test_launch_doubt as doubt
from .support import close_test_server, open_test_server
from .test_two_instances import _on_uvicorn

pytestmark = pytest.mark.server
_ROOT = "/client/work"
_REGISTRATION = {"folder": _ROOT, "root": _ROOT, "flavor": "posix"}
_LAUNCHES = "/_latet/engine/v1/launches"
_REFUSED = (503, {"error": "launch-unavailable"})


class _Instance:
    """An instance on a port of its own, as the launcher of ``token``'s computer reaches it."""

    def __init__(self, server, port, token):
        self.server, self.port, self.token = server, port, token
        self.base = f"http://127.0.0.1:{port}/u/{route_key(token)}"
        self.issuer = server.identities.by_secret(token).id

    def wire(self):
        return LaunchWire(self.base, self.token, None, lambda: None)

    def post(self, path, body, *, token=None):
        """What a control answers; with ``token``, another computer's or another identity's."""
        base = self.base if token is None else self.base.replace(route_key(self.token), route_key(token))
        headers = {"x-latet-token": token or self.token}
        answer = httpx.post(f"{base}{_LAUNCHES}{path}", json=body, headers=headers, trust_env=False, timeout=30)
        return answer.status_code, answer.json()

    def epoch(self):
        return self.wire().call("GET", f"{_LAUNCHES}/prepare", None)["epoch"]

    def exit(self, launch_id, *, token=None):
        status, answer = self.post(f"/{launch_id}/exit", {"epoch": self.epoch()}, token=token)
        return status, {name: answer[name] for name in ("retired", "error") if name in answer}

    def kept(self):
        """The mutation slots this instance keeps for the identity."""
        return self.server.launch_mutations.issuer_bytes(self.issuer) // MUTATION_BYTES


@pytest.fixture
def served(schema, prefix, default_upstream):
    """Two instances of one server, each at its own address, and the token of an identity with one project."""
    with closing(socket.socket()) as one, closing(socket.socket()) as two:
        servers = []
        try:
            for sock in (one, two):
                sock.bind(("127.0.0.1", 0))
                servers.append(open_test_server(schema, prefix, url=f"http://127.0.0.1:{sock.getsockname()[1]}"))
            server = servers[0]
            server.shared.set(Config(ocr="off", ner="off"), actor="server")
            identity, token = server.identities.add_key("a launcher's identity")
            key = root_key(server.db, server.master, identity.id, clock=server.clock)
            settings = PgSettings(server.db, server.shared, identity.id, key, kind="key")
            config = settings.prepare(settings.load().model_copy(update={"projects": [ProjectEntry(path=_ROOT)]}))
            settings.save(config)
            settings.save_reviewed(config)
            with (
                _on_uvicorn(create_server_app(servers[0]), one) as first,
                _on_uvicorn(create_server_app(servers[1]), two) as second,
            ):
                found = _Instance(servers[0], first, token), _Instance(servers[1], second, token)
                for instance in found:
                    ping, headers = f"{instance.base}/_latet/engine/v1/ping", {"x-latet-token": token}
                    until(
                        lambda ping=ping, headers=headers: (
                            httpx.get(ping, headers=headers, trust_env=False).status_code == 200
                        ),
                        seconds=20,
                    )
                yield found
        finally:
            for server in servers:
                close_test_server(server)


def _counts(instance):
    with instance.server.db.connection() as conn:
        return conn.execute("SELECT entries, bindings FROM launch_registry").fetchone()


def _row(instance, key):
    authority = instance.server.launch_authority
    return authority._snapshot(authority.locator(key.encode("ascii")))[0]


def _opened(calls, holds):
    """A launch whose controls go to one instance and whose hold is on another, or on the same."""
    wire, held = calls.wire(), holds.wire()
    owner = LaunchSession.open(wire.call, held.hold, _REGISTRATION, held.interrupt)
    assert owner is not None
    return owner


def _leave(owner):
    """The launcher's first step once its agent ended: the hold's connection closed."""
    owner.mark_terminal()
    owner.close_hold()


@contextmanager
def _paused(monkeypatch, instance, method, *, chosen=lambda *_args: True):
    """The first call of ``method`` on ``instance`` that is ``chosen`` waits before it runs, in its thread, until the
    block lets it go (or ends)."""
    entered, release = threading.Event(), threading.Event()
    real = getattr(LaunchAuthority, method)

    def waiting(self, *args, **kwargs):
        if self is instance.server.launch_authority and not entered.is_set() and chosen(*args):
            entered.set()
            assert release.wait(20)
        return real(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(LaunchAuthority, method, waiting)
        try:
            yield SimpleNamespace(entered=entered, release=release)
        finally:
            release.set()


def _deletes(publication):
    return publication.ticket.kind == Operation.DELETE


@pytest.mark.parametrize("exits", ["where its hold is", "on another instance"])
def test_an_agent_that_ends_by_itself_leaves_no_entry(served, monkeypatch, exits):
    """With the launcher's own runner: its hold closed and its exit sent one right after the other."""
    holds, other = served
    calls = holds if exits == "where its hold is" else other
    finish, answers = LaunchSession.finish, []

    def recorded(self):
        try:
            answers.append(finish(self))
        except LaunchControlUnavailable as error:
            answers.append(error.code)
            raise
        return answers[-1]

    monkeypatch.setattr(LaunchSession, "finish", recorded)
    for seconds in (0, 0.3, 0, 0.3):
        run_owned(
            _opened(calls, holds), [sys.executable, "-c", f"import time; time.sleep({seconds})"], dict(os.environ)
        )
    assert answers == [True] * 4
    assert _counts(holds) == (0, 0)


# Where the end of a hold stands when the exit comes: before its launch is ended in PostgreSQL, before its binding's
# deletion is marked, before the deletion is sent to Valkey.
_STEPS = {
    "before-the-end": ("terminal_control", lambda *_args: True),
    "before-the-deletion": ("reserve_cleanup", lambda *_args: True),
    "before-it-is-sent": ("submit", _deletes),
}


@pytest.mark.parametrize("step", _STEPS)
def test_an_exit_waits_for_its_own_hold_to_end_and_nothing_else_is_let_in(served, monkeypatch, step):
    """The wait holds no slot of the launches, no thread and not the event loop; a second exit, an end, a hold and a
    recovery of the same launch are refused meanwhile, as they were."""
    here, _ = served
    monkeypatch.setattr(launch_lifecycle, "EXIT_SECONDS", 20)  # room for a slow computer: nothing here waits it out
    method, chosen = _STEPS[step]
    owner = _opened(here, here)
    recovery = {**_REGISTRATION, "key": owner.key, "launch_id": owner.launch_id, "epoch": here.epoch(), "retirement": 0}
    with ThreadPoolExecutor(1) as pool, _paused(monkeypatch, here, method, chosen=chosen) as end:
        _leave(owner)
        assert end.entered.wait(10)
        exiting = pool.submit(here.exit, owner.launch_id)
        until(lambda: _waiting(here, owner.launch_id), seconds=5, what="the exit waits")
        assert here.kept() == 1  # the hold's own
        assert here.exit(owner.launch_id) == _REFUSED
        assert here.post(f"/{owner.launch_id}/end", {}) == _REFUSED
        assert here.post("/recover", recovery) == _REFUSED
        with pytest.raises(LaunchControlUnavailable):
            here.wire().hold(owner.launch_id, owner.generation)
        assert not exiting.done() and here.kept() == 1
        end.release.set()
        assert exiting.result(10) == (200, {"retired": True})
    assert _counts(here) == (0, 0) and here.kept() == 0
    assert here.exit(owner.launch_id) == (200, {"retired": False})  # nothing left to confirm


def _waiting(instance, launch_id):
    """Whether an exit waits for the hold of ``launch_id`` here."""
    target = bytes.fromhex(launch_id)
    return any(
        ticket is not None and ticket.target == target and getattr(ticket.driver, "_exiting", False)
        for ticket in instance.server.launch_mutations._slots
    )


@pytest.mark.parametrize("operation", ["hold", "refresh"])
def test_an_exit_that_meets_its_hold_in_an_operation_waits_for_it(served, monkeypatch, operation):
    """The agent ended while its launcher's hold was being taken, or renewed: the instance has not seen the launcher
    leave yet, and the exit tells it."""
    here, _ = served
    monkeypatch.setattr(launch_lifecycle, "_REFRESH_SECONDS", 0.2)
    with ThreadPoolExecutor(2) as pool, _paused(monkeypatch, here, f"reserve_{operation}") as step:
        if operation == "hold":
            wire = here.wire()
            opened = wire.call("POST", _LAUNCHES, _REGISTRATION)
            launch_id, held = opened["launch_id"], pool.submit(here.wire().hold, opened["launch_id"], 0)
        else:
            owner = _opened(here, here)
            launch_id, held = owner.launch_id, None
        assert step.entered.wait(10)
        exiting = pool.submit(here.exit, launch_id)
        until(lambda: _waiting(here, launch_id), seconds=5, what="the exit waits")
        step.release.set()
        assert exiting.result(10) == (200, {"retired": True})
        if held is not None:
            with pytest.raises(LaunchControlUnavailable):
                held.result(10)
    assert _counts(here) == (0, 0)
    until(lambda: here.kept() == 0 and here.server.launch_holds.count == 0, seconds=5)


def test_an_exit_with_another_epoch_stops_nothing(served, monkeypatch):
    """Refused before the hold is told anything, whether it is idle or in an operation."""
    here, _ = served
    monkeypatch.setattr(launch_lifecycle, "_REFRESH_SECONDS", 0.2)
    with _paused(monkeypatch, here, "reserve_refresh") as step:
        owner = _opened(here, here)
        path, wrong = f"/{owner.launch_id}/exit", {"epoch": secrets.token_hex(16)}
        assert here.post(path, wrong) == _REFUSED
        assert step.entered.wait(10)
        assert here.post(path, wrong) == _REFUSED and not _waiting(here, owner.launch_id)
    time.sleep(0.5)  # two more renewals
    assert here.server.launch_holds.count == 1 and _row(here, owner.key).state == State.LIVE
    _leave(owner)
    assert here.exit(owner.launch_id) == (200, {"retired": True})


@pytest.mark.parametrize("hold", ["still open", "ended already"])
def test_an_exit_that_meets_no_operation_is_confirmed_at_once(served, hold):
    here, _ = served
    owner = _opened(here, here)
    if hold == "ended already":
        _leave(owner)
        until(lambda: here.server.launch_holds.count == 0, seconds=5)
    assert here.exit(owner.launch_id) == (200, {"retired": True})
    assert _counts(here) == (0, 0)
    until(lambda: here.server.launch_holds.count == 0, seconds=5)  # an open one is told to end


def test_nothing_is_let_in_between_a_holds_last_operation_and_its_end(served, monkeypatch):
    """The exit joined a renewal: from then on the launch stays the hold's until it is retired, so that a recovery
    cannot take it up again, its row being live until the hold ends."""
    here, _ = served
    monkeypatch.setattr(launch_lifecycle, "EXIT_SECONDS", 20)  # room for a slow computer: nothing here waits it out
    monkeypatch.setattr(launch_lifecycle, "_REFRESH_SECONDS", 0.2)
    drain, reached, go = launch_lifecycle._ProtectedHold.drain, threading.Event(), threading.Event()

    async def held_back(self):
        reached.set()
        await asyncio.to_thread(go.wait, 20)
        await drain(self)

    monkeypatch.setattr(launch_lifecycle._ProtectedHold, "drain", held_back)
    with ThreadPoolExecutor(1) as pool, _paused(monkeypatch, here, "reserve_refresh") as step:
        owner = _opened(here, here)
        recovery = {**_REGISTRATION, "key": owner.key, "launch_id": owner.launch_id}
        recovery |= {"epoch": here.epoch(), "retirement": 0}
        try:
            assert step.entered.wait(10)
            exiting = pool.submit(here.exit, owner.launch_id)
            until(lambda: _waiting(here, owner.launch_id), seconds=5, what="the exit waits")
            step.release.set()
            assert reached.wait(10) and _row(here, owner.key).state == State.LIVE
            assert here.post("/recover", recovery) == _REFUSED
            assert here.exit(owner.launch_id) == _REFUSED
        finally:
            go.set()
        assert exiting.result(10) == (200, {"retired": True})
    assert _counts(here) == (0, 0)


def test_an_exit_past_its_wait_is_refused_and_the_hold_still_retires_the_launch(served, monkeypatch):
    here, _ = served
    monkeypatch.setattr(launch_lifecycle, "EXIT_SECONDS", 0.3)
    owner = _opened(here, here)
    with _paused(monkeypatch, here, "submit", chosen=_deletes) as end:
        _leave(owner)
        assert end.entered.wait(10)
        asked = time.monotonic()
        assert here.exit(owner.launch_id) == _REFUSED
        assert time.monotonic() - asked < 5
        row = _row(here, owner.key)
        assert row is not None and row.state == State.TERMINAL
    until(lambda: _counts(here) == (0, 0), seconds=10)


def test_an_exit_is_refused_when_its_holds_end_is_in_doubt(served, monkeypatch):
    """Valkey's reply to the deletion is lost: the launch is the sweep's to settle, its entry kept for its day."""
    here, _ = served
    owner = _opened(here, here)
    once = server_launches.binding_once

    def lost(bus, epoch, locator, blob):
        return once(bus, epoch, locator, blob) if blob is not None else WireResult(RemoteResult.UNKNOWN)

    monkeypatch.setattr(server_launches, "binding_once", lost)
    with ThreadPoolExecutor(1) as pool, _paused(monkeypatch, here, "submit", chosen=_deletes) as end:
        _leave(owner)
        assert end.entered.wait(10)
        exiting = pool.submit(here.exit, owner.launch_id)
        until(lambda: _waiting(here, owner.launch_id), seconds=5, what="the exit waits")
        end.release.set()
        assert exiting.result(10) == _REFUSED
    row = _row(here, owner.key)
    assert row is not None and (row.state, row.op_kind) == (State.TERMINAL, Operation.DELETE)
    assert _counts(here) == (1, 1)
    monkeypatch.setattr(server_launches, "binding_once", once)
    asyncio.run(doubt._beats(here.server.launch_authority))  # before its time the sweep leaves it
    assert _counts(here) == (1, 1)


@pytest.mark.parametrize("who", ["another identity", "another computer"])
def test_only_the_computer_that_holds_a_launch_waits_for_it(served, monkeypatch, who):
    """An exit that names another's launch, its hold in an operation: refused at once, and the hold goes on."""
    here, _ = served
    server = here.server
    if who == "another identity":
        _, stranger = server.identities.add_key("another identity")
        holder = here
    else:
        person, code = server.identities.add_person("Emily Carter")
        _, token, _ = server.identities.enrol(code, "laptop")
        _, stranger, _ = server.identities.enrol(server.identities.code(person.id), "desktop")
        holder = _Instance(server, here.port, token)
    monkeypatch.setattr(launch_lifecycle, "_REFRESH_SECONDS", 0.2)
    wire, held = holder.wire(), holder.wire()
    with _paused(monkeypatch, here, "reserve_refresh") as step:
        owner = LaunchSession.open(wire.call, held.hold, _REGISTRATION, held.interrupt)
        assert owner is not None and step.entered.wait(10)
        assert holder.exit(owner.launch_id, token=stranger) == _REFUSED
        assert not _waiting(here, owner.launch_id)
    row = _row(here, owner.key)
    assert row is not None and row.state == State.LIVE and server.launch_holds.count == 1
    _leave(owner)
    assert holder.exit(owner.launch_id) == (200, {"retired": True})


@pytest.mark.parametrize("operation", ["refresh", "end"])
def test_an_exit_waits_for_what_another_instance_does_to_its_launch(served, monkeypatch, operation):
    """The hold is on one instance, in an operation or ending, and the exit reaches the other: the row says so."""
    holds, calls = served
    monkeypatch.setattr(launch_lifecycle, "EXIT_SECONDS", 20)  # room for a slow computer: nothing here waits it out
    monkeypatch.setattr(launch_lifecycle, "_REFRESH_SECONDS", 0.2)
    kind = Operation.REFRESH if operation == "refresh" else Operation.DELETE
    with (
        ThreadPoolExecutor(1) as pool,
        _paused(monkeypatch, holds, "submit", chosen=lambda publication: publication.ticket.kind == kind) as step,
    ):
        owner = _opened(calls, holds)
        if operation == "end":
            _leave(owner)
        assert step.entered.wait(10)
        exiting = pool.submit(calls.exit, owner.launch_id)
        until(lambda: _row(calls, owner.key).exit_confirmed, seconds=5)
        time.sleep(0.2)
        assert not exiting.done()
        step.release.set()
        assert exiting.result(10) == (200, {"retired": True})
    assert _counts(calls) == (0, 0) and calls.kept() == 0


def test_an_exit_does_not_wait_past_its_time_for_another_instance(served, monkeypatch):
    """The other instance stopped midway: answered as an exit not yet retired is, its launch the sweep's to settle."""
    holds, calls = served
    monkeypatch.setattr(launch_lifecycle, "EXIT_SECONDS", 0.5)
    owner = _opened(calls, holds)
    with _paused(monkeypatch, holds, "submit", chosen=_deletes) as end:
        _leave(owner)
        assert end.entered.wait(10)
        asked = time.monotonic()
        assert calls.exit(owner.launch_id) == (200, {"retired": False})
        assert time.monotonic() - asked < 5
    row = _row(calls, owner.key)
    assert row is None or row.exit_confirmed


def test_an_unknown_launch_is_answered_as_before(served):
    here, _ = served
    assert here.exit(secrets.token_hex(16)) == (200, {"retired": False})
