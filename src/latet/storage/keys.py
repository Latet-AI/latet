"""The per-install root key: in the OS keyring, or a private file when no keyring is available."""

from __future__ import annotations

import base64
import contextlib
import logging
import os
import secrets
import time
from pathlib import Path

from latet import sudo
from latet.fileio import FileReadError, read_regular_bytes
from latet.logline import Paced, described
from latet.secret_text import KEY_BYTES, KEY_REQUIREMENT, key_problem
from latet.storage.folders import make_private_folder

log = logging.getLogger(__name__)

_SERVICE = "latet"
_USER = "root-key"
_REVIEWER = "reviewer-api-key"
_REVIEWER_FILE = "reviewer.key"
_REVIEWER_KEY_UNAVAILABLE = Paced()
_ROOT_KEY_BYTES = 32
_IN_ROOT_KEY = "root.key in Latet's data folder"
_IN_RING = "the system's keyring"
_WHOSE = "root.key.whose"  # in the data folder while a first start keeps its root key in the keyring
# In the data folder since before its vault: which of the two places keeps its root key. The first start writes it, with
# ``write_private_once``, and the others go by it: one that reaches the keyring and one that does not would otherwise
# each have a key of its own, and the keyring may show the key of another data folder later. A vault with no such file
# beside it is an earlier Latet's, or was restored with its key in the keyring: the keyring is read first there, as an
# earlier Latet may have made root.key over a vault whose key the keyring keeps. So it is with a text that is neither,
# such as the zeros a power cut may leave.
_PLACE = "root.key.first"
_IN_FILE = "The root key is in root.key: Latet does not read the system's keyring for it."
_IN_KEYRING = "The root key is in the system's keyring: Latet does not read root.key, nor makes one."
_OTHER_WRITES = 2.0  # seconds the start whose key is the root key has to put it in the keyring, before others do
_BETWEEN = 0.1  # seconds a keyring may show no key while it puts one in the place of another (macOS)


class RootKeyError(OSError):
    """The root key cannot be read where it is kept, or a new one would leave the vault unreadable. Its words name the
    place, never the key."""


def _decoded_key(text: str | bytes, source: str) -> bytes:
    try:
        key = base64.b64decode(text.strip(), validate=True)
    except ValueError:
        key = b""
    if len(key) != _ROOT_KEY_BYTES:
        raise RootKeyError(f"{source} holds no usable root key: 32 bytes in base64 are expected")
    return key


def _from_keyring(service: str = _SERVICE) -> tuple[bytes | None, bool]:
    """The key the keyring keeps, or None; and whether the keyring answered. ``service``: as in ``_to_keyring``."""
    try:
        import keyring

        value = keyring.get_password(service, _USER)
    except Exception as exc:  # no backend, locked keychain, headless Linux...
        log.info("keyring unavailable: %s", described(exc))
        return None, False
    return (_decoded_key(value, _IN_RING) if value else None), True


def _to_keyring(key: bytes, service: str = _SERVICE) -> bool:
    """``key`` kept in the keyring: whether it was. ``service``: another than the root key's own, for a key that is not
    the root key yet (``_made_in_keyring``)."""
    try:
        import keyring

        keyring.set_password(service, _USER, base64.b64encode(key).decode())
    except Exception as exc:
        log.info("keyring unavailable: %s", described(exc))
        return False
    return True


def _made_in_keyring(data_dir: Path) -> bytes | None:
    """A new root key in the keyring, the same for every process that makes it at the same moment; None where the
    keyring keeps none. Of two keys put there, the last would stay while the daemon that has the port seals the vault
    with the first. So each process keeps its own there under a name of its own, ``write_private_once`` says whose is
    the root key (its file holds that name, never a key), and that process alone puts it in its place: on macOS the key
    there is deleted before the new one is added, and a process that looked in between would find none. The others put
    it there only where that one was cut off. Raises ``RootKeyError`` where the keyring stops answering: another
    process may have read a key there.
    """
    import keyring

    from latet.config import write_private_once

    own = secrets.token_hex(8)
    if not _to_keyring(secrets.token_bytes(_ROOT_KEY_BYTES), f"{_SERVICE}-{own}"):
        return None
    names, first = {own}, ""
    try:
        make_private_folder(data_dir)
        whose = data_dir / _WHOSE
        first = write_private_once(whose, own)
        key = _seen_in_keyring(_BETWEEN if first == own else _OTHER_WRITES)
        if key is None:
            if (made := _seen_in_keyring(0, f"{_SERVICE}-{first}")) is not None:
                _to_keyring(made)  # refused where another process put it there meanwhile
            key = _seen_in_keyring(_BETWEEN)
        if key is not None:
            names.add(first)
        if first in names:  # done with: first the file that names it, then the key by that name
            with contextlib.suppress(OSError):  # on Windows, while another process reads it: that one takes it away
                whose.unlink(missing_ok=True)
        return key
    except BaseException:  # the file may go on naming this one's key: the next start finishes with it
        names.discard(first)
        raise
    finally:
        for name in names:
            with contextlib.suppress(Exception):  # another process took it away
                keyring.delete_password(f"{_SERVICE}-{name}", _USER)


def _put_back_in_keyring(data_dir: Path) -> bytes | None:
    """The root key that a first start cut off left in the keyring under its own name (``_made_in_keyring``), put in its
    place; None where there is none. Over a vault, which another start may have sealed with it: no new one is made."""
    from latet.config import kept_text

    first = kept_text(data_dir / _WHOSE)
    made = _seen_in_keyring(0, f"{_SERVICE}-{first}") if first else None
    if made is None or not _opens(
        data_dir / "latet.db", made
    ):  # another start finished with it, or sealed with another
        return _seen_in_keyring(0)
    _to_keyring(made)  # refused where another process put it there meanwhile
    key = _seen_in_keyring(_BETWEEN)
    if key == made:  # done with, as there; never where another data folder's key came first: this one is the vault's
        import keyring

        with contextlib.suppress(OSError):
            (data_dir / _WHOSE).unlink(missing_ok=True)
        with contextlib.suppress(Exception):
            keyring.delete_password(f"{_SERVICE}-{first}", _USER)
    return key


def _opens(vault: Path, key: bytes) -> bool:
    """Whether ``key`` opens what ``vault`` holds: nothing yet is opened by any. Not where it cannot be read."""
    from latet.leak.sources import connect_read_only
    from latet.storage.db import opens_with, sealer

    try:
        with connect_read_only(vault) as db:
            made = db.execute("SELECT 1 FROM sqlite_master WHERE name = 'entities'").fetchone()
            first = db.execute("SELECT original FROM entities LIMIT 1").fetchone() if made else None
    except Exception as exc:
        log.info("the vault cannot be read: %s", described(exc))
        return False
    return first is None or opens_with(sealer(key), bytes(first[0]))


def _seen_in_keyring(seconds: float, service: str = _SERVICE) -> bytes | None:
    """The key the keyring keeps, looked for during ``seconds``. Raises ``RootKeyError`` where it does not answer."""
    until = time.monotonic() + seconds
    while True:
        key, answered = _from_keyring(service)
        if not answered:
            raise RootKeyError(
                "the system's keyring stopped answering while the root key was being kept there: start Latet again "
                "once the keyring can be read (unlocked, in your desktop session)"
            )
        if key is not None or time.monotonic() >= until:
            return key
        time.sleep(min(0.02, seconds))


BRIDGE_PREFIX = "latet_brg_"  # the prefix by which Latet masks the token wherever it is written


def new_bridge_token() -> str:
    """A new bridge token: ``latet_brg_`` and 43 random URL-safe characters. One made before the prefix (43 characters
    alone, in ``bridge.token`` or in an agent's settings) is kept as it is until it is replaced: nothing here asks for
    a shape."""
    return BRIDGE_PREFIX + secrets.token_urlsafe(32)


def load_bridge_token(data_dir: Path) -> str:
    """The token the Claude Code plugin presents to the local bridge (stable across restarts)."""
    env = os.environ.get("LATET_BRIDGE_TOKEN")
    if env:
        return env
    from latet.config import kept_text, write_private_once

    path = data_dir / "bridge.token"
    if token := kept_text(path):
        return token
    if sudo.in_a_persons_home():  # a folder and a token of root's, which the person's Latet could not read: not kept
        return new_bridge_token()
    make_private_folder(data_dir)
    return write_private_once(path, new_bridge_token())


def _keyring_on() -> bool:
    # Off in the container: a keyring there would forget the key at every restart, and the vault
    # written with it could no longer be read.
    return os.environ.get("LATET_KEYRING", "").lower() not in ("off", "0", "false", "no")


def _named() -> bytes | None:
    """The root key that the environment gives, wherever this data folder's is kept."""
    env = os.environ.get("LATET_ROOT_KEY")
    if env:
        return _decoded_key(env, "LATET_ROOT_KEY")
    if secret := os.environ.get("LATET_ROOT_KEY_FILE"):  # a Docker secret, for one
        return _decoded_key(Path(secret).read_bytes(), "the file LATET_ROOT_KEY_FILE names")
    return None


def _found(data_dir: Path) -> tuple[bytes | None, bool]:
    """The root key where it is kept, or None; and whether every place asked answered."""
    from latet.config import kept_text

    sealed = (data_dir / "latet.db").exists()  # asked first: a start keeps its key before it seals anything
    place = kept_text(data_dir / _PLACE)
    kept = None if place == _IN_KEYRING else kept_text(data_dir / "root.key")
    key, answered = None, True
    if _keyring_on() and place != _IN_FILE:
        key, answered = _from_keyring()
    # An empty root.key was left by a start cut off: no key where no vault is, nor where the keyring may hold the
    # vault's. Where root.key is the place, it held that key, which only a backup has now.
    if key is None and (kept or (kept == "" and sealed and answered)):
        key = _decoded_key(kept, _IN_ROOT_KEY)
    return key, answered


def _place_said(data_dir: Path) -> None:
    """``_PLACE`` written, before there is a vault, by the first start: the keyring where it shows a key or keeps a new
    one, else root.key. Raises ``RootKeyError`` as ``_made_in_keyring``."""
    from latet.config import kept_text, write_private_once

    if kept_text(data_dir / _PLACE) in (_IN_FILE, _IN_KEYRING):
        return
    key, answered = _from_keyring() if _keyring_on() else (None, False)
    if key is None and answered and not kept_text(data_dir / "root.key"):
        key = _made_in_keyring(data_dir)
    make_private_folder(data_dir)
    write_private_once(data_dir / _PLACE, f"{_IN_FILE if key is None else _IN_KEYRING}\n")


def find_root_key(data_dir: Path) -> bytes | None:
    """The root key where ``load_root_key`` finds it (LATET_ROOT_KEY, LATET_ROOT_KEY_FILE, the keyring when it is on,
    ``root.key``), or None where there is none: never one made (``latet leak`` reads the vault with it, read-only).
    A key kept damaged raises ``RootKeyError``."""
    return _named() or _found(data_dir)[0]


def load_root_key(data_dir: Path) -> bytes:
    """The root key, made on first use, and never over a vault: where the vault's key is damaged, was in a root.key that
    is missing, or was in a keyring that does not answer, that shows none (reset, say) or that is off, this raises
    ``RootKeyError``, which says what to do."""
    if (named := _named()) is not None:
        return named
    from latet.config import kept_text, write_private_once

    sealed = (data_dir / "latet.db").exists()
    if not sealed:
        _place_said(data_dir)
    try:
        key, answered = _found(data_dir)
    except RootKeyError as damaged:
        if not sealed:
            raise
        raise RootKeyError(f"{damaged}. {_lost(in_keyring=str(damaged).startswith(_IN_RING))}") from None
    if key is not None:
        return key
    if kept_text(data_dir / _PLACE) == _IN_FILE:
        if sealed:
            raise RootKeyError(
                "root.key is missing from Latet's data folder, and the vault there is sealed with the key it held: "
                f"put it back from a copy. {_lost()}"
            )
        new = base64.b64encode(secrets.token_bytes(_ROOT_KEY_BYTES)).decode()
        return _decoded_key(write_private_once(data_dir / "root.key", new), _IN_ROOT_KEY)
    # The keyring had the key: on macOS a first start that comes late may have deleted it, to add it again. Where the
    # keyring did not answer it is not written either: the key it may hold would be lost.
    if _keyring_on() and answered:
        finish = _put_back_in_keyring if sealed else _made_in_keyring
        if (key := _seen_in_keyring(_OTHER_WRITES) or finish(data_dir)) is not None:
            return key
    raise RootKeyError(_not_reached(answered, sealed))


# What to do with a vault that nothing opens any more, before a new one or a backup's takes its place.
VAULT_MOVED_OUT = (
    f"move latet.db and exchanges.db, each with its -wal and -shm, root.key and {_PLACE} out of Latet's data folder"
)


def _lost(in_keyring: bool = False) -> str:
    """What to do where nothing has the vault's key any more. ``in_keyring``: a damaged one is there, which a start
    with no vault would read too."""
    return (
        f"Where that key is lost, {'delete it from the keyring (latet, account root-key), and ' if in_keyring else ''}"
        f"{VAULT_MOVED_OUT}: Latet then starts with a new vault, or `latet restore` puts a backup's there"
    )


def _not_reached(answered: bool, sealed: bool) -> str:
    """Why this start has no root key, and what to do: in words for the person."""
    from latet.config import in_container

    if sealed and in_container() and not _keyring_on():  # which cannot be turned on there
        return (
            "Latet finds no root key for the vault here, and reads no keyring in a container: start it again with "
            f"that key in a file that LATET_ROOT_KEY_FILE names. {_lost()}"
        )
    if not _keyring_on():
        why, then = "the system's keyring is off here (LATET_KEYRING)", "with it on"
    elif answered and sealed:
        why, then = (
            "the system's keyring shows no root key (was it reset, was root.key deleted from Latet's data folder, is "
            "that folder a copy from another computer, or is another keyring set in PYTHON_KEYRING_BACKEND?)",
            "with that key back in its place, or in a file that LATET_ROOT_KEY_FILE names at every start; for a copy, "
            "`latet backup <file> --vault` on that computer saves the vault with its key, and `latet restore <file>` "
            "puts it here once the files named below are moved",
        )
    elif answered:
        why, then = (
            "the system's keyring shows no root key and keeps none (is another one set, in PYTHON_KEYRING_BACKEND?)",
            "with the keyring it had",
        )
    else:
        why = "the system's keyring did not answer"
        then = "once the keyring can be read (unlocked, in your desktop session)"
    if sealed:
        return (
            f"{why}, and the vault here may be sealed with the root key kept there: start Latet again {then}. {_lost()}"
        )
    return (
        f"{why}, and Latet keeps the root key there since its first start here: start it again {then}. Nothing is "
        f"sealed with that key yet: to keep a new one in root.key instead, delete {_PLACE} from Latet's data folder"
    )


def keyring_state() -> str:
    """``off`` (LATET_KEYRING), ``ok``, or ``unreachable`` (no backend, or the null one, which takes
    a key and keeps none, a locked keychain, a session without D-Bus...): then a key saved there
    could not be read back."""
    if not _keyring_on():
        return "off"
    try:
        import keyring
        from keyring.backends import null

        if isinstance(keyring.get_keyring(), null.Keyring):
            return "unreachable"
        keyring.get_password(_SERVICE, _USER)
    except Exception as exc:
        log.info("keyring unavailable: %s", described(exc))
        return "unreachable"
    return "ok"


def save_root_key(data_dir: Path, key: bytes, aside: Path | None = None) -> str:
    """Make ``key`` the root key ``load_root_key`` finds (``latet restore``): in the keyring when it
    is on, else in ``root.key``. Returns where. The ``root.key`` that was there is moved to ``aside``,
    for ``latet restore --abort`` to put back; one left next to a keyring would be read if it ever
    failed. Checked by reading it back."""
    from latet.config import write_atomic

    fallback = data_dir / "root.key"
    if _keyring_on():
        if not _to_keyring(key):
            raise OSError("the system's keyring cannot be written")
        if fallback.exists():
            if aside is None:
                raise OSError("root.key would be left next to the keyring")
            make_private_folder(aside)
            os.replace(fallback, aside / "root.key")
        (data_dir / _PLACE).unlink(missing_ok=True)  # it may say root.key
        where = "keyring"
    else:
        make_private_folder(data_dir)
        if aside is not None and fallback.exists():
            make_private_folder(aside)
            os.replace(fallback, aside / "root.key")
        write_atomic(fallback, base64.b64encode(key).decode(), private=True)
        # The keyring may keep an older key, read before this one once it is on again. Written after the key: a root.key
        # that was there may not be the one that opens the vault of before, which a restore cut off here puts back.
        write_atomic(data_dir / _PLACE, f"{_IN_FILE}\n", private=True)
        where = "file"
    if load_root_key(data_dir) != key:
        raise OSError("the key read back is another one (LATET_ROOT_KEY or LATET_ROOT_KEY_FILE is set?)")
    return where


def load_reviewer_key(data_dir: Path) -> str | None:
    """The local reviewer's API key saved from the dashboard (or `latet llm key`), if any."""
    if _keyring_on():
        try:
            import keyring

            value = keyring.get_password(_SERVICE, _REVIEWER)
        except Exception as exc:
            log.info("keyring unavailable: %s", described(exc))
            value = None
        if value:
            if key_problem(value) is None:
                return value
            if _REVIEWER_KEY_UNAVAILABLE.due():
                log.warning("the local reviewer's saved keyring key is unusable")
            return None  # an invalid selected value never falls through to a different credential
    try:
        content = read_regular_bytes(data_dir / _REVIEWER_FILE, limit=KEY_BYTES, follow=True)
        value = content.decode("utf-8-sig").strip()
    except FileReadError as exc:
        if exc.reason == "missing":
            return None
        value = None
    except UnicodeDecodeError:
        value = None
    if value == "":  # a genuinely empty saved file retains its absent-source behavior
        return None
    if value is not None and key_problem(value) is None:
        return value
    if _REVIEWER_KEY_UNAVAILABLE.due():
        log.warning("the local reviewer's saved file key is unusable")
    return None


def save_reviewer_key(data_dir: Path, key: str) -> str:
    """Keep the reviewer's API key in the OS keyring, or in a private file when there is none.
    Returns where: ``keyring`` or ``file``."""
    if key_problem(key) is not None:
        raise ValueError(KEY_REQUIREMENT)
    if _keyring_on():
        try:
            import keyring

            keyring.set_password(_SERVICE, _REVIEWER, key)
        except Exception as exc:
            log.info("keyring unavailable: %s", described(exc))
        else:
            (data_dir / _REVIEWER_FILE).unlink(missing_ok=True)
            return "keyring"
    from latet.config import write_private_where_allowed

    make_private_folder(data_dir)
    write_private_where_allowed(data_dir / _REVIEWER_FILE, key)
    return "file"


def remove_reviewer_key(data_dir: Path) -> bool:
    """Forget the saved key. Whether there was one."""
    had = load_reviewer_key(data_dir) is not None
    if _keyring_on():
        try:
            import keyring

            keyring.delete_password(_SERVICE, _REVIEWER)
        except Exception as exc:  # none saved there, or no keyring
            log.debug("no reviewer key in the keyring: %s", described(exc))
    (data_dir / _REVIEWER_FILE).unlink(missing_ok=True)
    return had
