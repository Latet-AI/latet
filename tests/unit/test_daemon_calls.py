"""The command line's calls to this computer's daemon never go through a proxy, whatever HTTP_PROXY and NO_PROXY say:
the bridge token they carry would reach it."""

import contextlib
import dataclasses
import gc
import json
import socket
import subprocess
import sys
import threading
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from latet import wrappers
from latet.cli.admin import _admin
from latet.cli.rules import _known_in_vault
from latet.config import Config, data_dir, load_config, save_config
from latet.doctor.checks import _bridge_ping
from latet.service import daemon
from latet.storage.keys import load_bridge_token

from .conftest import _AGENT_VARIABLES, run_cli

DAEMON_ANSWER = {  # what each of the command line's calls reads in this computer's daemon's answer
    "name": "latet",
    "ok": True,
    "version": "test",
    "masking": True,
    "known": [],
    "surrogate": "usr_4f2a",
    "names": ["llm-acme-com"],
    "url": "http://127.0.0.1/_latet/ui/login?code=c",
}


class _Recorder:
    """A server on 127.0.0.1 that answers every request with ``DAEMON_ANSWER`` and keeps the path each asked: this
    computer's daemon, or a proxy standing by (a request sent through a proxy names its whole address)."""

    def __init__(self):
        paths = self.paths = []

        class Answer(BaseHTTPRequestHandler):
            def _answer(self):
                paths.append(self.path)
                self.rfile.read(int(self.headers.get("content-length") or 0))
                body = json.dumps(DAEMON_ANSWER).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = _answer

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Answer)
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def test_the_command_lines_calls_to_this_computers_daemon_never_go_through_a_proxy(computer, monkeypatch):
    here, proxy = _Recorder(), _Recorder()
    try:
        for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
            monkeypatch.setenv(name, proxy.url)  # a proxy that listens: urllib's own opener would send it all there
        for name in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(name, raising=False)
        config = Config(port=here.port)
        save_config(config)
        assert _admin("GET", "/_latet/admin/changes/c") == DAEMON_ANSWER
        assert _known_in_vault(["a value"]) == []
        assert _bridge_ping(here.port, load_bridge_token(data_dir()))
        assert daemon.status(here.port).running
        daemon.stop(timeout=0.1)
        assert wrappers.user_name_surrogate(config) == "usr_4f2a"
        assert wrappers.destination_for("https://llm.acme.com", "claude", config) == "llm-acme-com"
        shown = run_cli("dashboard", "--print-url")
        assert shown.exit_code == 0, shown.output
    finally:
        here.close()
        proxy.close()
    assert proxy.paths == []  # the bridge token never reached it
    asked = {
        "/_latet/admin/changes/c", "/_latet/admin/known", "/_latet/engine/v1/ping", "/_latet/health",
        "/_latet/admin/shutdown", "/_latet/admin/user-name", "/_latet/admin/destinations", "/_latet/admin/login-code",
    }  # fmt: skip
    assert asked <= set(here.paths), set(here.paths)


class _Scripted:
    """What listens on this computer's port: a daemon that answers its health, and every other call with ``status`` and
    ``body`` (or ``line``, written in place of an HTTP answer), and keeps the headers each call came with."""

    HEALTH = json.dumps({"name": "latet", "version": "test", "masking": True}).encode()

    def __init__(self, status: int, body: bytes, line: bytes | None = None, health: bytes = HEALTH):
        asked = self.asked = {}

        class Answer(BaseHTTPRequestHandler):
            def _answer(self):
                asked[self.path] = {name.lower(): value for name, value in self.headers.items()}
                self.rfile.read(int(self.headers.get("content-length") or 0))
                healthy = self.path == "/_latet/health"
                if line is not None and not healthy:
                    self.wfile.write(line)
                    return
                said = health if healthy else body
                self.send_response(200 if healthy else status)
                self.send_header("content-length", str(len(said)))
                self.end_headers()
                with contextlib.suppress(OSError):  # the caller stopped reading
                    self.wfile.write(said)

            do_GET = do_POST = _answer

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Answer)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        save_config(Config(port=self.port))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def _wrappers_call():
    try:
        return wrappers._daemon_call("/_latet/admin/destinations", {"destinations": []})
    except wrappers.DaemonError as exc:
        return str(exc), exc.status


def _dashboard() -> str:
    return run_cli("dashboard", "--print-url").output.splitlines()[0]


CALLS = {  # each of the command line's calls to this computer's daemon that carries its token
    "admin": lambda: _admin("POST", "/_latet/admin/reload"),
    "known": lambda: _known_in_vault(["a value"]),
    "ping": lambda: _bridge_ping(load_config().port, load_bridge_token(data_dir())),
    "stop": lambda: dataclasses.astuple(daemon.stop(timeout=0.1)),
    "user name": wrappers.user_name_surrogate,
    "wrappers": _wrappers_call,
    "dashboard": _dashboard,
}
GIVEN = {"ok": True, "known": [True], "surrogate": "usr_4f2a", "url": "http://127.0.0.1/_latet/ui/login?code=c"}
REFUSED = {"error": "below the floor", "reason": "below_floor", "floor": ["profile: from max to balanced"]}
NOT_REACHED = "Could not reach the dashboard: "


@pytest.mark.parametrize(
    ("status", "body", "said"),
    [
        (
            200,
            json.dumps(GIVEN).encode(),
            {
                "admin": GIVEN,
                "known": [True],
                "ping": True,
                "stop": (False, False),
                "user name": "usr_4f2a",
                "wrappers": GIVEN,
                "dashboard": GIVEN["url"],
            },
        ),
        (
            409,
            json.dumps(REFUSED).encode(),
            {
                "admin": {**REFUSED, "status": 409},
                "known": None,
                "ping": False,
                "stop": (False, True),
                "user name": None,
                "wrappers": ("below the floor", 409),
                "dashboard": f"{NOT_REACHED}HTTPError",
            },
        ),
        (
            500,
            b"<h1>Oops</h1>",
            {
                "admin": {"error": "HTTP 500", "status": 500},
                "known": None,
                "ping": False,
                "stop": (False, True),
                "user name": None,
                "wrappers": ("Internal Server Error", 500),
                "dashboard": f"{NOT_REACHED}HTTPError",
            },
        ),
        (
            200,
            b"<h1>Hello</h1>",
            {
                "admin": None,
                "known": None,
                "ping": False,
                "stop": (False, False),
                "user name": None,
                "wrappers": ("the daemon did not answer (JSONDecodeError)", None),
                "dashboard": f"{NOT_REACHED}JSONDecodeError",
            },
        ),
    ],
    ids=["given", "refused", "refused-by-another-program", "answered-by-another-program"],
)
def test_each_of_the_command_lines_calls_says_what_the_daemon_answered(computer, status, body, said):
    with _Scripted(status, body):
        assert {name: call() for name, call in CALLS.items()} == said


def test_each_of_the_command_lines_calls_says_that_nothing_answers(computer, monkeypatch):
    save_config(Config(port=_free_port()))
    monkeypatch.setattr(daemon, "start", lambda: daemon.Status(False))
    assert {name: call() for name, call in CALLS.items() if name != "dashboard"} == {
        "admin": None,
        "known": None,
        "ping": False,
        "stop": (True, False),
        "user name": None,
        "wrappers": ("the daemon did not answer (URLError)", None),
    }


TOO_LONG = json.dumps({**GIVEN, "error": "x" * (33 * 1024 * 1024)}).encode()


def test_no_call_reads_an_answer_without_end(computer):
    """What listens on the port may be another program, which sends for as long as it is read."""
    with _Scripted(200, TOO_LONG):
        said = {name: call() for name, call in CALLS.items()}
    assert said == {
        "admin": None,
        "known": None,
        "ping": False,
        "stop": (False, False),
        "user name": None,
        "wrappers": ("the daemon did not answer (ValueError)", None),
        "dashboard": f"{NOT_REACHED}ValueError",
    }
    with _Scripted(500, TOO_LONG):
        assert _admin("GET", "/_latet/admin/repositories") == {"error": "HTTP 500", "status": 500}
        assert _wrappers_call() == ("Internal Server Error", 500)
    with _Scripted(200, b"{}", health=json.dumps({"name": "latet", "version": "x" * (33 * 1024 * 1024)}).encode()):
        assert daemon.status().running is False


def test_a_call_stops_reading_at_its_bound(computer):
    sent, end = 0, 64 * 1024 * 1024

    def sends_while_it_is_read():
        nonlocal sent
        connection, _ = listening.accept()
        with connection, contextlib.suppress(OSError):
            connection.recv(65536)
            connection.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
            while sent < end:
                connection.sendall(bytes(65536))
                sent += 65536

    with socket.create_server(("127.0.0.1", 0)) as listening:
        sending = threading.Thread(target=sends_while_it_is_read, daemon=True)
        sending.start()
        address = f"http://127.0.0.1:{listening.getsockname()[1]}"
        with pytest.raises(daemon.CallError):
            daemon.call("GET", "/asked", timeout=10, address=address, token="t", most=1024 * 1024)
        sending.join(10)
    assert not sending.is_alive() and sent < end


def test_a_launcher_s_calls_read_less_than_the_others(computer):
    """A MiB, as its answers are short; an answer of the dashboard's own may be longer."""
    with _Scripted(200, json.dumps({**GIVEN, "more": "x" * (2 * 1024 * 1024)}).encode()):
        assert _wrappers_call() == ("the daemon did not answer (ValueError)", None)
        assert wrappers.user_name_surrogate() is None
        assert (_admin("GET", "/_latet/admin/repositories") or {}).get("ok") is True


def test_a_call_goes_to_the_address_it_is_given_with_the_token_it_is_given(computer):
    with _Scripted(200, b'{"ok": true}') as here:
        save_config(Config(port=_free_port()))
        address = f"http://127.0.0.1:{here.port}"
        assert daemon.call("GET", "/asked", timeout=5, address=address, token="another") == {"ok": True}
    assert here.asked["/asked"]["x-latet-token"] == "another" != load_bridge_token(data_dir())


@pytest.mark.parametrize("status", [200, 500])
def test_an_answer_that_is_no_object_is_none_of_the_daemons(computer, status):
    with _Scripted(status, b'["latet"]'):
        said = {name: call() for name, call in CALLS.items() if name != "dashboard"}
    assert said == {
        "admin": None if status == 200 else {"error": "HTTP 500", "status": 500},
        "known": None,
        "ping": False,
        "stop": (False, status == 500),
        "user name": None,
        "wrappers": ("the daemon did not answer (ValueError)", None)
        if status == 200
        else ("Internal Server Error", 500),
    }


def test_an_empty_answer_is_no_answer(computer):
    """Cut before its first byte, or another program's: `latet reload` would say that the rules were reloaded."""
    with _Scripted(200, b""):
        said = {name: call() for name, call in CALLS.items()}
    assert said == {
        "admin": None,
        "known": None,
        "ping": False,
        "stop": (False, False),
        "user name": None,
        "wrappers": ("the daemon did not answer (ValueError)", None),
        "dashboard": f"{NOT_REACHED}ValueError",
    }


def test_a_program_that_speaks_no_http_on_the_port_did_not_answer(computer):
    with _Scripted(200, b"", line=b"220 mail.example.com ESMTP\r\n\r\n"):
        said = {name: call() for name, call in CALLS.items() if name != "dashboard"}
    assert said == {
        "admin": None,
        "known": None,
        "ping": False,
        "stop": (False, False),
        "user name": None,
        "wrappers": ("the daemon did not answer (BadStatusLine)", None),
    }


def test_settings_that_cannot_be_read_are_never_taken_for_a_daemon_that_does_not_answer(computer):
    from latet.config import ConfigError, config_path

    config_path().parent.mkdir(parents=True, exist_ok=True)
    config_path().write_text("port: [5283\n", "utf-8")
    for name in ("admin", "known", "user name", "wrappers", "stop"):
        with pytest.raises(ConfigError):
            CALLS[name]()


def test_every_call_says_a_command_asks_and_which_agent_runs_it(computer, monkeypatch):
    for marker in _AGENT_VARIABLES:
        monkeypatch.delenv(marker, raising=False)
    monkeypatch.setenv("AGENT", "\N{HIRAGANA LETTER NO}aider\nx-other: 1")  # what a header cannot hold is left out
    with _Scripted(200, json.dumps(GIVEN).encode()) as here:
        said = {name: call() for name, call in CALLS.items()}
    assert said["admin"] == said["wrappers"] == GIVEN and said["dashboard"] == GIVEN["url"]
    health = here.asked.pop("/_latet/health")
    assert "x-latet-token" not in health  # asked before it is known to be Latet
    assert len(here.asked) == 7
    for path, headers in here.asked.items():
        assert headers["x-latet-token"] == load_bridge_token(data_dir()), path
        assert (headers["x-latet-command"], headers["x-latet-agent"]) == ("1", "aiderx-other: 1"), path


class _Answering:
    """A server on 127.0.0.1 that answers ``/_latet/health`` with ``health`` and the shutdown with ``shutdown``, and
    goes on answering whatever it is asked: another data folder's Latet, or a daemon that does not exit."""

    def __init__(self, health, shutdown: int):
        class Answer(BaseHTTPRequestHandler):
            def _answer(self, status: int, body: bytes) -> None:
                self.rfile.read(int(self.headers.get("content-length") or 0))
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self._answer(200, json.dumps(health).encode())

            def do_POST(self):
                self._answer(shutdown, b'{"stopping": true}' if shutdown == 200 else b'{"error": "unauthorized"}')

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Answer)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def program():
    """A process of its own that waits a minute, ended at the end: what a PID in ``daemon.pid`` may name."""
    started = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    yield started
    started.kill()
    started.wait(30)


def _on_the_port(health, shutdown: int):
    answering = _Answering(health, shutdown)
    save_config(Config(port=answering.port))
    data_dir().mkdir(parents=True, exist_ok=True)
    return answering


def test_a_stop_refused_by_what_answers_on_the_port_ends_no_process_and_keeps_the_pid_file(computer, program):
    """Another data folder's Latet answers there and refuses this one's token, while ``daemon.pid`` was left by a daemon
    of this folder that ended long ago, its PID now another program's: that program is never ended."""
    from latet.service import daemon

    answering = _on_the_port({"name": "latet", "version": "other"}, 401)
    try:
        (data_dir() / daemon.PID_FILE).write_text(str(program.pid))
        assert daemon.stop(timeout=0.3) == daemon.Stopped(False, refused=True)
        assert program.poll() is None
        assert (data_dir() / daemon.PID_FILE).read_text() == str(program.pid)
    finally:
        answering.close()


def test_latet_stop_refused_there_says_that_what_answers_on_the_port_refused_this_folder_s_token(computer):
    """Not "Latet is still running", which `latet stop` again would not change: what answers there is another folder's
    Latet, or another program, and nothing was stopped."""
    from typer.testing import CliRunner

    from latet.cli.main import app

    answering = _on_the_port({"name": "latet", "version": "other"}, 401)
    try:
        result = CliRunner().invoke(app, ["stop"])
    finally:
        answering.close()
    assert result.exit_code == 1
    assert f"127.0.0.1:{answering.port} refused this data folder's token" in result.output
    assert "nothing was stopped" in result.output and "still running" not in result.output


def test_a_daemon_that_accepts_the_stop_and_does_not_exit_is_ended_by_its_pid(computer, program):
    from latet.service import daemon

    answering = _on_the_port({"name": "latet", "version": "test"}, 200)
    try:
        (data_dir() / daemon.PID_FILE).write_text(str(program.pid))
        daemon.stop(timeout=0.3)
        assert program.wait(30) is not None
    finally:
        answering.close()


@pytest.mark.parametrize("health", [{"ok": True}, {"name": "another", "version": "1"}, ["latet"]])
def test_a_program_that_is_not_latet_answering_the_health_path_is_no_daemon_running(computer, health):
    from latet.service import daemon

    answering = _on_the_port(health, 401)
    try:
        assert daemon.status(answering.port).running is False
    finally:
        answering.close()


def test_the_daemon_s_output_file_is_closed_by_the_command_that_starts_it(computer, monkeypatch):
    """The daemon writes to ``logs/daemon.out``; the command that started it keeps no handle on it."""
    from latet.service import daemon, ports

    monkeypatch.setattr(ports, "probe", lambda port: SimpleNamespace(usable=True, reason=None))
    monkeypatch.setattr(daemon, "_daemon_command", lambda: [sys.executable, "-c", "pass"])
    save_config(Config(port=_free_port()))
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        daemon.start(wait=0)
        gc.collect()
    left = [str(w.message) for w in seen if issubclass(w.category, ResourceWarning) and "daemon.out" in str(w.message)]
    assert left == []


def _free_port() -> int:
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]
