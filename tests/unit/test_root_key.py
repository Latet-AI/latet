"""The root key of a computer's vault (``latet.storage.keys``): made once, on a first start, where it can be kept, and
never made again over a vault whose key could not be read."""

import base64
import os
import re
import stat
import threading

import keyring.core
import pytest
from keyring.backends import null

from latet import config
from latet.engine.types import EntityClass
from latet.engine.vault import Vault
from latet.storage import keys
from latet.storage.db import Store
from latet.storage.keys import load_root_key

from .conftest import LockedKeyring, MemoryKeyring

PLACE = "root.key.first"  # what the first start writes: whether the root key is in the keyring or in root.key


@pytest.fixture
def data(computer, monkeypatch):
    monkeypatch.delenv("LATET_ROOT_KEY", raising=False)
    monkeypatch.delenv("LATET_ROOT_KEY_FILE", raising=False)
    folder = computer / "data"
    folder.mkdir()
    return folder


def test_a_first_start_keeps_its_new_key_in_the_keyring(data, keyring_on):
    key = load_root_key(data)
    assert len(key) == 32 and base64.b64decode(keyring_on.kept[("latet", "root-key")]) == key
    assert not (data / "root.key").exists() and load_root_key(data) == key


@pytest.mark.parametrize("keyring_mode", ["off", "locked"])
def test_a_first_start_without_a_keyring_keeps_its_new_key_in_root_key(data, monkeypatch, keyring_mode):
    if keyring_mode == "locked":
        monkeypatch.setenv("LATET_KEYRING", "on")
        monkeypatch.setattr(keyring.core, "_keyring_backend", LockedKeyring())
    key = load_root_key(data)
    assert len(key) == 32 and base64.b64decode((data / "root.key").read_text()) == key
    assert load_root_key(data) == key


def test_a_first_start_goes_on_with_the_key_another_one_cut_off_had_kept(data, keyring_on):
    """Its root key was in the keyring by its own name, and said to be the one: another start may have read it."""
    kept = base64.b64encode(b"k" * 32).decode()
    keyring_on.set_password("latet-0123456789abcdef", "root-key", kept)
    (data / "root.key.whose").write_text("0123456789abcdef")
    assert load_root_key(data) == b"k" * 32
    assert keyring_on.kept == {("latet", "root-key"): kept} and [each.name for each in data.iterdir()] == [PLACE]


def test_the_start_whose_key_is_the_root_key_is_left_to_put_it_in_its_place(data, keyring_on, monkeypatch):
    """On macOS each write deletes the key first: one that others write too is missing for whoever looks then."""
    kept = base64.b64encode(b"k" * 32).decode()
    keyring_on.set_password("latet-0123456789abcdef", "root-key", kept)
    (data / "root.key.whose").write_text("0123456789abcdef")
    written, write = [], type(keyring_on).set_password

    def recorded(self, service, username, password):
        written.append(service)
        write(self, service, username, password)

    monkeypatch.setattr(type(keyring_on), "set_password", recorded)
    first = threading.Timer(0.3, write, (keyring_on, "latet", "root-key", kept))
    first.start()
    assert load_root_key(data) == b"k" * 32
    first.join()
    assert len(written) == 1 and written != ["latet"]  # its own, by its own name
    assert keyring_on.kept == {("latet", "root-key"): kept} and [each.name for each in data.iterdir()] == [PLACE]


@pytest.mark.parametrize(
    ("whose", "unseen"), [(None, 2), ("0123456789abcdef", 3)], ids=["its-turn", "the-turn-of-one-cut-off"]
)
def test_a_root_key_missing_between_its_delete_and_its_add_is_looked_for_again(
    data, keyring_on, monkeypatch, whose, unseen
):
    """On macOS, while another process writes it. Taken for none, a second one would be made, here or in root.key."""
    kept = base64.b64encode(b"k" * 32).decode()
    monkeypatch.setattr(keys, "_OTHER_WRITES", 0)
    if whose:
        keyring_on.set_password(f"latet-{whose}", "root-key", kept)
        (data / "root.key.whose").write_text(whose)
    keyring_on.set_password("latet", "root-key", kept)
    looks, read = iter(range(1, 100)), type(keyring_on).get_password

    def looked_for(self, service, username):
        return None if service == "latet" and next(looks) <= unseen else read(self, service, username)

    monkeypatch.setattr(type(keyring_on), "get_password", looked_for)
    assert load_root_key(data) == b"k" * 32
    assert keyring_on.kept == {("latet", "root-key"): kept} and [each.name for each in data.iterdir()] == [PLACE]


def test_a_root_key_that_a_late_first_start_puts_back_is_waited_for(data, keyring_on):
    """On macOS it deletes the key before it adds it, the same one, and a busy computer may stop it in between."""
    key = load_root_key(data)
    (data / "latet.db").write_bytes(b"a vault sealed with that key")
    kept = keyring_on.kept.pop(("latet", "root-key"))
    late = threading.Timer(0.5, keyring_on.set_password, ("latet", "root-key", kept))
    late.start()
    assert load_root_key(data) == key
    late.join()
    assert keyring_on.kept == {("latet", "root-key"): kept}


@pytest.mark.parametrize("left", [None, "0123456789abcdef"], ids=["nothing", "a-name-with-no-key"])
def test_a_keyring_that_keeps_nothing_leaves_the_new_key_in_root_key(data, keyring_on, monkeypatch, left):
    monkeypatch.setattr(type(keyring_on), "set_password", lambda *args: None)
    if left:
        (data / "root.key.whose").write_text(left)
    key = load_root_key(data)
    assert base64.b64decode((data / "root.key").read_text()) == key == load_root_key(data)
    assert left or sorted(path.name for path in data.iterdir()) == ["root.key", "root.key.first"]


def test_a_keyring_that_does_not_answer_makes_no_new_key_over_a_vault(data, keyring_on, monkeypatch):
    """The daemon started before the login keyring was unlocked: a new key would leave every value of the vault, and
    the history, sealed with the one the keyring keeps, unreadable."""
    key = load_root_key(data)
    (data / "latet.db").write_bytes(b"a vault sealed with that key")
    monkeypatch.setattr(keyring.core, "_keyring_backend", LockedKeyring())
    with pytest.raises(OSError, match="keyring did not answer"):
        load_root_key(data)
    assert not (data / "root.key").exists()
    unlocked = MemoryKeyring()
    unlocked.kept.update(keyring_on.kept)
    monkeypatch.setattr(keyring.core, "_keyring_backend", unlocked)
    assert load_root_key(data) == key


def test_an_empty_root_key_is_not_the_fault_while_the_keyring_does_not_answer(data, keyring_on, monkeypatch):
    """A start cut off left it, and the next one kept its key in the keyring."""
    (data / "root.key").touch()
    load_root_key(data)
    (data / "latet.db").write_bytes(b"a vault sealed with the keyring's key")
    monkeypatch.setattr(keyring.core, "_keyring_backend", LockedKeyring())
    with pytest.raises(OSError, match=r"keyring did not answer.*unlocked"):
        load_root_key(data)


@pytest.mark.parametrize("keyring_mode", ["locked", "with-an-older-key", "empty", "off"])
def test_a_root_key_emptied_over_the_vault_sealed_with_it_is_the_fault_whatever_the_keyring_says(
    data, keyring_on, monkeypatch, keyring_mode
):
    """A Linux with no keyring, and a disk fault: only a backup has that key, and no keyring to unlock."""
    monkeypatch.setattr(keyring.core, "_keyring_backend", LockedKeyring())
    load_root_key(data)
    (data / "latet.db").write_bytes(b"a vault sealed with that key")
    (data / "root.key").write_bytes(b"")
    if keyring_mode == "off":
        monkeypatch.setenv("LATET_KEYRING", "off")
    elif keyring_mode != "locked":
        monkeypatch.setattr(keyring.core, "_keyring_backend", keyring_on)
    if keyring_mode == "with-an-older-key":
        keyring_on.set_password("latet", "root-key", base64.b64encode(b"o" * 32).decode())
    for look in (load_root_key, keys.find_root_key):
        with pytest.raises(keys.RootKeyError, match=r"root\.key in Latet's data folder holds no usable root key"):
            look(data)
    assert (data / "root.key").read_bytes() == b""


_ELSEWHERE = {
    "off": "the system's keyring is off here (LATET_KEYRING)",
    "null": "the system's keyring shows no root key",
    "locked": "the system's keyring did not answer",
}


def _reached(monkeypatch, how):
    """The keyring as a start finds it that is not the desktop's: off; the null one, set in one shell for another
    program (PYTHON_KEYRING_BACKEND), which shows and keeps nothing; locked."""
    if how == "off":
        monkeypatch.setenv("LATET_KEYRING", "off")
    else:
        monkeypatch.setattr(keyring.core, "_keyring_backend", null.Keyring() if how == "null" else LockedKeyring())


@pytest.mark.parametrize("how", _ELSEWHERE)
@pytest.mark.parametrize("earlier", [False, True], ids=["", "made-by-0.19.7"])
def test_no_new_key_is_made_over_a_vault_whose_key_is_in_a_keyring_this_start_does_not_reach(
    data, keyring_on, monkeypatch, how, earlier
):
    """What it sealed would open no more once the keyring is back, and what the vault holds opens with no other key."""
    monkeypatch.setattr(keys, "_OTHER_WRITES", 0)
    key = load_root_key(data)
    (data / "latet.db").write_bytes(b"a vault sealed with that key")
    if earlier:
        (data / PLACE).unlink()
    with monkeypatch.context() as once:
        _reached(once, how)
        assert keys.find_root_key(data) is None
        with pytest.raises(keys.RootKeyError, match=r"the vault here may be sealed with.*start Latet again") as stopped:
            load_root_key(data)
        assert str(stopped.value).startswith(_ELSEWHERE[how]) and not (data / "root.key").exists()
    assert load_root_key(data) == key
    with monkeypatch.context() as for_good:
        _reached(for_good, how)
        _moved_out(data, str(stopped.value))
        assert load_root_key(data) == load_root_key(data) != key


def _moved_out(data, words):
    """The key is lost: what the words say to move out of Latet's data folder is moved."""
    files = re.search(r"Where that key is lost, .*?move (.*) out of Latet's data folder", words)[1]
    assert "latet.db and exchanges.db, each with its -wal and -shm" in files  # the last values may be in the -wal alone
    for name in re.findall(r"(?:latet|exchanges)\.db|root\.key(?:\.first)?", files):
        (data / name).unlink(missing_ok=True)


def _vault(data, key):
    """A vault with one value in it, sealed with ``key``."""
    store = Store(data / "latet.db", key)
    try:
        store.save_entity(Vault(key).intern("EMAIL", EntityClass.PII, "mario.rossi@acme.it"))
    finally:
        store.close()


@pytest.mark.parametrize("how", ["on", "locked", "off"])
def test_no_new_key_is_made_over_a_vault_whose_root_key_file_is_missing(data, keyring_on, monkeypatch, how):
    """A copy of the data folder made without it, say: what a new one sealed would open no more once it is put back."""
    with monkeypatch.context() as first:
        first.setenv("LATET_KEYRING", "off")
        key = load_root_key(data)
    (data / "latet.db").write_bytes(b"a vault sealed with that key")
    kept = (data / "root.key").read_bytes()
    (data / "root.key").unlink()
    if how != "on":
        _reached(monkeypatch, how)
    with pytest.raises(keys.RootKeyError, match=r"root\.key.* is missing.*put it back from a copy") as stopped:
        load_root_key(data)
    assert not (data / "root.key").exists() and keyring_on.kept == {}
    (data / "root.key").write_bytes(kept)
    assert load_root_key(data) == key
    _moved_out(data, str(stopped.value))
    assert load_root_key(data) == load_root_key(data) != key


@pytest.mark.parametrize("carried", [False, True], ids=["root.key-missing", "from-a-computer-with-a-keyring"])
def test_in_a_container_the_words_name_the_file_that_can_give_the_key(data, monkeypatch, keyring_on, carried):
    """No keyring is read there, and none can be turned on."""
    key = load_root_key(data)
    (data / "latet.db").write_bytes(b"a vault sealed with that key")
    if not carried:  # the data folder of an earlier Latet's container
        (data / PLACE).unlink()
    monkeypatch.setenv("LATET_KEYRING", "off")
    monkeypatch.setenv("LATET_CONTAINER", "1")
    with pytest.raises(keys.RootKeyError, match="a file that LATET_ROOT_KEY_FILE names") as stopped:
        load_root_key(data)
    assert "with it on" not in str(stopped.value)
    (data / "secret").write_text(base64.b64encode(key).decode())
    monkeypatch.setenv("LATET_ROOT_KEY_FILE", str(data / "secret"))
    assert load_root_key(data) == key


@pytest.mark.parametrize("text", ["\0" * 86, "another sentence"], ids=["zeroed", "unknown"])
def test_a_place_that_says_neither_shuts_the_keyrings_key_out_no_more_than_no_file(data, keyring_on, monkeypatch, text):
    """A power cut may leave a file full of zeros."""
    key = load_root_key(data)
    (data / "latet.db").write_bytes(b"a vault sealed with that key")
    (data / PLACE).write_text(text)
    assert load_root_key(data) == key and not (data / "root.key").exists()
    _reached(monkeypatch, "off")
    with pytest.raises(keys.RootKeyError, match="start Latet again with it on"):
        load_root_key(data)


@pytest.mark.parametrize("how", _ELSEWHERE)
def test_a_first_start_cut_off_before_the_vault_shuts_out_no_later_one_for_good(data, keyring_on, monkeypatch, how):
    """Another start may be about to seal the vault with the key in the keyring: the person says that none is."""
    monkeypatch.setattr(keys, "_OTHER_WRITES", 0)
    load_root_key(data)
    _reached(monkeypatch, how)
    with pytest.raises(keys.RootKeyError, match=rf"Nothing is sealed.*delete {PLACE}") as stopped:
        load_root_key(data)
    assert str(stopped.value).startswith(_ELSEWHERE[how])
    (data / PLACE).unlink()
    key = load_root_key(data)
    assert base64.b64decode((data / "root.key").read_text()) == key == load_root_key(data)


@pytest.mark.parametrize("earlier", [False, True], ids=["", "made-by-0.19.7"])
def test_a_keyring_that_lost_the_key_keeps_no_new_one_over_a_vault(data, keyring_on, monkeypatch, earlier):
    """A keychain made anew, or a data folder copied to another computer: with a new key what the vault holds would
    open no more, without a word, and the old key, once back, would be a second one."""
    monkeypatch.setattr(keys, "_OTHER_WRITES", 0)
    key = load_root_key(data)
    (data / "latet.db").write_bytes(b"a vault sealed with that key")
    if earlier:
        (data / PLACE).unlink()
    lost = dict(keyring_on.kept)
    keyring_on.kept.clear()
    with pytest.raises(
        keys.RootKeyError, match=r"keyring shows no root key \(was it reset.*start Latet again"
    ) as stopped:
        load_root_key(data)
    for why_or_way_out in (
        "was root.key deleted",
        "a copy from another computer",
        "`latet backup <file> --vault` on that computer",
        "`latet restore <file>` puts it here",
    ):
        assert why_or_way_out in str(stopped.value)
    assert keyring_on.kept == {} and not (data / "root.key").exists()
    with monkeypatch.context() as named:  # as the words say
        assert "a file that LATET_ROOT_KEY_FILE names at every start" in str(stopped.value)
        (data.parent / "key").write_text(lost["latet", "root-key"])
        named.setenv("LATET_ROOT_KEY_FILE", str(data.parent / "key"))
        assert load_root_key(data) == key
    keyring_on.kept.update(lost)
    assert load_root_key(data) == key
    keyring_on.kept.clear()
    _moved_out(data, str(stopped.value))
    assert load_root_key(data) == load_root_key(data) != key and not (data / "root.key").exists()


def test_a_root_key_that_a_first_start_cut_off_left_by_its_own_name_is_put_back_over_a_vault(data, keyring_on):
    """Another start had read it in its place, and sealed the vault, before a third one, late, deleted it there to add
    it again, as macOS does, and was cut off too."""
    kept = base64.b64encode(b"k" * 32).decode()
    keyring_on.set_password("latet-0123456789abcdef", "root-key", kept)
    (data / "root.key.whose").write_text("0123456789abcdef")
    _vault(data, b"k" * 32)
    assert load_root_key(data) == b"k" * 32 == load_root_key(data)
    assert keyring_on.kept == {("latet", "root-key"): kept} and not (data / "root.key.whose").exists()


def test_a_root_key_left_by_its_own_name_that_does_not_open_the_vault_is_not_put_in_its_place(data, keyring_on):
    """The vault was sealed since with the key that LATET_ROOT_KEY_FILE named, or `latet restore` put it there: with
    that first key it would open no more, without a word."""
    left = {("latet-0123456789abcdef", "root-key"): base64.b64encode(b"k" * 32).decode()}
    keyring_on.kept.update(left)
    (data / "root.key.whose").write_text("0123456789abcdef")
    _vault(data, b"v" * 32)
    with pytest.raises(keys.RootKeyError, match="keyring shows no root key"):
        load_root_key(data)
    assert keyring_on.kept == left


def test_the_vaults_key_left_by_its_own_name_stays_where_another_folders_key_came_first(data, keyring_on, monkeypatch):
    """Another data folder's first start puts its own key in the place in that moment: this one's has no other copy."""
    own = ("latet-0123456789abcdef", "root-key")
    keyring_on.kept[own] = base64.b64encode(b"k" * 32).decode()
    (data / "root.key.whose").write_text("0123456789abcdef")
    _vault(data, b"k" * 32)
    monkeypatch.setattr(
        keyring_on,
        "set_password",
        lambda service, username, password: keyring_on.kept.update(
            {(service, username): base64.b64encode(b"o" * 32).decode()}
        ),
    )
    load_root_key(data)
    assert base64.b64decode(keyring_on.kept[own]) == b"k" * 32 and (data / "root.key.whose").exists()


def test_a_first_start_with_the_keyring_off_is_read_before_another_folders_key_once_it_is_on(
    data, keyring_on, monkeypatch
):
    keyring_on.set_password("latet", "root-key", base64.b64encode(b"o" * 32).decode())
    with monkeypatch.context() as off:
        off.setenv("LATET_KEYRING", "off")
        key = load_root_key(data)
    (data / "latet.db").write_bytes(b"a vault sealed with that key")
    assert load_root_key(data) == key


@pytest.mark.parametrize("beside", [True, False], ids=["with-root.key", "alone"])
def test_a_key_restored_in_the_keyring_is_not_read_after_a_later_root_key(data, keyring_on, monkeypatch, beside):
    (data / "root.key.first").write_text("read root.key first")
    if beside:
        (data / "root.key").write_text(base64.b64encode(b"n" * 32).decode())
    (data / "latet.db").write_bytes(b"the vault restored")
    assert keys.save_root_key(data, b"k" * 32, data / "aside" if beside else None) == "keyring"
    assert not (data / "root.key.first").exists() and not (data / "root.key").exists()
    with monkeypatch.context() as off:
        off.setenv("LATET_KEYRING", "off")
        with pytest.raises(keys.RootKeyError, match="LATET_KEYRING"):
            load_root_key(data)
    assert load_root_key(data) == b"k" * 32


def test_a_key_restored_with_the_keyring_off_is_read_before_an_older_one_it_keeps(data, keyring_on, monkeypatch):
    keyring_on.set_password("latet", "root-key", base64.b64encode(b"o" * 32).decode())
    with monkeypatch.context() as off:
        off.setenv("LATET_KEYRING", "off")
        assert keys.save_root_key(data, b"k" * 32, data / "aside") == "file"
        assert load_root_key(data) == b"k" * 32
    assert load_root_key(data) == b"k" * 32


def test_a_restore_cut_off_between_its_two_writes_of_the_key_leaves_the_keyrings_one_read(
    data, keyring_on, monkeypatch
):
    """The vault of before, which `latet restore --abort` puts back, is sealed with that one: a root.key an earlier
    Latet left beside it is not the one to read, before the restore nor after."""
    keyring_on.set_password("latet", "root-key", base64.b64encode(b"o" * 32).decode())
    (data / "root.key").write_text(base64.b64encode(b"n" * 32).decode())
    written = []

    def cut_at_the_second(real):
        def write(path, *args, **kwargs):
            written.append(path.name)
            if len(written) == 2:
                raise KeyboardInterrupt
            return real(path, *args, **kwargs)

        return write

    with monkeypatch.context() as off:
        off.setenv("LATET_KEYRING", "off")
        for name in ("write_atomic", "write_private_once"):
            off.setattr(config, name, cut_at_the_second(getattr(config, name)))
        with pytest.raises(KeyboardInterrupt):
            keys.save_root_key(data, b"k" * 32, data / "aside")
    assert sorted(written) == ["root.key", "root.key.first"]
    assert load_root_key(data) == b"o" * 32


@pytest.mark.parametrize(
    ("where", "kept", "named"),
    [
        ("variable", "not a key", "LATET_ROOT_KEY"),
        ("variable", base64.b64encode(b"k" * 16).decode(), "LATET_ROOT_KEY"),
        ("file named by a variable", "", "LATET_ROOT_KEY_FILE"),
        ("keyring", "%%%%", "keyring"),
        ("root.key", "", "root.key"),
        ("root.key", "\0" * 44, "root.key"),
        ("root.key", base64.b64encode(b"k" * 33).decode(), "root.key"),
    ],
    ids=["not-base64", "16-bytes", "empty-file", "keyring-not-base64", "empty-root-key", "zeroed", "33-bytes"],
)
def test_a_damaged_key_stops_the_start_and_says_where_it_is(data, monkeypatch, where, kept, named):
    if where == "variable":
        monkeypatch.setenv("LATET_ROOT_KEY", kept)
    elif where == "file named by a variable":
        (data / "secret").write_text(kept)
        monkeypatch.setenv("LATET_ROOT_KEY_FILE", str(data / "secret"))
    elif where == "keyring":
        monkeypatch.setenv("LATET_KEYRING", "on")
        keyring.core.get_keyring().set_password("latet", "root-key", kept)
    else:
        (data / "root.key").write_text(kept)
        (data / "latet.db").write_bytes(b"a vault")
    with pytest.raises(OSError, match=named) as refused:
        load_root_key(data)
    assert "32 bytes in base64" in str(refused.value)


def test_a_key_file_written_with_a_line_end_is_read(data):
    key = bytes(range(32))
    (data / "root.key").write_text(base64.b64encode(key).decode() + "\r\n")
    assert load_root_key(data) == key


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes: on Windows a file takes its folder's access")
@pytest.mark.parametrize(
    ("write", "name"),
    [
        (keys.load_bridge_token, "bridge.token"),
        (load_root_key, "root.key"),
        (lambda data: keys.save_reviewer_key(data, "lower-valid-saved-key"), "reviewer.key"),
    ],
)
def test_a_key_file_is_private_from_the_moment_it_exists(data, monkeypatch, write, name):
    """Created for its owner alone, not made so once it holds the key: a chmod the file system refuses, or one not
    reached yet, never leaves the key readable by others."""
    monkeypatch.delenv("LATET_BRIDGE_TOKEN", raising=False)
    monkeypatch.setattr(os, "chmod", lambda *args, **kwargs: None)
    umask = os.umask(0o022)
    try:
        write(data)
    finally:
        os.umask(umask)
    assert stat.S_IMODE((data / name).stat().st_mode) & 0o077 == 0
