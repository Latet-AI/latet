"""Whose process listens on a port of this computer's: what the system shows, and nothing sent there to ask."""

import os
import socket
import subprocess
import sys
from types import SimpleNamespace

import pytest

from latet.service import listener


@pytest.fixture
def port():
    """One that a program of one's own, this one, listens on: it answers nobody."""
    with socket.create_server(("127.0.0.1", 0)) as listening:
        yield listening.getsockname()[1]


def test_ones_own_program_is_known_on_this_system(port):
    assert listener.listens(os.getpid(), port) is True
    assert listener.anothers(port) is False


def test_another_program_of_ones_own_is_not_what_listens_there(port):
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        assert listener.listens(other.pid, port) is False
    finally:
        other.kill()
        other.wait()
    assert listener.listens(other.pid, port) is False and listener.listens(None, port) is False


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own port mapper")
def test_a_program_of_windows_own_account_is_anothers():
    from latet.storage import folders

    with socket.socket() as asked:
        asked.settimeout(1)
        if asked.connect_ex(("127.0.0.1", 135)) != 0:
            pytest.skip("nothing listens on port 135 here")
    (pid,) = listener._pids(135) or {0}
    sessions = listener._sessions()
    try:
        folders.sid_of(pid)
    except OSError:
        if sessions.get(pid) == sessions.get(os.getpid()):  # a service runs the tests, as on a build server
            pytest.skip("Windows tells this account nothing of it")
    assert listener.anothers(135) is True
    assert listener.listens(os.getpid(), 135) is False


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' sessions")
@pytest.mark.parametrize(
    ("error", "listed", "said"),
    [
        (PermissionError(13, "denied"), True, [False, True, True]),
        (PermissionError(13, "denied"), False, [False, False, False]),
        (OSError(22, "no such process"), True, [False, True, False]),
    ],
    ids=["refused", "no-list", "gone"],
)
def test_a_process_windows_says_nothing_of_is_known_by_its_session(monkeypatch, error, listed, said):
    """One's own that runs as administrator is refused too, and is in one's own session. One that has ended, and left
    its socket to another, is in none: refused, it is another account's."""
    from latet.storage import folders

    def refused(pid):
        raise error

    monkeypatch.setattr(folders, "sid_of", refused)
    monkeypatch.setattr(listener, "_sessions", lambda: {os.getpid(): 2, 41: 2, 42: 3} if listed else {})
    assert [listener._of_another(pid) for pid in (41, 42, 43)] == said


TCP = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"


def _row(address: str, number: int, account: int, state: str = "0A", inode: int = 777) -> str:
    return f"   0: {address}:{number:04X} 00000000:0000 {state} 00000000:00000000 00:00000000 00000000 {account} 0 {inode} 1\n"


@pytest.fixture
def linux(tmp_path, monkeypatch):
    """``/proc`` of a Linux computer's, for account 1000's command."""
    (tmp_path / "net").mkdir()
    monkeypatch.setattr(listener, "PROC", tmp_path)
    monkeypatch.setattr(listener, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(os, "getuid", lambda: 1000, raising=False)
    return tmp_path


@pytest.mark.parametrize(
    ("rows", "said"),
    [
        ([("0100007F", 5283, 1001)], True),
        ([("00000000", 5283, 1001)], True),
        ([("0100007F", 5283, 1000)], False),
        ([("0" * 16 + "FFFF000000000000", 5283, 1001)], True),  # ::ffff:0.0.0.0, which any account may take
        ([("0" * 20 + "FFFF00000000", 5283, 1001)], True),
        ([("0100007F", 5283, 0)], False),  # root's: the port of a container, perhaps
        ([("0200007F", 5283, 1001)], False),  # it takes what goes to 127.0.0.2
        ([("0100007F", 5284, 1001)], False),
        ([("0100007F", 5283, 1001, "01")], False),  # a connection, no listener
        ([], False),
    ],
    ids=[
        "anothers",
        "every-address",
        "ones-own",
        "mapped",
        "mapped-big-endian",
        "roots",
        "another-address",
        "another-port",
        "connected",
        "none",
    ],
)
def test_linux_says_whose_each_listening_socket_is(linux, rows, said):
    (linux / "net" / "tcp").write_text(TCP + "".join(_row(*row) for row in rows))
    assert listener.anothers(5283) is said


@pytest.mark.parametrize(
    ("lsof", "another", "own"),
    [
        (SimpleNamespace(stdout="", stderr="", returncode=1), True, False),  # it lists one's own alone
        (SimpleNamespace(stdout="4242\n", stderr="", returncode=0), False, True),
        (SimpleNamespace(stdout="", stderr="lsof: can't open /dev/kmem", returncode=1), False, False),
        (FileNotFoundError(2, "no lsof"), False, False),
        (subprocess.TimeoutExpired("lsof", 5), False, False),
    ],
    ids=["none-of-ones-own", "ones-own", "cannot-look", "no-lsof", "stuck"],
)
def test_macos_says_which_of_ones_own_listen(monkeypatch, port, lsof, another, own):
    asked = []

    def run(command, **_settings):
        asked.append(command)
        if isinstance(lsof, Exception):
            raise lsof
        return lsof

    monkeypatch.setattr(listener, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(listener, "subprocess", SimpleNamespace(run=run, SubprocessError=subprocess.SubprocessError))
    assert listener.anothers(port) is another and listener.listens(4242, port) is own
    assert all(f"-iTCP:{port}" in command and "-sTCP:LISTEN" in command for command in asked)


def test_macos_takes_no_port_that_closed_meanwhile_for_anothers(monkeypatch, port):
    """`lsof` shows nothing of a program of another's, and nothing of a port that nobody has."""
    none = SimpleNamespace(stdout="", stderr="", returncode=1)
    monkeypatch.setattr(listener, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(listener, "_lsof", lambda number: set())
    monkeypatch.setattr(listener, "subprocess", SimpleNamespace(run=lambda *a, **k: none))
    with socket.create_server(("127.0.0.1", 0)) as closed:
        gone = closed.getsockname()[1]
    assert listener.anothers(port) is True and listener.anothers(gone) is False


@pytest.mark.parametrize("refused_at", ["the-folder", "each-link"])
@pytest.mark.parametrize(
    ("me", "its", "own"),
    [(0, 1000, True), (0, 1001, False), (1000, 1000, False)],
    ids=["root", "root-and-another-account", "no-root"],
)
def test_root_that_may_not_read_what_a_process_opened_knows_it_by_its_account(
    linux, monkeypatch, refused_at, me, its, own
):
    """`sudo latet stop` in a container, where root may not trace another account's process."""
    (linux / "net" / "tcp").write_text(TCP + _row("0100007F", 5283, 1000))
    (linux / "4242" / "fd").mkdir(parents=True)
    (linux / "4242" / "fd" / "7").write_text("")
    (linux / "4242" / "status").write_text(f"Name:\tlatet-daemon\nUid:\t{its}\t{its}\t{its}\t{its}\n")
    monkeypatch.setattr(os, "getuid", lambda: me, raising=False)

    def refused(*args):
        raise PermissionError(13, "denied")

    with monkeypatch.context() as patched:
        patched.setattr(*((type(linux), "iterdir") if refused_at == "the-folder" else (os, "readlink")), refused)
        assert listener.listens(4242, 5283) is own
