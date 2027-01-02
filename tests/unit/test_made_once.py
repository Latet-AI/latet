"""The secrets a first start makes, when several processes start at once (the login's daemon, an agent's wrapper, a
plugin; two `latet server init`): all of them go on with the one that stays, with no lock and no hard link, which some
network disks do not take. Two bridge tokens leave a daemon that refuses this folder's commands, and two keys values
that open no more.

Two ways to see it: processes that start together, many times; and one start stopped at each of its steps in turn,
where another one runs whole, or where the first is cut off as by a crash."""

from __future__ import annotations

import base64
import contextlib
import errno
import multiprocessing
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.backends import null
from keyring.errors import PasswordDeleteError, PasswordSetError

from latet.config import write_private_once
from latet.server import instance
from latet.server.master import MasterKey, MasterKeyError
from latet.storage import keys

TOGETHER = 6
_LINK = os.link


class FileKeyring(KeyringBackend):
    """A keyring every process of a test shares: a file for each entry. It puts an entry in the place of another in one
    step; or, ``as_macos``, as keyring does in the macOS keychain: the one there is deleted, then the new one is added,
    and refused where another process put one there in between."""

    priority = -10

    def __init__(self, folder: Path, as_macos: bool = False) -> None:
        super().__init__()
        self.folder, self.as_macos = folder, as_macos

    def _entry(self, service: str, username: str) -> Path:
        return self.folder / f"{service}@{username}"

    def get_password(self, service, username):
        try:
            return _held(self._entry(service, username).read_text)
        except FileNotFoundError:
            return None

    def set_password(self, service, username, password):
        handle, name = tempfile.mkstemp(dir=self.folder.parent)
        os.write(handle, password.encode())
        os.close(handle)
        entry = self._entry(service, username)
        if not self.as_macos:
            _held(lambda: os.replace(name, entry))
            return
        try:
            with contextlib.suppress(FileNotFoundError):
                _held(entry.unlink)
            _LINK(name, entry)
        except FileExistsError:
            raise PasswordSetError("the item is there already") from None
        finally:
            _held(lambda: os.unlink(name))

    def delete_password(self, service, username):
        try:
            _held(self._entry(service, username).unlink)
        except OSError:
            raise PasswordDeleteError(username) from None


def _held(do):
    """``do()``, again while Windows refuses it because another process has the file open."""
    for _ in range(2000):
        try:
            return do()
        except PermissionError:
            time.sleep(0.0005)
    raise AssertionError("a file of the test's keyring that stays open")


def _no_links(*args, **kwargs):
    raise OSError(errno.EPERM, "Operation not permitted")


def _master_key(folder: Path) -> str:
    """What `latet server init` and a server then do with the file of the master key: the key that seals."""
    settings = SimpleNamespace(master_key_file=folder / "master.key")
    instance.ensure_master_key(settings, object())
    return MasterKey.load(settings)._keys[-1].hex()


def _started(what: str, folder: Path) -> str:
    """The secret a start goes on with."""
    if what == "master":
        return _master_key(folder)
    if what == "token":
        return keys.load_bridge_token(folder)
    return keys.load_root_key(folder).hex()


_FILES = {"token": "bridge.token", "root": "root.key", "master": "master.key"}


def _stays(what: str, folder: Path, entries: Path | None) -> str:
    """The secret the next start finds; and nothing else is left beside it, of a draft or in the keyring."""
    if entries is not None:
        assert [path.name for path in entries.iterdir()] == ["latet@root-key"]
        assert [path.name for path in folder.iterdir()] == ["root.key.first"]
        return base64.b64decode((entries / "latet@root-key").read_text(), validate=True).hex()
    place = ["root.key.first"] if what == "root" else []
    assert sorted(path.name for path in folder.iterdir()) == [_FILES[what], *place]
    kept = (folder / _FILES[what]).read_text("utf-8")
    if sys.platform != "win32":
        assert stat.S_IMODE((folder / _FILES[what]).stat().st_mode) == 0o600
    if what == "token":
        assert kept.startswith(keys.BRIDGE_PREFIX) and len(kept) == len(keys.new_bridge_token())
        return kept
    return base64.b64decode(kept.strip(), validate=True).hex()


@pytest.fixture(autouse=True)
def _no_key_named(monkeypatch):
    for name in ("LATET_BRIDGE_TOKEN", "LATET_ROOT_KEY", "LATET_ROOT_KEY_FILE", "LATET_MASTER_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(instance, "_sealed", lambda database: False)


# Processes that start together.


def _asked(orders, barrier) -> None:
    """One of the processes: for each folder, at the same moment as the others, the secret it goes on with."""
    instance._sealed = lambda database: False
    os.fsync = lambda fd: None  # a hundred times the rounds in the same time
    while (order := orders.recv()) is not None:
        what, folders, entries, as_macos, same_pid = order
        os.environ["LATET_KEYRING"] = "on" if entries else "off"
        os.link = _no_links
        pid, os.getpid = os.getpid, (lambda: 1) if same_pid else os.getpid
        answers = []
        for folder in map(Path, folders):
            if entries:  # a keyring of its own for each round
                keyring.set_keyring(FileKeyring(Path(entries) / folder.name, as_macos))
            barrier.wait(60)
            try:
                answers.append(_started(what, folder))
            except Exception as exc:  # a start that fails is an answer too
                answers.append(f"{type(exc).__name__}: {exc}")
        os.getpid = pid
        orders.send(answers)


@pytest.fixture(scope="module")
def processes():
    """Six processes that wait for work: what each goes on with, for each folder."""
    spawned = multiprocessing.get_context("spawn")
    barrier = spawned.Barrier(TOGETHER)
    pairs = [spawned.Pipe() for _ in range(TOGETHER)]
    running = [spawned.Process(target=_asked, args=(theirs, barrier), daemon=True) for _, theirs in pairs]
    with pytest.MonkeyPatch.context() as environment:
        for name in ("LATET_BRIDGE_TOKEN", "LATET_ROOT_KEY", "LATET_ROOT_KEY_FILE", "LATET_MASTER_KEY"):
            environment.delenv(name, raising=False)
        for process in running:
            process.start()

    def ask(what, folders, entries=None, as_macos=False, same_pid=False) -> list[set[str]]:
        for ours, _ in pairs:
            ours.send((what, [str(folder) for folder in folders], entries and str(entries), as_macos, same_pid))
        answers = [ours.recv() for ours, _ in pairs]
        return [set(each) for each in zip(*answers, strict=True)]

    yield ask
    for ours, _ in pairs:
        ours.send(None)
    for process in running:
        process.join(30)


@pytest.mark.parametrize(
    ("what", "how", "rounds"),
    [
        ("token", "", 100),
        ("root", "", 200 if os.name == "nt" else 800),
        ("master", "", 150),
        ("token", "empty", 50),
        ("root", "empty", 50),
        ("root", "same-pid", 100),  # two containers on one volume: each is process 1 of its own
        ("root", "keyring", 20),
        ("root", "keyring-as-macos", 20),
    ],
)
def test_processes_that_start_at_once_go_on_with_the_secret_that_stays(processes, tmp_path, what, how, rounds):
    folders = [tmp_path / f"data-{n}" for n in range(rounds)]
    entries = tmp_path / "keyring" if how.startswith("keyring") else None
    for folder in folders:
        folder.mkdir(mode=0o700)
        if how == "empty":
            (folder / _FILES[what]).touch()
        if entries is not None:
            (entries / folder.name).mkdir(parents=True)
    answers = processes(what, folders, entries, how == "keyring-as-macos", how == "same-pid")
    for folder, said in zip(folders, answers, strict=True):
        assert said == {_stays(what, folder, entries and entries / folder.name)}, folder.name


# One start stopped at each of its steps.


class _CutOffError(BaseException):
    """The process ended there: nothing it does after is done."""


class _Steps:
    """Each thing a start asks of the system's folders or of the keyring, counted: at the ``n``th, ``then()`` first."""

    def __init__(self, monkeypatch) -> None:
        self.waiting: list[tuple[int, object]] = []
        self.taken, self.dead = 0, False
        for name in ("mkdir", "open", "write", "link", "rename", "replace", "unlink", "rmdir"):
            monkeypatch.setattr(os, name, self._counted(getattr(os, name)))
        monkeypatch.setattr(Path, "read_bytes", self._counted(Path.read_bytes))

    def _counted(self, real):
        def counted(*args, **kwargs):
            self.step()
            return real(*args, **kwargs)

        return counted

    def step(self) -> None:
        if self.dead:
            raise _CutOffError
        self.taken += 1
        if self.waiting and self.taken == self.waiting[0][0]:
            then = self.waiting.pop(0)[1]
            left, self.waiting, taken = self.waiting, [], self.taken
            then()
            self.waiting, self.taken = left, taken

    def cut_off(self) -> None:
        self.dead = True
        raise _CutOffError

    def run(self, start, *stops) -> bool:
        """``start()``, stopped at each step of ``stops``: whether it had that many."""
        self.waiting, self.taken, self.dead = sorted(stops, key=lambda stop: stop[0]), 0, False
        with contextlib.suppress(_CutOffError):
            start()
        reached, self.waiting, self.dead = not self.waiting, [], False
        return reached


class _SteppedKeyring(KeyringBackend):
    """A keyring in memory whose every step is one of ``_Steps``; ``as_macos``: as ``FileKeyring``."""

    priority = -10

    def __init__(self, steps: _Steps, as_macos: bool) -> None:
        super().__init__()
        self.steps, self.as_macos, self.kept = steps, as_macos, {}

    def get_password(self, service, username):
        self.steps.step()
        return self.kept.get((service, username))

    def set_password(self, service, username, password):
        self.steps.step()
        if self.as_macos:
            self.kept.pop((service, username), None)
            self.steps.step()
            if (service, username) in self.kept:
                raise PasswordSetError("the item is there already")
        self.kept[(service, username)] = password

    def delete_password(self, service, username):
        self.steps.step()
        if self.kept.pop((service, username), None) is None:
            raise PasswordDeleteError(username)


@pytest.fixture
def stepped(monkeypatch, tmp_path):
    """A start of ``what`` in a new folder, found as ``how`` says: what it goes on with, and what stays."""
    monkeypatch.setattr(os, "fsync", lambda fd: None)
    monkeypatch.setattr(os, "link", _no_links)
    monkeypatch.setattr(keys, "_OTHER_WRITES", 0.03, raising=False)
    monkeypatch.setattr(keys, "_BETWEEN", 0.005, raising=False)
    steps, count = _Steps(monkeypatch), iter(range(100_000))

    def new(what: str, how: str):
        folder = tmp_path / f"data-{next(count)}"
        folder.mkdir(mode=0o700)
        if how == "empty":
            (folder / _FILES[what]).touch()
        if how == "anothers":  # a start cut off left the folder of its draft, where macOS had put a file too
            (folder / f"{_FILES[what]}.made").mkdir()
            (folder / f"{_FILES[what]}.made" / f"._.{_FILES[what]}.1.tmp").write_bytes(b"\0\5\x16\7")
        monkeypatch.setenv("LATET_KEYRING", "on" if how.startswith("keyring") else "off")
        backend = _SteppedKeyring(steps, how == "keyring-as-macos")
        if how.startswith("keyring"):
            monkeypatch.setattr(keyring.core, "_keyring_backend", backend)

        def stays() -> str:
            if not how.startswith("keyring"):
                return _stays(what, folder, None)
            assert list(backend.kept) == [("latet", "root-key")]
            assert [path.name for path in folder.iterdir()] == ["root.key.first"]
            return base64.b64decode(backend.kept[("latet", "root-key")]).hex()

        return lambda: _started(what, folder), stays

    return steps, new


_STEPPED = pytest.mark.parametrize(
    ("what", "how"),
    [
        ("token", ""),
        ("token", "empty"),
        ("token", "anothers"),
        ("root", ""),
        ("root", "empty"),
        ("master", ""),
        ("root", "keyring"),
        ("root", "keyring-as-macos"),
    ],
)


@_STEPPED
def test_a_start_goes_on_with_the_secret_of_others_that_came_while_it_was_at_any_step(stepped, what, how):
    """One other at each step; and two, each at a step of its own. Of all the pairs of steps one is left out, which
    nothing but a lock would hold: in the macOS keychain, just before the delete and just after it. There a start must
    be stopped for the two seconds in which another one puts its key there for it, delete that key, and be stopped
    again for the two seconds in which a third one looks for it."""
    steps, new = stepped
    for first in range(1, 200):
        for second in (None, *range(first + 1 + (how == "keyring-as-macos"), 200)):
            start, stays = new(what, how)
            said: list[str] = []
            stops = [(step, lambda: said.append(start())) for step in (first, second) if step]  # noqa: B023
            reached = steps.run(lambda: said.append(start()), *stops)  # noqa: B023
            if not reached:
                break
            assert set(said) == {stays()} and len(said) == len(stops) + 1, (first, second)
        if second is None:
            break
    assert first > 5


@_STEPPED
def test_a_start_cut_off_at_any_step_stops_none_of_the_next(stepped, what, how):
    """Nor is the secret of one that read it before another was cut off given up."""
    steps, new = stepped
    for cut in range(1, 200):
        start, _ = new(what, how)
        if not steps.run(start, (cut, steps.cut_off)):
            break
        said = [start()]
        for again in range(1, 200, 4):  # the next ones too are more than one
            if not steps.run(lambda: said.append(start()), (again, lambda: said.append(start()))):  # noqa: B023
                break
        assert len(set(said)) == 1, cut
        assert said[0] == start(), cut
        if how.startswith("keyring"):
            continue
        # What is left is never taken for the secret, where the person deletes the file to have a new one.
        (_folder_of(start) / _FILES[what]).unlink()
        assert start() != said[0], cut
    assert cut > 5


def test_a_start_that_comes_late_and_is_cut_off_changes_nothing(stepped, tmp_path):
    """One that found no file before another made it has its turn all the same, and may end with its own key there."""
    steps, _ = stepped
    for stop in range(1, 200):
        for cut in range(1, 200):
            path, said = tmp_path / f"late-{stop}-{cut}", []

            def others(path=path, said=said, cut=cut):
                said.append(write_private_once(path, "the one that came first"))
                said.append(steps.run(lambda: write_private_once(path, "the late one"), (cut, steps.cut_off)))

            reached = steps.run(
                lambda path=path, said=said: said.append(write_private_once(path, "own")), (stop, others)
            )
            if not reached or not said[1]:
                break
            assert said[0] == said[2] == path.read_text(), (stop, cut)
        if not reached:
            break
    assert stop > 5 and cut == 1


def test_a_vault_made_while_an_empty_root_key_is_read_is_not_taken_for_one_without_its_key(stepped, monkeypatch):
    steps, new = stepped
    monkeypatch.setattr(Path, "exists", steps._counted(Path.exists))
    for stop in range(1, 200):
        start, _ = new("root", "empty")
        said = []

        def other(start=start, said=said):
            said.append(start())
            (_folder_of(start) / "latet.db").touch()

        if not steps.run(lambda start=start, said=said: said.append(start()), (stop, other)):
            break
        assert said[0] == said[1], stop
    assert stop > 5


@pytest.mark.parametrize(
    ("one", "other", "between", "older"),
    [
        ("on", "locked", True, True),
        ("off", "on", True, True),
        ("null", "on", True, False),
        ("locked", "on", False, False),
    ],
    ids=["on-locked", "off-on", "null-on", "locked-cut-off-on"],
)
def test_starts_that_reach_the_keyring_and_others_that_do_not_seal_with_one_key(
    stepped, tmp_path, one, other, between, older
):
    """The desktop's, and one of an SSH session, with LATET_KEYRING=off or with the null keyring: the other comes at each
    step of the first, or after the first was cut off there. Whichever seals the vault, all that come later go on with
    the same key or stop with words."""
    from .conftest import LockedKeyring  # not above: the processes import this file, and that one names a root key

    steps, _ = stepped
    for stop in range(1, 200):
        folder, ring, sealed = tmp_path / f"both-{stop}", _SteppedKeyring(steps, False), []
        folder.mkdir()
        if older:  # another data folder's key
            ring.kept[("latet", "root-key")] = base64.b64encode(b"o" * 32).decode()
        backends = {"on": ring, "locked": LockedKeyring(), "null": null.Keyring(), "off": ring}

        def start(reach, folder=folder, sealed=sealed, backends=backends):
            with pytest.MonkeyPatch.context() as its, contextlib.suppress(keys.RootKeyError):
                its.setenv("LATET_KEYRING", "off" if reach == "off" else "on")
                its.setattr(keyring.core, "_keyring_backend", backends[reach])
                key = keys.load_root_key(folder)
                steps.step()
                (folder / "latet.db").touch()
                sealed.append(key)

        reached = steps.run(lambda: start(one), (stop, (lambda: start(other)) if between else steps.cut_off))
        if not between:
            start(other)
        for reach in ("on", "locked", "null", "off"):
            start(reach)
        before = len(sealed)
        start("on")
        assert len(sealed) == before + 1 and len(set(sealed)) == 1, stop
        if not reached:
            break
    assert stop > 5


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows refuses a file that another process moves")
def test_a_master_key_that_windows_refuses_while_another_process_puts_it_in_its_place_is_read_again(tmp_path):
    """Two `latet server init` at once: the one that read the file just then stopped, and said that it cannot be read."""
    import _winapi

    key = _master_key(tmp_path)
    alone = _winapi.CreateFile(str(tmp_path / "master.key"), 0x80000000, 0, 0, 3, 0, 0)  # read, shared with nobody
    free = threading.Timer(0.1, _winapi.CloseHandle, (alone,))
    free.start()
    try:
        assert MasterKey.load(SimpleNamespace(master_key_file=tmp_path / "master.key"))._keys[-1].hex() == key
    finally:
        free.join()


def _folder_of(start) -> Path:
    return next(cell.cell_contents for cell in start.__closure__ if isinstance(cell.cell_contents, Path))


# What is there already.


def test_a_secret_is_written_only_where_none_is_kept(tmp_path):
    path = tmp_path / "secret"
    assert write_private_once(path, "the first") == "the first" == write_private_once(path, "the second")
    assert path.read_text() == "the first" and [each.name for each in tmp_path.iterdir()] == ["secret"]


def test_a_file_the_system_puts_beside_a_draft_is_never_taken_for_the_secret(tmp_path, monkeypatch):
    """macOS puts a ``._`` one beside each on a disk with no extended attributes."""
    listed = os.listdir
    monkeypatch.setattr(os, "listdir", lambda folder: sorted(listed(folder), key=lambda name: name[:2] != "._"))
    made = tmp_path / "secret.made"
    made.mkdir()
    (made / "._.secret.1.tmp").write_bytes(b"\0\5\x16\7")
    (made / ".secret.1.tmp").write_text("that of a start cut off")
    assert write_private_once(tmp_path / "secret", "the next one's") == "that of a start cut off"
    assert [each.name for each in tmp_path.iterdir()] == ["secret"]


def test_a_draft_s_folder_with_another_programs_file_alone_stops_no_start(tmp_path):
    """Left by a start cut off once it had moved its own file: the folder's name is never free by itself."""
    made = tmp_path / "secret.made"
    made.mkdir()
    (made / "._.secret.1.tmp").write_bytes(b"\0\5\x16\7")
    assert write_private_once(tmp_path / "secret", "a secret") == "a secret"
    assert [each.name for each in tmp_path.iterdir()] == ["secret"] and (tmp_path / "secret").read_text() == "a secret"


@pytest.mark.skipif(os.name != "nt", reason="Windows' access lists")
def test_on_windows_the_secret_takes_the_access_of_its_folder(tmp_path):
    """Latet run as administrator makes files that are the Administrators': the folder's entries name the person."""
    from latet.storage.folders import folder_grants

    folder, users = tmp_path / "data", "S-1-5-32-545"
    folder.mkdir()
    grant = ["icacls", str(folder), "/grant", f"*{users}:(OI)(CI)R"]
    subprocess.run(grant, check=True, capture_output=True, timeout=30)
    (folder / "plain").touch()
    write_private_once(folder / "secret", "a secret")
    grants = folder_grants(folder / "secret")[1]
    assert users in {each.sid for each in grants} and grants == folder_grants(folder / "plain")[1]


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes: on Windows a file takes its folder's access")
def test_the_folder_of_a_draft_is_its_owners_alone(tmp_path, monkeypatch):
    seen, rename = [], os.rename
    monkeypatch.setattr(os, "rename", lambda mine, made: (seen.append(os.stat(mine).st_mode), rename(mine, made)))
    before = os.umask(0)
    try:
        write_private_once(tmp_path / "secret", "a secret")
    finally:
        os.umask(before)
    assert [stat.S_IMODE(mode) for mode in seen] == [0o700]


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes: on Windows a file takes its folder's access")
def test_an_empty_file_others_may_read_never_holds_the_secret(tmp_path):
    path = tmp_path / "secret"
    path.touch(0o644)
    path.chmod(0o644)
    with path.open() as opened:  # by another account, before
        assert write_private_once(path, "a secret") == "a secret"
        assert opened.read() == ""
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_an_empty_root_key_is_filled_only_where_nothing_was_sealed(tmp_path, monkeypatch):
    """A start cut off left it. With a vault there its key was in it, or is somewhere else: a new one opens nothing."""
    monkeypatch.setenv("LATET_KEYRING", "off")
    (tmp_path / "root.key").touch()
    (tmp_path / "latet.db").write_bytes(b"a vault")
    with pytest.raises(keys.RootKeyError, match=r"root\.key in Latet's data folder holds no usable root key"):
        keys.load_root_key(tmp_path)
    assert (tmp_path / "root.key").read_bytes() == b""
    (tmp_path / "latet.db").unlink()
    key = keys.load_root_key(tmp_path)
    assert base64.b64decode((tmp_path / "root.key").read_text()) == key == keys.load_root_key(tmp_path)


def test_an_empty_master_key_is_filled_only_where_nothing_was_sealed(tmp_path, monkeypatch):
    folder = tmp_path / "server"
    folder.mkdir(mode=0o700)
    settings = SimpleNamespace(master_key_file=folder / "master.key")
    settings.master_key_file.touch()
    monkeypatch.setattr(instance, "_sealed", lambda database: True)
    with pytest.raises(MasterKeyError, match="started with another master key"):
        instance.ensure_master_key(settings, object())
    assert settings.master_key_file.read_bytes() == b""
    monkeypatch.setattr(instance, "_sealed", lambda database: False)
    assert instance.ensure_master_key(settings, object()) == settings.master_key_file
    assert MasterKey.load(settings).version == 1


class _NotRead(KeyringBackend):
    """A keyring that does not show the root key it has, and takes a write: a keychain asks before it shows a program
    an item that another one made, and here the answer was no."""

    priority = -10

    def __init__(self) -> None:
        super().__init__()
        self.kept: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        if service == "latet":
            raise keyring.errors.KeyringError("denied")
        return self.kept.get((service, username))

    def set_password(self, service, username, password):
        self.kept[(service, username)] = password

    def delete_password(self, service, username):
        del self.kept[(service, username)]


@pytest.mark.parametrize("written", [True, False], ids=["it-would-be-written", "nor-written"])
def test_a_root_key_the_keyring_does_not_show_is_never_replaced_nor_taken_later_for_this_folders(
    tmp_path, monkeypatch, written
):
    """The vault is sealed with the key in root.key, and the keyring may show the other one at the next start."""
    monkeypatch.setenv("LATET_KEYRING", "on")
    backend, others = _NotRead(), base64.b64encode(b"o" * 32).decode()
    backend.kept[("latet", "root-key")] = others
    with monkeypatch.context() as refusing:
        refusing.setattr(keyring.core, "_keyring_backend", backend)
        if not written:
            refusing.setattr(_NotRead, "set_password", lambda *args: backend.get_password("latet", "root-key"))
        key = keys.load_root_key(tmp_path)
    assert backend.kept == {("latet", "root-key"): others}
    assert base64.b64decode((tmp_path / "root.key").read_text()) == key
    monkeypatch.setattr(_NotRead, "get_password", lambda self, service, username: self.kept.get((service, username)))
    monkeypatch.setattr(keyring.core, "_keyring_backend", backend)
    assert keys.load_root_key(tmp_path) == key == keys.find_root_key(tmp_path)


def test_a_root_key_file_that_was_not_made_in_the_keyrings_place_is_read_after_it(tmp_path, keyring_on):
    """An earlier Latet left one over a vault whose key is in the keyring, where that did not answer once."""
    keyring_on.set_password("latet", "root-key", base64.b64encode(b"k" * 32).decode())
    (tmp_path / "root.key").write_text(base64.b64encode(b"n" * 32).decode())
    assert keys.load_root_key(tmp_path) == b"k" * 32


def test_a_keyring_that_stops_answering_halfway_stops_the_start_and_the_next_one_finishes(
    tmp_path, monkeypatch, keyring_on
):
    """Another start may have read there the key this one cannot: a key in root.key would be a second one."""
    real = type(keyring_on).get_password

    def once(self, service, username):
        if self.kept:
            raise keyring.errors.KeyringLocked("locked again")
        return real(self, service, username)

    with monkeypatch.context() as stopping:
        stopping.setattr(type(keyring_on), "get_password", once)
        with pytest.raises(keys.RootKeyError, match=r"keyring stopped answering.*start Latet again"):
            keys.load_root_key(tmp_path)
    assert not (tmp_path / "root.key").exists()
    monkeypatch.setattr(keys, "_OTHER_WRITES", 0)
    [kept] = keyring_on.kept.values()
    assert keys.load_root_key(tmp_path) == base64.b64decode(kept)
    assert keyring_on.kept == {("latet", "root-key"): kept}
    assert [path.name for path in tmp_path.glob("root.key*")] == ["root.key.first"]


@pytest.mark.parametrize("moved", ["by-another", "by-nobody"])
def test_a_secret_macos_says_it_cannot_move_is_the_one_another_start_moved(tmp_path, monkeypatch, moved):
    """Of two processes that move one file at the same moment, macOS answers the second EINVAL, and not that the file is
    gone: that start ended with an error, though the other had put the secret in its place."""
    path, move, refused = tmp_path / "secret", os.replace, []

    def refusing(source, target):
        if Path(target) == path and not refused:
            refused.append(source)
            if moved == "by-another":
                move(source, target)
            raise OSError(errno.EINVAL, os.strerror(errno.EINVAL), str(source), None, str(target))
        move(source, target)

    monkeypatch.setattr(os, "replace", refusing)
    assert write_private_once(path, "the first") == "the first" == path.read_text()
    assert refused and [each.name for each in tmp_path.iterdir()] == ["secret"]


def test_a_secret_no_start_can_move_is_said(tmp_path, monkeypatch):
    def refusing(source, target):
        raise OSError(errno.EINVAL, os.strerror(errno.EINVAL), str(source), None, str(target))

    monkeypatch.setattr("latet.config._MADE_IN", 0.05)
    monkeypatch.setattr(os, "replace", refusing)
    with pytest.raises(OSError, match="Invalid argument"):
        write_private_once(tmp_path / "secret", "the first")


@pytest.mark.skipif(os.name != "nt", reason="only Windows refuses to move or delete a file that is open")
@pytest.mark.parametrize("when", ["at-once", "a-moment-later"])
def test_another_program_that_opens_each_new_file_for_a_moment_stops_no_start(tmp_path, monkeypatch, when):
    """An antivirus does: a start that has its secret already would end for a draft it cannot delete yet."""
    closing, seen = [], set()

    def looked_at(real):
        def looking(*args, **kwargs):
            done = real(*args, **kwargs)
            for new in {path for path in tmp_path.rglob("*.tmp") if path.is_file()} - seen:
                seen.add(new)
                closing.append(threading.Timer(0.08, new.open("rb").close))
                closing[-1].start()
            return done

        return looking

    path = tmp_path / "secret"
    with monkeypatch.context() as patched:
        if when == "at-once":
            patched.setattr(os, "open", looked_at(os.open))
        else:
            patched.setattr(Path, "read_bytes", looked_at(Path.read_bytes))
        assert write_private_once(path, "the first") == "the first" == write_private_once(path, "the second")
    assert closing
    for timer in closing:
        timer.join()
    assert path.read_text() == "the first" and [each.name for each in tmp_path.iterdir()] == ["secret"]
