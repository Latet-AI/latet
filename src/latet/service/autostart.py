"""Start the daemon at login: HKCU Run key (Windows), launchd agent (macOS), systemd user unit (Linux).
None of them needs administrator rights."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple
from xml.sax.saxutils import escape

from latet import sudo
from latet.config import write_atomic
from latet.server.service import systemd_quoted
from latet.service.daemon import _daemon_command

_NAME = "Latet"
_LABEL = "dev.latet.daemon"


AT_NEXT_LOGIN = (
    "Latet starts at your next login: launchd starts it in a desktop session, and none of yours is open now."
)


class Installed(NamedTuple):
    """Where Latet is set to start at login, and a line to say with it (None: nothing to add)."""

    where: str
    note: str | None = None


class NotInstalled(Exception):
    """Why Latet is not set to start at login, in words that end no sentence: root asked on macOS, what starts it cannot
    be written, or launchd did not load it (with launchctl's own words)."""


def _write(path: Path, text: str) -> bool:
    """Write what starts Latet at login, whole and in place of what is there, whoever owns that: one an earlier `sudo`
    left in a folder of the person's is replaced. Where ``path`` is a link, what it leads to. Returns whether another
    was there; one that cannot be read is another."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        there = path.exists()
        try:
            same = there and path.read_bytes() == text.encode()
        except OSError:
            same = False
        write_atomic(path.resolve(), text)
    except OSError as exc:
        left = sudo.left_by_root(path)
        why = f"{path} cannot be written ({exc.strerror or type(exc).__name__})"
        raise NotInstalled(f"{why}: {left}" if left else why) from None
    return there and not same


def install() -> Installed:
    command = _daemon_command()
    if os.name == "nt":
        import winreg

        # Quoted for the program's own splitting of its command line. Explorer may read a `%NAME%` pair in a Run
        # value as an environment variable, whatever the value's type, and nothing escapes it there.
        line = subprocess.list2cmdline(command)
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, _NAME, 0, winreg.REG_SZ, line)
        return Installed(f"HKCU\\...\\Run\\{_NAME} = {line}")
    if sys.platform == "darwin":
        if os.getuid() == 0:
            # Root has no desktop session, and macOS's sudo keeps the person's home: launchd would not load the agent,
            # and the person could not write it again.
            raise NotInstalled(
                "Latet starts at your login, not at root's: run the command again as yourself, without sudo"
            )
        plist = Path.home() / "Library" / "LaunchAgents" / f"{_LABEL}.plist"
        # Written by hand, not by plistlib, so that an agent that does not change keeps its bytes and is not booted out.
        args = "".join(f"<string>{escape(a)}</string>" for a in command)
        text = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
            f'<plist version="1.0"><dict><key>Label</key><string>{_LABEL}</string>'
            f"<key>ProgramArguments</key><array>{args}</array>"
            # Started again when it fails, as systemd's Restart=on-failure: never after `latet stop`, a restore under
            # way or a Latet already running there, which exit 0.
            "<key>RunAtLoad</key><true/><key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>"
            "</dict></plist>\n"
        )
        domain = f"gui/{os.getuid()}"
        if _write(plist, text):
            # launchd keeps the agent it loaded until it is booted out, which stops the daemon it started: only an
            # agent that changes is, so that bootstrap does not leave the earlier one in effect until the next login.
            subprocess.run(["launchctl", "bootout", domain, str(plist)], check=False, capture_output=True)  # noqa: S603,S607
        bootstrap = subprocess.run(  # noqa: S603
            ["launchctl", "bootstrap", domain, str(plist)],  # noqa: S607
            check=False,
            capture_output=True,
            text=True,
            errors="replace",
        )
        # bootstrap fails too for an agent launchd already holds, as after an install that changes nothing: whether
        # launchd holds the agent now is what tells.
        held = subprocess.run(["launchctl", "print", f"{domain}/{_LABEL}"], check=False, capture_output=True)  # noqa: S603,S607
        if held.returncode == 0:
            return Installed(str(plist))
        # No desktop session of the user's, as over SSH (bootstrap answers 125): launchd loads the agents in
        # ~/Library/LaunchAgents at the next login.
        session = subprocess.run(["launchctl", "print", domain], check=False, capture_output=True)  # noqa: S603,S607
        if session.returncode != 0:
            return Installed(str(plist), AT_NEXT_LOGIN)
        # Its first line: the next one says to run the command again as root, whose agents are not the user's.
        said = bootstrap.stderr.strip().partition("\n")[0] or f"launchctl bootstrap exited {bootstrap.returncode}"
        raise NotInstalled(f"launchd did not load {plist} ({said})")
    unit = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user" / "latet.service"
    _write(
        unit,
        "[Unit]\nDescription=Latet privacy firewall for AI agents\n\n"
        f"[Service]\nExecStart={' '.join(systemd_quoted(word) for word in command)}\nRestart=on-failure\n\n"
        "[Install]\nWantedBy=default.target\n",
    )
    if shutil.which("systemctl"):
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=False, capture_output=True)  # noqa: S607
        subprocess.run(["systemctl", "--user", "enable", "latet.service"], check=False, capture_output=True)  # noqa: S607
    return Installed(str(unit))


def uninstall() -> str:
    if os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.DeleteValue(key, _NAME)
        except FileNotFoundError:
            return "not installed"
        return "removed"
    if sys.platform == "darwin":
        plist = Path.home() / "Library" / "LaunchAgents" / f"{_LABEL}.plist"
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}", str(plist)], check=False, capture_output=True)  # noqa: S603,S607
        plist.unlink(missing_ok=True)
        return "removed"
    unit = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user" / "latet.service"
    if shutil.which("systemctl"):
        subprocess.run(["systemctl", "--user", "disable", "latet.service"], check=False, capture_output=True)  # noqa: S607
    unit.unlink(missing_ok=True)
    return "removed"


def installed() -> bool:
    if os.name == "nt":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
                winreg.QueryValueEx(key, _NAME)
        except FileNotFoundError:
            return False
        return True
    if sys.platform == "darwin":
        return (Path.home() / "Library" / "LaunchAgents" / f"{_LABEL}.plist").exists()
    return (
        Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user" / "latet.service"
    ).exists()
