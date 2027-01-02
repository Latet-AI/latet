"""What a launch's holds keep on a server, against what they are charged."""

from __future__ import annotations

import asyncio
import json
import threading
import weakref
from urllib.parse import urlsplit

import pytest

from latet.gateway.launch_keys import HOLD_BYTES
from latet.server import machines as server_machines
from latet.server.launch_mutations import MUTATION_BYTES
from latet.server.launch_records import Operation, State
from latet.server.launches import LaunchAuthority

from ..retained import traced
from ..unit.test_launch_keys import HOLD_SPARE
from .protected import protected_server
from .support import URL
from .test_launch_server_adapter import _launch_state, _wait_tasks
from .test_launch_server_adapter import _prove_owned_launch_namespaces as _prove_owned_launch_namespaces

pytestmark = pytest.mark.server
_REGISTRATION = {"folder": "/client/work/child", "root": "/client/work", "flavor": "posix"}


class _Held:
    """A hold's request with the largest headers and query it takes, and its client's side."""

    def __init__(self, app, path, token, generation):
        parsed = urlsplit(URL)
        headers = [(b"host", parsed.netloc.encode("ascii")), (b"x-latet-token", token.encode("ascii"))]
        headers.extend((f"x-hold-pad-{index:02}".encode("ascii"), b"p") for index in range(29))
        last = b"x-hold-pad-last"
        remaining = 4096 - sum(len(name) + len(value) for name, value in headers) - len(last)
        headers.append((last, b"p" * remaining))
        query = f"generation={generation:020d}".encode("ascii") + b"&" * 33
        assert len(headers) == 32 and sum(len(name) + len(value) for name, value in headers) == 4096
        assert len(query) == 64 and len(path.encode("ascii")) <= 256
        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.4"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": parsed.scheme,
            "path": path,
            "raw_path": path.encode("ascii"),
            "root_path": "",
            "query_string": query,
            "headers": headers,
            "client": ("127.0.0.1", 123),
            "server": (parsed.hostname, parsed.port or 443),
        }
        self.generation = generation
        self.status = 0
        self.body = b""
        self.asked = False
        self.acknowledged, self.waiting, self.gone = (asyncio.Event() for _ in range(3))
        self.task = asyncio.ensure_future(app(scope, self._receive, self._send))

    async def _receive(self):
        if not self.asked:
            self.asked = True
            return {"type": "http.request", "body": b"", "more_body": False}
        self.waiting.set()
        await self.gone.wait()
        return {"type": "http.disconnect"}

    async def _send(self, message):
        if message["type"] == "http.response.start":
            self.status = message["status"]
        elif not self.acknowledged.is_set():
            self.body = message.get("body", b"") if message.get("more_body") else b""
            self.acknowledged.set()

    async def ready(self):
        await self.acknowledged.wait()
        assert self.status == 200 and json.loads(self.body) == {"held": True, "generation": self.generation + 1}
        await self.waiting.wait()


async def test_what_a_servers_holds_keep_stays_within_their_charge_through_replacement_and_drain(
    owned_launch_namespaces, settings, tmp_path, monkeypatch
):
    """Each launch's hold, opened through the server's own app with the largest request it takes, keeps at most
    ``HOLD_BYTES`` less ``HOLD_SPARE``, its launch control, charged apart, and its client's side counted too: once
    acknowledged, beside the one that replaces it, and while the replaced one ends its launch's generation in the
    store, its request cancelled. Eight launches, so that what one hold keeps is told from what is made once. Ended,
    the replaced holds leave their charge and their work in the store."""
    release = threading.Event()
    replaced: set[bytes] = set()
    ending = []  # the replaced holds whose end has reached the store's threads
    futures = []  # what the store's threads ran for the launches, each kept by nobody once it has ended
    original_terminal, original_submit = LaunchAuthority.terminal_control, server_machines.submit_store

    def terminal(authority, issuer, target, **options):
        if target in replaced and options.get("generation") == 1:
            ending.append(target)
            assert release.wait(20)
        return original_terminal(authority, issuer, target, **options)

    def submit(work, argument):
        future = original_submit(work, argument)
        futures.append(weakref.ref(future))
        return future

    monkeypatch.setattr(LaunchAuthority, "terminal_control", terminal)
    monkeypatch.setattr(server_machines, "submit_store", submit)
    async with (
        protected_server(owned_launch_namespaces, settings, tmp_path / "models", monkeypatch) as found,
        asyncio.timeout(60),
    ):
        server, app, client, issuer, token, route = found
        ledger, baseline = server.launch_mutations, server.launch_mutations.retained_bytes
        space = server.spaces._spaces[issuer]
        fence = (await client.get(route + "/launches/prepare")).json()

        async def opened():
            answer = await client.post(route + "/launches", json=_REGISTRATION)
            assert answer.status_code == 200
            return answer.json()

        def state(launch):
            row = _launch_state(server, bytes.fromhex(launch["launch_id"]))
            return None if row is None else (row.state, row.generation, row.operation)

        def charged(holds):
            return (
                server.launch_holds.count == holds
                and ledger.retained_bytes == baseline + holds * MUTATION_BYTES
                and ledger.issuer_bytes(issuer) == holds * MUTATION_BYTES
            )

        def long(holds):
            """The space's long connections, which it ends as it closes, are the requests of ``holds`` and no other."""
            tasks = {hold.task for hold in holds}
            return space.long == tasks == space.long_scopes.keys()

        async def through_replacement_and_drain(launches, measure):
            count = len(launches)
            first: list[_Held] = []
            second: list[_Held] = []
            paths = [f"{route}/launches/{launch['launch_id']}" for launch in launches]
            try:
                first += [_Held(app, path + "/hold", token, 0) for path in paths]
                await asyncio.gather(*(hold.ready() for hold in first))
                assert charged(count) and {state(launch) for launch in launches} == {(State.LIVE, 1, Operation.NONE)}
                assert long(first)
                measure("acknowledged", count)
                for launch in launches:
                    asked = {**_REGISTRATION, **fence, "key": launch["key"], "launch_id": launch["launch_id"]}
                    recovered = await client.post(route + "/launches/recover", json=asked)
                    assert recovered.status_code == 200 and recovered.json()["generation"] == 2
                second += [_Held(app, path + "/hold", token, 2) for path in paths]
                await asyncio.gather(*(hold.ready() for hold in second))
                latest = {state(launch) for launch in launches}
                assert charged(2 * count) and latest == {(State.LIVE, 3, Operation.NONE)}
                assert not any(hold.task.done() for hold in (*first, *second)) and long([*first, *second])
                measure("beside the one that replaces it", 2 * count)
                replaced.update(bytes.fromhex(launch["launch_id"]) for launch in launches)
                for hold in first:
                    hold.gone.set()
                while len(ending) < min(count, server_machines.STORE_THREADS):  # noqa: ASYNC110 - the store's threads fill it
                    await asyncio.sleep(0.01)
                for hold in first:
                    hold.task.cancel()
                await asyncio.gather(*(hold.task for hold in first), return_exceptions=True)
                assert all(hold.task.cancelled() for hold in first)
                first.clear()
                del hold  # the loop's own reference to the last of them
                assert charged(2 * count) and long(second)
                measure("its request cancelled while it ends in the store", 2 * count)
                assert len(futures) >= count
                release.set()
                while server.launch_holds.count > count or any(each() is not None for each in futures):  # noqa: ASYNC110
                    await asyncio.sleep(0.01)
                assert charged(count) and {state(launch) for launch in launches} == latest
                assert not any(hold.task.done() for hold in second) and long(second)
                measure("once the one it replaced has ended", count)
            finally:
                release.set()
                for hold in (*first, *second):
                    hold.gone.set()
                await _wait_tasks({hold.task for hold in (*first, *second)}, allow_cancelled=True)
            assert server.launch_holds.count == 0 and long([])
            for path in paths:
                ended = await client.post(path + "/end", json={})
                assert ended.status_code == 200 and ended.json() == {"ended": True}
                exited = await client.post(path + "/exit", json={"epoch": fence["epoch"]})
                assert exited.status_code == 200 and exited.json()["retired"] is True
            assert charged(0) and {state(launch) for launch in launches} == {None}
            release.clear()
            ending.clear()

        # First untraced: what the server and the event loop make once, for as many requests, is no hold's.
        await through_replacement_and_drain([await opened() for _ in range(8)], lambda *_: None)
        fence = (await client.get(route + "/launches/prepare")).json()
        launches = [await opened() for _ in range(8)]
        measured = {}
        with traced() as memory:

            def measure(step, holds):
                measured[step] = memory.grown() // holds

            await through_replacement_and_drain(launches, measure)
    assert len(measured) == 4 and all(each <= HOLD_BYTES - HOLD_SPARE for each in measured.values()), measured
