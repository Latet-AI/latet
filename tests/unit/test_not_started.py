"""A daemon that refuses to start: its own reason reaches the person who started it, and nothing else it wrote does."""

import os
import socket
import sys

import pytest
from typer.testing import CliRunner

from latet.cli import admin
from latet.cli import main as cli_main
from latet.cli.main import app
from latet.config import Config, save_config
from latet.service import autostart, daemon

REASON = "the system's keyring did not answer: unlock it, and start Latet again"
TRACEBACK = "Traceback (most recent call last):\nValueError: hunter2-in-clear\n"


@pytest.fixture
def data(tmp_path, monkeypatch):
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    monkeypatch.setenv("LATET_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("LATET_CONFIG", str(tmp_path / "config.yaml"))
    monkeypatch.setenv("LATET_KEYRING", "off")
    monkeypatch.delenv("LATET_PORT", raising=False)
    monkeypatch.delenv("LATET_ROOT_KEY", raising=False)
    monkeypatch.setattr("latet.config.in_container", lambda: False)
    monkeypatch.setattr(autostart, "installed", lambda: False)
    save_config(Config(port=port))
    (tmp_path / "data" / "logs").mkdir(parents=True)
    return tmp_path / "data"


def _writes(monkeypatch, text: str, encoding: str = "utf-8") -> None:
    """A daemon that writes ``text`` and ends."""
    script = f"import sys; sys.stderr.buffer.write({text.encode(encoding)!r}); sys.exit(1)"
    monkeypatch.setattr(daemon, "_daemon_command", lambda: [sys.executable, "-c", script])


def _said(*command: str) -> tuple[int, str]:
    result = CliRunner().invoke(app, list(command))
    return result.exit_code, " ".join(result.output.split())


def _daemon_check() -> tuple[str, str]:
    from latet.doctor.checks import check_daemon

    check = next(check for check in check_daemon() if check.title == "Daemon")
    return check.status, str(check.detail)


def test_latet_start_says_why_the_daemon_refused_to_start(data, monkeypatch):
    _writes(monkeypatch, f"{TRACEBACK}Not started: {REASON}\r\n")
    code, said = _said("start")
    assert code == 1 and said.startswith(f"Latet did not start: {REASON}. See daemon.log and daemon.out in")


def test_a_command_that_starts_the_daemon_on_the_way_says_it_too(data, monkeypatch, capsys):
    import typer

    _writes(monkeypatch, f"Not started: {REASON}\n")
    with pytest.raises(typer.Exit):
        cli_main._ensure_daemon()
    assert f"Latet did not start: {REASON}." in capsys.readouterr().err
    admin._start_again()
    assert (
        f"The daemon did not start again: {REASON}. Once that is settled, run `latet start`." in capsys.readouterr().out
    )


@pytest.mark.parametrize("wrote", ["", TRACEBACK, "a library: Not started: hunter2-in-clear\n"])
def test_no_other_line_and_no_older_start_s_is_said(data, monkeypatch, wrote):
    """A traceback may hold a value; what an older start said may be settled since."""
    (data / "logs" / "daemon.out").write_text("Not started: an older start's reason\n")
    _writes(monkeypatch, wrote)
    code, said = _said("start")
    assert code == 1 and "it stopped while starting (exit code 1). See daemon.log and daemon.out in" in said
    assert "older start" not in said and "hunter2" not in said and "ValueError" not in said


@pytest.mark.parametrize("encoding", ["utf-8", "cp1252"])
def test_a_reason_reads_as_it_was_written_in_either_encoding(data, monkeypatch, encoding):
    monkeypatch.setattr("locale.getencoding", lambda: "cp1252")
    words = "C:/M\N{LATIN SMALL LETTER U WITH DIAERESIS}ller is no folder"
    _writes(monkeypatch, f"Not started: {words}\n", encoding)
    assert daemon.start().said == words


def test_latets_own_daemon_says_it_so(data, monkeypatch):
    monkeypatch.setattr(daemon, "_daemon_command", lambda: [sys.executable, "-m", "latet.service.daemon"])
    (data / "root.key").write_text("not a key")
    code, said = _said("start")
    assert code == 1 and said.startswith(
        "Latet did not start: root.key in Latet's data folder holds no usable root key"
    )
    status, detail = _daemon_check()
    assert status == "fail" and "root.key in Latet's data folder holds no usable root key" in detail


def test_doctor_says_why_the_last_start_was_refused(data, monkeypatch):
    _writes(monkeypatch, f"Not started: {REASON}\n")
    assert _daemon_check()[1].startswith("not running: `latet start`")
    daemon.start()
    status, detail = _daemon_check()
    assert status == "fail" and detail.startswith("not running: at its last start, on 2")
    assert detail.endswith(f"it said: {REASON}. Once that is settled, `latet start`")


@pytest.mark.parametrize("since", ["ran", "ended-otherwise"])
def test_doctor_says_no_reason_of_a_start_that_is_not_the_last(data, monkeypatch, since):
    """A daemon that runs writes in daemon.log; one that ends otherwise writes after that line."""
    _writes(monkeypatch, f"Not started: {REASON}\n")
    daemon.start()
    out = data / "logs" / "daemon.out"
    if since == "ran":
        (data / "logs" / "daemon.log").write_text("it ran\n")
        os.utime(data / "logs" / "daemon.log", (out.stat().st_mtime + 5, out.stat().st_mtime + 5))
    else:
        _writes(monkeypatch, TRACEBACK)
        daemon.start()
    detail = _daemon_check()[1]
    assert detail.startswith("not running: `latet start`") and "hunter2" not in detail
