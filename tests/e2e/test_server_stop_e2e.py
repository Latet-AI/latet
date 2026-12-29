"""A Latet server's instance that stops ends its spaces' long answers at once, on a real uvicorn server with real
sockets, as `latet server run` makes it (``cli.main.uvicorn_server``, with the instance's 30 seconds of graceful stop):
an AWS session's hold and a dashboard's stream end as soon as the instance takes no new connection, with no traceback in
its log, and the session stays for the instance the agent's requests reach next.

The instance's own app needs PostgreSQL and Valkey (``tests/server``); here a stand-in serves one space's app in front
of it, as far as the stop goes: its lifespan watches its uvicorn server as the server's app does
(``server.app.watch_stopping``), and hands the event to the space's app as ``Spaces._started`` does. The daemon's own
stop is ``test_aws_hold_e2e.py``'s."""

import base64
import contextlib
import http.client
import logging
import socket
import threading
import time
from types import SimpleNamespace

import pytest
from starlette.applications import Starlette

from latet.bridge import api
from latet.cli.main import uvicorn_server
from latet.config import Config, IdentityConfig
from latet.gateway.app import GatewayConfig, OnServer, create_app
from latet.gateway.aws import AwsCredentialStore, AwsError
from latet.gateway.sigv4 import AwsCredentials
from latet.runtime import make_runtime
from latet.server import app as server_app
from latet.server.instance import GRACEFUL_SECONDS

from ..conftest import ROOT_KEY

pytestmark = pytest.mark.e2e

BEAT = 0.1  # seconds between the bytes a hold gets here (15 on a server)
IDENTITY = "one"
URL = "https://latet.example"
HOST = {"host": "latet.example"}  # the server's own name: a space refuses any other (``LocalOnlyMiddleware``)
# Seconds the tests wait for a stop: under the instance's graceful timeout (30 s), so that a server still running then
# waits it out, the regression (which also logs "timeout graceful shutdown exceeded" and a traceback for each answer
# cut, which the tests read without a clock). Only the test marked ``timing`` bounds how long a stop takes.
JOINED = 25.0
STOPPED = 5.0  # seconds a stop with every long answer open takes at most here; it takes a few tenths


class _Instance:
    """An instance's app, as far as its stop goes, in front of one identity's space: the requests it hands the space
    are that identity's, as the server's gate says once it has checked their token."""

    def __init__(self, gateway: GatewayConfig) -> None:
        self.gateway = gateway
        self.server = SimpleNamespace(stopping=None)  # the instance's ``server.app.Server``, as far as its stop goes
        self.outer = Starlette(lifespan=self._lifespan)
        self.state = self.outer.state  # where `uvicorn_server` tells the app its uvicorn server, as ``Operations``
        self.space = None

    @contextlib.asynccontextmanager
    async def _lifespan(self, app):
        watching = server_app.watch_stopping(self.server, app)
        self.gateway.stopping = self.server.stopping  # as ``Spaces._started`` hands it to each space
        self.space = create_app(self.gateway)
        try:
            async with self.space.router.lifespan_context(self.space):
                yield
        finally:
            if watching is not None:
                watching.cancel()
                with contextlib.suppress(BaseException):
                    await watching

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            await self.outer(scope, receive, send)
            return
        scope["latet.identity"] = IDENTITY
        assert self.space is not None
        await self.space(scope, receive, send)


class _Errors(logging.Handler):
    """What uvicorn logs as an error, each record's message and traceback."""

    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self.said: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.said.append(self.format(record))


@pytest.fixture
def instance(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "SESSION_BEAT", BEAT)
    monkeypatch.setenv("LATET_ROOT_KEY", base64.b64encode(ROOT_KEY).decode())
    config = Config(identity=IdentityConfig(enabled=False))
    runtime = make_runtime(config, data=tmp_path / "data", config_file=tmp_path / "config.yaml")
    runtime.gateway.on_server = OnServer(URL, IDENTITY)
    runtime.gateway.aws = AwsCredentialStore()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    errors, logger = _Errors(), logging.getLogger("uvicorn.error")
    logger.addHandler(errors)
    app = _Instance(runtime.gateway)
    server = uvicorn_server(
        app, "127.0.0.1", port, "warning", log_config=None, timeout_graceful_shutdown=GRACEFUL_SECONDS
    )  # type: ignore[arg-type]
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.02)
    assert server.started
    running = SimpleNamespace(server=server, thread=thread, port=port, aws=runtime.gateway.aws, errors=errors.said)
    yield running
    server.should_exit = True
    thread.join(timeout=GRACEFUL_SECONDS + 10)
    logger.removeHandler(errors)
    runtime.close()


def _stopped(instance) -> float:
    """The instance told to stop, as a signal tells it: how long until it stopped (at most ``JOINED``)."""
    started = time.monotonic()
    instance.server.should_exit = True
    instance.thread.join(timeout=JOINED)
    return time.monotonic() - started


def _holds(aws: AwsCredentialStore, session: str) -> bool:
    try:
        aws.session(session)
    except AwsError:
        return False
    return True


def test_an_instance_that_stops_ends_its_spaces_aws_holds_at_once_and_keeps_their_sessions(instance):
    session = instance.aws.add_session(AwsCredentials("AKIDSESSION", "s3cr3t", "token"))
    conn = http.client.HTTPConnection("127.0.0.1", instance.port, timeout=10)
    try:
        conn.request("GET", f"/_latet/engine/v1/aws-sessions/{session}/hold", headers=HOST)
        answer = conn.getresponse()
        assert answer.status == 200 and answer.read(1) == b"\n"
        _stopped(instance)
        # Not after the instance's 30 seconds, with "timeout graceful shutdown exceeded" and the hold's traceback.
        assert not instance.thread.is_alive()
        assert instance.errors == []
        while answer.read(1) == b"\n":  # its answer ended, as an answer ends
            pass
        # Kept, for the instance the agent's requests reach next (Valkey's, on a server), until `latet claude` ends.
        assert _holds(instance.aws, session)
    finally:
        conn.close()


@pytest.mark.parametrize("route", ["stream", "approvals/stream"])
def test_an_instance_that_stops_ends_its_spaces_dashboard_streams_at_once(instance, route):
    conn = http.client.HTTPConnection("127.0.0.1", instance.port, timeout=10)
    try:
        conn.request("GET", f"/_latet/api/v1/{route}", headers=HOST)
        stream = conn.getresponse()
        assert stream.status == 200
        while not stream.readline().startswith(b"retry:"):  # its first event: the dashboard watches
            pass
        _stopped(instance)
        assert not instance.thread.is_alive()
        assert instance.errors == []
        while stream.readline():  # its stream ended: the dashboard connects again, to the next instance
            pass
    finally:
        conn.close()


@pytest.mark.timing  # a whole stop, the lifespan's end included: a loaded runner can take longer
def test_an_instance_with_its_spaces_long_answers_open_stops_well_within_its_graceful_timeout(instance):
    session = instance.aws.add_session(AwsCredentials("AKIDSESSION", "s3cr3t", "token"))
    opened = []
    try:
        for path in (f"/_latet/engine/v1/aws-sessions/{session}/hold", "/_latet/api/v1/stream"):
            conn = http.client.HTTPConnection("127.0.0.1", instance.port, timeout=10)
            opened.append(conn)
            conn.request("GET", path, headers=HOST)
            answer = conn.getresponse()
            assert answer.status == 200 and answer.read(1)  # a hold's first beat, a stream's first event
        assert _stopped(instance) < STOPPED and not instance.thread.is_alive()
        assert instance.errors == []
    finally:
        for conn in opened:
            conn.close()
