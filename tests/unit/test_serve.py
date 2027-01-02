"""The uvicorn settings `latet serve`, the daemon and the tutorial's sandbox share: one helper makes the server, so
they cannot drift apart. The app is told its server (what `POST end` and the shutdown route stop)."""

import asyncio
import logging
import os
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn
from starlette.applications import Starlette

from latet.cli import main as cli_main
from latet.cli.main import run_server, uvicorn_server
from latet.server.logs import RequestLog, TextFormatter, saved
from latet.service import ports


def test_the_server_has_the_gateways_settings():
    application = Starlette()
    server = uvicorn_server(application, "127.0.0.1", 6699, "warning", log_config=None)
    config = server.config
    assert (config.host, config.port, config.log_level) == ("127.0.0.1", 6699, "warning")
    assert config.ws == "websockets-sansio" and config.ws_per_message_deflate is True
    assert config.ws_max_size == 64 * 1024 * 1024
    assert config.timeout_keep_alive == 75 and config.timeout_graceful_shutdown == 3
    assert config.log_config is None  # the caller logs (the daemon to a file, the tutorial to its folder)
    assert application.state.server is server


def test_serve_and_the_daemon_make_their_server_with_it(tmp_path, monkeypatch):
    """Both log as a server's instance does: one line per request (``RequestLog``, outermost), uvicorn's access lines
    off and its logging left alone; `latet serve` sets a server's own up on the console, the daemon its own before."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    free = sock.getsockname()[1]
    sock.close()
    made, logged = [], []

    def fake(application, host, port, log_level="info", log_config="default", **settings):
        assert callable(settings.pop("listening"))  # what writes daemon.pid
        made.append((host, port, log_level, log_config, settings, application.user_middleware[0].cls))
        logged.append([type(handler.formatter) for handler in logging.getLogger().handlers])
        return SimpleNamespace(run=lambda: None)

    monkeypatch.setenv("LATET_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("LATET_HOST", raising=False)
    monkeypatch.setattr(cli_main, "uvicorn_server", fake)
    # A server made any other way would run for good: fail instead.
    monkeypatch.setattr(uvicorn.Server, "run", lambda self, sockets=None: pytest.fail("a server of its own was run"))
    monkeypatch.setattr(ports, "probe", lambda port: ports.PortState(port, True, "free"))
    with saved():
        run_server(port=free)  # latet serve
        run_server(port=free, log_config=None, log_level="warning")  # as the daemon passes its own
    assert made == [("127.0.0.1", free, None, None, {"access_log": False}, RequestLog)] * 2
    assert logged[0] == [TextFormatter]  # a server's writer, on the console


@pytest.mark.parametrize("level", ["trace", "critical", "loud"])
def test_serve_refuses_a_level_a_servers_log_does_not_take(level, monkeypatch, capsys):
    monkeypatch.setattr(cli_main, "uvicorn_server", lambda *args, **kwargs: pytest.fail("a server was made"))
    with pytest.raises(SystemExit) as refused:
        run_server(log_level=level)
    assert refused.value.code == 2 and "debug, info, warning or error" in capsys.readouterr().err


def test_the_daemon_leaves_a_port_latet_already_runs_on_without_failing(monkeypatch):
    """launchd and systemd start the daemon again when it fails: one that found Latet running there (a daemon another
    start made) was started again every few seconds for good. `latet serve` still fails there."""
    from latet.service import daemon

    monkeypatch.delenv("LATET_HOST", raising=False)
    monkeypatch.setattr(daemon, "configure_file_logging", lambda: None)
    monkeypatch.setattr(ports, "probe", lambda port: ports.PortState(port, True, "latet"))
    monkeypatch.setattr(cli_main, "uvicorn_server", lambda *args, **kwargs: pytest.fail("a second server was made"))
    with pytest.raises(SystemExit) as background:
        daemon.main()
    with pytest.raises(SystemExit) as foreground:
        run_server()  # latet serve
    # Windows starts it once, at login (the Run key), and restarts nothing: there it is as it was.
    assert (background.value.code, foreground.value.code) == (1 if os.name == "nt" else 0, 1)


def test_the_daemon_still_fails_on_a_port_another_program_holds(monkeypatch):
    from latet.service import daemon

    monkeypatch.delenv("LATET_HOST", raising=False)
    monkeypatch.setattr(daemon, "configure_file_logging", lambda: None)
    monkeypatch.setattr(ports, "probe", lambda port: ports.PortState(port, False, "in use by another program"))
    with pytest.raises(SystemExit) as background:
        daemon.main()
    assert background.value.code == 1  # started again until the port is free, as before


def test_the_server_takes_a_certificate_for_https(tmp_path):
    server = uvicorn_server(Starlette(), "127.0.0.1", 6699, tls=(tmp_path / "server.crt", tmp_path / "server.key"))
    assert (server.config.ssl_certfile, server.config.ssl_keyfile) == (
        str(tmp_path / "server.crt"), str(tmp_path / "server.key"),
    )  # fmt: skip


def test_the_server_believes_forwarded_headers_from_the_proxys_address_alone(monkeypatch):
    # uvicorn's own variable, which the proxies' addresses of a Latet server are never read from
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "*")
    server = uvicorn_server(Starlette(), "127.0.0.1", 6699, forwarded_allow_ips="10.0.5.2")
    assert server.config.proxy_headers and server.config.forwarded_allow_ips == "10.0.5.2"


def test_a_latet_servers_instance_bounds_its_websockets_and_waits_for_its_requests_when_it_stops():
    server = uvicorn_server(
        Starlette(), "0.0.0.0", 5283, None, log_config=None, ws_max_size=8 * 1024 * 1024,
        timeout_graceful_shutdown=30, access_log=False,
    )  # fmt: skip
    config = server.config
    assert config.ws_max_size == 8 * 1024 * 1024  # a message once inflated, as max_request_mb bounds a body
    assert config.timeout_graceful_shutdown == 30  # a rolling restart: what is under way ends first
    assert config.log_level is None and config.access_log is False and config.log_config is None  # the server's log
    assert config.limit_concurrency is None  # a process-wide count would let any client refuse everyone


@pytest.fixture
def daemon_pid(tmp_path, monkeypatch):
    """``daemon.pid`` in a data folder of the test's own, with no root key looked for on this computer."""
    monkeypatch.setenv("LATET_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("LATET_CONFIG", str(tmp_path / "config.yaml"))
    monkeypatch.setenv("LATET_KEYRING", "off")
    monkeypatch.delenv("LATET_HOST", raising=False)
    (tmp_path / "data").mkdir()
    return tmp_path / "data" / "daemon.pid"


def test_a_latet_that_finds_its_port_taken_as_it_listens_leaves_the_other_ones_pid(daemon_pid, monkeypatch):
    """Two started together both find the port free: the one that cannot listen ends, and the file goes on naming the
    one that serves, whose number `latet stop` and an upgrade need."""
    monkeypatch.setattr(ports, "probe", lambda port: ports.PortState(port, True, "free"))  # as it was a moment ago
    written = []
    real = Path.write_text
    monkeypatch.setattr(Path, "write_text", lambda self, *a, **k: written.append(self.name) or real(self, *a, **k))
    with socket.socket() as other, saved():
        other.bind(("127.0.0.1", 0))
        other.listen()
        real(daemon_pid, "4242")
        with pytest.raises(SystemExit) as ended:
            run_server(port=other.getsockname()[1])
    assert ended.value.code not in (0, None)
    assert daemon_pid.read_text() == "4242" and "daemon.pid" not in written


def test_daemon_pid_is_written_once_latet_listens_and_goes_with_it(daemon_pid, monkeypatch):
    """Who waits for the daemon reads the number once it answers: it is there by then, and before it the file still
    says what it said."""
    from latet.service import daemon

    seen: dict[str, object] = {}
    startup = uvicorn.Server.startup

    async def watched(self, sockets=None):
        seen["before"] = daemon_pid.exists()
        await startup(self, sockets=sockets)

    async def answering(self):
        seen["status"] = await asyncio.to_thread(daemon.status, self.config.port)

    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    monkeypatch.setattr(uvicorn.Server, "startup", watched)
    monkeypatch.setattr(uvicorn.Server, "main_loop", answering)
    with saved():
        run_server(port=port)
    status = seen["status"]
    assert seen["before"] is False and isinstance(status, daemon.Status)
    assert status.running and status.pid == os.getpid() and not daemon_pid.exists()


def test_the_pid_of_a_latet_that_began_to_listen_while_it_was_asked_is_its_own(daemon_pid, monkeypatch):
    """The file read before the answer may name a Latet that ended, or none."""
    from latet.service import daemon

    daemon_pid.write_text("4242")

    class Health:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def read(self, most):
            daemon_pid.write_text("77")
            return b'{"name": "latet", "version": "1"}'

    monkeypatch.setattr(daemon, "local_urlopen", lambda request, timeout: Health())
    with socket.create_server(("127.0.0.1", 0)) as listening:
        current = daemon.status(listening.getsockname()[1])
    assert current.running and current.pid == 77
