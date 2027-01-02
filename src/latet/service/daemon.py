"""Running the gateway as a background daemon: start (detached), stop, status, and the
windowless ``latet-daemon`` entry point used by the login autostart."""

from __future__ import annotations

import calendar
import contextlib
import dataclasses
import http.client
import json
import locale
import logging
import logging.handlers
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from latet import sudo
from latet.config import data_dir, in_container, load_config
from latet.logline import described
from latet.service import listener
from latet.storage.folders import make_private_folder

PID_FILE = "daemon.pid"
NOT_STARTED = "Not started: "  # before the reason, in Latet's own words, of a daemon that refuses to start
START_LOCK = ".start.lock"  # in the data folder: held by the command that starts the daemon and waits for it
_START_WAIT = 120.0  # seconds another command waits for that one: a stop and a slow start
_PROC = Path("/proc")
# The command line of Latet's daemon, as its launcher or as a module, or of `latet serve`.
_LATET = re.compile(r"(?:^|[\s/])(?:latet-daemon|latet\.service\.daemon|latet(?:\.cli\.main)? serve)(?:\s|$)")
_TICKS = 100  # a second, in /proc/PID/stat
_ROUNDED = 2.0  # seconds a clock, or a file's time on some disks, may round by
ROOTS = "the Latet that runs is root's, started by an earlier `sudo`"
ANOTHERS = "in use by another account's Latet"
ANSWER_MOST = 32 * 1024 * 1024  # bytes of an answer read at most: room for the longest, each repository remembered


@dataclass(slots=True)
class Status:
    running: bool
    version: str | None = None
    pid: int | None = None
    port: int = 5283
    masking: bool = False
    reason: str | None = None  # why it is not running, when known
    exited: int | None = None  # the exit code of a daemon that stopped while starting
    said: str | None = None  # and its own reason, where it wrote one
    waiting: int = 0  # batches waiting for you in the Live Reviewer
    viewers: int = 0  # dashboards watching them
    unreadable: int = 0  # vault values the daemon's root key cannot open
    cards: int | None = None  # cards that wait for your approval; None: the daemon does not say
    another: bool = False  # what listens on the port answers as no Latet does, or is another account's: not one's own


def _url(port: int, path: str) -> str:
    return f"http://127.0.0.1:{port}{path}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is the refusal it is (an HTTPError): followed, it would carry the token to wherever it points."""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


def local_urlopen(request: urllib.request.Request | str, timeout: float) -> Any:
    """A call of the command line's to this computer's daemon, never through a proxy whatever HTTP_PROXY, HTTPS_PROXY
    and NO_PROXY say (urllib's own opener sends 127.0.0.1 to a proxy unless NO_PROXY names it), and following no
    redirect (urllib's own follows one to another host, the token with it): the bridge token it carries would reach
    either."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect()).open(request, timeout=timeout)


class CallError(Exception):
    """A call the daemon refused, or that no answer of a daemon's came to. ``status``: the HTTP status it refused with,
    None without an answer; ``answer``: what it said with it, {} where that is no JSON object. Its words are the
    status's own, or the type of what went wrong, which is its cause."""

    def __init__(self, reason: str, status: int | None = None, answer: dict[str, Any] | None = None) -> None:
        super().__init__(reason)
        self.status, self.answer = status, answer or {}


def call(
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    *,
    timeout: float,
    address: str | None = None,
    token: str | None = None,
    most: int = ANSWER_MOST,
) -> dict[str, Any]:
    """The daemon's answer to one of the command line's own calls (``_request``): a JSON object of ``most`` bytes at
    most, as what listens on the port may be another program. One that is shown to be another account's is sent
    nothing, neither the token nor what ``body`` holds. Raises CallError."""
    request = _request(method, path, body, address, token)
    if _of_another_account(_written_pid(), urllib.parse.urlsplit(request.full_url).port or 80):
        raise CallError("its port is in use by another account")
    try:
        with local_urlopen(request, timeout=timeout) as response:
            raw = response.read(most + 1)
        if not raw:
            raise ValueError("empty")
        return json_object(raw, most)
    except urllib.error.HTTPError as refusal:
        answer: dict[str, Any] = {}
        with refusal, contextlib.suppress(OSError, ValueError, http.client.HTTPException):
            answer = json_object(refusal.read(most + 1), most)
        raise CallError(str(refusal.reason), refusal.code, answer) from refusal
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise CallError(type(exc).__name__) from exc


def _request(
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    address: str | None = None,
    token: str | None = None,
) -> urllib.request.Request:
    """A call of the command line's to the daemon at ``address`` (None: this configuration's), with its bridge token
    (None: this data folder's). It says that a command asks, and the agent that runs it: a reload tells the person so,
    and no other route reads either."""
    from latet.cli.agent import agent_name
    from latet.storage.keys import load_bridge_token

    agent = "".join(char for char in agent_name() or "" if char.isascii() and char.isprintable())  # as a header may be
    return urllib.request.Request(  # noqa: S310 - 127.0.0.1 only
        f"{address or _url(load_config().port, '')}{path}",
        data=None if body is None else json.dumps(body).encode(),
        method=method,
        headers={
            "x-latet-token": token if token is not None else load_bridge_token(data_dir()),
            "x-latet-command": "1",
            "x-latet-agent": agent,
            "content-type": "application/json",
        },
    )


def json_object(raw: bytes, most: int) -> dict[str, Any]:
    """An answer, or a file, as the JSON object of ``most`` bytes at most it is, however deep. Raises ValueError."""
    if len(raw) > most:
        raise ValueError("too long")
    try:
        found = json.loads(raw or b"{}")
    except RecursionError:
        raise ValueError("nested too deep") from None
    if not isinstance(found, dict):
        raise ValueError("not a JSON object")
    return found


def _written_pid() -> int | None:
    with contextlib.suppress(ValueError, OSError):
        return int((data_dir() / PID_FILE).read_text().strip())
    return None


def status(port: int | None = None) -> Status:
    port = port or load_config().port
    pid = _written_pid()
    # A closed port takes ~1-2 s to refuse on Windows: probe the socket briefly first.
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.3).close()
    except OSError:
        return Status(False, pid=pid, port=port)
    try:
        with local_urlopen(_url(port, "/_latet/health"), timeout=2) as response:  # no token: who answers is not known
            data = json_object(response.read(ANSWER_MOST + 1), ANSWER_MOST)
    except (OSError, ValueError, http.client.HTTPException) as exc:
        refused = isinstance(exc, urllib.error.HTTPError) and exc.code < 500  # past it a Latet in trouble, maybe
        another = refused or not isinstance(exc, OSError) or _of_another_account(pid, port)
        return Status(False, pid=pid, port=port, another=another)
    if data.get("name") != "latet":
        return Status(False, pid=pid, port=port, another=True)
    pid = _written_pid()  # read again: the daemon writes it as it begins to listen, before it answers
    if _of_another_account(pid, port):
        return Status(False, pid=pid, port=port, another=True, reason=ANOTHERS)
    live = data.get("live") or {}
    parts = data.get("new_parts")
    cards = parts.get("waiting") if isinstance(parts, dict) else None
    return Status(
        True, data.get("version"), pid, port, bool(data.get("masking")),
        waiting=int(live.get("waiting") or 0), viewers=int(live.get("viewers") or 0),
        unreadable=int((data.get("vault") or {}).get("unreadable") or 0),
        cards=cards if type(cards) is int and cards >= 0 else None,
    )  # fmt: skip


def _of_another_account(pid: int | None, port: int) -> bool:
    """Whether what listens on ``port`` is shown to be another account's: never the daemon ``daemon.pid`` names,
    whoever runs it, nor the one a container holds. macOS tells root's from no other account's: root's Latet is known
    there by that number."""
    if in_container() or not listener.anothers(port) or listener.listens(pid, port):
        return False
    return sys.platform != "darwin" or _latet_of_roots(pid) is None


def unanswered(current: Status) -> bool:
    """Whether the daemon ``daemon.pid`` names is what listens on the port and answers nothing: busy, or ending."""
    return not current.running and not current.another and listener.listens(current.pid, current.port)


def _daemon_command() -> list[str]:
    """The windowless launcher when installed, else this interpreter (pythonw on Windows)."""
    launcher = shutil.which("latet-daemon")
    if launcher:
        return [launcher]
    python = Path(sys.executable)
    if os.name == "nt":
        windowless = python.with_name("pythonw.exe")
        if windowless.exists():
            python = windowless
    return [str(python), "-m", "latet.service.daemon"]


# Folders the daemon reads from its environment: a relative one is made absolute for it, as the
# daemon runs in its own folder.
_PATH_VARIABLES = (
    "LATET_DATA_DIR", "LATET_CONFIG", "LATET_ROOT_KEY_FILE", "CLAUDE_CONFIG_DIR", "CODEX_HOME",
    "XDG_CONFIG_HOME",
)  # fmt: skip


def _daemon_env() -> dict[str, str]:
    env = dict(os.environ)
    for name in _PATH_VARIABLES:
        if env.get(name):
            env[name] = str(Path(env[name]).resolve())
    return env


def _reason(lines: list[bytes]) -> str | None:
    """The last reason a daemon wrote in ``lines``, as a terminal may show it; no other line of theirs is ever said: a
    traceback may hold a value."""
    from latet.server.client import printable

    for line in reversed(lines):
        try:
            text = line.decode()
        except UnicodeDecodeError:  # a daemon writes a file in the system's own encoding on Windows
            text = line.decode(locale.getencoding(), "replace")
        if text.startswith(NOT_STARTED):
            return printable(text.removeprefix(NOT_STARTED).strip().rstrip("."), 2000) or None
    return None


def _wrote(out: Path, since: int = 0) -> list[bytes]:
    """The lines of daemon.out from byte ``since``, of its last 64 KiB."""
    try:
        with out.open("rb") as file:
            start = max(since, file.seek(0, os.SEEK_END) - 65536)
            file.seek(start)
            lines = file.read().splitlines()
    except OSError:
        return []
    return lines if start == since else lines[1:]  # the first may be cut


def last_refusal() -> tuple[str, str] | None:
    """When the daemon last refused to start, and its reason, where nothing shows a start after that one: it is the last
    line of daemon.out, and daemon.log, which a daemon that runs writes in, is no newer."""
    logs = data_dir() / "logs"
    said = _reason([line for line in _wrote(logs / "daemon.out") if line.strip()][-1:])
    if said is None:
        return None
    try:
        refused = (logs / "daemon.out").stat().st_mtime
        with contextlib.suppress(FileNotFoundError):  # no daemon has run
            if (logs / "daemon.log").stat().st_mtime > refused:
                return None
    except OSError:
        return None
    return time.strftime("%Y-%m-%d at %H:%M", time.localtime(refused)), said


def start(wait: float = 15.0, patience: float = 90.0, slow: Callable[[], None] | None = None) -> Status:
    """Start the daemon detached; with ``wait=0`` return as soon as it is launched.

    A daemon still starting after ``wait`` seconds is waited for up to ``patience`` seconds in all:
    the first start after an install compiles Python's bytecode, and an antivirus checks the new
    files. ``slow`` is called once then, to say so. One that stops while starting is told at once."""
    from latet.service import ports
    from latet.storage.backup import restoring

    current = status()
    if current.running:
        return current
    if restoring(data_dir()):
        return Status(False, pid=current.pid, port=current.port, reason=RESTORING)
    state = ports.probe(current.port)
    if not state.usable:  # answer at once instead of waiting for a server that cannot bind
        return dataclasses.replace(current, reason=state.reason)
    log_dir = make_private_folder(data_dir() / "logs")
    kwargs: dict = {"stdin": subprocess.DEVNULL, "close_fds": True}
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        kwargs["creationflags"] = flags
    else:
        kwargs["start_new_session"] = True
    # In a folder of its own: started from a project, the daemon would hold that folder, and Windows
    # would not let you rename or delete it while the daemon runs.
    kwargs["cwd"] = log_dir.resolve()
    kwargs["env"] = _daemon_env()
    with (log_dir / "daemon.out").open("ab") as out:
        before = out.seek(0, os.SEEK_END)
        process = subprocess.Popen(_daemon_command(), stdout=out, stderr=out, **kwargs)  # noqa: S603 - fixed argv
    if wait <= 0:
        return status()
    started = time.monotonic()
    told = False
    while (elapsed := time.monotonic() - started) < max(wait, patience):
        current = status()
        if current.running:
            return current
        code = process.poll()
        if code is not None:
            said = _reason(_wrote(log_dir / "daemon.out", before))
            return Status(False, pid=current.pid, port=current.port, exited=code, said=said)
        if elapsed >= wait and not told:
            told = True
            if slow is not None:
                slow()
        time.sleep(0.25)
    return status()


def _latet_of_roots(pid: int | None) -> float | None:
    """When process ``pid`` started, by this computer's clock, where it is a Latet of root's that the person's own can
    take the place of: root runs it, and its command line is Latet's daemon or `latet serve`. Infinity where the system
    does not say when. None for any other, and for what cannot be read; always on Windows, and for root."""
    if pid is None or sys.platform == "win32" or os.getuid() == 0:
        return None
    try:
        if sys.platform == "darwin":
            command = ["/bin/ps", "-ww", "-o", "uid=,lstart=,command=", "-p", str(pid)]
            plain = {"LC_ALL": "C", "TZ": "UTC0"}  # a start as `Sat Jan  2 00:13:33 2027`, in UTC
            shown = subprocess.run(  # noqa: S603
                command, capture_output=True, text=True, timeout=5, check=False, env=plain
            ).stdout
            uid, _, words = shown.strip().partition(" ")
        else:
            lines = (_PROC / str(pid) / "status").read_text().splitlines()
            uid = next((line.split()[1] for line in lines if line.startswith("Uid:")), "")
            words = (_PROC / str(pid) / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        if uid != "0" or _LATET.search(words) is None:
            return None
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None
    try:
        if sys.platform == "darwin":  # the clock as it was then
            return calendar.timegm(time.strptime(" ".join(words.split()[:5]), "%a %b %d %H:%M:%S %Y"))
        # In ticks since this computer started, the time it slept included; by the clock as it is now.
        ticks = int((_PROC / str(pid) / "stat").read_text().rpartition(")")[2].split()[19])
        return time.time() - time.clock_gettime(time.CLOCK_BOOTTIME) + ticks / _TICKS
    except (OSError, ValueError, IndexError):
        return math.inf


def roots_own(pid: int | None) -> bool:
    """Whether process ``pid`` is a Latet of root's and the daemon that wrote ``daemon.pid``: it is older than the file.
    A number names one process at a time, so one that started after it took the number of a daemon that is gone. A clock
    put forward after the start makes the daemon look younger on Linux, and it is then known by its token alone
    (``roots_there``)."""
    started = _latet_of_roots(pid)
    with contextlib.suppress(OSError):
        return started is not None and started <= (data_dir() / PID_FILE).stat().st_mtime + _ROUNDED
    return False


def _not_roots(port: int) -> bool:
    """Whether what listens on 127.0.0.1:``port`` is shown to be no process of root's. Linux says to everyone whose each
    listening socket is; macOS to root alone, so there nothing shows it."""
    accounts = {account for account, _ in listener.sockets(port, _PROC)}
    return bool(accounts) and "0" not in accounts


def roots_there(current: Status) -> bool:
    """Whether root's Latet, the daemon that wrote this folder's ``daemon.pid``, is what holds this configuration's
    port: it answers there, or what holds the port answers nothing, as one that is busy. It is shown by its age, or,
    while it answers, by this folder's token, which it takes; never where the port is shown to be another account's."""
    if current.another or _latet_of_roots(current.pid) is None or not _may_hold(current):
        return False
    return roots_own(current.pid) or (current.running and _takes_the_token(current.port) is True)


def may_be_roots(current: Status) -> bool:
    """Whether what holds the port and answers nothing may be root's Latet, where ``roots_there`` cannot tell: words
    with no pid, as the number in ``daemon.pid`` may be another Latet's of root's."""
    return not current.another and _latet_of_roots(current.pid) is not None and _may_hold(current)


def _may_hold(current: Status) -> bool:
    from latet.service import ports

    held = current.reason or ("latet" if current.running else ports.probe(current.port).reason)
    return (held == "latet" or held.startswith("in use")) and not _not_roots(current.port)


def _takes_the_token(port: int) -> bool | None:
    """Whether the Latet on ``port`` takes this folder's token; None where it does not say."""
    try:
        return call("GET", "/_latet/engine/v1/ping", timeout=3, address=_url(port, "")).get("ok") is True or None
    except CallError as refusal:
        return False if refusal.status in (401, 403) else None


def shows_who(port: int) -> str:
    """The command that shows which process listens on ``port``, whoever runs it."""
    if sys.platform == "darwin":
        return f"`sudo lsof -nP -iTCP:{port} -sTCP:LISTEN`"
    return f"`sudo ss -ltnp 'sport = :{port}'`"


def whose(current: Status) -> str | None:
    """That the daemon that runs is root's, and what puts the person's own in its place or why it goes on, in words with
    no full stop at the end; None where it is not shown to be root's."""
    if current.pid is None or not roots_there(current):
        return None
    if _takes_the_token(current.port) is False:  # nor would it take what ends it
        return refused_by(current)
    return _why_roots_goes_on(current.pid) or f"{ROOTS}: `latet start` puts your own in its place"


def refused_by(current: Status) -> str:
    """What is known of a Latet that refused this folder's token where ``roots_there`` holds."""
    return (
        f"what answers on 127.0.0.1:{current.port} refused this data folder's token: root's Latet, started by an "
        f"earlier `sudo` ({_ends(current.pid or 0)}), or another person's"
    )


def _left_of_roots() -> str | None:
    from latet.config import config_path

    return sudo.left_in(data_dir()) or sudo.left_by_root(config_path())


def start_own(slow: Callable[[], None] | None = None) -> tuple[Status, str | None]:
    """``start``, for a command that waits for the daemon and goes on with it. Where the one that runs is root's, the
    person's own takes its place, or it goes on, as it protects the agents, where the person's own could not start or
    it does not end; then also what to say of it. The agents' address is the same throughout: in between nothing
    answers there, and their requests fail. One command at a time: another waits for the daemon this one starts."""
    from latet.storage.upgrade_copies import CopyError, file_held

    current = status()
    roots = roots_there(current)
    if current.running and not roots:
        return current, None
    if roots and (goes_on := _why_roots_goes_on(current.pid or 0)) is not None:
        return current, goes_on
    if os.name == "nt" and not roots and not roots_own(current.pid):  # no daemon of root's there
        return start(slow=slow), None
    with contextlib.ExitStack() as held:
        alone = False
        with contextlib.suppress(CopyError, OSError):  # not to be had: ``start`` says what is wrong with the folder
            held.enter_context(file_held(make_private_folder(data_dir()) / START_LOCK, _START_WAIT))
            alone = True
        current = status()
        if current.pid is not None and roots_there(current):
            if alone:
                return _in_roots_place(current.pid, slow)
            return current, f"{ROOTS}: {_ends(current.pid)}"
        if current.running:
            return current, None
        # Root's with this port free: config.yaml named another when it started, or it is ending.
        elsewhere = current.pid if roots_own(current.pid) else None
        current = start(slow=slow)
        return current, _still_runs(elsewhere) if current.running else None


def _still_runs(roots: int | None) -> str | None:
    """Root's daemon, process ``roots``, beside the person's own, which has the port: nothing names it from now on, as
    ``daemon.pid`` is the person's own's."""
    if _latet_of_roots(roots) is None:
        return None
    return (
        "your own Latet has the port now, and root's, started by an earlier `sudo`, still runs without it: "
        f"`sudo kill {roots}` ends it"
    )


def _why_roots_goes_on(roots: int) -> str | None:
    """Why root's daemon, process ``roots``, is not ended, in words to say: the person's own could not start in its
    place, or not open what the vault holds. None where nothing is in the way."""
    from latet.storage.backup import restoring
    from latet.storage.keys import RootKeyError, find_root_key

    if restoring(data_dir()):
        return f"{ROOTS}, and goes on: {RESTORING}"
    if (left := _left_of_roots()) is not None:
        return f"{ROOTS}, and goes on: {left}, and then `latet start` puts your own in its place"
    try:
        found = find_root_key(data_dir())
    except Exception as exc:  # a key kept damaged, or that cannot be read
        why = exc if isinstance(exc, RootKeyError) else described(exc)
        return f"{ROOTS}, and goes on: your own would not start, as its vault's key cannot be read ({why})"
    if found is None and (data_dir() / "latet.db").exists():
        return (
            f"{ROOTS}, and goes on: your own would not find the key that opens its vault. Unlock the system's keyring, "
            f"if it is locked, and run `latet start` again. Or end root's with `sudo kill {roots}`: `latet start` then "
            "says how your own starts, with that key or with a new vault"
        )
    return None


def _ends(pid: int) -> str:
    return f"`sudo kill {pid}` ends it, and then `latet start` starts your own"


def _in_roots_place(roots: int, slow: Callable[[], None] | None) -> tuple[Status, str | None]:
    """Root's daemon, process ``roots``, ended by its own shutdown, which takes this folder's token, and the person's
    own started. Only one that refuses the token goes on: one that is busy has been asked all the same, and ends when
    it gets to it."""
    from latet.service import ports

    asked = stop()
    ended = not asked.refused and wait_exit(roots)  # its vault and history closed
    # Not ended, but its port closed: the person's own can listen there.
    if not ended and _latet_of_roots(roots) is not None and (held := ports.probe(load_config().port).reason) != "free":
        current = status()
        if not current.running:  # what the command says of it then: whose it is, and what ends it
            return dataclasses.replace(current, reason=held if held.startswith("in use") else None), None
        if asked.refused:
            return current, refused_by(current)
        return current, f"{ROOTS}, and was asked to end, and has not yet: {_ends(roots)}"
    current = start(slow=slow)
    until = time.monotonic() + 5
    while not current.running and current.exited is not None and time.monotonic() < until:
        time.sleep(0.25)  # ended because another command's own start came first: that one is about to answer
        current = dataclasses.replace(status(), exited=current.exited, said=current.said)
    if not current.running:
        return current, ("root's Latet was ended, and your own did not start: your agents' requests fail until it does")
    if not ended and (said := _still_runs(roots)) is not None:
        return current, said
    return current, (
        "your own Latet took the place of root's, which an earlier `sudo` had started: requests under way in other "
        "windows were cut"
    )


@dataclass(frozen=True, slots=True)
class Stopped:
    """What ``stop`` did: true once no Latet of this folder's is on the port. ``refused``: what answers there refused
    this folder's token (another folder's Latet), so nothing was ended, and a `latet stop` again would not end it."""

    stopped: bool
    refused: bool = False

    def __bool__(self) -> bool:
        return self.stopped


def stop(timeout: float = 10.0) -> Stopped:
    """Ask this data folder's daemon to exit, and end its process by the PID it wrote only once it accepted and did not
    exit within ``timeout``: what refuses this folder's token (another folder's Latet) is never ended, whatever
    ``daemon.pid`` names, and what is shown to be another account's, or no Latet, is not even sent it. Whether no Latet
    of this folder's is on the port now; ``daemon.pid`` is removed only where nothing else is."""
    port = load_config().port
    request = _request("POST", "/_latet/admin/shutdown")
    accepted = refused = False
    if not status(port).another:
        try:
            local_urlopen(request, timeout=3).close()  # accepted, whatever it says: nothing of it is read
            accepted = True
        except urllib.error.HTTPError as refusal:
            refusal.close()
            refused = True
        except (OSError, http.client.HTTPException):
            pass  # nothing answers there, no answer in time, or no HTTP
    deadline = time.monotonic() + timeout
    while not refused and time.monotonic() < deadline:
        if not there(status(port)):
            break
        time.sleep(0.2)
    current = status(port)
    if accepted and there(current) and current.pid:
        _kill(current.pid)
        time.sleep(0.5)
    current = status(port)
    stopped = not there(current) and not roots_there(current)
    # Root's still there, busy or ending, is known by daemon.pid alone.
    if stopped and not current.another and _latet_of_roots(current.pid) is None:
        with contextlib.suppress(OSError):
            (data_dir() / PID_FILE).unlink()
    return Stopped(stopped, refused and not stopped)


def there(current: Status) -> bool:
    """Whether a Latet is on the port, or this folder's own, busy, which answers nothing."""
    return current.running or unanswered(current)


def stop_and_wait(was: Status | None = None) -> bool:
    """Stop the daemon and wait for its process to end, as before its files are replaced or moved: whether it ended.
    Its port closes first, while it still closes its vault and history, and Windows replaces no file a program holds.
    ``was``: its status read just before, when the caller has it."""
    was = was or status()
    busy = unanswered(was)
    if not stop() and busy:
        return False
    return not ((was.running or busy) and was.pid) or wait_exit(was.pid)


RESTORING = "a restore is under way: finish it, or `latet restore --abort`"


def wait_exit(pid: int, timeout: float = 15.0) -> bool:
    """Wait for process ``pid`` to end (its files closed); whether it did within ``timeout``."""
    if sys.platform == "win32":  # there os.kill(pid, 0) would end it
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return True  # gone already
        try:
            return kernel32.WaitForSingleObject(handle, int(timeout * 1000)) == 0
        finally:
            kernel32.CloseHandle(handle)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            pass  # someone else's: still there
        time.sleep(0.1)
    return False


def _kill(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, check=False)  # noqa: S603,S607
    else:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, 15)


class _DaemonLog:
    """daemon.log as the output a server's log writes its lines to (``configure_logging``): each line appended by a
    rotating file handler, rotated as before (5 MB, three copies, UTF-8)."""

    def __init__(self, path: Path) -> None:
        self._file = logging.handlers.RotatingFileHandler(path, maxBytes=5_000_000, backupCount=3, encoding="utf-8")
        self._file.terminator = ""  # each line comes with its own end

    def write(self, text: str) -> int:
        self._file.emit(logging.makeLogRecord({"msg": text}))  # the line as it is: no arguments to format
        return len(text)

    def flush(self) -> None:
        self._file.flush()


def configure_file_logging() -> Path:
    """Under pythonw there is no console (sys.stdout is None): log to a rotating file instead, with a server's own
    logging (one code path, ``latet.server.logs.configure_logging``): its text lines, their fields where daemon.log had
    them and the same redaction of what a line must never hold (a launch key, a token, a library's arguments, an
    error's words) as a second layer; Latet's records from INFO, uvicorn's from INFO, every other library's from
    WARNING; one line per request (``RequestLog``, which ``run_server`` puts in front of the app), uvicorn's access
    lines off."""
    from typing import TextIO, cast

    from latet.server.logs import configure_logging

    log_dir = make_private_folder(data_dir() / "logs")
    path = log_dir / "daemon.log"
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")  # noqa: SIM115 - process-lifetime sink
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")  # noqa: SIM115
    configure_logging("text", "info", stream=cast(TextIO, _DaemonLog(path)))
    return path


def main() -> None:
    """``latet-daemon``: the gateway in the background, logging to a file."""
    if sudo.in_a_persons_home():  # exit 0: a service manager does not restart it in a loop
        from latet.cli.as_root import say_refused

        say_refused("latet-daemon")
        raise SystemExit(0)
    configure_file_logging()
    from latet.cli.main import run_server

    run_server(log_config=None, background=True)


if __name__ == "__main__":
    main()
