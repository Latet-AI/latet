"""`latet start`, `latet status` and `latet stop` where the port is another account's Latet's, another program's, or a
Latet's of one's own that does not answer: what they say, and that nothing of the person's goes to a stranger."""

import contextlib
import json
import os
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from typer.testing import CliRunner

import latet.cli.admin  # noqa: F401 - registers the commands
from latet.cli.main import app
from latet.config import Config, save_config
from latet.service import daemon, listener, ports

LATET = json.dumps({"name": "latet", "version": "0.19.7", "masking": True}).encode()


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("LATET_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("LATET_CONFIG", str(tmp_path / "config.yaml"))
    monkeypatch.setenv("LATET_KEYRING", "off")
    monkeypatch.delenv("LATET_PORT", raising=False)
    monkeypatch.delenv("LATET_BRIDGE_TOKEN", raising=False)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "bridge.token").write_text("the-token")
    monkeypatch.setattr(daemon, "_daemon_command", lambda: pytest.fail("a daemon was started"))
    monkeypatch.setattr(daemon, "stop", lambda real=daemon.stop: real(timeout=0.5))
    return tmp_path / "data"


@contextlib.contextmanager
def _program(status: int, health: bytes, *, ends: bool = False):
    """A program on this configuration's port that answers each GET so, and keeps what it was sent; ``ends``: it ends
    where its shutdown is asked for, as a Latet does."""
    sent: list[tuple[str, str | None]] = []

    class Answer(BaseHTTPRequestHandler):
        def do_GET(self):
            self.said(status, health)

        def do_POST(self):
            self.said(200, b"{}")
            if ends:
                threading.Thread(target=over, daemon=True).start()

        def said(self, code: int, body: bytes) -> None:
            sent.append((self.command, self.headers.get("x-latet-token")))
            self.send_response(code)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    def over() -> None:
        server.shutdown()
        server.server_close()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Answer)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    save_config(Config(port=server.server_port))
    try:
        yield sent
    finally:
        over()


@contextlib.contextmanager
def _busy(data, monkeypatch):
    """A Latet of this folder's that takes connections and answers none: this process, as ``daemon.pid`` names it."""
    real = daemon.local_urlopen
    monkeypatch.setattr(daemon, "local_urlopen", lambda request, timeout: real(request, 0.3))
    with socket.create_server(("127.0.0.1", 0)) as listening:
        (data / "daemon.pid").write_text(str(os.getpid()))
        save_config(Config(port=listening.getsockname()[1]))
        yield listening.getsockname()[1]


def _said(*command: str) -> tuple[int, str]:
    result = CliRunner().invoke(app, list(command))
    return result.exit_code, " ".join(result.output.split())


def test_another_accounts_latet_on_the_port_is_never_taken_for_ones_own(data, monkeypatch):
    monkeypatch.setattr(listener, "anothers", lambda port: True)
    (data / "daemon.pid").write_text("4242")
    with _program(200, LATET) as sent:
        port = daemon.load_config().port
        code, said = _said("status")
        assert code == 3 and said == f"not running: 127.0.0.1:{port} is in use by another account's Latet"
        for command in (["start"], ["start", "--no-wait"]):
            code, said = _said(*command)
            assert code == 1 and f"cannot listen on 127.0.0.1:{port}: in use by another account's Latet" in said
            assert "`latet global-install`" in said
        code, said = _said("stop")
        assert code == 0 and "Latet stopped" not in said
        assert f"127.0.0.1:{port} is in use by another account's Latet" in said and "nothing was stopped" in said
        assert (data / "daemon.pid").read_text() == "4242"  # one's own may be elsewhere
    assert sent and {(method, token) for method, token in sent} == {("GET", None)}


@pytest.mark.parametrize("answers", [(200, LATET), (404, b"not found")], ids=["a-latet", "another-program"])
def test_no_command_gives_another_accounts_program_the_token_or_a_value(data, monkeypatch, answers):
    from latet import wrappers
    from latet.cli import rules

    monkeypatch.setattr(listener, "anothers", lambda port: True)
    monkeypatch.setattr("latet.cli.agent.agent_name", lambda strict=False: None)
    monkeypatch.setattr("latet.cli.agent.at_your_terminal", lambda strict=False: True)
    with _program(*answers) as sent:
        port = daemon.load_config().port
        whose = "another program" if answers[0] == 404 else "another account's Latet"
        taken = f"127.0.0.1:{port} is in use by {whose}."
        assert _said("reload") == (1, f"{taken} The daemon is not running (or did not answer): `latet start`.")
        code, said = _said("config", "add", "phone_regions", "NO")
        assert code == 0 and taken in said and "the change applies when it starts" in said
        assert rules._known_in_vault(["a-value"]) is None
        with pytest.raises(wrappers.DaemonError, match="its port is in use by another account"):
            wrappers.destination_for("https://llm.acme.com", "claude")
        with pytest.raises(daemon.CallError, match="its port is in use by another account") as refused:
            daemon.call("GET", "/_latet/engine/v1/ping", timeout=3, address=f"http://127.0.0.1:{port}", token="t")
        assert refused.value.status is None
    assert [method for method, token in sent if method != "GET" or token is not None] == []


def test_ones_own_latet_is_asked_as_before(data):
    with _program(200, b'{"ok": true}') as sent:
        assert daemon.call("POST", "/_latet/admin/known", {}, timeout=3) == {}
    assert sent == [("POST", "the-token")]


@pytest.mark.parametrize("known", ["by-its-number", "in-the-container"])
def test_this_folders_latet_is_ones_own_whichever_account_runs_it(data, monkeypatch, known):
    """`docker exec -u 0`: the container holds one Latet, which runs as an account of its own."""
    monkeypatch.setattr(listener, "anothers", lambda port: True)
    if known == "by-its-number":
        (data / "daemon.pid").write_text(str(os.getpid()))
    else:
        monkeypatch.setenv("LATET_CONTAINER", "1")
    with _program(200, LATET):
        code, said = _said("status")
        assert code == 0 and said.startswith("running: Latet 0.19.7 on")


def test_a_program_that_is_no_latet_is_sent_nothing_by_a_stop(data):
    with _program(404, b"not found") as sent:
        code, said = _said("stop")
        assert code == 0 and "Latet stopped" not in said
        assert "is in use by another program" in said and "nothing was stopped" in said
    assert {(method, token) for method, token in sent} == {("GET", None)}


def test_latet_stop_says_so_where_a_latet_stopped_and_only_there(data):
    with _program(200, LATET, ends=True) as sent:
        port = daemon.load_config().port
        assert _said("stop") == (0, "Latet stopped.")
        assert ("POST", "the-token") in sent
    assert _said("stop") == (0, f"No Latet was running on 127.0.0.1:{port}.")


def test_a_latet_that_does_not_answer_is_not_said_to_have_stopped(data, monkeypatch):
    with _busy(data, monkeypatch) as port:
        code, said = _said("stop")
        assert code == 1 and "stopped" not in said and f"process {os.getpid()}" in said
        assert f"127.0.0.1:{port}" in said and "does not answer" in said and "was asked to end" in said
        assert (data / "daemon.pid").read_text() == str(os.getpid())


def test_what_takes_the_port_and_does_not_answer_is_not_said_to_be_another_program(data, monkeypatch):
    """Without its number a busy Latet of one's own cannot be told from another program: it was asked to end."""
    with _busy(data, monkeypatch) as port:
        (data / "daemon.pid").unlink()
        code, said = _said("stop")
        assert code == 1 and "nothing was stopped" not in said and "Latet stopped" not in said
        assert said.startswith(f"What has 127.0.0.1:{port} does not answer: it may be a Latet of yours, busy, or")
        assert "It was asked to end" in said


def test_latet_dashboard_says_once_why_latet_does_not_start(data, monkeypatch):
    monkeypatch.setattr(listener, "anothers", lambda port: True)
    with _program(200, LATET):
        code, said = _said("dashboard", "--print-url")
    assert code == 1 and "in use by another account's Latet" in said and "Could not reach" not in said, said


def test_doctor_and_dashboard_say_what_is_wrong_in_config_yaml(data, tmp_path):
    """Once, where each of doctor's checks met it."""
    (tmp_path / "config.yaml").write_text('terms:\n  - value: !hunter2 "x\n')
    wrong = f"{tmp_path / 'config.yaml'} is not valid YAML (line 3, column 1)"
    result = CliRunner().invoke(app, ["doctor"])
    assert result.exit_code == 1 and result.output.splitlines().count(f"[FAIL] Settings: {wrong}") == 1
    assert "ConfigError" not in result.output and "hunter2" not in result.output
    assert _said("dashboard", "--print-url") == (1, f"Could not reach the dashboard: {wrong}")


@pytest.mark.parametrize("found", ["ones-own", "another-accounts", "busy", "nothing"])
def test_global_uninstall_says_of_the_daemon_what_latet_stop_says(data, monkeypatch, found):
    from latet.service import autostart

    monkeypatch.setattr("latet.cli.agent.agent_name", lambda strict=False: None)
    monkeypatch.setattr("latet.cli.admin._undo", lambda agents: True)
    monkeypatch.setattr("latet.cli.admin._records_trusted", lambda: None)
    monkeypatch.setattr("latet.cli.admin._offer_to_unreserve", lambda: None)
    monkeypatch.setattr(autostart, "uninstall", lambda: "not installed")
    monkeypatch.setattr(listener, "anothers", lambda port: found == "another-accounts")
    there = {
        "ones-own": lambda: _program(200, LATET, ends=True),
        "another-accounts": lambda: _program(200, LATET),
        "busy": lambda: _busy(data, monkeypatch),
        "nothing": contextlib.nullcontext,
    }[found]
    if found == "nothing":
        with socket.create_server(("127.0.0.1", 0)) as free:
            save_config(Config(port=free.getsockname()[1]))
    with there():
        code, said = _said("global-uninstall")
        port = daemon.load_config().port
    expected = {
        "ones-own": "Latet stopped.",
        "another-accounts": f"No Latet of yours was running: 127.0.0.1:{port} is in use by another account's Latet",
        "busy": f"Latet, process {os.getpid()}, is on 127.0.0.1:{port} and does not answer",
        "nothing": f"No Latet was running on 127.0.0.1:{port}.",
    }[found]
    assert expected in said and code == (1 if found == "busy" else 0)


def test_a_latet_that_does_not_answer_has_not_ended_for_what_replaces_its_files(data, monkeypatch):
    with _busy(data, monkeypatch):
        monkeypatch.setattr(daemon, "wait_exit", lambda pid, timeout=15.0: pid != os.getpid())
        assert daemon.stop_and_wait() is False
    assert daemon.stop_and_wait() is True  # nothing there


def test_a_latet_that_does_not_answer_is_neither_not_running_nor_another_program(data, monkeypatch):
    with _busy(data, monkeypatch) as port:
        code, said = _said("status")
        assert code == 3 and "not running" not in said
        assert f"process {os.getpid()}, is on 127.0.0.1:{port} and does not answer" in said
        for command in (["start"], ["start", "--no-wait"]):
            code, said = _said(*command)
            assert code == 1 and "another program" not in said and "global-install" not in said
            assert f"process {os.getpid()}, is on 127.0.0.1:{port} and does not answer" in said


def test_another_accounts_latet_is_a_reason_of_its_own_to_choose_another_port(data, monkeypatch):
    from latet.cli import admin

    monkeypatch.setattr(listener, "anothers", lambda port: True)
    monkeypatch.setattr(ports, "choose", lambda current, ours=(): ports.PortState(current - 1, True, "free"))
    with _program(200, LATET):
        port = daemon.load_config().port
        assert ports.probe(port) == ports.PortState(port, False, "in use by another account's Latet")
        assert admin._install_port(port, None) == (
            port - 1,
            f"{port - 1}: {port} is in use by another account's Latet, and your agents move with it",
        )


def _refused_install(capsys, current: int, option: str | None) -> str:
    """What `latet global-install` says as it ends with nothing changed."""
    import typer

    from latet.cli import admin

    with pytest.raises(typer.Exit) as ended:
        admin._install_port(current, option)
    assert ended.value.exit_code == 1
    return " ".join(capsys.readouterr().err.split())


@pytest.mark.parametrize("option", [None, "auto", "the same", "another"])
def test_global_install_moves_nothing_while_ones_own_latet_does_not_answer(data, monkeypatch, capsys, option):
    """On another port a second Latet would start on the same data folder, and the agents follow it."""
    monkeypatch.setattr(ports, "choose", lambda *args, **kwargs: pytest.fail("a port to move to was looked for"))
    with _busy(data, monkeypatch) as port:
        said = _refused_install(capsys, port, {"the same": str(port), "another": str(port - 1)}.get(option, option))
    assert f"Nothing changed: Latet, process {os.getpid()}, is on 127.0.0.1:{port} and does not answer" in said
    assert "run `latet global-install` again" in said and "another program" not in said


@pytest.mark.parametrize("sure", [True, False])
def test_global_install_on_the_port_of_roots_latet_that_does_not_answer_names_it(data, monkeypatch, capsys, sure):
    with _busy(data, monkeypatch) as port:
        (data / "daemon.pid").write_text("4242")
        monkeypatch.setattr(daemon, "roots_there", lambda current: sure and current.pid == 4242)
        monkeypatch.setattr(daemon, "may_be_roots", lambda current: current.pid == 4242)
        said = _refused_install(capsys, port, str(port))
    assert "is in use by another program" not in said and "root's Latet, started by an earlier `sudo`" in said
    assert ("`sudo kill 4242` ends it" in said) is sure and (daemon.shows_who(port) in said) is not sure


def test_global_install_takes_the_port_of_a_latet_that_answers_the_second_time(data, monkeypatch):
    from latet.cli import admin

    with _program(200, LATET):
        port = daemon.load_config().port
        busy = ports.PortState(port, False, "in use by another program")
        monkeypatch.setattr(ports, "probe", lambda asked: busy)  # as it was a moment ago
        assert admin._install_port(port, str(port)) == (port, None)
