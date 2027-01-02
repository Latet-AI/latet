"""What an OPEN keeps while the store works for it, against its charge, which lasts as long as the work's own thread holds
any of it."""

from __future__ import annotations

import asyncio
import threading
import weakref

import pytest

from latet.server import machines as server_machines
from latet.server.launch_mutations import MUTATION_BYTES, MutationAdmission
from latet.server.launches import LaunchAuthority

from ..retained import traced
from .protected import largest_open, protected_server
from .support import scanned_once
from .test_launch_server_adapter import _prove_owned_launch_namespaces as _prove_owned_launch_namespaces
from .test_launch_short_graph import _registration

pytestmark = pytest.mark.server
# What is left of the charge beside what a request keeps while the store works: the charge is for the most a request
# takes on its way there, far more than it keeps.
_SPARE = 98304


class _Stop:
    """A point where the store's thread waits until the test lets it go on."""

    def __init__(self, signal):
        self._signal = signal
        self.reached = asyncio.Event()
        self.release = threading.Event()

    def wait(self):
        self._signal(self.reached.set)
        assert self.release.wait(20)


async def test_what_an_open_keeps_in_the_store_stays_within_its_charge_until_its_thread_lets_it_go(
    owned_launch_namespaces, settings, tmp_path, monkeypatch
):
    """The largest registration an OPEN takes, against the most folders a config has: while its rows are written, once
    they are and its request has yet to hear of it, and once it has heard but the store's thread still holds the work.
    The charge is given back, and the request answered, only when that thread has let the work go."""
    loop = asyncio.get_running_loop()
    schedule = loop.call_soon_threadsafe
    writing, written, heard = stops = [_Stop(schedule) for _ in range(3)]
    work = []  # the store's work for the request, and its future
    original_write, original_submit = LaunchAuthority.submit, server_machines.submit_store

    def write(authority, publication):
        writing.wait()
        return original_write(authority, publication)

    def submit(fn, argument):
        future = original_submit(fn, argument)
        work.extend((weakref.ref(argument), weakref.ref(future)))
        return future

    def call_soon_threadsafe(callback, *args, context=None):
        hears = getattr(callback, "__func__", None) is MutationAdmission._consume
        if hears:
            written.wait()
        handle = schedule(callback, *args, context=context)
        if hears:
            heard.wait()  # reached only after the callback, queued before it, has run
        return handle

    body, projects = _registration()
    async with (
        protected_server(owned_launch_namespaces, settings, tmp_path / "models", monkeypatch, projects) as found,
        asyncio.timeout(60),
    ):
        server, app, _client, issuer, token, route = found
        ledger, baseline = server.launch_mutations, server.launch_mutations.retained_bytes
        statuses = []

        def opening():
            assert len(body) == 8192
            scope = largest_open(route, token)

            async def receive():
                return {"type": "http.request", "body": body, "more_body": False}

            async def send(message):
                if message["type"] == "http.response.start":
                    statuses.append(message["status"])

            return asyncio.create_task(app(scope, receive, send))

        await opening()  # untraced: what the server makes once is no request's
        assert statuses == [200]
        statuses.clear()
        measured = {}
        with monkeypatch.context() as hooks, traced() as memory:
            hooks.setattr(LaunchAuthority, "submit", write)
            hooks.setattr(server_machines, "submit_store", submit)
            hooks.setattr(loop, "call_soon_threadsafe", call_soon_threadsafe)
            request = opening()
            try:
                for step, stop in zip(("writing", "written", "heard"), stops, strict=True):
                    await stop.reached.wait()
                    invocation, future = (each() for each in work)
                    assert invocation is not None and future is not None and future.done() is (stop is not writing)
                    del invocation, future
                    assert not statuses and not request.done()
                    assert ledger.retained_bytes == baseline + MUTATION_BYTES == baseline + ledger.issuer_bytes(issuer)
                    measured[step] = memory.grown()
                    stop.release.set()
                await request
            finally:
                for stop in stops:
                    stop.release.set()
                await asyncio.gather(request, return_exceptions=True)
            assert statuses == [200] and len(work) == 2
            while any(each() is not None for each in work):  # noqa: ASYNC110 - the store's thread lets them go
                await asyncio.sleep(0.01)
        ledger.require_drained()
        assert ledger.retained_bytes == baseline and not ledger.issuer_bytes(issuer) and not server.launch_holds.count
        with server.db.connection() as connection:
            counts = connection.execute("SELECT entries, bindings FROM launch_registry WHERE singleton = 1").fetchone()
        assert counts == (2, 2)  # the untraced request's and this one's
        assert len(scanned_once(server.bus.client.scan_iter(match=server.bus.key("launch:*"), count=100), 3)) == 2
    assert len(measured) == 3 and all(each <= MUTATION_BYTES - _SPARE for each in measured.values()), measured
