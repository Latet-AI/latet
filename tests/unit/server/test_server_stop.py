"""A Latet server's instance that stops tells each of its spaces' apps, as a daemon tells its own app
(``tests/unit/test_daemon_stop.py``): the instance watches the uvicorn server that runs it (``latet.gateway.stopping``)
and hands the event that sets to every space's app, whose long answers end on it, so that the stop does not wait its
graceful timeout (``instance.GRACEFUL_SECONDS``) for them and then cancel them with a traceback in its log. What the
holds leave for the next instance is ``test_launch_tail.py``'s and ``test_task23_aws_hold.py``'s; the whole stop on a real
uvicorn server is ``tests/e2e/test_server_stop_e2e.py``'s."""

import asyncio
from types import SimpleNamespace

import pytest
from starlette.applications import Starlette

from latet.config import Config, IdentityConfig
from latet.gateway.app import OnServer, create_app
from latet.runtime import make_runtime
from latet.server import app as server_app
from latet.server import spaces

from ...conftest import ROOT_KEY


@pytest.fixture
def runtime(tmp_path):
    config = Config(identity=IdentityConfig(enabled=False))
    rt = make_runtime(config, data=tmp_path / "data", config_file=tmp_path / "config.yaml", root_key=ROOT_KEY)
    yield rt
    rt.close()


def _watching() -> list[asyncio.Task]:
    return [task for task in asyncio.all_tasks() if task.get_name() == "latet-stopping" and not task.done()]


def _instance(uvicorn=None):
    """The instance's server (``server.app.Server``) as far as its stop goes, and its app, told the uvicorn server that
    runs it as ``cli.main.uvicorn_server`` tells it (none: a test's app)."""
    app = Starlette()
    if uvicorn is not None:
        app.state.server = uvicorn
    return SimpleNamespace(stopping=None), app


async def test_an_instance_learns_that_its_server_is_stopping():
    uvicorn = SimpleNamespace(should_exit=False, servers=[])
    server, app = _instance(uvicorn)
    watching = server_app.watch_stopping(server, app)
    try:
        assert watching is not None and _watching() == [watching]
        stopping = server.stopping
        await asyncio.sleep(0.3)
        assert not stopping.is_set()
        uvicorn.should_exit = True  # a signal, or the Windows service: uvicorn begins to stop
        await asyncio.wait_for(stopping.wait(), 1)
        await asyncio.wait_for(watching, 1)
    finally:
        watching.cancel()


async def test_an_instance_is_not_stopping_while_it_still_takes_connections():
    # As a daemon (the review of 86b8e6358): uvicorn closes its listeners first as it stops, and until then a load
    # balancer may still hand this instance a new connection. A launch's hold that ended before had its wrapper ask
    # again, possibly of this instance still.
    listener = await asyncio.start_server(lambda reader, writer: writer.close(), "127.0.0.1", 0)
    uvicorn = SimpleNamespace(should_exit=False, servers=[listener])
    server, app = _instance(uvicorn)
    watching = server_app.watch_stopping(server, app)
    try:
        uvicorn.should_exit = True  # and uvicorn's loop has not looked yet: it still takes connections
        await asyncio.sleep(0.3)
        assert not server.stopping.is_set()
        listener.close()  # what uvicorn's shutdown does first
        await asyncio.wait_for(server.stopping.wait(), 1)
    finally:
        assert watching is not None
        watching.cancel()
        listener.close()
        await listener.wait_closed()


async def test_an_instance_no_server_runs_is_never_stopping_and_watches_nothing():
    server, app = _instance()
    assert server_app.watch_stopping(server, app) is None
    await asyncio.sleep(0.3)
    assert isinstance(server.stopping, asyncio.Event) and not server.stopping.is_set()
    assert _watching() == []


async def test_a_spaces_app_is_stopping_when_its_instance_is_and_watches_nothing_of_its_own(runtime):
    # One watch for the instance, whatever the number of its spaces: a space's app is never told a uvicorn server.
    stopping = asyncio.Event()
    runtime.gateway.on_server = OnServer("https://latet.example", "one")
    runtime.gateway.stopping = stopping
    app = create_app(runtime.gateway)
    async with app.router.lifespan_context(app):
        assert app.state.stopping is stopping
        assert _watching() == []
        stopping.set()
    assert _watching() == []


async def test_a_spaces_app_no_instance_told_has_a_stop_of_its_own_never_set(runtime):
    runtime.gateway.on_server = OnServer("https://latet.example", "one")
    app = create_app(runtime.gateway)
    async with app.router.lifespan_context(app):
        assert isinstance(app.state.stopping, asyncio.Event) and not app.state.stopping.is_set()
        assert _watching() == []


class _Made(Exception):
    """What the stand-in of ``create_app`` raises, once it has seen the space's settings."""


async def test_each_space_is_given_its_instances_stop_before_its_app_is_made(monkeypatch):
    # A space's app was given none, and made its own, which nothing set: its long answers waited out the instance's 30
    # seconds, and were cancelled with a traceback each.
    stopping, seen = asyncio.Event(), []

    def made(config):
        seen.append(config.stopping)
        raise _Made

    monkeypatch.setattr(spaces, "create_app", made)
    instance = SimpleNamespace(server=SimpleNamespace(stopping=stopping))
    built = SimpleNamespace(runtime=SimpleNamespace(gateway=SimpleNamespace(stopping=None)))
    with pytest.raises(_Made):
        await spaces.Spaces._started(instance, built)  # type: ignore[arg-type]
    assert seen == [stopping]
