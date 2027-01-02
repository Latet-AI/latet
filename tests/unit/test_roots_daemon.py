"""The daemon an earlier `sudo` started, root's still once its folder is the person's again: `latet start`, the agents'
commands and the dashboard put the person's own in its place. The daemons here are processes that answer as Latet's
does (its health, its shutdown with the folder's token), and root's is the one ``daemon.roots_own`` is told is."""

from __future__ import annotations

import contextlib
import errno
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from latet import wrappers
from latet.cli import admin
from latet.cli.main import app
from latet.config import Config, save_config
from latet.service import daemon

# A daemon: says it started, listens after a moment, answers its health, and ends at a shutdown with the folder's token,
# unless it is told otherwise: "stays" takes the shutdown and goes on, "busy=N" answers nothing for N seconds from it
# and takes it a second after, "lingers=N" closes its port at once and ends N seconds later. Says it ended.
_DAEMON = """
import contextlib, json, os, pathlib, socketserver, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
data, port = pathlib.Path(sys.argv[1]), int(sys.argv[2])
how, _, seconds = (sys.argv[3:] or [""])[0].partition("=")
free = threading.Event()
free.set()
def said(name):
    with (data / name).open("a") as out:
        out.write(f"{os.getpid()}\\n")
    with (data / "events").open("a") as out:
        out.write(f"{name}\\n")
said("started")
time.sleep(0.5)
class Answer(BaseHTTPRequestHandler):
    def say(self, code, body):
        raw = json.dumps(body).encode()
        self.send_response(code); self.send_header("content-length", str(len(raw))); self.end_headers()
        self.wfile.write(raw)
    def do_GET(self):
        free.wait()
        if self.path.endswith("/ping"):
            ours = self.headers.get("x-latet-token") == (data / "bridge.token").read_text()
            return self.say(200 if ours else 401, {"ok": ours})
        self.say(200, {"name": "latet", "version": "test"})
    def do_POST(self):
        if self.headers.get("x-latet-token") != (data / "bridge.token").read_text():
            return self.say(401, {})
        if how == "busy":
            if free.is_set():
                free.clear()
                time.sleep(float(seconds))
                free.set()
            free.wait()
            time.sleep(1)
        with contextlib.suppress(OSError):  # who asked may have given up
            self.say(200, {})
        if how != "stays":
            threading.Thread(target=self.server.shutdown).start()
    def log_message(self, *args):
        pass
class Server(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"
    def server_bind(self):  # HTTPServer's asks for the address's name too, for which macOS may take 35 seconds
        socketserver.TCPServer.server_bind(self)
server = Server(("127.0.0.1", port), Answer)
(data / "daemon.pid").write_text(str(os.getpid()))
server.serve_forever(0.05)
server.server_close()
time.sleep(float(seconds) if how == "lingers" else 0)
said("ended")
"""
# A command of the person's in a process of its own: what it goes on with, and what it says.
_COMMAND = """
import json, os, pathlib, sys
from latet.service import daemon
data = pathlib.Path(sys.argv[1])
daemon.roots_own = lambda pid: str(pid) == (data / "roots").read_text()
daemon._latet_of_roots = lambda pid: 0.0 if daemon.roots_own(pid) else None
daemon._not_roots = lambda port: False  # the test's own account listens there
daemon._daemon_command = lambda: [sys.executable, str(data / "daemon.py"), str(data), sys.argv[2]]
current, said = daemon.start_own()
print(json.dumps([current.running, current.pid, said]))
"""


class _Computer:
    def __init__(self, data: Path, port: int) -> None:
        self.data, self.port = data, port
        self.root = 0
        self.wrote = True  # root's process is older than daemon.pid
        self.holder = "root"  # whose the process that listens on the port is shown to be
        self.others: list[subprocess.Popen] = []

    def roots(self, *more: str) -> int:
        """Root's daemon, started and answering."""
        command = [sys.executable, str(self.data / "daemon.py"), str(self.data), str(self.port), *more]
        process = subprocess.Popen(command)
        threading.Thread(target=process.wait, daemon=True).start()  # a process that ended is gone, as root's would be
        deadline = time.monotonic() + 30
        while not daemon.status().running and time.monotonic() < deadline:
            time.sleep(0.05)
        self.root = daemon.status().pid or 0  # on Windows a virtual environment's python starts another
        (self.data / "roots").write_text(str(self.root))
        return self.root

    def names_another(self) -> int:
        """``daemon.pid`` names a process that is not on the port, a Latet of root's: its pid."""
        self.others.append(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"]))
        self.root = self.others[-1].pid
        (self.data / "daemon.pid").write_text(str(self.root))
        return self.root

    def moved(self, monkeypatch) -> None:
        """Another port in config.yaml, where the person's own would listen."""
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            self.port = free.getsockname()[1]
        save_config(Config(port=self.port))
        command = [sys.executable, str(self.data / "daemon.py"), str(self.data), str(self.port)]
        monkeypatch.setattr(daemon, "_daemon_command", lambda: command)

    def started(self) -> list[int]:
        return self._said("started")

    def still_there(self) -> list[int]:
        """The daemons that have not said they ended: of those that did, the system may have given the number out."""
        ended = self._said("ended")
        return [pid for pid in self._said("started") if pid not in ended]

    def _said(self, name: str) -> list[int]:
        said = self.data / name
        return [int(line) for line in said.read_text().split()] if said.exists() else []

    def events(self) -> list[str]:
        return (self.data / "events").read_text().split()


@pytest.fixture
def computer(monkeypatch, tmp_path):
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("LATET_DATA_DIR", str(data))
    monkeypatch.setenv("LATET_CONFIG", str(tmp_path / "config.yaml"))
    monkeypatch.setenv("LATET_KEYRING", "off")
    monkeypatch.delenv("LATET_PORT", raising=False)
    monkeypatch.delenv("LATET_BRIDGE_TOKEN", raising=False)
    save_config(Config(port=port))
    (data / "bridge.token").write_text("the-token")
    (data / "daemon.py").write_text(_DAEMON)
    (data / "command.py").write_text(_COMMAND)
    found = _Computer(data, port)
    monkeypatch.setattr(
        daemon, "_latet_of_roots", lambda pid: 0.0 if pid and pid == found.root else None, raising=False
    )
    monkeypatch.setattr(daemon, "roots_own", lambda pid: bool(pid) and pid == found.root and found.wrote)
    monkeypatch.setattr(daemon, "_not_roots", lambda port: found.holder != "root", raising=False)
    monkeypatch.setattr(
        daemon, "_daemon_command", lambda: [sys.executable, str(data / "daemon.py"), str(data), str(port)]
    )
    yield found
    for process in found.others:
        process.kill()
        process.wait()
    for pid in found.still_there():
        with contextlib.suppress(OSError):
            os.kill(pid, 9)


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_latet_start_puts_the_persons_own_in_the_place_of_roots(computer):
    root = computer.roots()
    result = CliRunner().invoke(app, ["start"])
    assert result.exit_code == 0, result.output
    own = daemon.status()
    assert own.running and own.pid != root and computer.started() == [root, own.pid]
    said = _flat(result.stderr)
    assert "root's" in said and "`sudo`" in said and "under way in other windows were cut" in said
    assert len(result.stderr.strip().splitlines()) == 1
    again = CliRunner().invoke(app, ["start"])
    assert again.exit_code == 0 and again.stderr == "" and daemon.status().pid == own.pid


def test_an_agents_command_and_the_dashboard_do_it_too(computer):
    from latet.cli.main import _ensure_daemon

    root = computer.roots()
    _ensure_daemon()
    assert daemon.status().pid not in (None, root)


def test_a_start_that_does_not_wait_goes_on_with_roots(computer):
    root = computer.roots()
    result = CliRunner().invoke(app, ["start", "--no-wait"])
    assert result.exit_code == 0 and daemon.status().pid == root and computer.started() == [root]


@pytest.mark.skipif(os.name == "nt", reason="no daemon is root's on Windows, where a start waits for no other")
def test_two_commands_at_once_end_roots_alone_and_go_on_with_the_same_daemon(computer):
    root = computer.roots()
    command = [sys.executable, str(computer.data / "command.py"), str(computer.data), str(computer.port)]
    both = [subprocess.Popen(command, stdout=subprocess.PIPE, text=True) for _ in range(2)]
    answers = [json.loads(each.communicate(timeout=120)[0].splitlines()[-1]) for each in both]
    own = daemon.status().pid
    assert computer.started() == [root, own]
    assert [answer[:2] for answer in answers] == [[True, own]] * 2
    assert sorted(answer[2] is None for answer in answers) == [False, True]  # said by the one that did it


@pytest.mark.skipif(os.name == "nt", reason="a start waits for no other on Windows")
def test_two_commands_at_once_where_no_daemon_runs_start_one(computer):
    """Without a turn each starts a daemon of its own, and one of the two finds the port taken."""
    (computer.data / "roots").write_text("0")
    command = [sys.executable, str(computer.data / "command.py"), str(computer.data), str(computer.port)]
    both = [subprocess.Popen(command, stdout=subprocess.PIPE, text=True) for _ in range(2)]
    answers = [json.loads(each.communicate(timeout=120)[0].splitlines()[-1]) for each in both]
    assert computer.started() == [daemon.status().pid]
    assert answers == [[True, daemon.status().pid, None]] * 2


def test_a_command_that_cannot_have_its_turn_never_ends_roots_and_says_what_does(computer, monkeypatch):
    """Two that end root's at once may end each other's new daemon."""
    from latet.storage import upgrade_copies

    def refused(path, wait):
        raise upgrade_copies.CopyError("held")

    root = computer.roots()
    monkeypatch.setattr(upgrade_copies, "file_held", refused)
    result = CliRunner().invoke(app, ["start"])
    assert result.exit_code == 0 and daemon.status().pid == root and computer.events() == ["started"]
    assert f"`sudo kill {root}`" in result.stderr


@pytest.mark.skipif(os.name == "nt", reason="a start takes no lock on Windows")
def test_a_start_on_a_disk_that_takes_no_locks_does_not_wait_for_one(computer, monkeypatch):
    import fcntl

    def refused(*args):
        raise OSError(errno.ENOLCK, "No locks available")

    monkeypatch.setattr(fcntl, "flock", refused)
    monkeypatch.setattr(daemon, "_START_WAIT", 20.0)
    began = time.monotonic()
    current, said = daemon.start_own()
    assert current.running and said is None and time.monotonic() - began < 15


def test_roots_process_has_ended_before_the_persons_own_starts(computer):
    """Its port closes first, while it still writes its vault and history."""
    computer.roots("lingers=2")
    current, said = daemon.start_own()
    assert current.running and said is not None and "took the place" in said
    assert computer.events() == ["started", "ended", "started"]


def test_roots_process_that_stays_with_its_port_closed_does_not_keep_the_persons_own_from_starting(
    computer, monkeypatch
):
    root = computer.roots("lingers=60")
    monkeypatch.setattr(daemon, "wait_exit", lambda pid, real=daemon.wait_exit: real(pid, 0.5))
    current, said = daemon.start_own()
    assert current.running and current.pid == computer.started()[1] != root
    assert said is not None and "took the place" not in said and "still runs" in said
    assert f"`sudo kill {root}` ends it" in said


def test_roots_daemon_that_takes_its_end_late_is_waited_for(computer):
    """One that loads a model answers nothing for a while, then does what it was asked: taken for one that goes on, it
    would leave the agents with no daemon at all."""
    root = computer.roots("busy=6")
    result = CliRunner().invoke(app, ["start"])
    assert result.exit_code == 0, result.output
    assert daemon.status().running and daemon.status().pid != root
    assert computer.events() == ["started", "ended", "started"]
    assert "took the place" in _flat(result.stderr) and "goes on" not in result.stderr


def test_roots_daemon_that_has_not_ended_yet_is_never_taken_for_another_program(computer, monkeypatch):
    """Whose agents would then be moved to another port, for a port that is free a moment later."""
    root = computer.roots("busy=60")
    _gives_up_soon(monkeypatch)
    monkeypatch.setattr(daemon, "wait_exit", lambda pid, real=daemon.wait_exit: real(pid, 0.5))
    for command in (["start"], ["start"], ["start", "--no-wait"]):  # asked to end at the first
        result = CliRunner().invoke(app, command)
        assert result.exit_code == 1 and computer.events() == ["started"]
        assert f"`sudo kill {root}` ends it, and then `latet start` starts your own" in _flat(result.stderr)
        assert "another program" not in result.output and "global-install" not in result.output
        assert "goes on" not in result.output and len(result.output.strip().splitlines()) == 1


@pytest.mark.parametrize("found", ["nothing", "no-key", "a-thing-of-roots"])
@pytest.mark.parametrize("why", ["port-changed", "pid-taken-again"])
def test_root_process_that_is_not_on_this_port_neither_delays_the_persons_own_nor_is_named(
    computer, monkeypatch, why, found
):
    """Root's on the port config.yaml had before, or a Latet of root's own, in root's home, that took the number."""

    def asked(*args, **kwargs):
        raise AssertionError("root's process was asked to end, or waited for")

    if why == "port-changed":
        computer.roots()
        computer.moved(monkeypatch)
    else:
        computer.names_another()
        computer.wrote = False
    if found == "no-key":
        monkeypatch.delenv("LATET_ROOT_KEY", raising=False)
        (computer.data / "latet.db").write_bytes(b"")
    elif found == "a-thing-of-roots":
        monkeypatch.setattr(daemon.sudo, "left_in", lambda path: "/home/tom/x is root's")
    monkeypatch.setattr(daemon, "stop", asked)
    monkeypatch.setattr(daemon, "wait_exit", asked)
    result = CliRunner().invoke(app, ["start"])
    assert result.exit_code == 0, result.output
    if why == "port-changed":  # root's has the vault open too, and this is the last time the file names it
        assert "still runs" in result.stderr and f"`sudo kill {computer.root}` ends it" in result.stderr
        assert len(result.stderr.strip().splitlines()) == 1 and "took the place" not in result.stderr
    else:
        assert result.stderr == ""
    own = daemon.status()
    assert own.running and own.pid == computer.started()[-1] != computer.root
    assert "ended" not in computer.events()


@pytest.mark.parametrize("answers", [False, True], ids=["silent", "a-latet"])
def test_what_is_not_shown_to_be_roots_daemon_is_neither_waited_for_nor_named(computer, monkeypatch, answers):
    """``daemon.pid`` names a Latet of root's, and another account's program has the port: one that is silent, or the
    Latet of another person, or of another data folder."""
    computer.names_another()
    computer.holder = "ann"
    monkeypatch.setattr(daemon, "wait_exit", lambda pid: pytest.fail("waited for"))
    with _answering(computer.port, b'HTTP/1.0 200 OK\r\n\r\n{"name": "latet", "version": "x"}' if answers else None):
        if not answers:
            _gives_up_soon(monkeypatch)
        for command in (["start"], ["status"]):
            result = CliRunner().invoke(app, command)
            assert "root" not in result.output and "sudo" not in result.output, result.output
            assert (result.exit_code == 0) is answers


@pytest.mark.parametrize(
    ("platform", "look"), [("linux", "sudo ss -ltnp 'sport = :"), ("darwin", "sudo lsof -nP -iTCP:")]
)
def test_where_it_is_not_known_whose_the_silent_process_is_no_pid_is_named(computer, monkeypatch, platform, look):
    """Root's Latet of the number in ``daemon.pid`` may be the one on the port, busy, or started after the file."""
    named = computer.names_another()
    computer.wrote = False
    monkeypatch.setattr(daemon, "wait_exit", lambda pid: pytest.fail("waited for"))
    _gives_up_soon(monkeypatch)
    monkeypatch.setattr(daemon, "sys", SimpleNamespace(platform=platform))
    with _answering(computer.port, None):
        for command in (["start"], ["start", "--no-wait"]):
            result = CliRunner().invoke(app, command)
            said = _flat(result.stderr)
            assert result.exit_code == 1 and "sudo kill" not in said and str(named) not in said
            assert "root's Latet" in said and "or another program" in said and f"`{look}{computer.port}" in said


def test_roots_daemon_is_known_by_this_folders_token_where_the_clock_says_otherwise(computer):
    """A clock put right after it started makes it look younger than the file it wrote."""
    root = computer.roots()
    computer.wrote = False
    assert "root's" in CliRunner().invoke(app, ["status"]).output
    current, said = daemon.start_own()
    assert current.running and current.pid != root and said is not None and "took the place" in said


def test_a_latet_that_refuses_the_token_is_not_roots_for_a_number_alone(computer, monkeypatch):
    computer.roots()
    computer.wrote = False
    monkeypatch.setenv("LATET_BRIDGE_TOKEN", "another")
    for command in (["start"], ["status"], ["stop"]):
        assert "root's" not in CliRunner().invoke(app, command).output


def test_where_the_persons_own_does_not_answer_roots_process_on_another_port_is_not_named(computer, monkeypatch):
    computer.names_another()
    monkeypatch.setattr(daemon, "_daemon_command", lambda: [sys.executable, "-c", "import time; time.sleep(5)"])
    monkeypatch.setattr(daemon, "start", lambda slow, real=daemon.start: real(wait=0.5, patience=0.5))
    result = CliRunner().invoke(app, ["start"])
    assert result.exit_code == 1 and "did not answer in time" in result.output and "sudo" not in result.output


def _gives_up_soon(monkeypatch) -> None:
    """A call of the command line's waits 0.4 s, for what gives no answer at all: an answer may take longer."""
    monkeypatch.setattr(daemon, "local_urlopen", lambda request, timeout, real=daemon.local_urlopen: real(request, 0.4))


@contextlib.contextmanager
def _answering(port: int, answer: bytes | None):
    """A program on ``port`` that answers each connection with ``answer``, or takes it and answers nothing."""
    with socket.socket() as listening:
        if os.name != "nt":
            listening.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listening.bind(("127.0.0.1", port))
        listening.listen(16)
        taken: list[socket.socket] = []

        def take() -> None:
            with contextlib.suppress(OSError):  # closed
                while True:
                    connection = listening.accept()[0]
                    taken.append(connection)
                    if answer is not None:
                        with contextlib.suppress(OSError):  # who only looked is gone
                            connection.settimeout(2)
                            connection.recv(4096)
                            connection.sendall(answer)
                            connection.shutdown(socket.SHUT_WR)

        threading.Thread(target=take, daemon=True).start()
        try:
            yield
        finally:
            with contextlib.suppress(OSError):  # on Linux a close alone leaves the thread in accept, and the port taken
                listening.shutdown(socket.SHUT_RDWR)
            for connection in taken:
                connection.close()


@pytest.mark.parametrize(
    ("answer", "roots"),
    [
        (b"HTTP/1.0 404 Not Found\r\n\r\n", False),
        (b"HTTP/1.0 200 OK\r\n\r\n<html>", False),
        (b'HTTP/1.0 200 OK\r\n\r\n{"name": "other"}', False),
        (b"SSH-2.0-OpenSSH_9.9\r\n", False),
        (b"HTTP/1.0 500 Internal Server Error\r\n\r\n", True),  # a Latet's own, in trouble
        (b"", True),  # ending: the connection closed with no answer
        (None, True),  # busy
    ],
    ids=["404", "a-page", "json", "not-http", "500", "closed", "silent"],
)
def test_what_answers_on_the_port_as_no_latet_does_is_never_taken_for_roots(computer, monkeypatch, answer, roots):
    if answer is None:
        _gives_up_soon(monkeypatch)
    monkeypatch.setattr(daemon, "wait_exit", lambda pid, real=daemon.wait_exit: real(pid, 0.2))
    monkeypatch.setattr(daemon, "stop", lambda real=daemon.stop: real(timeout=0.5))
    computer.names_another()
    with _answering(computer.port, answer):
        for command in (["start"], ["start", "--no-wait"]):
            result = CliRunner().invoke(app, command)
            assert result.exit_code == 1, result.output
            assert (f"`sudo kill {computer.root}`" in result.output) is roots, result.output
            assert ("in use by another program" in result.output) is not roots, result.output


def test_where_the_persons_own_does_not_start_the_end_of_roots_is_said_first(computer, monkeypatch):
    computer.roots()
    monkeypatch.setattr(daemon, "_daemon_command", lambda: [sys.executable, "-c", "raise SystemExit(3)"])
    result = CliRunner().invoke(app, ["start"])
    said = _flat(result.stderr)
    assert result.exit_code == 1 and not daemon.status().running
    ended = said.index("Root's Latet was ended, and your own did not start: your agents' requests fail until it does.")
    assert ended < said.index("exit code 3")


def test_in_between_the_agents_address_is_the_same_and_a_request_fails(computer):
    """It is this computer's own, where nothing else answers: no request goes to a provider."""
    computer.roots()
    before = wrappers.claude_env()["ANTHROPIC_BASE_URL"]
    assert before.startswith(f"http://127.0.0.1:{computer.port}/")
    outcomes, addresses, done = [], set(), threading.Event()

    def ask() -> None:
        while not done.is_set():
            addresses.add(wrappers.claude_env()["ANTHROPIC_BASE_URL"])
            try:  # a short limit, as Windows tries a closed port again for two seconds
                with daemon.local_urlopen(addresses.copy().pop(), timeout=0.5) as answer:
                    outcomes.append(json.loads(answer.read())["name"])
            except (urllib.error.URLError, OSError):
                outcomes.append("failed")

    asking = threading.Thread(target=ask)
    asking.start()
    try:
        current, _ = daemon.start_own()
    finally:
        done.set()
        asking.join()
    assert current.running and addresses == {before}
    assert set(outcomes) == {"latet", "failed"}


@pytest.mark.parametrize("where", ["data", "config"])
def test_while_something_of_roots_is_left_roots_daemon_goes_on_and_the_chown_is_named(computer, monkeypatch, where):
    """Ended, the person's own could not start: nothing would protect the agents."""
    root = computer.roots()
    left = "/home/tom/x is root's, as an earlier `sudo` may have left it; `sudo chown -h tom /home/tom/x` gives it back"
    name = "left_in" if where == "data" else "left_by_root"
    monkeypatch.setattr(daemon.sudo, name, lambda path: left)
    result = CliRunner().invoke(app, ["start"])
    assert result.exit_code == 0 and daemon.status().pid == root and computer.started() == [root]
    assert "`sudo chown -h tom /home/tom/x`" in result.stderr and "root's" in result.stderr


def test_while_a_restore_is_under_way_roots_daemon_goes_on(computer, monkeypatch):
    root = computer.roots()
    monkeypatch.setattr("latet.storage.backup.restoring", lambda data: True)
    assert daemon.start_own()[0].pid == root and computer.started() == [root]
    status = _flat(CliRunner().invoke(app, ["status"]).output)
    assert "`latet restore --abort`" in status and "puts your own in its place" not in status


def test_roots_daemon_goes_on_where_the_persons_own_would_not_find_its_vaults_key(computer, monkeypatch):
    """The key root's Latet keeps in a keyring of root's: the person's own would find none, and would not start over
    that vault."""
    root = computer.roots()
    monkeypatch.delenv("LATET_ROOT_KEY", raising=False)
    (computer.data / "latet.db").write_bytes(b"")
    current, said = daemon.start_own()
    assert current.pid == root and computer.started() == [root]
    assert said is not None and "key" in said
    for way_out in (
        "Unlock the system's keyring",
        f"`sudo kill {root}`",
        "`latet start` then says how your own starts, with that key or with a new vault",
    ):
        assert way_out in said
    status = _flat(CliRunner().invoke(app, ["status"]).output)
    assert said[1:] in status and "puts your own in its place" not in status


def test_roots_daemon_goes_on_where_the_persons_key_is_damaged(computer, monkeypatch):
    root = computer.roots()
    monkeypatch.delenv("LATET_ROOT_KEY", raising=False)
    (computer.data / "root.key").write_text("not a key")
    current, said = daemon.start_own()
    assert current.pid == root and computer.started() == [root]
    assert said is not None and "your own would not start" in said and "root.key" in said


def test_roots_daemon_that_does_not_end_is_said_with_what_ends_it(computer, monkeypatch):
    root = computer.roots("stays")
    monkeypatch.setattr(daemon, "_kill", lambda pid: None)  # root's: the system refuses it
    monkeypatch.setattr(daemon, "wait_exit", lambda pid, real=daemon.wait_exit: real(pid, 0.5))
    monkeypatch.setattr(daemon, "stop", lambda real=daemon.stop: real(timeout=0.5))
    result = CliRunner().invoke(app, ["start"])
    assert result.exit_code == 0 and daemon.status().pid == root and computer.started() == [root]
    assert f"`sudo kill {root}`" in result.stderr
    stopped = CliRunner().invoke(app, ["stop"])
    assert stopped.exit_code == 1 and f"`sudo kill {root}`" in stopped.output


def test_a_stop_refused_by_roots_daemon_names_what_ends_it(computer, monkeypatch):
    root = computer.roots()
    monkeypatch.setenv("LATET_BRIDGE_TOKEN", "another")
    for command, code in ((["start"], 0), (["status"], 0), (["stop"], 1)):
        result = CliRunner().invoke(app, command)
        said = _flat(result.output)
        assert result.exit_code == code and f"`sudo kill {root}` ends it" in said, said
        assert "refused this data folder's token" in said and "or another person's" in said
        assert "The Latet that runs is root's" not in said


def test_latet_status_says_whose_it_is_and_what_replaces_it(computer):
    root = computer.roots()
    said = _flat(CliRunner().invoke(app, ["status"]).output)
    assert f"pid {root}" in said and "root's" in said and "`latet start` puts your own in its place" in said
    daemon.start_own()
    assert "root's" not in CliRunner().invoke(app, ["status"]).output


def test_a_change_roots_daemon_did_not_apply_is_said_as_such(computer, monkeypatch):
    unrecorded = {"error": "the daemon's own words", "status": 503, "reason": "settings_unrecorded"}
    computer.roots()
    monkeypatch.setattr(admin, "_admin", lambda *args, **kwargs: dict(unrecorded))
    result = CliRunner().invoke(app, ["reload"])
    assert result.exit_code == 1 and "antivirus" not in result.output
    said = _flat(result.output)
    assert "root's" in said and "`latet start` puts your own in its place" in said and "nothing applied" in said
    daemon.start_own()
    assert "antivirus" in CliRunner().invoke(app, ["reload"]).output


def test_an_approval_roots_daemon_did_not_record_is_said_as_such(computer, monkeypatch):
    unrecorded = {"error": "an antivirus may be holding it", "status": 503, "reason": "settings_unrecorded"}
    computer.roots()
    monkeypatch.setattr("latet.cli.agent.at_your_terminal", lambda: True)
    monkeypatch.setattr("latet.gateway.approvals.lowered_lines", lambda pending: ["It lowers protection:"])
    monkeypatch.setattr("typer.confirm", lambda *args, **kwargs: True)
    monkeypatch.setattr(admin, "_admin", lambda *args, **kwargs: dict(unrecorded))
    with CliRunner().isolation() as (out, *_):
        assert admin.settle_change({"id": "c1"}) is False
        said = _flat(out.getvalue().decode())
    assert "Not applied: " in said and "antivirus" not in said and "`latet start` puts your own in its place" in said


_LAUNCHER = ["/home/tom/.local/share/uv/tools/latet/bin/python", "/home/tom/.local/bin/latet-daemon"]


@pytest.mark.parametrize(
    ("uid", "command", "roots"),
    [
        ("0", _LAUNCHER, True),
        ("0", ["/usr/bin/python3", "-m", "latet.service.daemon"], True),
        ("0", ["/usr/bin/python3", "/home/tom/.local/bin/latet", "serve", "--port", "5283"], True),
        ("0", ["/usr/bin/python3", "-m", "latet", "serve"], True),
        ("501", _LAUNCHER, False),
        ("0", ["/usr/sbin/cron", "-f"], False),  # its number, once the daemon ended
        ("0", ["/usr/bin/python3", "/home/tom/.local/bin/latet", "status"], False),
        ("0", ["/opt/notlatet-daemon"], False),
        ("0", [], False),  # a thread of the kernel's
    ],
)
@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_which_process_is_roots_latet(monkeypatch, tmp_path, platform, uid, command, roots):
    _process(monkeypatch, tmp_path, platform, uid, command, started=-20.0)
    assert daemon.roots_own(4242) is roots


def _process(monkeypatch, tmp_path, platform, uid="0", command=_LAUNCHER, started: float | None = -20.0) -> None:
    """Process 4242 as the system shows it, ``started`` seconds from when ``daemon.pid`` was last written (None: the
    system does not say when)."""
    (tmp_path / "data").mkdir()
    monkeypatch.setenv("LATET_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data" / "daemon.pid").write_text("4242")
    wrote = time.time() - 300
    os.utime(tmp_path / "data" / "daemon.pid", (wrote, wrote))

    def ps(argv, **kwargs):
        assert argv[0] == "/bin/ps" and argv[-1] == "4242" and kwargs["env"] == {"LC_ALL": "C", "TZ": "UTC0"}
        when = "-" if started is None else time.strftime("%a %b %d %H:%M:%S %Y", time.gmtime(wrote + started))
        return subprocess.CompletedProcess(argv, 0, stdout=f"  {uid} {when}     {' '.join(command)}\n")

    boot = 5000.0  # seconds since this computer started, the time it slept included
    of_start = "x" if started is None else str(int((boot - (time.time() - wrote - started)) * 100))
    (tmp_path / "4242").mkdir()
    (tmp_path / "4242" / "status").write_text(f"Name:\tpython\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\nGid:\t0\t0\t0\t0\n")
    (tmp_path / "4242" / "cmdline").write_bytes("".join(f"{word}\0" for word in command).encode())
    (tmp_path / "4242" / "stat").write_text(f"4242 (a (b) c) S {' '.join(['0'] * 18)} {of_start} 0 0\n")
    monkeypatch.setattr(daemon, "_PROC", tmp_path)
    monkeypatch.setattr(daemon, "subprocess", SimpleNamespace(run=ps, SubprocessError=subprocess.SubprocessError))
    monkeypatch.setattr(daemon, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(os, "getuid", lambda: 501, raising=False)
    monkeypatch.setattr(time, "CLOCK_BOOTTIME", 7, raising=False)
    monkeypatch.setattr(time, "clock_gettime", lambda clock: boot, raising=False)


@pytest.mark.parametrize(
    ("started", "roots"), [(-3600.0, True), (-0.5, True), (1.0, True), (30.0, False), (None, False)],
    ids=["long-before", "just-before", "as-clocks-round", "after", "not-said"],
)  # fmt: skip
@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_only_a_process_older_than_daemon_pid_wrote_it(monkeypatch, tmp_path, platform, started, roots):
    """Its number names one process at a time: one that started after the file was written took it from the daemon."""
    _process(monkeypatch, tmp_path, platform, started=started)
    assert daemon.roots_own(4242) is roots
    (tmp_path / "data" / "daemon.pid").unlink()
    assert not daemon.roots_own(4242)


_V6 = "0000000000000000FFFF0000"


@pytest.mark.parametrize(
    ("listening", "not_roots"),
    [
        ([("tcp", "0100007F:14A3", "0A", 501)], True),
        ([("tcp", "0100007F:14A3", "0A", 0)], False),
        ([("tcp", "00000000:14A3", "0A", 501)], True),
        ([("tcp6", f"{'0' * 32}:14A3", "0A", 501)], True),
        ([("tcp6", f"{_V6}0100007F:14A3", "0A", 501)], True),
        ([("tcp", "0100007F:14A3", "0A", 0), ("tcp6", f"{'0' * 32}:14A3", "0A", 501)], False),
        ([("tcp", "0100007F:14A4", "0A", 501)], False),  # another port
        ([("tcp", "0A01A8C0:14A3", "0A", 501)], False),  # another address of this computer
        ([("tcp", "0100007F:14A3", "01", 501)], False),  # a connection
        ([], False),
        (None, False),  # a system that does not say, as macOS
    ],
)
def test_whose_the_process_on_the_port_is_where_the_system_says_it(monkeypatch, tmp_path, listening, not_roots):
    monkeypatch.setattr(daemon, "_PROC", tmp_path)
    if listening is not None:
        (tmp_path / "net").mkdir()
        for name in ("tcp", "tcp6"):
            lines = [
                f"   0: {local} 00000000:0000 {state} 00000000:00000000 00:00000000 00000000 {uid:5}        0 4242 1\n"
                for file, local, state, uid in listening
                if file == name
            ]
            (tmp_path / "net" / name).write_text("  sl  local_address rem_address   st ... uid\n" + "".join(lines))
    assert daemon._not_roots(5283) is not_roots


def test_what_cannot_be_read_is_not_roots_and_root_and_windows_replace_nothing(monkeypatch, tmp_path):
    def no_ps(argv, **kwargs):
        raise OSError

    monkeypatch.setattr(daemon, "_PROC", tmp_path)
    monkeypatch.setattr(daemon, "subprocess", SimpleNamespace(run=no_ps, SubprocessError=subprocess.SubprocessError))
    monkeypatch.setattr(os, "getuid", lambda: 501, raising=False)
    for platform in ("linux", "darwin"):
        monkeypatch.setattr(daemon, "sys", SimpleNamespace(platform=platform))
        assert not daemon.roots_own(4242) and not daemon.roots_own(None)
    _process(monkeypatch, tmp_path, "linux")
    assert daemon.roots_own(4242)
    monkeypatch.setattr(os, "getuid", lambda: 0, raising=False)
    assert not daemon.roots_own(4242)
    monkeypatch.setattr(daemon, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(os, "getuid", lambda: 501, raising=False)
    assert not daemon.roots_own(4242)
