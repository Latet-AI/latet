"""Start at login on macOS: a launchd agent that starts the daemon again when it fails, as systemd's Restart=on-failure
does, never when it exits by itself (latet stop, a restore under way, a Latet already running there), and that
`latet service install` hands launchd at once. The launcher runs the daemon's command word for word: on macOS and Linux
whatever its path holds, on Windows with a space, `&` or a lone `%` in it. No test asks the real launchctl, systemctl or
registry."""

import ctypes
import os
import plistlib
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

import latet.cli.admin  # noqa: F401 - registers the service commands
from latet.cli.main import app
from latet.service import autostart
from tests.unit.owners import PERSON, ROOT, run_as

COMMAND = ["/opt/latet/bin/latet-daemon"]
# A home folder may hold a space, `&`, `<`, `%` or `$`: none of them may split or change the command.
ODD = ["/home/Tom & Jerry/50% <new> $HOME/bin/python", "-m", "latet.service.daemon"]

# The agent an earlier Latet made: KeepAlive true starts the daemon again however it exits, every 10 seconds.
EARLIER = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
    '<plist version="1.0"><dict><key>Label</key><string>dev.latet.daemon</string>'
    f"<key>ProgramArguments</key><array><string>{COMMAND[0]}</string></array>"
    "<key>RunAtLoad</key><true/><key>KeepAlive</key><true/></dict></plist>\n"
)


# What launchctl says when it fails, as macOS prints it ("domain": `launchctl print gui/<uid>`, the user's domain).
FAILED = {
    "bootstrap": "Bootstrap failed: 5: Input/output error\nTry re-running the command as root for richer errors.\n",
    "print": 'Could not find service "dev.latet.daemon" in domain for user gui: 501\n',
    "domain": "Bad request.\nCould not find domain for user gui: 501\n",
}


@pytest.fixture
def exits() -> dict[str, int]:
    """launchctl's exit code for each subcommand, "domain" for the print of the user's domain alone: 0 unless the test
    sets another."""
    return {}


@pytest.fixture
def launchctl(monkeypatch, exits):
    if os.name == "nt":
        pytest.skip("the launchd agent is made on macOS")
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(os, "getuid", lambda: 501)  # never root, whoever runs the tests
    monkeypatch.setattr(autostart, "_daemon_command", lambda: COMMAND)
    asked: list[list[str]] = []

    def run(args, **kwargs):
        assert args[0] == "launchctl"
        asked.append(args[1:])
        what = "domain" if args[1] == "print" and "/" not in args[2].removeprefix("gui/") else args[1]
        code = exits.get(what, 0)
        return subprocess.CompletedProcess(args, code, stdout="", stderr=FAILED.get(what, "") if code else "")

    monkeypatch.setattr(autostart.subprocess, "run", run)
    return asked


no_root = pytest.mark.skipif(getattr(os, "geteuid", lambda: 0)() == 0, reason="a mode refuses nothing to root")


def _agent() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / "dev.latet.daemon.plist"


def test_launchd_starts_the_daemon_again_only_when_it_failed(launchctl):
    assert autostart.install() == autostart.Installed(str(_agent()))
    agent = plistlib.loads(_agent().read_bytes())
    assert agent["Label"] == "dev.latet.daemon" and agent["ProgramArguments"] == COMMAND
    assert agent["RunAtLoad"] is True
    assert agent["KeepAlive"] == {"SuccessfulExit": False}
    domain = f"gui/{os.getuid()}"
    assert launchctl == [["bootstrap", domain, str(_agent())], ["print", f"{domain}/dev.latet.daemon"]]


def test_a_service_install_replaces_the_agent_launchd_holds(launchctl):
    """launchd keeps the agent it loaded until it is booted out: bootstrap alone left the earlier one in effect until
    the next login."""
    _agent().parent.mkdir(parents=True)
    _agent().write_text(EARLIER)
    autostart.install()
    domain = f"gui/{os.getuid()}"
    assert launchctl == [
        ["bootout", domain, str(_agent())],
        ["bootstrap", domain, str(_agent())],
        ["print", f"{domain}/dev.latet.daemon"],
    ]
    assert plistlib.loads(_agent().read_bytes())["KeepAlive"] == {"SuccessfulExit": False}


def test_a_service_install_that_changes_nothing_leaves_the_daemon_running(launchctl):
    """Booting the agent out stops the daemon launchd started: only an agent that changes is."""
    autostart.install()
    launchctl.clear()
    autostart.install()
    domain = f"gui/{os.getuid()}"
    assert launchctl == [["bootstrap", domain, str(_agent())], ["print", f"{domain}/dev.latet.daemon"]]


@pytest.mark.parametrize("bootstrap", [0, 5], ids=["bootstrap-loaded-it", "bootstrap-failed"])
def test_the_agent_is_installed_when_launchd_holds_it_whatever_bootstrap_said(launchctl, exits, bootstrap):
    """bootstrap fails too for an agent launchd already holds, as after an install that changes nothing: launchd
    holding the agent is what counts."""
    exits["bootstrap"] = bootstrap
    assert autostart.install() == autostart.Installed(str(_agent()))


def test_an_agent_launchd_did_not_load_is_a_failure_in_launchctl_words(launchctl, exits):
    """Its first line alone: the next one sends the user to root, whose agents are not the user's."""
    exits.update(bootstrap=5, print=113)
    with pytest.raises(autostart.NotInstalled) as failed:
        autostart.install()
    assert str(failed.value) == f"launchd did not load {_agent()} (Bootstrap failed: 5: Input/output error)"


def test_service_install_says_launchd_did_not_load_the_agent(launchctl, exits):
    exits.update(bootstrap=5, print=113)
    result = CliRunner().invoke(app, ["service", "install"])
    assert result.exit_code == 1
    assert result.output == f"launchd did not load {_agent()} (Bootstrap failed: 5: Input/output error).\n"
    assert "installed:" not in result.output


def test_a_failure_launchctl_says_nothing_of_is_told_by_its_exit_code(launchctl, exits, monkeypatch):
    monkeypatch.setitem(FAILED, "bootstrap", "")
    exits.update(bootstrap=5, print=113)
    result = CliRunner().invoke(app, ["service", "install"])
    assert result.exit_code == 1
    assert result.output == f"launchd did not load {_agent()} (launchctl bootstrap exited 5).\n"


def test_with_no_desktop_session_of_the_users_open_the_agent_is_installed_for_the_next_login(launchctl, exits):
    """Over SSH with no desktop login of the user's, launchd has no domain of theirs and bootstrap answers 125: the agent
    written in ~/Library/LaunchAgents is loaded at the next login, which is no failure."""
    exits.update(bootstrap=125, print=113, domain=113)
    assert autostart.install() == autostart.Installed(str(_agent()), autostart.AT_NEXT_LOGIN)
    domain = f"gui/{os.getuid()}"
    assert launchctl == [
        ["bootstrap", domain, str(_agent())],
        ["print", f"{domain}/dev.latet.daemon"],
        ["print", domain],
    ]


def test_service_install_says_latet_starts_at_the_next_login_when_no_desktop_session_is_open(launchctl, exits):
    exits.update(bootstrap=125, print=113, domain=113)
    result = CliRunner().invoke(app, ["service", "install"])
    assert result.exit_code == 0
    assert result.output == (
        f"installed: {_agent()}\n"
        "Latet starts at your next login: launchd starts it in a desktop session, and none of yours is open now.\n"
    )


def test_as_root_nothing_is_written_or_booted_out(launchctl, monkeypatch):
    """Root (`sudo`) has no desktop session, and macOS's sudo keeps the person's home: an agent written there as root
    would be one launchd does not load and they cannot write again."""
    monkeypatch.setattr(os, "getuid", lambda: 0)
    there = _agent().parent.exists()
    with pytest.raises(autostart.NotInstalled) as refused:
        autostart.install()
    assert str(refused.value) == (
        "Latet starts at your login, not at root's: run the command again as yourself, without sudo"
    )
    assert launchctl == [] and not _agent().exists() and _agent().parent.exists() == there


@no_root
@pytest.mark.parametrize("mode", [0o444, 0o000], ids=["not-writable", "not-readable"])
def test_an_agent_its_owner_alone_may_write_is_replaced(launchctl, mode):
    """One an earlier `sudo` left is root's, in a folder of the person's: a file moved over it takes its place, whoever
    owns it. One that cannot be read counts as different."""
    _agent().parent.mkdir(parents=True)
    _agent().write_text(EARLIER)
    _agent().chmod(mode)
    autostart.install()
    assert [words[0] for words in launchctl] == ["bootout", "bootstrap", "print"]
    _agent().chmod(0o600)
    assert plistlib.loads(_agent().read_bytes())["KeepAlive"] == {"SuccessfulExit": False}
    assert [path.name for path in _agent().parent.iterdir()] == [_agent().name]


@pytest.fixture
def roots_folder(launchctl, monkeypatch):
    """~/Library/LaunchAgents as an earlier `sudo` may have left it: root's, with an agent of an earlier Latet's that
    launchd runs."""
    folder = _agent().parent
    folder.mkdir(parents=True)
    _agent().write_text(EARLIER)
    folder.chmod(0o555)
    run_as(monkeypatch, PERSON, "darwin", {folder: ROOT})
    monkeypatch.setattr("latet.config.os_user_name", lambda: "tom")
    yield folder
    folder.chmod(0o755)


@no_root
def test_a_folder_of_roots_is_said_with_what_gives_it_back_and_the_agent_there_keeps_running(launchctl, roots_folder):
    result = CliRunner().invoke(app, ["service", "install"])
    assert result.exit_code == 1
    assert result.output == (
        f"{_agent()} cannot be written (Permission denied): {roots_folder} is root's, as an earlier `sudo` may have "
        f"left it; `sudo chown -hR tom {shlex.quote(str(roots_folder))}` gives it back to you.\n"
    )
    assert launchctl == [] and _agent().read_text() == EARLIER


def test_an_agent_that_is_a_link_is_written_where_the_link_leads(tmp_path, launchctl):
    """As a write into it does: a person who keeps the file elsewhere keeps the link."""
    kept = tmp_path / "kept.plist"
    kept.write_text(EARLIER)
    _agent().parent.mkdir(parents=True)
    _agent().symlink_to(kept)
    autostart.install()
    assert _agent().is_symlink() and plistlib.loads(kept.read_bytes())["KeepAlive"] == {"SuccessfulExit": False}


def test_launchd_runs_a_command_whose_path_holds_xml_characters(launchctl, monkeypatch):
    monkeypatch.setattr(autostart, "_daemon_command", lambda: ODD)
    autostart.install()
    assert plistlib.loads(_agent().read_bytes())["ProgramArguments"] == ODD


@pytest.fixture
def systemctl(monkeypatch):
    if os.name == "nt":
        pytest.skip("the systemd user unit is made on Linux")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(autostart.shutil, "which", lambda name: f"/usr/bin/{name}")
    asked: list[list[str]] = []
    monkeypatch.setattr(autostart.subprocess, "run", lambda args, **kwargs: asked.append(args))
    return asked


def _exec_start(unit: Path) -> list[str]:
    """ExecStart's words as systemd reads them: `%%` is a `%`, double quotes keep a word whole with `\\` and `\\"`
    escaped, and `$$` is a `$`."""
    [line] = [line for line in unit.read_text().splitlines() if line.startswith("ExecStart=")]
    words = shlex.split(line.removeprefix("ExecStart=").replace("%%", "%"))
    return [word.replace("$$", "$") for word in words]


def test_systemd_runs_a_command_whose_path_holds_spaces_and_specifiers(systemctl, monkeypatch):
    monkeypatch.setattr(autostart, "_daemon_command", lambda: ODD)
    unit = Path(autostart.install().where)
    assert _exec_start(unit) == ODD
    assert systemctl == [["systemctl", "--user", "daemon-reload"], ["systemctl", "--user", "enable", "latet.service"]]


@no_root
def test_a_unit_an_earlier_sudo_left_is_replaced_and_a_folder_of_roots_is_said(systemctl, monkeypatch):
    """`sudo -E latet service install` left a unit of root's, or its folder too: the unit is replaced, the folder said
    with what gives it back, and systemd is asked nothing."""
    unit = Path(autostart.install().where)
    unit.write_text("[Unit]\n")
    unit.chmod(0o444)
    systemctl.clear()
    autostart.install()
    assert "ExecStart=" in unit.read_text() and len(systemctl) == 2
    systemctl.clear()
    unit.parent.chmod(0o555)
    run_as(monkeypatch, PERSON, "linux", {unit.parent: ROOT})
    monkeypatch.setattr("latet.config.os_user_name", lambda: "tom")
    try:
        result = CliRunner().invoke(app, ["service", "install"])
    finally:
        unit.parent.chmod(0o755)
    assert result.exit_code == 1 and systemctl == []
    assert result.output == (
        f"{unit} cannot be written (Permission denied): {unit.parent} is root's, as an earlier `sudo` may have left "
        f"it; `sudo chown -hR tom {shlex.quote(str(unit.parent))}` gives it back to you.\n"
    )


@pytest.mark.skipif(os.name != "nt", reason="the Run key is written on Windows")
def test_the_run_key_runs_a_command_whose_path_holds_spaces_and_shell_characters(monkeypatch):
    import contextlib
    import winreg

    command = [r"C:\Users\Tom & Jerry\50% off\Scripts\pythonw.exe", "-m", "latet.service.daemon"]
    monkeypatch.setattr(autostart, "_daemon_command", lambda: command)
    written: list[str] = []
    monkeypatch.setattr(winreg, "OpenKey", lambda *args: contextlib.nullcontext())
    monkeypatch.setattr(winreg, "SetValueEx", lambda key, name, reserved, kind, value: written.append(value))
    autostart.install()
    [line] = written
    # Split as the program started from the Run key splits its own command line.
    split = ctypes.WinDLL("shell32").CommandLineToArgvW
    split.restype = ctypes.POINTER(ctypes.c_wchar_p)
    count = ctypes.c_int()
    words = split(line, ctypes.byref(count))
    try:
        assert [words[n] for n in range(count.value)] == command
    finally:
        ctypes.WinDLL("kernel32").LocalFree(words)
