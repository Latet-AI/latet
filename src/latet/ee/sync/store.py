"""What term sync keeps: the synced terms, each source's last run, and the syncs asked for. On a server in PostgreSQL
(pgstore.py, every term sealed with the master key's `terms` sealer); in memory for the tests, with the same meaning. A
term its source no longer gives keeps its row, marked gone: it stays masked until someone removes it."""

from __future__ import annotations

import hashlib
import hmac
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


@dataclass(frozen=True, slots=True)
class StoredTerm:
    id: str  # a hash keyed with a secret: it says nothing of the value
    source: str
    type: str
    value: str = field(repr=False)  # a synced term is sensitive in itself: never in a log line or a traceback
    first_seen: float
    gone: float | None  # when its source stopped giving it; None: it still does


@dataclass(frozen=True)
class Run:
    """A source's last sync: what it gave, or why it failed. Never a term."""

    source: str
    kind: str  # file, url, graph or ldap: the metrics' label
    started: float
    finished: float
    outcome: Literal["ok", "failed"]
    code: str | None = None  # why it failed (records.CODES), for the events and the metrics
    reason: str | None = None  # why it failed, for people: Latet's words and codes, never a record's
    found: int = 0  # terms the source gave
    added: int = 0  # of them, new
    gone: int = 0  # terms it no longer gave
    skipped: dict[str, int] = field(default_factory=dict)  # values left out, by why


@dataclass(frozen=True)
class Asked:
    """A sync asked for by hand, not run yet: when, and by whom (a person's id; None for the administration)."""

    source: str
    at: float
    by: str | None


class SealedElsewhere(Exception):
    """The synced terms were sealed with another master key: none can be read, nor a new one matched to them."""


class NewerKey(Exception):
    """A term is sealed with a master key version newer than this server's newest: another instance may open it, so
    nothing is removed as unreadable (B-R5)."""


class TooMany(Exception):
    """A run would keep more terms than ``most``, gone ones included: nothing is written."""

    def __init__(self, kept: int) -> None:
        super().__init__(f"{kept} terms would be kept")
        self.kept = kept


def uncounted(run: Run) -> None:
    """A run counted nowhere: a term sync's count of runs while no metrics are bound to it (``TermMetrics.unbind``)."""
    return None


def term_id(key: bytes, source: str, etype: str, value: str) -> str:
    """A term's id: a hash keyed with a secret, over its source, its type and its value composed and case-folded (a
    change of case at the source is the same term), so that neither the id nor a guessed value tells the other."""
    folded = unicodedata.normalize("NFC", value).casefold()
    return hmac.new(key, f"{source}\x00{etype}\x00{folded}".encode(), hashlib.sha256).hexdigest()[:24]


def tally(rows: Iterable[tuple[str, str, bool, int]]) -> dict[str, dict[str, Any]]:
    """(source, type, gone, count) rows, as `counts()` answers them: per source, its terms still in it by type, and
    how many are no longer."""
    out: dict[str, dict[str, Any]] = {}
    for source, etype, gone, n in rows:
        entry = out.setdefault(source, {"terms": 0, "by_type": {}, "gone": 0})
        if gone:
            entry["gone"] += n
        else:
            entry["terms"] += n
            entry["by_type"][etype] = entry["by_type"].get(etype, 0) + n
    return out


class TermStore(Protocol):
    """What term sync keeps, and how it changes. Every change of the terms moves `version()`. A change given ``conn``
    is written in the caller's transaction (a route writes it with its entry in the administration log)."""

    unreadable: int  # terms the last `terms()` could not open (sealed with another master key)

    def version(self) -> int: ...
    def apply(
        self, source: str, terms: Sequence[tuple[str, str]], now: float, *, most: int | None = None, conn: Any = None
    ) -> tuple[int, int]: ...
    def retire(self, configured: Iterable[str], now: float, *, conn: Any = None) -> int: ...
    def terms(self) -> list[StoredTerm]: ...
    def kept(self) -> int: ...
    def gone(self, limit: int = 1000, source: str | None = None) -> tuple[list[StoredTerm], int]: ...
    def remove(
        self, ids: Iterable[str] | None = None, *, source: str | None = None, conn: Any = None
    ) -> dict[str, int]: ...
    def record_run(self, run: Run) -> None: ...
    def forget_runs(self, names: Iterable[str], *, conn: Any = None) -> None: ...
    def runs(self) -> dict[str, Run]: ...
    def ask(self, names: Iterable[str], by: str | None, now: float, *, conn: Any = None) -> None: ...
    def remove_unreadable(self, *, conn: Any = None) -> dict[str, int]: ...
    def asks(self) -> dict[str, Asked]: ...
    def counts(self) -> dict[str, dict[str, Any]]: ...
    def close(self) -> None: ...
