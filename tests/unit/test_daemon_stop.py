"""A daemon that stops ends its long answers at once: its app learns that its server is stopping once uvicorn no
longer takes a connection and before it waits for the answers under way, and a dashboard's stream ends then (an AWS
session's hold too: ``server/test_task23_aws_hold.py``), so the stop does not wait uvicorn's graceful timeout for them
and then cancel them with a traceback in the daemon's log (``e2e/test_aws_hold_e2e.py`` on a real server)."""

import asyncio
from types import SimpleNamespace

import pytest
from starlette.requests import Request

from latet.config import Config, IdentityConfig
from latet.gateway.app import create_app
from latet.runtime import make_runtime

from ..conftest import ROOT_KEY

API = "/_latet/api/v1"


@pytest.fixture
def runtime(tmp_path):
    config = Config(identity=IdentityConfig(enabled=False))
    rt = make_runtime(config, data=tmp_path / "data", config_file=tmp_path / "config.yaml", root_key=ROOT_KEY)
    yield rt
    rt.close()


def _watching() -> list[asyncio.Task]:
    return [task for task in asyncio.all_tasks() if task.get_name() == "latet-stopping" and not task.done()]


async def test_the_app_learns_that_its_server_is_stopping(runtime):
    app = create_app(runtime.gateway)
    server = app.state.server = SimpleNamespace(should_exit=False, servers=[])  # what `uvicorn_server` tells it
    async with app.router.lifespan_context(app):
        stopping = app.state.stopping
        await asyncio.sleep(0.3)
        assert not stopping.is_set()
        server.should_exit = True  # a signal, `latet stop` or the Windows service: uvicorn begins to stop
        await asyncio.wait_for(stopping.wait(), 1)
    assert _watching() == []


async def test_the_app_is_not_stopping_while_its_server_still_takes_connections(runtime):
    # The app looks at uvicorn's flag every tenth of a second, and so does uvicorn's own loop, each on its own clock:
    # when the app looks first, uvicorn still listens. A launch's hold that ended then had its wrapper ask again at
    # once, and the daemon that was going away told it that its launch had ended: it never asked the next daemon. The
    # app is stopping only once uvicorn has closed its listeners, the first thing it does as it stops.
    app = create_app(runtime.gateway)
    listener = await asyncio.start_server(lambda reader, writer: writer.close(), "127.0.0.1", 0)
    server = app.state.server = SimpleNamespace(should_exit=False, servers=[listener])
    try:
        async with app.router.lifespan_context(app):
            stopping = app.state.stopping
            server.should_exit = True  # and uvicorn's loop has not looked yet: it still takes connections
            await asyncio.sleep(0.3)
            assert not stopping.is_set()
            listener.close()  # what uvicorn's shutdown does first
            await asyncio.wait_for(stopping.wait(), 1)
        assert _watching() == []
    finally:
        listener.close()
        await listener.wait_closed()


async def test_an_app_no_server_runs_is_never_stopping_and_leaves_nothing_running(runtime):
    app = create_app(runtime.gateway)
    async with app.router.lifespan_context(app):
        await asyncio.sleep(0.3)
        assert not app.state.stopping.is_set()
    assert _watching() == []


@pytest.mark.parametrize("spec", ["2.3", "2.4"])
@pytest.mark.parametrize("route", ["stream", "approvals_stream"])
async def test_a_dashboards_stream_ends_at_once_when_the_daemon_stops(runtime, route, spec):
    app = create_app(runtime.gateway)
    server = app.state.server = SimpleNamespace(should_exit=False, servers=[])
    approvals = runtime.mediator.approvals
    async with app.router.lifespan_context(app):
        path = f"{API}/approvals/stream" if route == "approvals_stream" else f"{API}/stream"
        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": spec},
            "method": "GET",
            "path": path,
            "headers": [],
            "query_string": b"",
            "app": app,
        }
        client_left, sent = asyncio.Event(), []

        async def receive():  # the dashboard stays open
            await client_left.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)

        response = await getattr(runtime.gateway.dashboard, route)(Request(scope, receive))
        task = asyncio.create_task(response(scope, receive, send))
        try:
            for _ in range(100):
                if any(m.get("body") for m in sent):
                    break
                await asyncio.sleep(0.01)
            assert sent[0]["type"] == "http.response.start" and sent[0]["status"] == 200
            watched = approvals.viewers
            server.should_exit = True
            await asyncio.wait_for(task, 1)
            assert sent[-1] == {"type": "http.response.body", "body": b"", "more_body": False}
            if route == "approvals_stream":  # its subscription let go: one dashboard fewer watching, soon after
                for _ in range(100):
                    if approvals.viewers == 0:
                        break
                    await asyncio.sleep(0.01)
                assert (watched, approvals.viewers) == (1, 0)
        finally:
            client_left.set()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
