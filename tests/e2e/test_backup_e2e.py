"""Backup and restore end to end: an installation moved to another machine keeps its fakes, and
nothing of the machine it lands on is lost. The daemon is never the real one: its calls are faked."""

import base64
import itertools
import json
import logging
import os
import re
import shutil
import socket
import stat
from pathlib import Path
from types import SimpleNamespace

import keyring.core
import pytest
from keyring.backend import KeyringBackend
from keyring.backends import null
from keyring.errors import KeyringLocked
from typer.testing import CliRunner

from latet.config import Config, IdentityConfig, ProjectEntry, TermConfig, load_config, save_config
from latet.engine.types import EntityClass
from latet.engine.vault import Vault
from latet.runtime import REVIEWED_FILE, make_runtime
from latet.service import daemon
from latet.storage import backup as backup_module
from latet.storage import keys
from latet.storage.backup import read_backup
from latet.storage.db import Store
from latet.storage.keys import load_root_key

pytestmark = pytest.mark.e2e
PASS = "correct horse battery staple"
EMAIL = "mario.rossi@acme.it"
FREE_PORT = 6799  # never the port of a daemon that may run on this machine


@pytest.fixture
def machines(tmp_path, monkeypatch):
    monkeypatch.delenv("LATET_ROOT_KEY", raising=False)
    monkeypatch.delenv("LATET_ROOT_KEY_FILE", raising=False)
    monkeypatch.setenv("LATET_KEYRING", "off")
    monkeypatch.setattr(backup_module, "KDF", {"memory": 8 * 1024, "iterations": 1, "lanes": 1})
    from latet.cli import admin, agent

    monkeypatch.setattr(agent, "agent_name", lambda strict=False: None)
    monkeypatch.setattr(agent, "at_your_terminal", lambda strict=False: True)
    monkeypatch.setattr(admin, "_reload_answer", lambda: None)
    calls: list[str] = []
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(False, port=FREE_PORT))
    monkeypatch.setattr(daemon, "stop", lambda timeout=10.0: calls.append("stop") or True)
    monkeypatch.setattr(daemon, "start", lambda *a, **k: calls.append("start") or daemon.Status(False))

    def use(name):
        home = tmp_path / name
        monkeypatch.setenv("LATET_DATA_DIR", str(home / "data"))
        monkeypatch.setenv("LATET_CONFIG", str(home / "config.yaml"))
        return home

    return use, calls


def _cli(*args, input=None):
    import latet.cli.admin  # noqa: F401 - registers the commands
    from latet.cli.main import app

    return CliRunner().invoke(app, list(args), input=input)


def _vault_on(home, value=EMAIL, **settings):
    save_config(Config(identity=IdentityConfig(enabled=False), port=FREE_PORT, **settings))
    runtime = make_runtime(data=home / "data")
    surrogate = runtime.built.vault.intern("EMAIL", EntityClass.PII, value).surrogate
    runtime.close()
    return surrogate


def _vault_of(home):
    data = home / "data"
    key = load_root_key(data)
    store = Store(data / "latet.db", key)
    try:
        return Vault(key, store.load_entities()), store.unreadable
    finally:
        store._db.close()


def test_the_vault_moved_keeps_its_fakes(machines, tmp_path):
    use, calls = machines
    a = use("a")
    projects = [ProjectEntry(path="C:/Users/alice/dev/shop", allow_values=["shop-dev"])]
    surrogate = _vault_on(a, profile="max", projects=projects)
    file = tmp_path / "a.latet"
    made = _cli("backup", str(file), "--vault", input=f"{PASS}\n")
    assert made.exit_code == 0, made.output
    key = load_root_key(a / "data")
    b = use("b")
    done = _cli("restore", str(file), "--paths", "C:/Users/alice/dev=D:/work", input=f"{PASS}\ny\n")
    assert done.exit_code == 0, done.output
    assert load_root_key(b / "data") == key
    vault, unreadable = _vault_of(b)
    assert unreadable == 0 and vault.by_original(EMAIL).surrogate == surrogate
    config = load_config()
    assert config.profile == "max" and config.port == 5283  # this machine's port, not the backup's
    assert config.identity.hostname == socket.gethostname()  # this machine's identity, added
    assert [e.path for e in config.projects] == [r"D:\work\shop"]  # moved, and read in its canonical form (I-7)
    reviewed = json.loads((b / "data" / REVIEWED_FILE).read_text("utf-8"))
    assert reviewed["profile"] == "max"  # confirmed at your terminal: approved
    assert calls == [] and not (b / "data" / "restore.json").exists()
    assert "Not moved" in done.output


def test_this_machine_s_own_vault_is_replaced_only_when_asked_and_kept(machines, tmp_path):
    use, _ = machines
    a = use("a")
    surrogate = _vault_on(a)
    file = tmp_path / "a.latet"
    assert _cli("backup", str(file), "--vault", "--history", input=f"{PASS}\n").exit_code == 0
    b = use("b")
    _vault_on(b, "luigi.verdi@acme.it")
    refused = _cli("restore", str(file), input=f"{PASS}\ny\n")
    assert refused.exit_code == 2 and "--replace" in refused.output
    done = _cli("restore", str(file), "--replace", input=f"{PASS}\ny\n")
    assert done.exit_code == 0, done.output
    vault, unreadable = _vault_of(b)
    assert unreadable == 0 and vault.by_original(EMAIL).surrogate == surrogate
    assert vault.by_original("luigi.verdi@acme.it") is None
    [before] = (b / "data").glob("before-restore-*.latet")
    kept = read_backup(before, PASS, b / "scratch")
    assert kept.contents.values == 2  # the address and its domain
    assert kept.root_key != load_root_key(b / "data")  # B's own key, saved
    kept.discard()
    [aside] = [p for p in (b / "data").glob("before-restore-*") if p.is_dir()]
    assert (aside / "latet.db").exists()


@pytest.fixture
def keyring_with_an_older_key(monkeypatch):
    """The system's keyring, which `latet restore` could not reach from the session it runs in (SSH)."""
    kept = {("latet", "root-key"): base64.b64encode(b"o" * 32).decode()}

    class Kept(KeyringBackend):
        priority = -10  # never the one a search finds

        def get_password(self, service, username):
            return kept.get((service, username))

        def set_password(self, service, username, password):
            kept[service, username] = password

    monkeypatch.setattr(keyring.core, "_keyring_backend", Kept())
    return kept


def test_a_vault_restored_with_the_keyring_off_opens_once_it_is_on_again(
    machines, tmp_path, monkeypatch, keyring_with_an_older_key
):
    """LATET_KEYRING=off is what the command says to set where it cannot reach the keyring."""
    use, _ = machines
    a = use("a")
    surrogate = _vault_on(a)
    file = tmp_path / "a.latet"
    assert _cli("backup", str(file), "--vault", input=f"{PASS}\n").exit_code == 0
    b = use("b")
    done = _cli("restore", str(file), input=f"{PASS}\ny\n")
    assert done.exit_code == 0 and "in root.key" in done.output, done.output
    monkeypatch.setenv("LATET_KEYRING", "on")
    vault, unreadable = _vault_of(b)
    assert unreadable == 0 and vault.by_original(EMAIL).surrogate == surrogate


def test_a_vault_whose_key_is_in_a_keyring_that_is_off_is_never_saved_nor_replaced_without_it(
    machines, tmp_path, monkeypatch, keyring_with_an_older_key
):
    """A backup of it with another key would open nothing, and be found out the day it is needed."""
    use, _ = machines
    use("a")
    _vault_on(use("a"))
    file = tmp_path / "a.latet"
    assert _cli("backup", str(file), "--vault", input=f"{PASS}\n").exit_code == 0
    b = use("b")
    with monkeypatch.context() as on:
        on.setenv("LATET_KEYRING", "on")
        _vault_on(b, "luigi.verdi@acme.it")
    saved = _cli("backup", str(tmp_path / "b.latet"), "--vault", input=f"{PASS}\n")
    assert saved.exit_code == 1 and not (tmp_path / "b.latet").exists()
    assert "Nothing was saved" in saved.output and "LATET_KEYRING" in saved.output
    done = _cli("restore", str(file), "--replace", input=f"{PASS}\ny\n")
    assert done.exit_code == 1 and not list((b / "data").glob("before-restore-*"))
    assert "Nothing was restored" in done.output and "LATET_KEYRING" in done.output
    monkeypatch.setenv("LATET_KEYRING", "on")
    vault, unreadable = _vault_of(b)
    assert unreadable == 0 and vault.by_original("luigi.verdi@acme.it") is not None


@pytest.mark.parametrize("own", ["in-the-keyring", "in-root.key"])
def test_a_restore_cut_off_once_it_wrote_the_key_is_undone_with_it(
    machines, tmp_path, monkeypatch, keyring_with_an_older_key, own
):
    """The key of the vault put back is read again; or, where it was written over, the command that has it is said. A
    vault keyed in the keyring has no value here: with one, nothing is restored while the keyring is off."""
    use, _ = machines
    a = use("a")
    _vault_on(a)
    file = tmp_path / "a.latet"
    assert _cli("backup", str(file), "--vault", input=f"{PASS}\n").exit_code == 0
    b = use("b")
    with monkeypatch.context() as on:
        on.setenv("LATET_KEYRING", "on" if own == "in-the-keyring" else "off")
        if own == "in-the-keyring":
            save_config(Config(identity=IdentityConfig(enabled=False), port=FREE_PORT))
            make_runtime(data=b / "data").close()
        else:
            _vault_on(b, "luigi.verdi@acme.it")
        key = load_root_key(b / "data")
    save = keys.save_root_key

    def cut_off(*args):
        save(*args)
        raise KeyboardInterrupt

    with monkeypatch.context() as cut:
        cut.setattr(keys, "save_root_key", cut_off)
        assert _cli("restore", str(file), "--replace", input=f"{PASS}\ny\n").exit_code != 0
    assert (b / "data" / "restore.json").exists() and load_root_key(b / "data") != key  # the cut came after the key
    undone = _cli("restore", "--abort")
    assert undone.exit_code == 0, undone.output
    if own == "in-root.key":
        [before] = (b / "data").glob("before-restore-*.latet")
        assert f"`latet restore {before} --replace`" in undone.output
        assert _cli("restore", str(before), "--replace", input=f"{PASS}\ny\n").exit_code == 0
    monkeypatch.setenv("LATET_KEYRING", "on")
    assert load_root_key(b / "data") == key
    vault, unreadable = _vault_of(b)
    assert unreadable == 0 and (vault.by_original("luigi.verdi@acme.it") is not None) == (own == "in-root.key")


def test_the_undo_of_a_restore_that_lost_this_machines_key_says_a_command_that_works(
    machines, tmp_path, monkeypatch, keyring_with_an_older_key
):
    """macOS deletes the key before it adds the new one: refused in between, the keychain has none. Over a vault whose
    key is gone `--replace` saves nothing first, and stops."""
    use, _ = machines
    monkeypatch.setenv("LATET_KEYRING", "on")
    keyring_with_an_older_key.clear()
    _vault_on(use("a"))
    file = tmp_path / "a.latet"
    assert _cli("backup", str(file), "--vault", input=f"{PASS}\n").exit_code == 0
    keyring_with_an_older_key.clear()
    b = use("b")
    _vault_on(b, "luigi.verdi@acme.it")

    def refused(*args):
        keyring_with_an_older_key.clear()
        raise OSError("the keychain refused it")

    with monkeypatch.context() as cut:
        cut.setattr(keys, "save_root_key", refused)
        assert _cli("restore", str(file), "--replace", input=f"{PASS}\ny\n").exit_code != 0
    undone = _cli("restore", "--abort")
    assert undone.exit_code == 0, undone.output
    [before] = (b / "data").glob("before-restore-*.latet")
    said = re.search(r"move (.*) out of Latet's data folder, then `latet restore (.*)`", undone.output)
    assert said is not None and said[2] == str(before), undone.output
    for name in re.findall(r"(?:latet|exchanges)\.db|root\.key(?:\.first)?", said[1]):
        for side in ("", "-wal", "-shm"):
            (b / "data" / f"{name}{side}").unlink(missing_ok=True)
    done = _cli("restore", str(before), input=f"{PASS}\ny\n")
    assert done.exit_code == 0, done.output
    vault, unreadable = _vault_of(b)
    assert unreadable == 0 and vault.by_original("luigi.verdi@acme.it") is not None


@pytest.mark.parametrize("unread", ["keyring-locked", "key-file-missing"])
def test_the_undo_moves_no_vault_whose_key_cannot_be_read_now(
    machines, tmp_path, monkeypatch, keyring_with_an_older_key, unread
):
    """The keychain that locked while the restore ran still holds the key: to unlock it is enough."""
    use, _ = machines
    monkeypatch.setenv("LATET_KEYRING", "on")
    data = use("b") / "data"
    _vault_on(data.parent)
    (data / "restore.json").write_text(
        json.dumps({"before": str(data / "before-restore-x.latet"), "key": True}), "utf-8"
    )
    if unread == "keyring-locked":

        class Locked(KeyringBackend):
            priority = -10

            def get_password(self, service, username):
                raise KeyringLocked("the keyring is locked")

            def set_password(self, service, username, password):
                raise KeyringLocked("the keyring is locked")

        monkeypatch.setattr(keyring.core, "_keyring_backend", Locked())
    else:
        monkeypatch.setenv("LATET_ROOT_KEY_FILE", str(tmp_path / "not-there"))
    undone = _cli("restore", "--abort")
    assert undone.exit_code == 0, undone.output
    assert f"`latet restore {data / 'before-restore-x.latet'} --replace`" in undone.output
    assert "out of Latet's data folder" not in undone.output


@pytest.mark.parametrize("damaged", ["root.key-emptied", "root.key-damaged", "keyring-damaged"])
def test_a_good_backup_is_restored_over_a_vault_whose_key_is_damaged_as_the_words_say(
    machines, tmp_path, monkeypatch, keyring_with_an_older_key, damaged
):
    """The vault here cannot be saved first, as nothing opens it: what is left is to move it out of the way."""
    use, _ = machines
    surrogate = _vault_on(use("a"))
    file = tmp_path / "a.latet"
    assert _cli("backup", str(file), "--vault", input=f"{PASS}\n").exit_code == 0
    b = use("b")
    if damaged == "keyring-damaged":
        monkeypatch.setenv("LATET_KEYRING", "on")
    _vault_on(b, "luigi.verdi@acme.it")
    if damaged == "keyring-damaged":
        keyring_with_an_older_key["latet", "root-key"] = "not a key"
    else:
        (b / "data" / "root.key").write_text("" if damaged == "root.key-emptied" else "not a key")
    refused = _cli("restore", str(file), "--replace", input=f"{PASS}\ny\n")
    assert refused.exit_code == 1 and "Nothing was restored" in refused.output, refused.output
    words = re.search(r"Where that key is lost, (.*?)move (.*) out of Latet's data folder", refused.output)
    assert words is not None, refused.output
    assert ("account root-key" in words[1]) == (damaged == "keyring-damaged")
    if words[1]:
        keyring_with_an_older_key.clear()
    for name in re.findall(r"(?:latet|exchanges)\.db|root\.key(?:\.first)?", words[2]):
        for side in ("", "-wal", "-shm"):
            (b / "data" / f"{name}{side}").unlink(missing_ok=True)
    done = _cli("restore", str(file), input=f"{PASS}\ny\n")
    assert done.exit_code == 0, done.output
    vault, unreadable = _vault_of(b)
    assert unreadable == 0 and vault.by_original(EMAIL).surrogate == surrogate


def test_a_keyring_that_keeps_nothing_is_refused_before_anything_is_restored(machines, tmp_path, monkeypatch):
    """It takes the key without a word, and would leave the vault restored with none."""
    use, _ = machines
    _vault_on(use("a"))
    file = tmp_path / "a.latet"
    assert _cli("backup", str(file), "--vault", input=f"{PASS}\n").exit_code == 0
    b = use("b")
    monkeypatch.setattr(keyring.core, "_keyring_backend", null.Keyring())
    with monkeypatch.context() as on:
        on.setenv("LATET_KEYRING", "on")
        refused = _cli("restore", str(file), input=f"{PASS}\ny\n")
    assert refused.exit_code == 2 and "set LATET_KEYRING=off" in refused.output, refused.output
    assert not (b / "config.yaml").exists() and not (b / "data" / "restore.json").exists()
    assert _cli("restore", str(file), input=f"{PASS}\ny\n").exit_code == 0  # as it says


@pytest.mark.parametrize("own", ["neither", "config.yaml-alone", "both"])
def test_an_undone_restore_leaves_the_settings_this_machine_had(machines, tmp_path, monkeypatch, own):
    """A fresh install has no config.yaml, and its profile is `balanced`: with the backup's `secrets` left in force,
    and approved, personal data would reach the provider."""
    use, _ = machines
    _vault_on(use("a"), profile="secrets")
    file = tmp_path / "a.latet"
    assert _cli("backup", str(file), "--vault", input=f"{PASS}\n").exit_code == 0
    b = use("b")
    files = [b / "config.yaml", b / "data" / REVIEWED_FILE]
    (b / "data").mkdir(parents=True)
    if own != "neither":
        save_config(Config(identity=IdentityConfig(enabled=False), profile="max", port=FREE_PORT))
    if own == "both":
        files[1].write_text(json.dumps(load_config().model_dump(mode="json")), "utf-8")
    had = [each.read_bytes() if each.exists() else None for each in files]

    def refused(*args):
        raise OSError("the system's keyring cannot be written")

    with monkeypatch.context() as cut:
        cut.setattr(keys, "save_root_key", refused)
        assert _cli("restore", str(file), input=f"{PASS}\ny\n").exit_code != 0
    assert load_config().profile == "secrets" and files[1].exists()
    undone = _cli("restore", "--abort")
    assert undone.exit_code == 0, undone.output
    assert [each.read_bytes() if each.exists() else None for each in files] == had
    assert load_config().profile == ("balanced" if own == "neither" else "max")
    # Where there was none, the one there may be the person's, written since: it is kept beside, and said.
    kept = b / "config.yaml.undone"
    assert (kept.exists(), str(kept) in undone.output) == (own == "neither",) * 2
    assert own != "neither" or "profile: secrets" in kept.read_text("utf-8")


@pytest.mark.parametrize("by", ["this-latet", "0.19.7"])
def test_the_undo_of_an_earlier_latets_restore_says_that_the_key_may_be_gone(machines, monkeypatch, by):
    """0.19.7 wrote in the journal that the key was replaced once it was: cut off in between, it says that it is not.
    Its copy of the settings is config.yaml, whatever name LATET_CONFIG gives yours."""
    use, _ = machines
    data = use("b") / "data"
    (data / "before-restore-x").mkdir(parents=True)
    (data / "before-restore-x" / "config.yaml").write_text("profile: max")
    monkeypatch.setenv("LATET_CONFIG", str(data.parent / "mine.yaml"))
    said = {"aside": str(data / "before-restore-x"), "before": str(data / "before-restore-x.latet"), "key": False}
    if by == "this-latet":
        said |= {"key_place": None, "had": ["latet.db"]}
    (data / "restore.json").write_text(json.dumps(said), "utf-8")
    undone = _cli("restore", "--abort")
    assert undone.exit_code == 0, undone.output
    assert (f"`latet restore {said['before']} --replace`" in undone.output) == (by == "0.19.7")
    assert (data.parent / "mine.yaml").read_text() == "profile: max"


_OWN_KEY = base64.b64encode(b"k" * 32).decode()
_FILES = [f"{name}{side}" for name in ("latet.db", "exchanges.db") for side in ("", "-wal", "-shm")]


@pytest.mark.parametrize("restored_with", ["on", "off"])
@pytest.mark.parametrize(
    "own",
    [
        {
            "root.key": _OWN_KEY,
            "root.key.first": keys._IN_FILE,
            "latet.db": "v",
            "latet.db-wal": "w",
            "exchanges.db": "h",
            "config.yaml": "profile: max",
            REVIEWED_FILE: "the settings approved last",
        },
        {"root.key": _OWN_KEY, "exchanges.db": "h", "exchanges.db-wal": "w"},
        {"latet.db": "v", "latet.db-wal": "w", "latet.db-shm": "s"},
        {"root.key.first": keys._IN_KEYRING, "latet.db": "v", "config.yaml": "profile: max"},
        {},
    ],
    ids=["root.key", "root.key-made-by-0.19.7", "the-keyring-by-0.19.7", "the-keyring", "nothing"],
)
def test_what_an_undone_restore_puts_back_is_what_was_there(
    machines, monkeypatch, keyring_with_an_older_key, own, restored_with
):
    """Wherever the restore was cut off, and wherever the undo was, that is then run again: this machine's databases
    with what SQLite keeps beside them, its root.key and where its key is, its settings and the ones approved last,
    each as it was, there or not."""
    use, _ = machines
    monkeypatch.setenv("LATET_KEYRING", restored_with)
    monkeypatch.setattr(os, "fsync", lambda handle: None)
    steps, cut_at = 0, None

    class Cut(BaseException):
        pass

    def stepped(real):
        def call(*args, **kwargs):
            nonlocal steps
            steps += 1
            if cut_at is not None and steps >= cut_at:  # a process that is gone does nothing more
                raise Cut
            return real(*args, **kwargs)

        return call

    monkeypatch.setattr(os, "replace", stepped(os.replace))
    monkeypatch.setattr(os, "unlink", stepped(os.unlink))
    monkeypatch.setattr(keyring, "set_password", stepped(keyring.set_password))
    whole = stepped(shutil.copy2)

    def copied(source, to):
        if steps + 1 == cut_at:  # cut off half way
            Path(to).write_bytes(Path(source).read_bytes()[:5])
        whole(source, to)

    monkeypatch.setattr(shutil, "copy2", copied)

    def cut_off(step, run, *args):
        nonlocal steps, cut_at
        steps, cut_at = 0, step
        try:
            run(*args)
        except Cut:
            return True
        finally:
            cut_at = None
        return False

    def there(data):
        names = [*_FILES, "root.key", "root.key.first", REVIEWED_FILE]
        files = {name: data / name for name in names} | {"config.yaml": data.parent / "config.yaml"}
        return {name: file.read_text("utf-8").strip() for name, file in files.items() if file.exists()}

    from latet.cli import backup as command

    def restored(step, second):
        data = use(f"{step}-{second}") / "data"
        data.mkdir(parents=True)
        for name, text in own.items():
            (data.parent if name == "config.yaml" else data).joinpath(name).write_text(text)
        staged = data / ".latet.db.restoring"
        staged.write_text("the backup's")
        opened = SimpleNamespace(root_key=b"b" * 32, certificates={}, staged={"latet.db": staged})
        config = Config(identity=IdentityConfig(enabled=False), profile="secrets")
        return data, cut_off(step, command._restore_vault, opened, config, data, "x", None)

    undone = 0
    for first in itertools.count(1):
        for second in itertools.count(1 + first % 3, 3):  # one in three, others at the next step of the restore
            data, cut = restored(first, second)
            if not (data / "restore.json").exists():  # cut off before it began, or once it was done
                break
            if there(data).get("latet.db") == "the backup's":  # a command has read it meanwhile
                (data / "latet.db-wal").write_text("the backup's")
            again = cut_off(second, command._abort, data)
            if (data / "restore.json").exists():
                command._abort(data)
            assert there(data) == own, (first, second)
            assert not (data / ".latet.db.restoring").exists()
            undone += 1
            if not again:
                break
        if not cut:
            break
    assert undone > 20 and there(data)["latet.db"] == "the backup's"


def test_a_restore_says_why_the_daemon_it_stopped_does_not_start_again(machines, tmp_path, monkeypatch):
    use, calls = machines
    _vault_on(use("a"))
    file = tmp_path / "a.latet"
    assert _cli("backup", str(file), "--vault", input=f"{PASS}\n").exit_code == 0
    use("b")
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status("stop" not in calls, port=FREE_PORT))
    refused = daemon.Status(False, port=FREE_PORT, exited=1, said="its key is not read")
    monkeypatch.setattr(daemon, "start", lambda *a, **k: refused)
    done = _cli("restore", str(file), input=f"{PASS}\ny\n")
    again = "The daemon did not start again: its key is not read. Once that is settled, run `latet start`."
    assert again in done.output and calls == ["stop"]


@pytest.mark.parametrize("ends", [False, True], ids=["stays", "ends"])
def test_a_restore_moves_nothing_under_a_latet_that_does_not_answer(machines, tmp_path, monkeypatch, ends):
    """A busy one holds the vault open: nothing is moved before it has ended, and it is started again after."""
    from latet.service import listener

    use, calls = machines
    surrogate = _vault_on(use("a"))
    file = tmp_path / "a.latet"
    assert _cli("backup", str(file), "--vault", input=f"{PASS}\n").exit_code == 0
    b = use("b")
    _vault_on(b, "luigi.verdi@acme.it")
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(False, pid=4242, port=FREE_PORT))
    monkeypatch.setattr(listener, "listens", lambda pid, port: pid == 4242 and not (ends and "stop" in calls))
    monkeypatch.setattr(daemon, "stop", lambda timeout=10.0: calls.append("stop") or daemon.Stopped(ends))
    monkeypatch.setattr(daemon, "wait_exit", lambda pid, timeout=15.0: ends)
    done = _cli("restore", str(file), "--replace", input=f"{PASS}\ny\n")
    vault, _ = _vault_of(b)
    if ends:
        assert calls == ["stop", "start"] and vault.by_original(EMAIL).surrogate == surrogate, done.output
    else:
        assert done.exit_code == 1 and "The daemon did not stop: nothing was changed." in done.output
        assert calls == ["stop"] and vault.by_original("luigi.verdi@acme.it") is not None
        assert not [p for p in (b / "data").glob("before-restore-*") if p.is_dir()]


def test_a_restore_in_the_container_refuses_over_a_latet_that_does_not_answer(machines, tmp_path, monkeypatch):
    from latet.service import listener

    _, calls = machines
    monkeypatch.setenv("LATET_CONTAINER", "1")
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(False, pid=4242, port=FREE_PORT))
    monkeypatch.setattr(listener, "listens", lambda pid, port: pid == 4242)
    refused = _cli("restore", str(tmp_path / "a.latet"), input=f"{PASS}\ny\n")
    assert refused.exit_code == 2 and "Stop the container first" in refused.output and calls == []


def test_settings_alone_leave_the_key_alone(machines, tmp_path):
    use, _ = machines
    a = use("a")
    save_config(Config(identity=IdentityConfig(enabled=False), profile="max", port=FREE_PORT))
    file = tmp_path / "settings.latet"
    assert _cli("backup", str(file), input=f"{PASS}\n").exit_code == 0
    assert not (a / "data" / "root.key").exists()  # no key was made for a backup without the vault
    b = use("b")
    done = _cli("restore", str(file), input=f"{PASS}\ny\n")
    assert done.exit_code == 0, done.output
    assert load_config().profile == "max" and not (b / "data" / "root.key").exists()
    wrong = _cli("restore", str(file), input="not the passphrase\n")
    assert wrong.exit_code == 1 and "passphrase is wrong" in wrong.output


def _a_backup_of_settings_alone(use, tmp_path):
    """A backup of the settings of machine a (profile max), and the data folder of machine b, which restores it."""
    use("a")
    terms = [TermConfig(value="Mercury Labs", type="CLIENT")]
    save_config(Config(identity=IdentityConfig(enabled=False), profile="max", port=FREE_PORT, terms=terms))
    file = tmp_path / "settings.latet"
    assert _cli("backup", str(file), input=f"{PASS}\n").exit_code == 0
    return file, use("b") / "data"


def test_the_settings_a_restore_approves_are_written_for_you_alone(machines, tmp_path, monkeypatch):
    """config.reviewed.json holds your terms, your identity and the values you let through: a restore writes it as the
    daemon does, for you alone where the system allows it (on Windows a file's access follows its folder's, and the
    write asks for the same)."""
    use, _ = machines
    file, data = _a_backup_of_settings_alone(use, tmp_path)
    asked, chmod = [], os.chmod

    def recording(path, mode, *args, **kwargs):
        asked.append((Path(path).name, mode))
        chmod(path, mode, *args, **kwargs)

    monkeypatch.setattr(os, "chmod", recording)
    done = _cli("restore", str(file), input=f"{PASS}\ny\n")
    assert done.exit_code == 0, done.output
    assert [mode for name, mode in asked if name.startswith(f".{REVIEWED_FILE}")] == [0o600]  # the copy being written
    assert json.loads((data / REVIEWED_FILE).read_text("utf-8"))["profile"] == "max"
    if os.name == "posix":
        assert stat.S_IMODE((data / REVIEWED_FILE).stat().st_mode) == 0o600


def test_a_restore_where_chmod_is_refused_still_approves_the_settings_it_restored(machines, tmp_path, request, caplog):
    """On a mount that shows files as another owner's chmod is refused: the restore goes on, and the copy is written
    with a warning that names it. Without it the restored settings would not count as approved."""
    use, _ = machines
    file, data = _a_backup_of_settings_alone(use, tmp_path)
    request.getfixturevalue("chmod_refused")  # after the backup, whose file is made private too
    done = _cli("restore", str(file), input=f"{PASS}\ny\n")
    assert done.exit_code == 0, done.output
    assert json.loads((data / REVIEWED_FILE).read_text("utf-8"))["profile"] == "max"
    [warning] = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert str(data / REVIEWED_FILE) in warning.getMessage() and "Mercury" not in caplog.text


def test_a_restore_cut_off_keeps_the_daemon_down_until_undone(machines, monkeypatch):
    use, _ = machines
    home = use("c")
    _vault_on(home)
    data = home / "data"
    aside = data / "before-restore-x"
    aside.mkdir()
    os.replace(data / "latet.db", aside / "latet.db")  # as a restore that had begun
    (data / "latet.db").write_bytes(b"half of something")
    (data / "restore.json").write_text(json.dumps({"aside": str(aside), "key": False}), "utf-8")
    with pytest.raises(RuntimeError, match="restore"):
        make_runtime(data=data)
    monkeypatch.undo()  # the real daemon functions, on a free port
    monkeypatch.delenv("LATET_ROOT_KEY", raising=False)
    monkeypatch.setenv("LATET_DATA_DIR", str(data))
    monkeypatch.setenv("LATET_CONFIG", str(home / "config.yaml"))
    monkeypatch.setenv("LATET_KEYRING", "off")
    assert "restore" in (daemon.start(wait=0).reason or "")
    from latet.cli.main import run_server

    with pytest.raises(SystemExit) as stopped:
        run_server(port=FREE_PORT)
    assert stopped.value.code == 0  # a service manager does not start it again in a loop
    from latet.cli import agent

    monkeypatch.setattr(agent, "agent_name", lambda strict=False: None)
    undone = _cli("restore", "--abort")
    assert undone.exit_code == 0, undone.output
    assert not (data / "restore.json").exists()
    store = Store(data / "latet.db", load_root_key(data))
    assert len(store.load_entities()) == 2  # the address and its domain, readable again
    store._db.close()


def test_refused_in_an_agent_or_with_a_key_from_the_environment(machines, monkeypatch, tmp_path):
    use, _ = machines
    use("d")
    from latet.cli import agent

    monkeypatch.setattr(agent, "agent_name", lambda strict=False: "claude-code")
    assert _cli("backup", str(tmp_path / "x.latet"), input=f"{PASS}\n").exit_code == 2
    assert _cli("restore", str(tmp_path / "x.latet"), input=f"{PASS}\n").exit_code == 2
    monkeypatch.setattr(agent, "agent_name", lambda strict=False: None)
    monkeypatch.setenv("LATET_ROOT_KEY", base64.b64encode(b"k" * 32).decode())
    keyed = _cli("restore", str(tmp_path / "x.latet"), input=f"{PASS}\n")
    assert keyed.exit_code == 2 and "LATET_ROOT_KEY" in keyed.output
    monkeypatch.delenv("LATET_ROOT_KEY")
    short = _cli("backup", str(tmp_path / "y.latet"), input="short\n")
    assert short.exit_code == 2 and not (tmp_path / "y.latet").exists()
    monkeypatch.setattr(agent, "at_your_terminal", lambda strict=False: False)
    blind = _cli("restore", str(tmp_path / "x.latet"), input=f"{PASS}\n")
    assert blind.exit_code == 2 and "terminal" in blind.output


def test_values_sealed_with_another_key_are_counted(machines):
    from starlette.testclient import TestClient

    from latet.gateway.app import create_app

    use, _ = machines
    home = use("e")
    _vault_on(home)
    (home / "data" / "root.key").write_text(base64.b64encode(b"x" * 32).decode(), "utf-8")  # another key
    runtime = make_runtime(data=home / "data")
    try:
        assert runtime.gateway.unreadable == 2
        with TestClient(create_app(runtime.gateway), base_url=f"http://127.0.0.1:{FREE_PORT}") as client:
            health = client.get("/_latet/health")
            assert health.json().get("vault") == {"unreadable": 2}, health.text
    finally:
        runtime.close()
