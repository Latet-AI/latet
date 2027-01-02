"""The in-memory stores of the Enterprise tests: ``Records``, the event log and SIEM queue (``EventStore``,
``SiemQueue``), ``TermStore`` and the jobs' locks, each with the meaning of its server implementation in
PostgreSQL or Valkey, kept in this process's memory."""

from __future__ import annotations

import collections
import json
import os
import threading
import time
import uuid
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import replace
from typing import Any

from psycopg import Connection

from latet.ee import approvals
from latet.ee.approvals import APPROVED_CHANGED, Row, View, _names_who_approved
from latet.ee.events.schema import checked
from latet.ee.events.store import (
    _HOUR,
    _PROJECT,
    BATCH_DAYS,
    COUNTED,
    DAY,
    DIMENSIONS,
    FIRST_DROPPED,
    GAP,
    NEVER_DROPPED,
    Holder,
    Noting,
    QueueState,
    Skipped,
    UnreadableQueue,
    _marker,
    audit_rows,
    bounded,
    counted,
    dimensions,
    holder,
    holders,
    hours,
    is_gap,
    queued,
    ranked,
    retention,
    rows_of,
    skipped_head,
    span_of,
    to_collapse,
)
from latet.ee.sync.store import Asked, Run, StoredTerm, TooMany, tally, term_id
from latet.state import IdentityRef


class MemoryRecords:
    """``Records`` in memory: for the tests, and nothing else."""

    def __init__(self) -> None:
        self._rows: dict[str, Row] = {}
        self._lock = threading.Lock()

    def add(self, row: Row) -> None:
        with self._lock:
            self._rows.setdefault(row.id, row)

    def end(self, identity_id: str, item_id: str, state: str, decided: float, by: IdentityRef | None) -> bool:
        with self._lock:
            row = self._rows.get(item_id)
            if row is None or row.identity_id != identity_id:
                return False
            if _names_who_approved(row.state, row.by_id, state, by) and by is not None:
                self._rows[item_id] = replace(row, by_id=by.id, by_name=by.name)  # withheld first: the approval named
                return True
            if row.state is not None:
                return False
            by_id, by_name = (by.id, by.name) if by is not None else (None, None)
            self._rows[item_id] = replace(row, state=state, decided=decided, by_id=by_id, by_name=by_name)
            return True

    def forget(self, identity_id: str, item_id: str) -> bool:
        with self._lock:
            row = self._rows.get(item_id)
            if row is None or row.identity_id != identity_id or row.state is not None:
                return False
            del self._rows[item_id]
            return True

    def get(self, item_id: str, *, conn: Connection[Any] | None = None) -> Row | None:
        with self._lock:
            return self._rows.get(item_id)

    def _all(self) -> list[Row]:
        with self._lock:
            return list(self._rows.values())

    def waiting(self, view: View, limit: int) -> list[Row]:
        rows = [row for row in self._all() if row.state is None and view.sees(row)]
        return sorted(rows, key=lambda row: (row.created, row.id))[:limit]  # as PostgreSQL orders them

    def count(self, view: View) -> int:
        return sum(1 for row in self._all() if row.state is None and view.decides(row))

    def history(self, view: View, limit: int) -> list[Row]:
        rows = [row for row in self._all() if row.state is not None and view.sees(row)]
        return sorted(rows, key=lambda row: (-(row.decided or 0.0), row.id))[:limit]  # as PostgreSQL orders them

    def counts(self) -> dict[tuple[str, str], int]:
        return dict(collections.Counter((row.kind, row.route) for row in self._all() if row.state is None))

    def prune(self, before: float) -> int:
        with self._lock:
            old = {key for key, row in self._rows.items() if row.state is not None and (row.decided or 0.0) < before}
            ended: dict[str, list[Row]] = collections.defaultdict(list)
            for key, row in self._rows.items():
                if row.state is not None and key not in old:
                    ended[row.identity_id].append(row)
            for rows in ended.values():  # past ENDED_KEPT of one identity's, its oldest (L3)
                rows.sort(key=lambda row: (row.decided or 0.0, row.id), reverse=True)
                old.update(row.id for row in rows[approvals.ENDED_KEPT :])  # read here: the tests set it
            for key in old:
                del self._rows[key]
        return len(old)

    def unapplied(self, identity_id: str, item_id: str) -> bool:
        with self._lock:
            row = self._rows.get(item_id)
            if row is None or row.identity_id != identity_id or row.state != "approved":
                return False
            self._rows[item_id] = replace(row, state="approved-unapplied")
            return True

    def withheld(self, identity_id: str, item_id: str, decided: float) -> bool:
        with self._lock:
            row = self._rows.get(item_id)
            if row is None or row.identity_id != identity_id or row.state not in (None, "approved"):
                return False
            self._rows[item_id] = replace(row, state=APPROVED_CHANGED, decided=row.decided or decided)
            return True


# A row of the queue in memory: (place, output, when, the event's JSON, its type, its entry's id in the log).
_Row = tuple[int, str, float, str, str, int | None]


class MemoryEvents:
    """The event log and the SIEM queue in this process's memory."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._counts: dict[tuple[Any, ...], list[int]] = {}
        self._projects: dict[Holder, set[str]] = {}  # the projects each holder's rows name (the bound's)
        self._batches: dict[str, float] = {}
        self._keys: dict[str, bytes] = {}
        self._jobs: dict[str, tuple[float | None, str | None]] = {}
        # (place, output, when, the event's JSON, its type, its entry's id in the administration log)
        self._queue: list[_Row] = []
        self._seq = 0
        self._state: dict[str, dict[str, Any]] = {}
        self._admin_dropped = 0

    def write(self, batch: str, events: Sequence[Mapping[str, Any]], outputs: Sequence[str] = (), *, at: float) -> bool:
        """Count ``events`` and queue them for each of ``outputs``, together, once a batch: False, and nothing written,
        for a batch written already. Each event is checked once, before anything is written (NotAnEvent refuses the
        batch whole), and the outputs get the events as checked, never as given."""
        events = [checked(e) for e in events]
        rows = rows_of(events)
        waiting = queued(outputs, events, at)  # made before anything is written: written with the counts, or neither
        with self._lock:
            if batch in self._batches:
                return False
            self._batches[batch] = at
            self._add(rows)
            self._append(waiting)
        return True

    def _add(self, rows: Mapping[tuple[Any, ...], Sequence[int]]) -> None:
        """Add ``rows`` to the counts, each project past its bound as ``OTHER``. The lock held."""
        known = {who: self._projects.get(who, set()) for who in holders(rows)}
        for key, (count, values) in bounded(rows, known).items():
            row = self._counts.setdefault(key, [0, 0])
            row[0] += count
            row[1] += values
            if key[_PROJECT]:
                self._projects.setdefault(holder(key), set()).add(key[_PROJECT])

    def query(
        self, since: float, until: float, by: Sequence[str] = (), where: Mapping[str, Collection[str]] | None = None
    ) -> list[dict[str, Any]]:
        """The counts of ``[since, until)`` (taken by the hour), summed over every dimension but those in ``by`` and
        the kind of value. ``events``: the events counted (in a kind's row, those that masked a value of it);
        ``masked``: values, in a kind's rows. ``where`` keeps the rows whose dimension is one of its values."""
        names = dimensions(by, where)
        index = {name: i for i, name in enumerate(DIMENSIONS)}
        chosen = {name: set(values) for name, values in (where or {}).items()}
        first, last = hours(since, until)
        with self._lock:
            items = [(key, list(row)) for key, row in self._counts.items()]
        out: dict[tuple[Any, ...], list[int]] = {}
        for key, (count, values) in items:
            if not first <= key[_HOUR] < last or any(key[index[name]] not in found for name, found in chosen.items()):
                continue
            row = out.setdefault((*(key[index[name]] for name in names), key[-1]), [0, 0])
            row[0] += count
            row[1] += values
        keys = [*names, "category"]
        return [dict(zip(keys, group, strict=True)) | {"events": n, "masked": v} for group, (n, v) in out.items()]

    def each(
        self, since: float, until: float, by: Sequence[str] = (), where: Mapping[str, Collection[str]] | None = None
    ) -> Iterator[dict[str, Any]]:
        yield from self.query(since, until, by, where)

    def sums(
        self,
        since: float,
        until: float,
        by: Sequence[str] = (),
        where: Mapping[str, Collection[str]] | None = None,
        *,
        category: str | None = None,
        limit: int | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """A report's arithmetic over ``[since, until)`` by ``by`` (the log's dimensions, and ``category``), within
        ``where``: ``exchanges`` the events (their own rows), ``stopped`` those of type `stopped`, ``masked`` the
        values (the kinds' rows); with a kind of value chosen (``category``), the events that masked one of it and its
        values alone. Ranked by requests, then values, then key, the first ``limit`` of them (all with None); and how
        many keys there were. PostgreSQL's does it in SQL: a report never reads every row."""
        names = counted(by, where, limit)
        index = {name: i for i, name in enumerate(COUNTED)}
        chosen = {name: set(values) for name, values in (where or {}).items()}
        first, last = hours(since, until)
        kind_of, type_of = index["category"], index["type"]
        with self._lock:
            items = [(key, list(row)) for key, row in self._counts.items()]
        added: dict[tuple[Any, ...], list[int]] = {}
        for key, (count, values) in items:
            if not first <= key[_HOUR] < last or any(key[index[name]] not in found for name, found in chosen.items()):
                continue
            kind = key[kind_of]
            if category is not None and kind != category:
                continue
            row = added.setdefault(tuple(key[index[name]] for name in names), [0, 0, 0])
            if category is not None or not kind:  # the events: their own rows, or the chosen kind's
                row[0] += count
                row[1] += count if key[type_of] == "stopped" else 0
            if category is not None or kind:  # the values: the kinds' rows
                row[2] += values
        return ranked(added, names, limit)

    def prune(self, days: int, *, now: float) -> int:
        """Forget the counts older than ``days`` days and the batches older than a day: the rows of counts removed.
        ValueError, and nothing forgotten, for ``days`` that are not a retention (``retention``)."""
        oldest = int((now - retention(days) * DAY) // 3600)
        with self._lock:
            old = [key for key in self._counts if key[_HOUR] < oldest]
            for key in old:
                del self._counts[key]
            for who in [who for who in self._projects if who[0] < oldest]:
                del self._projects[who]
            for batch in [b for b, at in self._batches.items() if at < now - BATCH_DAYS * DAY]:
                del self._batches[batch]
        return len(old)

    def kept(self, name: str, value: bytes) -> bytes:
        with self._lock:
            return self._keys.setdefault(name, value)

    def job(self, name: str) -> tuple[float | None, str | None]:
        with self._lock:
            return self._jobs.get(name, (None, None))

    def set_job(self, name: str, at: float, note: str | None = None) -> None:
        with self._lock:
            self._jobs[name] = (at, note)

    def swap_job(self, name: str, at: float, note: str, *, expected: str | None) -> bool:
        """The job's note written only while it is still ``expected``, the one read (None: no note yet): False, and
        nothing written, when another instance moved it meanwhile. A job whose lock may run out while it looks (the
        license's) records what it found only when its write won."""
        with self._lock:
            if self._jobs.get(name, (None, None))[1] != expected:
                return False
            self._jobs[name] = (at, note)
            return True

    # --- the SIEM queue -----------------------------------------------------------------------------------------------

    def _append(self, rows: Iterable[tuple[str, float, str, str, int | None]]) -> None:
        """``queued``'s rows at the end of the queue, each with its place. The lock held."""
        for output, when, kind, text, ref in rows:
            self._seq += 1
            self._queue.append((self._seq, output, when, text, kind, ref))

    def put(
        self,
        outputs: Sequence[str],
        events: Sequence[Mapping[str, Any]],
        *,
        at: float,
        refs: Sequence[int | None] | None = None,
    ) -> None:
        rows = queued(outputs, events, at, refs)
        with self._lock:
            self._append(rows)

    def put_audit(
        self,
        outputs: Sequence[str],
        events: Sequence[Mapping[str, Any]],
        *,
        refs: Sequence[int | None],
        job: str,
        note: str,
        expected: str | None,
        at: float,
        noted: Callable[[Any], None] | None = None,
    ) -> bool:
        """Queue the `admin` events of a page of the administration log, and note the last entry read, at once; only
        while the note is still ``expected``, the one the round read (R2-10): False, and nothing written, otherwise.
        Each event is checked, and names its entry (``audit_rows``). ``noted`` writes the entry of the log naming a gap
        whose marker the page begins with, first: when it raises, nothing is written (R3-1)."""
        with self._lock:
            if self._jobs.get(job, (None, None))[1] != expected:
                return False
            rows = audit_rows(outputs, events, refs, at)
            if noted is not None:
                noted(None)
            self._append(rows)
            self._jobs[job] = (at, note)
            return True

    def collapse(
        self,
        output: str,
        most: int,
        *,
        origin: str,
        at: float,
        keep: int | None = None,
        noted: Noting | None = None,
    ) -> tuple[int, int, int] | None:
        """Past ``most`` events of the administration log waiting for ``output``, the oldest collapse in place into one
        gap marker, which keeps the place of the oldest, until ``keep`` wait (``most`` when not given: see ``SLACK``);
        a marker there already is extended, never a second made: (first id, last id, the entries it stands for); None
        within the bound. A marker is itself one of the log's rows: a bound below one keeps it alone. The marker is
        made, then ``noted`` writes the log's entry naming the range: when either raises, nothing is collapsed and no
        entry written (R3-1)."""
        with self._lock:
            admin = [row for row in self._queue if row[1] == output and row[4] == NEVER_DROPPED]
            many = to_collapse(len(admin), most, keep)
            if not many:
                return None
            chosen = admin[:many]
            spans = [span_of(json.loads(row[3]), row[5]) for row in chosen]
            total = sum(span[2] for span in spans)
            marker = _marker(spans, origin=origin, at=at)
            if noted is not None:
                noted(None, GAP, {"output": output, "from": spans[0][0], "to": spans[-1][1], "count": total})
            head, gone = chosen[0], {row[0] for row in chosen[1:]}
            self._queue = [
                (row[0], row[1], row[2], marker, row[4], spans[0][0]) if row[0] == head[0] else row
                for row in self._queue
                if row[0] not in gone
            ]
            self._row(output)["collapsed"] = total  # FAIL in the status until the output delivers again
            return spans[0][0], spans[-1][1], total

    def skip(self, output: str, *, origin: str, at: float, conn: Any = None, held_only: bool = False) -> Skipped | None:
        """What holds the queue's head, passed (R2-12; Task 7's fix round 2: ``skipped_head``): the events other than
        the log's that the receiver refused, each alone, dropped and counted; and the entry of the administration log
        the queue waits at, sent no more: it stands behind a gap marker of its own, and a marker refused in its turn is
        taken off. The queue is no longer held. What it passed, which the caller records as `siem.skipped` (R3-1: in
        ``conn``'s transaction, on a server); None when nothing holds the head. ``held_only`` (the route's, Task 10):
        None, and nothing passed, unless the receiver refused the head (``blocked``, or a run refused: ``held_to``), so
        that an entry merely waiting its turn is never put behind a marker."""
        with self._lock:
            mine = [row for row in self._queue if row[1] == output]
            state = self._state.get(output) or {}
            held_to = state.get("held_to")
            if held_only and not state.get("blocked") and held_to is None:
                return None
            run, entry = skipped_head(((row[0], row[4]) for row in mine), held_to)
            if not run and entry is None:
                return None
            dropped = self._take(output, run)
            first: int | None = None
            last: int | None = None
            count = 0
            if entry is not None:
                head = next(row for row in mine if row[0] == entry)
                event = json.loads(head[3])
                span = span_of(event, head[5])
                first, last, count = span[0], span[1], span[2]
                if is_gap(event):
                    self._take(output, [entry])
                else:
                    marker = _marker([span], origin=origin, at=at)
                    self._queue = [(*row[:3], marker, *row[4:]) if row[0] == entry else row for row in self._queue]
            row = self._row(output)
            row.update(retry_at=None, tries=0, blocked=False, held_to=None)
            row["dropped"] += dropped
            return Skipped(first, last, count, dropped)

    def markers(self) -> list[tuple[str, dict[str, Any]]]:
        """Every event waiting in every queue whose `outcome` is `siem.gap`, by output, oldest first, whatever its
        `type` or form: what `latet server log verify` accounts for (R3-1, R4-1). ``UnreadableQueue`` for a row that
        is not JSON."""
        with self._lock:
            rows = [(row[1], row[3]) for row in self._queue]
        found: list[tuple[str, dict[str, Any]]] = []
        for output, text in rows:
            try:
                event = json.loads(text)
            except ValueError as exc:
                raise UnreadableQueue("a row of a SIEM queue is not JSON") from exc
            if isinstance(event, dict) and event.get("outcome") == GAP:
                found.append((output, event))
        return found

    def peek(self, output: str, n: int) -> list[tuple[int, dict[str, Any]]]:
        return [(seq, event) for seq, event, _ in self.peek_rows(output, n)]

    def peek_rows(self, output: str, n: int) -> list[tuple[int, dict[str, Any], str]]:
        """``peek``'s rows, each with its text as the queue keeps it: what ``done`` takes back to know them."""
        with self._lock:
            mine = [(row[0], row[3]) for row in self._queue if row[1] == output][:n]
        return [(seq, json.loads(text), text) for seq, text in mine]

    def _take(self, output: str, seqs: Collection[int]) -> int:
        wanted = set(seqs)
        before = len(self._queue)
        self._queue = [row for row in self._queue if not (row[1] == output and row[0] in wanted)]
        return before - len(self._queue)

    def _row(self, output: str) -> dict[str, Any]:
        empty = {"dropped": 0, "last_ok": None, "last_error": None, "failing_since": None, "retry_at": None, "tries": 0,
                 "blocked": False, "collapsed": 0, "held_to": None}  # fmt: skip
        return self._state.setdefault(output, empty)

    def done(self, output: str, seqs: Sequence[int], *, at: float, texts: Sequence[str] | None = None) -> None:
        """Delivered: these rows leave the queue, and the failure, if any, is over. With ``texts`` (each row's text as
        ``peek_rows`` read it, in the same order) a row leaves only while it holds that text still: one a collapse or a
        skip made a gap marker of meanwhile stays, and goes out in its turn (Task 7's fix rounds 1 and 2), whatever its
        event holds (an id of any kind, a number PostgreSQL's JSON cannot hold)."""
        with self._lock:
            if texts is None:
                self._take(output, seqs)
            else:
                sent = dict(zip(seqs, texts, strict=True))
                self._queue = [
                    row for row in self._queue if not (row[1] == output and row[0] in sent and row[3] == sent[row[0]])
                ]
            self._row(output).update(
                last_ok=at, last_error=None, failing_since=None, retry_at=None, tries=0, blocked=False, collapsed=0,
                held_to=None,
            )  # fmt: skip

    def drop(self, output: str, seqs: Sequence[int], why: str) -> int:
        """A batch the receiver refused for good taken off and counted as dropped, but never an event of the
        administration log in it: one refused holds the queue until the administrator skips it (I5)."""
        with self._lock:
            admin = {row[0] for row in self._queue if row[1] == output and row[4] == NEVER_DROPPED}
            gone = self._take(output, [seq for seq in seqs if seq not in admin])
            row = self._row(output)
            row["dropped"] += gone
            row["last_error"] = why
        return gone

    def failed(
        self, output: str, why: str, *, at: float, retry_at: float, blocked: bool = False, held_to: int | None = None
    ) -> None:
        """A try that failed: tried again at ``retry_at``. ``blocked``: an entry of the log the receiver refuses holds
        the queue (I5); ``held_to``: the place of the last of the events at the head it refused, each alone, taking
        none. Each failure says both anew: the last try's is what holds."""
        with self._lock:
            row = self._row(output)
            row.update(last_error=why, retry_at=retry_at, tries=row["tries"] + 1, blocked=blocked, held_to=held_to)
            if row["failing_since"] is None:
                row["failing_since"] = at

    def schedule(self, output: str) -> tuple[float | None, int]:
        with self._lock:
            row = self._state.get(output)
            return (row["retry_at"], row["tries"]) if row is not None else (None, 0)

    def trim(self, output: str, limit: int) -> int:
        """The queue kept to ``limit`` events: the oldest of the applications API's go first, then the oldest of the
        others but the administration log's, which are never trimmed (I5, I13); how many went, counted as dropped."""
        with self._lock:
            mine = [row for row in self._queue if row[1] == output]
            order = [r for r in mine if r[4] == FIRST_DROPPED] + [
                r for r in mine if r[4] not in (FIRST_DROPPED, NEVER_DROPPED)
            ]
            taken = self._take(output, [row[0] for row in order[: max(len(mine) - limit, 0)]])
            if taken:
                self._row(output)["dropped"] += taken
        return taken

    def state(self, output: str) -> QueueState:
        with self._lock:
            mine = [row for row in self._queue if row[1] == output]
            admin = [row for row in mine if row[4] == NEVER_DROPPED]
            row = dict(self._state.get(output) or {})
        return QueueState(len(mine), **row, admin=len(admin))

    def _gone(self, keep: Callable[[_Row], bool]) -> int:
        """Under the lock: the rows ``keep`` refuses taken off, the administration log's among them counted apart."""
        old = len(self._queue)
        self._admin_dropped += sum(1 for row in self._queue if not keep(row) and row[4] == NEVER_DROPPED)
        self._queue = [row for row in self._queue if keep(row)]
        return old - len(self._queue)

    def forget(self, outputs: Collection[str]) -> int:
        gone = set(outputs)
        with self._lock:
            taken = self._gone(lambda row: row[1] not in gone)
            for name in gone:
                self._state.pop(name, None)
            return taken

    def forget_unknown(self, keep: Collection[str], *, before: float) -> int:
        kept = set(keep)
        with self._lock:
            taken = self._gone(lambda row: row[1] in kept or row[2] >= before)
            waiting = {row[1] for row in self._queue}
            for name in [n for n in self._state if n not in kept and n not in waiting]:
                del self._state[name]
            return taken

    def admin_waiting(self, output: str) -> int:
        with self._lock:
            return sum(1 for row in self._queue if row[1] == output and row[4] == NEVER_DROPPED)

    def admin_dropped(self) -> int:
        with self._lock:
            return self._admin_dropped

    def counts(self) -> dict[str, int]:
        with self._lock:
            return dict(Counter(row[1] for row in self._queue))


class MemoryTermStore:
    """The store in memory, for the tests: what PgTermStore keeps, with the same meaning. It has no transaction, so a
    change given ``conn`` ignores it, and it seals nothing, so no term is ever unreadable."""

    def __init__(self, ids_key: bytes | None = None) -> None:
        self._key = ids_key if ids_key is not None else os.urandom(32)
        self._lock = threading.RLock()
        self._terms: dict[str, StoredTerm] = {}
        self._runs: dict[str, Run] = {}
        self._asks: dict[str, Asked] = {}
        self._version = 0
        self.unreadable = 0

    def term_id(self, source: str, etype: str, value: str) -> str:
        return term_id(self._key, source, etype, value)

    def version(self) -> int:
        with self._lock:
            return self._version

    def apply(
        self, source: str, terms: Sequence[tuple[str, str]], now: float, *, most: int | None = None, conn: Any = None
    ) -> tuple[int, int]:
        """A successful run of ``source``, which gave ``terms`` (value, type): new ones are added, those back in it
        are no longer gone, those it no longer gives are marked gone. A term already kept keeps its first spelling,
        whatever its case now. With ``most``, `TooMany` and nothing changed when the rows kept after it (every
        source's, gone ones included, and its new ones) would be more. How many were added, and newly gone."""
        given: dict[str, tuple[str, str]] = {}
        for value, etype in terms:
            given.setdefault(self.term_id(source, etype, value), (value, etype))  # the first spelling a run gives
        with self._lock:
            known = {i: t for i, t in self._terms.items() if t.source == source}
            new = [i for i in given if i not in known]
            if most is not None and len(self._terms) + len(new) > most:
                raise TooMany(len(self._terms) + len(new))
            back = [i for i, t in known.items() if i in given and t.gone is not None]
            left = [i for i, t in known.items() if i not in given and t.gone is None]
            for i in new:
                value, etype = given[i]
                self._terms[i] = StoredTerm(i, source, etype, value, now, None)
            for i in back:
                self._terms[i] = replace(self._terms[i], gone=None)
            for i in left:
                self._terms[i] = replace(self._terms[i], gone=now)
            if new or back or left:
                self._version += 1
        return len(new), len(left)

    def retire(self, configured: Iterable[str], now: float, *, conn: Any = None) -> int:
        """The terms of the sources no longer set up become gone. How many did."""
        keep = set(configured)
        with self._lock:
            ids = [i for i, t in self._terms.items() if t.gone is None and t.source not in keep]
            for i in ids:
                self._terms[i] = replace(self._terms[i], gone=now)
            if ids:
                self._version += 1
        return len(ids)

    def terms(self) -> list[StoredTerm]:
        with self._lock:
            return list(self._terms.values())

    def kept(self) -> int:
        """Every row kept, gone ones included: what `most` counts."""
        with self._lock:
            return len(self._terms)

    def gone(self, limit: int = 1000, source: str | None = None) -> tuple[list[StoredTerm], int]:
        """The terms no longer in their source (``source``'s, or every one's), the latest gone first: at most
        ``limit`` of them, and how many there are."""
        with self._lock:
            found = [t for t in self._terms.values() if t.gone is not None and (source is None or t.source == source)]
        found.sort(key=lambda t: (-(t.gone or 0.0), t.id))
        return found[:limit], len(found)

    def remove(
        self, ids: Iterable[str] | None = None, *, source: str | None = None, conn: Any = None
    ) -> dict[str, int]:
        """Forget terms no longer in their source: these, or every one of ``source``, or every one. A term still in
        its source is left alone. How many of each type went."""
        wanted = set(ids) if ids is not None else None
        removed: Counter[str] = Counter()
        with self._lock:
            for i, t in list(self._terms.items()):
                if t.gone is None or (wanted is not None and i not in wanted):
                    continue
                if wanted is None and source is not None and t.source != source:
                    continue
                del self._terms[i]
                removed[t.type] += 1
            if removed:
                self._version += 1
        return dict(removed)

    def remove_unreadable(self, *, conn: Any = None) -> dict[str, int]:
        """Forget the gone terms no key of this server opens (B-R5): memory seals nothing, so there are none."""
        return {}

    def record_run(self, run: Run) -> None:
        """``run`` is its source's last; a sync asked for before it began is done (one asked while it ran stays for
        the next run)."""
        with self._lock:
            self._runs[run.source] = run
            asked = self._asks.get(run.source)
            if asked is not None and asked.at <= run.started:
                del self._asks[run.source]

    def forget_runs(self, names: Iterable[str], *, conn: Any = None) -> None:
        """The last runs of ``names``, and a sync asked for of them, forgotten: each runs at the next look (a source
        taken out, changed or set up again under its name: the final review's M4)."""
        with self._lock:
            for name in names:
                self._runs.pop(name, None)
                self._asks.pop(name, None)

    def runs(self) -> dict[str, Run]:
        with self._lock:
            return dict(self._runs)

    def ask(self, names: Iterable[str], by: str | None, now: float, *, conn: Any = None) -> None:
        """A sync of each of ``names`` asked for at ``now`` by ``by``: the next run of each takes it. A source whose
        last run began at ``now`` or after has it already, as `record_run` would have it: that run, kept before the
        ask, is the one a save woke as the sync was asked for, and no run is due after it."""
        with self._lock:
            for name in names:
                run = self._runs.get(name)
                if run is None or run.started < now:
                    self._asks[name] = Asked(name, now, by)

    def asks(self) -> dict[str, Asked]:
        with self._lock:
            return dict(self._asks)

    def counts(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            found = Counter((t.source, t.type, t.gone is not None) for t in self._terms.values())
        return tally((source, etype, gone, n) for (source, etype, gone), n in found.items())

    def close(self) -> None:
        return None


class Held:
    """``MemoryLocks``' lease."""

    def __init__(
        self, mine: bool, left: Callable[[], float | None], give_back: Callable[[], None] = lambda: None
    ) -> None:
        self._mine, self._left, self._give_back = mine, left, give_back

    def __bool__(self) -> bool:
        return self._mine

    def held(self, margin: float = 0.0) -> bool:
        if not self._mine:
            return False
        left = self._left()  # seconds; None when the lock is no longer this holder's
        return left is not None and left > 0 and left >= margin

    def release(self) -> None:
        if self._mine:
            self._give_back()


class MemoryLocks:
    """Locks in this process's memory, each running out ``seconds`` after it was taken, by ``clock``."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._held: dict[str, tuple[str, float]] = {}
        self._mutex = threading.Lock()

    @contextmanager
    def lease(self, name: str, seconds: float) -> Iterator[Held]:
        """True: this holder runs the job now, until it leaves the block or ``seconds`` pass; ``held(margin)`` says
        whether it still does, with ``margin`` seconds left."""
        token = uuid.uuid4().hex
        with self._mutex:
            found = self._held.get(name)
            mine = found is None or found[1] <= self.clock()
            if mine:
                self._held[name] = (token, self.clock() + seconds)

        def left() -> float | None:
            with self._mutex:
                now = self._held.get(name)
                return now[1] - self.clock() if now is not None and now[0] == token else None

        def give_back() -> None:
            with self._mutex:
                if self._held.get(name, ("", 0.0))[0] == token:  # still its own: not one that ran out and was taken
                    del self._held[name]

        try:
            yield Held(mine, left, give_back)
        finally:
            if mine:
                give_back()

    @contextmanager
    def lock(self, name: str, seconds: float) -> Iterator[bool]:
        with self.lease(name, seconds) as taken:
            yield bool(taken)
