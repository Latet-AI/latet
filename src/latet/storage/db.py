"""Local SQLite store. Originals are encrypted at rest (AES-GCM, key derived from the root key). A value's rule is kept
in clear, naming the field the value sat in by its kind alone (``modules.kept``): a field's name can be a value; and so
is how it was found (``decoded``: 1 where the text's escapes read as what they stand for, 0 as it is written, NULL for
an entry kept before Latet 0.9.10 recorded it).

Every statement names the columns it reads and writes, as 0.9.9's do: a vault with a column more, of a later Latet's,
stays one an earlier Latet opens, and its new entries say nothing of how they were found (NULL).

Which entries' values were given back to an agent is kept in a table of its own beside them (``marks``: an entry's id
and the write that marked it, never a value), not in a column: an earlier Latet opens the vault as before. A mark is
written only from the entry that is there and goes with it on Forget, in one transaction, so that a value forgotten and
met again (its id the same keyed hash of it) has none; one left by an earlier Latet's Forget goes as the vault opens.

The approved new parts (``state.local.LocalParts``) are kept here too, each sealed whole (it holds a request's value, a
member's name, its place) and bound to its id and to the write that made it, which the counter's own sealed row names:
a row written back over a later write of it is never read. So are the cards that wait for a person (``gateway.cards``),
their parts' tallies and the refused parts' records: each row sealed whole, bound to its scope, its id and the counter
it was written at, and ``card_counters`` keeping, sealed, the highest counter written for each, so that a row below it
(a decided card written back) is never read; a decided or dropped card's row goes, its counter row kept 30 days."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from latet.engine import modules
from latet.engine.types import EntityClass
from latet.engine.vault import Entity, EntryGone, FakeTaken
from latet.storage.folders import make_private_folder

if TYPE_CHECKING:
    from latet.storage.upgrade_copies import Follow

log = logging.getLogger(__name__)

_SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA secure_delete=ON;
-- The store's one connection keeps up to 32 MiB of the file's pages (KiB where negative; SQLite's own is 2 MB), read in
-- as they are needed and held until it closes: an answer's marks written beside 100,000 each land on a leaf of their
-- own of the marks' key, read through it (0.19.1's Task 7).
PRAGMA cache_size=-32768;
CREATE TABLE IF NOT EXISTS entities (
    id TEXT PRIMARY KEY,
    etype TEXT NOT NULL,
    eclass INTEGER NOT NULL,
    original BLOB NOT NULL,
    surrogate TEXT NOT NULL UNIQUE,
    counter INTEGER NOT NULL,
    created REAL NOT NULL,
    rule TEXT,
    decoded INTEGER
);
CREATE TABLE IF NOT EXISTS reviews (
    key BLOB PRIMARY KEY,          -- keyed hash of the text the local reviewer read
    data BLOB NOT NULL,            -- sealed JSON: its findings (values in clear) and whether it blocked
    ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS reviews_ts ON reviews(ts);
CREATE TABLE IF NOT EXISTS image_decisions (
    key BLOB PRIMARY KEY,          -- keyed hash of the image
    data BLOB NOT NULL,            -- sealed JSON: the rectangles you drew on it, or that you withheld it
    ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS approved_parts (
    id TEXT PRIMARY KEY,           -- the approval's id
    written INTEGER NOT NULL,      -- the parts' counter at the write that made the row as it is
    data BLOB NOT NULL             -- sealed JSON, bound to its id and written: the approval, the part it approves whole
);
CREATE TABLE IF NOT EXISTS parts_counter (
    one INTEGER PRIMARY KEY CHECK (one = 1),
    counter INTEGER NOT NULL,      -- moved by every write of approved_parts, in its transaction: it only grows
    data BLOB NOT NULL             -- sealed JSON: the counter, and the write each row of approved_parts is at
);
CREATE TABLE IF NOT EXISTS cards (
    id TEXT PRIMARY KEY,           -- the card's id
    scope TEXT NOT NULL,           -- its scope, "<kind>:<owner>" (an identity's or a key's id, never a value)
    counter INTEGER NOT NULL,      -- the write the row is at: card_counters says the one it must be
    data BLOB NOT NULL             -- sealed JSON, bound to its scope, id and counter: the card, its parts whole
);
CREATE TABLE IF NOT EXISTS part_tally (
    id TEXT PRIMARY KEY,           -- a tally's id: who met one part of a scope, destination and profile, how often
    scope TEXT NOT NULL,
    counter INTEGER NOT NULL,
    data BLOB NOT NULL             -- sealed JSON, bound as a card's: the part, its requesters, requests and example
);
CREATE TABLE IF NOT EXISTS refused_parts (
    id TEXT PRIMARY KEY,           -- a refused part's record's id
    scope TEXT NOT NULL,
    counter INTEGER NOT NULL,
    data BLOB NOT NULL             -- sealed JSON, bound as a card's: the part, when it was refused, asked again or not
);
CREATE TABLE IF NOT EXISTS card_counters (
    id TEXT PRIMARY KEY,           -- a card's, a tally's or a refused part's id
    counter INTEGER NOT NULL,      -- the highest write of that row: it only grows
    ended INTEGER,                 -- when its card was decided or dropped, kept 30 days; NULL while its row lasts
    data BLOB NOT NULL             -- sealed JSON, bound to its id: the counter and the end
);
CREATE TABLE IF NOT EXISTS marks (
    id TEXT PRIMARY KEY,           -- an entry's id (a keyed hash, never a value) whose value was given back to an agent
    counted INTEGER NOT NULL       -- the write that marked it: each one more than the last
);
-- An entry's mark goes with it, whoever deletes it: also a Forget of an earlier Latet (0.18, after a downgrade), which
-- knows no marks but runs what the vault holds, so that the value met again there, its id the same keyed hash, is no
-- marked one back on 0.19 (0.19.0's final review, Minor 8).
CREATE TRIGGER IF NOT EXISTS marks_go_with_their_entry AFTER DELETE ON entities
BEGIN
    DELETE FROM marks WHERE id = OLD.id;
END;
"""
_REVIEW_DAYS = 90  # a text not resent for this long is reviewed again if it ever comes back
_ENTITY = "SELECT id, etype, eclass, original, surrogate, counter, created, rule, decoded"
FORGET = "DELETE FROM entities WHERE id = ?"  # what Forget does to a vault: this one, and its upgrade copies'
FORGET_ANSWER = "DELETE FROM reviews WHERE key = ?"  # and to the local reviewer's answers that hold a value forgotten
FORGET_MARK = "DELETE FROM marks WHERE id = ?"  # and to the mark of a value forgotten, where the vault keeps marks
_IDS_AT_ONCE = 500  # the ids one statement names at most (SQLite's parameters were bounded at 999 before 3.32)
_SETTLE_WAIT_MS = 250  # how long writing the journal into the file waits for another program's read (``settle``)
_BUSY_MS = 5000  # the stores' own wait on another program (sqlite3.connect's five seconds)
# What the parts' counter row is sealed with beside its JSON: its own name, so that no other sealed bytes stand in it.
_PARTS_INDEX = b"parts-counter"


def _part_bound(part_id: str, written: int) -> bytes:
    """What a row of approved_parts is sealed with beside its JSON: its id and the counter it was written at, so that
    its sealed bytes are that row's, at that write, alone."""
    return f"approved-part:{part_id}:{written}".encode()


# The tables of what waits for a person (gateway.cards), each row bound to its counter in card_counters.
_CARD_TABLES = ("cards", "part_tally", "refused_parts")
_ENDED_KEPT = 30 * 86400  # a decided or dropped card's counter row is kept this long, in seconds


def _card_bound(scope: str, row_id: str, counter: int) -> bytes:
    """What a row of cards, part_tally or refused_parts is sealed with beside its JSON: its scope, its id and the
    counter it was written at (``<kind>:<owner>:<id>:<counter>``), so that its sealed bytes are that row's, at that
    write, alone."""
    return f"{scope}:{row_id}:{counter}".encode()


def _counter_bound(row_id: str) -> bytes:
    """What a row of card_counters is sealed with beside its JSON: whose counter it is."""
    return f"card-counter:{row_id}".encode()


class RowStale(Exception):
    """A card's, a tally's or a refused part's row is not at the write it was read at: another write moved it, or it
    ended. Nothing was written."""


@dataclass(frozen=True, slots=True, repr=False)
class CardRow:
    """One row ``Store.write_cards`` writes: in ``table``, of ``id`` and ``scope`` (``<kind>:<owner>``), at
    ``counter`` (one past the one kept for it, 1 for a new row), its JSON ``text`` kept sealed, or None for a row that
    goes. Its text is the client's: its repr names its table, id, counter and whether it is kept, alone."""

    table: str
    id: str
    scope: str
    counter: int
    text: str | None

    def __repr__(self) -> str:
        return f"CardRow(table={self.table!r}, id={self.id!r}, counter={self.counter}, kept={self.text is not None})"


def settle(db: sqlite3.Connection, vacuum: bool = False) -> bool:
    """What a deletion overwrote where it was (``secure_delete``) written into the database's file and its journal
    emptied (``wal_checkpoint(TRUNCATE)``), a VACUUM first for Clear history: no page of either keeps what was deleted
    for SQLite to reuse some day. It waits ``_SETTLE_WAIT_MS`` at most for another program reading the file (masking
    waits on the vault meanwhile), and never fails what was deleted, done already: False, said in the log in one line,
    when it could not, and the next deletion, or the store's close, writes the journal into the file."""
    if vacuum:
        try:
            db.execute("VACUUM")
        except sqlite3.Error as error:
            log.warning("the history's file was not made anew after it was cleared (%s)", type(error).__name__)
    try:
        db.execute(f"PRAGMA busy_timeout = {_SETTLE_WAIT_MS}")
        try:
            row = db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        finally:
            db.execute(f"PRAGMA busy_timeout = {_BUSY_MS}")
    except sqlite3.Error as error:
        log.warning(
            "the journal was not written into the file after a deletion (%s): the next deletion, or the stop, does it",
            type(error).__name__,
        )
        return False
    if row is not None and row[0]:
        log.warning(
            "another program was reading the file: the journal is written into it at the next deletion, or the stop"
        )
        return False
    return True


def _opened(aead: AESGCM, sealed: bytes) -> str | None:
    """A text sealed in a vault, opened with ``aead``; None when another root key sealed it."""
    try:
        return aead.decrypt(bytes(sealed[:12]), bytes(sealed[12:]), None).decode()
    except Exception:  # sealed with another root key
        return None


def opened_values(db: sqlite3.Connection, aead: AESGCM, entity_ids: Iterable[str]) -> list[str]:
    """The values of ``entity_ids`` in the vault ``db``, opened with ``aead`` (``sealer``); one that does not open is
    left out."""
    ids = list(entity_ids)
    values = []
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        marks = ", ".join("?" * len(chunk))
        rows = db.execute(f"SELECT original FROM entities WHERE id IN ({marks})", chunk).fetchall()  # noqa: S608
        values += [value for (sealed,) in rows if (value := _opened(aead, sealed)) is not None]
    return values


def answers_holding(db: sqlite3.Connection, aead: AESGCM, values: Iterable[str]) -> list[bytes]:
    """The keys of the local reviewer's remembered answers (``reviews``: sealed JSON whose findings, and those it could
    not place, are values in clear) that found one of ``values``: each answer opened and read once, whatever how many
    values, its findings looked up among them. One that does not open with ``aead``, or is no answer, stays."""
    wanted = {value for value in values if value}
    if not wanted:
        return []
    found = []
    for key, data in db.execute("SELECT key, data FROM reviews").fetchall():
        try:
            answer = json.loads(_opened(aead, data) or "null")
        except ValueError:
            continue
        if not isinstance(answer, dict):
            continue
        held = {
            str(entry[0])
            for group in ("findings", "unlocated")
            for entry in answer.get(group) or ()
            if isinstance(entry, list) and entry
        }
        if held & wanted:
            found.append(bytes(key))
    return found


def sealer(root_key: bytes) -> AESGCM:
    """What a vault's values are sealed with, made from the root key (``upgrade_copies.Follow`` checks a copy's)."""
    return AESGCM(hmac.new(root_key, b"storage", hashlib.sha256).digest())


def opens_with(aead: AESGCM, sealed: bytes) -> bool:
    """Whether a value sealed in a vault opens with ``aead`` (``sealer``): not when another root key sealed it."""
    try:
        aead.decrypt(sealed[:12], sealed[12:], None)
    except Exception:  # sealed with another root key, or no sealed value at all
        return False
    return True


class Store:
    def __init__(self, path: Path, root_key: bytes) -> None:
        make_private_folder(path.parent)
        self.path = path
        self._aead = sealer(root_key)
        self._image_hmac = hmac.new(root_key, b"image-decisions", hashlib.sha256).digest()
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.unreadable = 0  # values sealed with another root key: skipped (latet doctor says so)
        # What forgetting a value does to the upgrade copies' vaults too (``upgrade_copies.Follow``): this computer's
        # vault alone has one, given by ``state.local.local_backends``.
        self.copies: Follow | None = None
        # The count of the last write of marks (``save_marks``), read as the vault opens: one process writes them.
        self._marks_counted = 0
        try:
            self._prepare()
        except BaseException:  # not a vault (a file damaged, or of something else): its file is not held open
            self._db.close()
            raise

    def _prepare(self) -> None:
        self._db.executescript(_SCHEMA)
        columns = {row[1] for row in self._db.execute("PRAGMA table_info(entities)")}
        if "rule" not in columns:  # a vault from before the rules were kept
            self._db.execute("ALTER TABLE entities ADD COLUMN rule TEXT")
        if "decoded" not in columns:  # a vault from before how a value was found was kept (0.9.9 and earlier)
            self._db.execute("ALTER TABLE entities ADD COLUMN decoded INTEGER")
        # Rules an earlier Latet kept with a field's name in them, which can be a value: by the field's kind from now
        # on (``modules.kept``).
        named = "SELECT id, rule FROM entities WHERE rule LIKE 'strict:%' OR rule LIKE 'field:%' OR rule LIKE 'field-%'"
        for entity_id, rule in self._db.execute(named).fetchall():
            if modules.kept(rule) != rule:
                self._db.execute("UPDATE entities SET rule = ? WHERE id = ?", (modules.kept(rule), entity_id))
        # The marks of entries an earlier Latet forgot, which knows no marks: gone, so that the value met again has
        # none (``save_marks``).
        self._db.execute("DELETE FROM marks WHERE id NOT IN (SELECT id FROM entities)")
        self._marks_counted = self._db.execute("SELECT COALESCE(MAX(counted), 0) FROM marks").fetchone()[0]

    def seal(self, text: str, bound: bytes | None = None) -> bytes:
        """``text`` sealed with the vault's key; ``bound``: what else it is sealed with (AES-GCM's associated data),
        which opening it needs too, so that the sealed bytes stand for nothing else."""
        nonce = os.urandom(12)
        return nonce + self._aead.encrypt(nonce, text.encode(), bound)

    def open(self, blob: bytes, bound: bytes | None = None) -> str:
        return self._aead.decrypt(blob[:12], blob[12:], bound).decode()

    def _entity(self, row: Any) -> Entity | None:
        """A row as an entity; None when it was sealed with another root key (counted in ``unreadable``)."""
        try:
            original = self.open(row[3])
        except Exception:  # written with another root key: unusable
            log.warning("skipping vault entry %s: cannot decrypt", row[0])
            self.unreadable += 1
            return None
        decoded = None if row[8] is None else bool(row[8])
        return Entity(
            row[0], row[1], EntityClass(row[2]), original, row[4], row[5], row[6], modules.kept(row[7]), decoded
        )

    def load_entities(self) -> list[Entity]:
        with self._lock:
            rows = self._db.execute(f"{_ENTITY} FROM entities").fetchall()
        self.unreadable = 0
        return [entity for row in rows if (entity := self._entity(row)) is not None]

    def load_entity(self, entity_id: str) -> Entity | None:
        """One value by its id (another process may have kept it); None when there is none or it cannot be opened."""
        with self._lock:
            row = self._db.execute(f"{_ENTITY} FROM entities WHERE id = ?", (entity_id,)).fetchone()
        return self._entity(row) if row is not None else None

    def holds(self, entity_id: str) -> bool:
        """Whether an entry of that id is there, whether it opens or not."""
        with self._lock:
            return self._db.execute("SELECT 1 FROM entities WHERE id = ?", (entity_id,)).fetchone() is not None

    def opens(self) -> bool:
        """Whether its values open with this root key, as its first one does (an empty vault does)."""
        with self._lock:
            row = self._db.execute("SELECT original FROM entities LIMIT 1").fetchone()
        return row is None or opens_with(self._aead, row[0])

    def save_entity(self, e: Entity) -> Entity | None:
        """Keep ``e``: None when it is kept as given; the entity of the same value when another process kept it first
        (the vault uses that one). Raises FakeTaken when ``e``'s fake is another value's."""
        rule = modules.kept(e.rule)
        decoded = None if e.decoded is None else int(e.decoded)
        row = (e.id, e.etype, int(e.eclass), self.seal(e.original), e.surrogate, e.counter, e.created, rule, decoded)
        with self._lock:
            done = self._db.execute(
                "INSERT OR IGNORE INTO entities"
                " (id, etype, eclass, original, surrogate, counter, created, rule, decoded)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                row,
            ).rowcount
        if done:
            return None
        kept = self.load_entity(e.id)
        if kept is None:
            raise FakeTaken(f"the fake made for a {e.etype} is another value's")
        return kept

    def save_rule(self, e: Entity) -> None:
        """The rule of a value recorded before rules were kept."""
        with self._lock:
            self._db.execute("UPDATE entities SET rule = ? WHERE id = ? AND rule IS NULL", (modules.kept(e.rule), e.id))

    def replace_fake(self, old: Entity, new: Entity) -> Entity | None:
        """Keep ``new``'s fake in place of ``old``'s, in their value's entry: None when kept so; the entry as another
        process changed it first otherwise. Raises FakeTaken when the fake is another value's, EntryGone when the entry
        is gone."""
        with self._lock:
            try:
                done = self._db.execute(
                    "UPDATE entities SET surrogate = ?, counter = ? WHERE id = ? AND surrogate = ?",
                    (new.surrogate, new.counter, old.id, old.surrogate),
                ).rowcount
            except sqlite3.IntegrityError:  # the surrogate is unique: another value's
                raise FakeTaken(f"the fake made for a {new.etype} is another value's") from None
        if done:
            return None
        now = self.load_entity(old.id)
        if now is None:
            raise EntryGone(f"the entry of a {old.etype} was forgotten meanwhile")
        return now

    def load_review(self, key: bytes) -> dict[str, Any] | None:
        """What the local reviewer found in a text it read before (see engine.reviewer)."""
        with self._lock:
            row = self._db.execute("SELECT data FROM reviews WHERE key = ?", (key,)).fetchone()
            if row is not None:
                self._db.execute("UPDATE reviews SET ts = ? WHERE key = ?", (time.time(), key))
        if row is None:
            return None
        try:
            data = json.loads(self.open(row[0]))
        except Exception:  # written with another root key: unusable
            return None
        return data if isinstance(data, dict) else None

    def _image_key(self, key: str) -> bytes:
        return hmac.new(self._image_hmac, key.encode(), hashlib.sha256).digest()

    def load_image_decision(self, key: str) -> dict[str, Any] | None:
        """What you decided on an image in the Live Reviewer (``key``: the image's own key)."""
        with self._lock:
            row = self._db.execute("SELECT data FROM image_decisions WHERE key = ?", (self._image_key(key),)).fetchone()
        if row is None:
            return None
        try:
            return json.loads(self.open(row[0]))
        except Exception:  # sealed with another root key
            return None

    def save_image_decision(self, key: str, decision: dict[str, Any]) -> None:
        sealed = self.seal(json.dumps(decision))
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO image_decisions (key, data, ts) VALUES (?, ?, ?)",
                (self._image_key(key), sealed, time.time()),
            )

    def save_review(self, key: bytes, answer: dict[str, Any]) -> None:
        sealed = self.seal(json.dumps(answer, ensure_ascii=False))
        now = time.time()
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO reviews (key, data, ts) VALUES (?, ?, ?)", (key, sealed, now))
            self._db.execute("DELETE FROM reviews WHERE ts < ?", (now - _REVIEW_DAYS * 86400,))

    def forget_reviews(self) -> None:
        """Every answer the local reviewer remembered: what it read is read again."""
        with self._lock:
            self._db.execute("DELETE FROM reviews")

    def _parts_index(self) -> tuple[int, dict[str, int] | None]:
        """The parts' counter as its row holds it in clear, and, from the same row sealed, the write each row of
        approved_parts is at: None where it does not open (another root key's, or changed) or holds another counter."""
        row = self._db.execute("SELECT counter, data FROM parts_counter WHERE one = 1").fetchone()
        if row is None:
            return 0, {}
        counter = int(row[0])
        try:
            index = json.loads(self.open(row[1], _PARTS_INDEX))
        except Exception:  # sealed with another root key, or changed
            return counter, None
        rows = index.get("rows") if isinstance(index, dict) else None
        if (
            not isinstance(index, dict)
            or type(index.get("counter")) is not int
            or index["counter"] != counter
            or not isinstance(rows, dict)
            or not all(type(written) is int for written in rows.values())
        ):
            return counter, None
        return counter, rows

    def _parts_opened(self, index: dict[str, int] | None) -> tuple[dict[str, str], int]:
        """Each row of approved_parts that opens at the write the index names for it, by id; and how many others."""
        opened: dict[str, str] = {}
        others = 0
        for part_id, written, data in self._db.execute("SELECT id, written, data FROM approved_parts").fetchall():
            if index is None or index.get(part_id) != written:
                others += 1  # written back over a later write of it, or named by an index that does not open
                continue
            try:
                opened[part_id] = self.open(data, _part_bound(part_id, written))
            except Exception:  # sealed with another root key, or its bytes another row's
                others += 1
        return opened, others

    def load_parts(self) -> tuple[dict[str, str], int]:
        """The approved new parts kept, each one's JSON opened, by id, and the parts' counter. A row that the counter's
        index does not name at the write it holds (one written back over a later write of it), whose sealed bytes are
        another row's, or that another root key sealed, is left out: it grants nothing. The counter's row and the rows
        are read in one transaction, at one moment: another process writing between the two reads tears nothing."""
        with self._lock:
            self._db.execute("BEGIN")
            try:
                counter, index = self._parts_index()
                opened, others = self._parts_opened(index)
            finally:
                if self._db.in_transaction:
                    self._db.execute("COMMIT")
        if others:
            log.warning("%d approved new parts kept cannot be read: they grant nothing", others)
        return opened, counter

    def _parts_write(self, update: Callable[[dict[str, str]], Mapping[str, str | None]]) -> int:
        """``write_parts``'s change, inside the transaction its caller holds: the counter after it."""
        counter, index = self._parts_index()
        opened, _ = self._parts_opened(index)
        changes = dict(update(dict(opened)))
        if not changes:
            return counter
        counter += 1
        rows = {part_id: (index or {})[part_id] for part_id in opened}
        for part_id, text in changes.items():
            if text is None:
                rows.pop(part_id, None)
                continue
            self._db.execute(
                "INSERT OR REPLACE INTO approved_parts (id, written, data) VALUES (?, ?, ?)",
                (part_id, counter, self.seal(text, _part_bound(part_id, counter))),
            )
            rows[part_id] = counter
        # Those deleted, and those that no index names any more, which could never be read again.
        kept = self._db.execute("SELECT id FROM approved_parts").fetchall()
        gone = [(part_id,) for (part_id,) in kept if part_id not in rows]
        self._db.executemany("DELETE FROM approved_parts WHERE id = ?", gone)
        self._db.execute(
            "INSERT OR REPLACE INTO parts_counter (one, counter, data) VALUES (1, ?, ?)",
            (counter, self.seal(json.dumps({"counter": counter, "rows": rows}), _PARTS_INDEX)),
        )
        return counter

    def write_parts(self, update: Callable[[dict[str, str]], Mapping[str, str | None]]) -> int:
        """Change the approved new parts in one transaction: ``update`` is given those kept, as ``load_parts`` opens
        them, and answers, by id, the JSON to keep for each one it changes, or None for one it deletes (should it raise,
        nothing is written). When it changes some, the counter moves by one, each row written is bound to it, the index
        names the write every row is at, and a row no index names any more goes. The counter after it: as it was where
        nothing changed."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                counter = self._parts_write(update)
                self._db.execute("COMMIT")
            except BaseException:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise
        return counter

    def _card_counters(self) -> dict[str, tuple[int, int | None]]:
        """Each counter row of card_counters that opens and agrees with itself (its clear counter and end the sealed
        ones), by id: its counter and when its row ended (None while it lasts). One that does not names nothing."""
        kept: dict[str, tuple[int, int | None]] = {}
        rows = self._db.execute("SELECT id, counter, ended, data FROM card_counters").fetchall()
        for row_id, counter, ended, data in rows:
            try:
                sealed = json.loads(self.open(data, _counter_bound(row_id)))
            except Exception:  # sealed with another root key, or its bytes another row's
                sealed = None
            if (
                not isinstance(sealed, dict)
                or type(sealed.get("counter")) is not int
                or sealed["counter"] != counter
                or sealed.get("ended") != ended
            ):
                continue
            kept[row_id] = (counter, ended)
        return kept

    def load_cards(self) -> dict[str, dict[str, tuple[str, int, str]]]:
        """The cards, tallies and refused parts kept, by table (cards, part_tally, refused_parts) and id: each row's
        scope, counter and JSON opened. A row whose counter row does not name it at the counter it holds (written back
        below a later write, or ended), that no counter row names, or whose sealed bytes are another row's or another
        root key's, is left out: it counts for nothing. Read in one transaction, at one moment."""
        found: dict[str, dict[str, tuple[str, int, str]]] = {}
        others = 0
        with self._lock:
            self._db.execute("BEGIN")
            try:
                counters = self._card_counters()
                for table in _CARD_TABLES:
                    rows: dict[str, tuple[str, int, str]] = {}
                    query = f"SELECT id, scope, counter, data FROM {table}"  # noqa: S608 (a table of _CARD_TABLES)
                    for row_id, scope, counter, data in self._db.execute(query).fetchall():
                        live = counters.get(row_id)
                        if live is None or live[1] is not None or live[0] != counter:
                            others += 1
                            continue
                        try:
                            rows[row_id] = (scope, counter, self.open(data, _card_bound(scope, row_id, counter)))
                        except Exception:  # sealed with another root key, or its bytes another row's
                            others += 1
                    found[table] = rows
            finally:
                if self._db.in_transaction:
                    self._db.execute("COMMIT")
        if others:
            log.warning("%d cards, tallies or refused parts kept cannot be read: they count for nothing", others)
        return found

    def write_cards(
        self,
        rows: Sequence[CardRow],
        *,
        now: int,
        parts: Callable[[dict[str, str]], Mapping[str, str | None]] | None = None,
        end_cards: Iterable[str] = (),
    ) -> int:
        """Write ``rows`` in one transaction, with ``parts`` (``write_parts``'s change of the approved new parts, a
        decision's approvals) and the end of ``end_cards`` (each card at the write after its own, unchecked): each row
        at ``counter``, one past the one its counter row keeps (1 for a new row), sealed and bound to its scope, id and
        counter, or gone: a card's counter row kept, ended at ``now``, for 30 days; a tally's or a refused part's
        deleted with it (a row no counter row names is never read). Raises ``RowStale`` for a row not at the write it
        was read at, or ended: nothing is written. A row no counter row names at its counter any more, and a counter
        row that does not read, go; so do counter rows ended 30 days before ``now``. The approved parts' counter after
        it (as it was without ``parts``)."""
        written = list(rows)
        ids = {row.id for row in written}
        if len(ids) != len(written) or any(row.table not in _CARD_TABLES for row in written):
            raise ValueError("each row once, in a table of cards, tallies or refused parts")
        deleted = False
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                counters = self._card_counters()
                for card_id in end_cards:
                    live = counters.get(card_id)
                    if live is not None and live[1] is None and card_id not in ids:
                        written.append(CardRow("cards", card_id, "", live[0] + 1, None))
                for row in written:
                    live = counters.get(row.id)
                    kept = 0 if live is None else live[0]
                    if (live is not None and live[1] is not None) or row.counter != kept + 1:
                        raise RowStale("a row is not at the write it was read at")
                    ended = None if row.text is not None else now
                    if row.text is None:
                        self._db.execute(f"DELETE FROM {row.table} WHERE id = ?", (row.id,))  # noqa: S608
                        deleted = True
                        # A tally's or a refused part's counter row goes with it: no row is read without one.
                        if row.table != "cards":
                            self._db.execute("DELETE FROM card_counters WHERE id = ?", (row.id,))
                            counters.pop(row.id, None)
                            continue
                    else:
                        sealed = self.seal(row.text, _card_bound(row.scope, row.id, row.counter))
                        self._db.execute(
                            f"INSERT OR REPLACE INTO {row.table} (id, scope, counter, data) VALUES (?, ?, ?, ?)",  # noqa: S608
                            (row.id, row.scope, row.counter, sealed),
                        )
                    self._db.execute(
                        "INSERT OR REPLACE INTO card_counters (id, counter, ended, data) VALUES (?, ?, ?, ?)",
                        (
                            row.id,
                            row.counter,
                            ended,
                            self.seal(json.dumps({"counter": row.counter, "ended": ended}), _counter_bound(row.id)),
                        ),
                    )
                    counters[row.id] = (row.counter, ended)
                # What could never be read again: a row no counter row names at its counter (written back, or left by
                # a write that ended it), and a counter row that does not read; then the ends 30 days old.
                for table in _CARD_TABLES:
                    for row_id, counter in self._db.execute(f"SELECT id, counter FROM {table}").fetchall():  # noqa: S608
                        live = counters.get(row_id)
                        if live is None or live[1] is not None or live[0] != counter:
                            self._db.execute(f"DELETE FROM {table} WHERE id = ?", (row_id,))  # noqa: S608
                            deleted = True
                for (row_id,) in self._db.execute("SELECT id FROM card_counters").fetchall():
                    if row_id not in counters:
                        self._db.execute("DELETE FROM card_counters WHERE id = ?", (row_id,))
                self._db.execute(
                    "DELETE FROM card_counters WHERE ended IS NOT NULL AND ended <= ?", (now - _ENDED_KEPT,)
                )
                counter = self._parts_write(parts) if parts is not None else self._parts_index()[0]
                self._db.execute("COMMIT")
            except BaseException:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise
            if deleted:  # a decided card's sealed data overwritten where it was, into the file (``settle``)
                settle(self._db)
        return counter

    def save_marks(self, ids: Sequence[str]) -> list[str]:
        """Mark the entries of ``ids`` as given back to an agent (``Vault.mark``'s ``on_mark``), in one transaction,
        each from the entry that is there (``INSERT ... SELECT``): an entry forgotten meanwhile is marked nowhere, so
        the value met again, its id the same keyed hash of it, has no mark. Those marked now hold the write's count, one
        more than this process's last; one marked before keeps its own. Answers the ids of ``ids`` whose entry is
        there, each marked now or before, in their order."""
        wanted = list(dict.fromkeys(ids))
        if not wanted:
            return []
        found: set[str] = set()
        with self._lock:
            counted = self._marks_counted + 1
            added = 0
            self._db.execute("BEGIN IMMEDIATE")
            try:
                for start in range(0, len(wanted), _IDS_AT_ONCE):
                    chunk = wanted[start : start + _IDS_AT_ONCE]
                    places = ", ".join("?" * len(chunk))
                    now = self._db.execute(
                        f"INSERT OR IGNORE INTO marks (id, counted) SELECT id, ? FROM entities WHERE id IN ({places})",  # noqa: S608
                        (counted, *chunk),
                    ).rowcount
                    added += now
                    if now == len(chunk):  # each there and marked now: an answer's new values, read no more
                        found.update(chunk)
                        continue
                    rows = self._db.execute(f"SELECT id FROM entities WHERE id IN ({places})", chunk)  # noqa: S608
                    found.update(str(row[0]) for row in rows)
                self._db.execute("COMMIT")
            except BaseException:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise
            if added:
                self._marks_counted = counted
        return [entity_id for entity_id in wanted if entity_id in found]

    def load_marks(self) -> list[str]:
        """The ids of the entries marked as given back to an agent (``save_marks``), read as the vault opens, in the
        order they were marked: by the write that marked them, those of one write by their ids, as the vault holds them
        (``Vault.mark``; it finds the one marked first of several entries of one number first, design section 4)."""
        with self._lock:
            return [str(row[0]) for row in self._db.execute("SELECT id FROM marks ORDER BY counted, id").fetchall()]

    def forget_entity(self, entity_id: str) -> None:
        """Forget a value: here, and in every copy `latet upgrade` took of this vault (``copies``)."""
        self.forget_entities([entity_id])

    def forget_entities(self, entity_ids: Iterable[str], *, copies: bool = True) -> None:
        """Forget values at once (the names today's filters reject, at the start), their marks, and the local
        reviewer's answers that hold one: here, then in every copy `latet upgrade` took of this vault, each opened once
        for all of them (``forget_in_copies``). ``copies`` False: here alone, the copies left to the caller's
        ``forget_in_copies`` (``Runtime.forget``, which does them once the vault's marks are free again)."""
        ids = list(dict.fromkeys(entity_ids))
        if not ids:
            return
        with self._lock:
            # The local reviewer's answers that hold one of the values go with them (read again if their text comes
            # back): opened before the values go.
            answers = answers_holding(self._db, self._aead, opened_values(self._db, self._aead, ids))
            # The values, their marks and their answers in one transaction: never a value gone while an answer still
            # holds it, nor a mark left for it (``save_marks`` marks only an entry that is there).
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._db.executemany(FORGET, [(entity_id,) for entity_id in ids])
                self._db.executemany(FORGET_MARK, [(entity_id,) for entity_id in ids])
                self._db.executemany(FORGET_ANSWER, [(key,) for key in answers])
                self._db.execute("COMMIT")
            except BaseException:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise
            settle(self._db)  # what was deleted, overwritten, into the file; never fails the Forget
        if copies:
            self.forget_in_copies(ids)

    def forget_in_copies(self, entity_ids: Iterable[str]) -> None:
        """``forget_entities``' part in the copies `latet upgrade` took of this vault, alone (``copies``): each opened,
        its digests made again, and one another process holds waited for, seconds at worst. Never fails the Forget:
        what cannot be done to a copy now is done the next time, and before it is put back."""
        if self.copies is not None:
            self.copies.forget_entities(entity_ids)

    def close(self) -> None:
        with self._lock:
            self._db.close()
