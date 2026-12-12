"""Who met each company field, kept 30 days (``notes/company-met-record-design.md`` §5): a row per requester and new
part, its who, value and field keyed hashes, its data sealed where it is, found again by the part's value or by its
field, with every version of the master key, for 31 days after its last meeting; a key's row keeps who controlled the
key at any of its meetings. At most ``BOUND`` live rows per requester: past it, a new part writes the requester's row of
its field instead, at most ``BOUND`` of those too, and past that bound the requester's record closes (for parts met by
value, only past the value bound too), said once in the administration log. A pair an instance wrote is written again
after a day, or when ``behind`` grows; what lapsed is swept once an hour. Nothing of the meeting is in clear, and a
write that fails is logged by its type alone. A request let through by an approval of the requester's own is written
the same way, off the hot path (the addendum's A.3): a person's meeting remembered asks no thread, a key's controllers
are read once every few seconds and joined in each write with those its transaction finds, and one requester's
meetings, blocked or passing, take their turn. The record's writes and its sweep hold their bound of connections."""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from datetime import timedelta
from typing import Any, Literal

import pytest

from latet.ee import new_part_met
from latet.ee.new_part_met import (
    BOUND,
    CONTROLLERS_SECONDS,
    MET_FULL,
    PURPOSE,
    REWRITE_SECONDS,
    SWEEP_SECONDS,
    WINDOW,
    Met,
    MetPlace,
    NewPartMet,
)
from latet.gateway.approved_parts import Destination, PartsScope
from latet.gateway.new_parts import NewPart
from latet.server.sealing import Sealer

from ...server.support import Forward, in_zone, zone_changed_lately
from ..people.server_support import BY_HAND, SERVER_TESTS
from .test_new_parts_company import CHATGPT, EFFORT, PROFILE

pytestmark = SERVER_TESTS
COMPANY = PartsScope("company", "")
XHIGH = dataclasses.replace(EFFORT, shown="xhigh")  # the same field as EFFORT, another value
# Another field: the reasoning summary.
SUMMARY = NewPart("value", "/reasoning/summary", "", "string", "auto", 4, "responses.reasoning.summary")


def met_of(server, sealer: Sealer | None = None, *, db: Any = None, **options: Any) -> NewPartMet:
    """The record over ``server``'s database (or ``db``): who controls a key read by the edition's People in the
    write's transaction, a closed record's entry written in the server's administration log."""
    people = server.edition.people
    return NewPartMet(
        server.db if db is None else db,
        sealer or server.master.sealer(PURPOSE),
        controlling=lambda key_id, conn: people.controlling(key_id, conn=conn),
        audit=lambda conn, requester: server.audit.record("server", MET_FULL, requester, {}, conn=conn),
        **options,
    )


class Counted:
    """``db``, counting the transactions asked of it."""

    def __init__(self, db: Any) -> None:
        self.db, self.transactions = db, 0

    def transaction(self) -> Any:
        self.transactions += 1
        return self.db.transaction()


class Ticks:
    """A monotonic clock the test moves."""

    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


def meet(
    met: NewPartMet,
    requester: str,
    parts: Iterable[NewPart],
    *,
    kind: Literal["identity", "key"] = "identity",
    scope: PartsScope = COMPANY,
    destination: Destination = CHATGPT,
    profile: str = PROFILE,
    swept: bool = True,
    fields: Iterable[NewPart] = (),
) -> None:
    """``requester``'s meeting of ``parts`` (and of ``fields``, by their field alone), written by ``met``
    (``meet_now``); then, ``swept``, every sweep asked for so far ended (``sweeps_done``), so that the test reads the
    record as the meeting and its sweep left it, and a row it ages afterwards is never deleted behind its back by a
    sweep that started late. A meeting made while a sweep is held is not ``swept``: it would wait for that sweep."""
    met.meet_now(
        list(parts),
        requester=requester,
        kind=kind,
        scope=scope,
        destination=destination,
        profile=profile,
        fields=list(fields),
    )
    if swept:
        sweeps_done()


def place(part: NewPart, *, wide: bool = False, scope: PartsScope = COMPANY) -> MetPlace:
    return MetPlace(scope, CHATGPT, PROFILE, part, wide)


def whom(met: NewPartMet, at: MetPlace) -> Mapping[str, frozenset[str]]:
    """Who met ``at``, as one read of the record finds them."""
    return asyncio.run(met.found([at])).met(at).requesters


def fields_of(met: NewPartMet, at: MetPlace) -> Mapping[str, frozenset[str]]:
    """Who the record keeps by the field of ``at`` alone, as one read of the record finds them."""
    return asyncio.run(met.found([at])).met(at).fields


def execute(server, statement: str, params: Any = ()) -> list[Any]:
    with server.db.connection() as conn:
        cursor = conn.execute(statement, params)
        return cursor.fetchall() if cursor.description else []


def met_rows(server) -> list[tuple[bytes, bytes, bytes, int, bytes]]:
    """Each row of the record: its who, value, field, version and data."""
    rows = execute(server, "SELECT who, value, field, version, data FROM ee_new_part_met")
    return [(bytes(who), bytes(value), bytes(field), version, bytes(data)) for who, value, field, version, data in rows]


def new_row(server, met: NewPartMet, requester: str, part: NewPart) -> tuple[bytes, bytes, bytes, int, bytes]:
    """The row that ``requester`` meeting ``part`` makes."""
    before = {row[:2] for row in met_rows(server)}
    meet(met, requester, [part])
    [row] = [row for row in met_rows(server) if row[:2] not in before]
    return row


def version_of_new_parts_state(server) -> int:
    [(version,)] = execute(server, "SELECT version FROM ee_new_parts_state")
    return version


def rows_of(server) -> int:
    """How many rows the record holds."""
    [(count,)] = execute(server, "SELECT count(*) FROM ee_new_part_met")
    return count


def field_rows(server) -> list[tuple[bytes, bytes, int, bytes]]:
    """Each field row of the record: its who, field, version and data."""
    rows = execute(server, "SELECT who, field, version, data FROM ee_new_part_met_field")
    return [(bytes(who), bytes(field), version, bytes(data)) for who, field, version, data in rows]


def field_rows_of(server) -> int:
    """How many field rows the record holds."""
    [(count,)] = execute(server, "SELECT count(*) FROM ee_new_part_met_field")
    return count


def field_age_of(server) -> timedelta:
    """How long ago the one field row of the record was last met, by the database's time."""
    [(age,)] = execute(server, "SELECT clock_timestamp() - last FROM ee_new_part_met_field")
    return age


def closed_of(server) -> int:
    """How many closed records the record holds, whether they last or not."""
    [(count,)] = execute(server, "SELECT count(*) FROM ee_new_part_met_full")
    return count


def age_of(server) -> timedelta:
    """How long ago the one row of the record was last met, by the database's time."""
    [(age,)] = execute(server, "SELECT clock_timestamp() - last FROM ee_new_part_met")
    return age


def ages(server) -> tuple[timedelta, timedelta]:
    """How long ago the youngest and the oldest rows of the record were last met, by the database's time."""
    [(youngest, oldest)] = execute(
        server, "SELECT min(clock_timestamp() - last), max(clock_timestamp() - last) FROM ee_new_part_met"
    )
    return youngest, oldest


def part_no(n: int, *, field: int | None = None) -> NewPart:
    """The ``n``-th of distinct parts: each a value of its own of the reasoning effort; with ``field``, the same value
    at the ``field``-th of distinct fields (its leaf) instead."""
    part = dataclasses.replace(EFFORT, shown=f"effort-{n}")
    return part if field is None else dataclasses.replace(part, leaf=f"leaf-{field}")


def parts(count: int, *, field: int | None = None) -> list[NewPart]:
    return [part_no(n, field=field) for n in range(count)]


def apart(count: int, start: int = 0) -> list[NewPart]:
    """``count`` distinct parts, each at a field of its own (the ``start``-th first)."""
    return [part_no(n, field=n) for n in range(start, start + count)]


def closed(met: NewPartMet) -> Mapping[str, frozenset[str]]:
    """Every closed record that lasts, as one read of the record finds them, with what they stand behind."""
    return asyncio.run(met.found([])).closed


def sweeps_done() -> None:
    """Every sweep asked for so far has ended: they run one at a time, in a thread of their own, which no meeting
    waits for."""
    new_part_met._SWEEPS.submit(lambda: None).result(timeout=30)


@contextmanager
def meetings_held() -> Iterator[None]:
    """While it lasts, both of the meetings' threads are busy: a meeting given to them waits."""
    held, release = threading.Semaphore(0), threading.Event()

    def hold() -> None:
        held.release()
        assert release.wait(30)

    busy = [new_part_met._WRITES.submit(hold) for _ in range(2)]
    try:
        assert held.acquire(timeout=30) and held.acquire(timeout=30)
        yield
    finally:
        release.set()
        for done in busy:
            done.result(timeout=30)


def test_a_meeting_is_found_by_its_value_and_by_its_field(server):
    met, version_before = met_of(server), version_of_new_parts_state(server)
    meet(met, "u_ann", [EFFORT])
    places = [place(EFFORT), place(XHIGH), place(XHIGH, wide=True)]
    found = asyncio.run(met.found(places))
    assert found.met(places[0]).requesters == {"u_ann": frozenset()}
    assert found.met(places[1]).requesters == {}
    assert found.met(places[2]).requesters == {"u_ann": frozenset()}
    elsewhere = MetPlace(PartsScope("identity", "u_ann"), CHATGPT, PROFILE, EFFORT)
    assert asyncio.run(met.found([elsewhere])).met(elsewhere).requesters == {}
    another = Destination("chatgpt", "https://chatgpt.example:443")  # the same name at another address
    assert whom(met, MetPlace(COMPANY, another, PROFILE, EFFORT)) == {}
    assert whom(met, MetPlace(COMPANY, CHATGPT, "chatgpt.codex.responses.2", EFFORT)) == {}
    assert whom(met, place(SUMMARY, wide=True)) == {}
    # spec §5.2: its own transaction, which moves no version (no instance reads anything again for it)
    assert version_of_new_parts_state(server) == version_before


def test_a_request_s_parts_are_met_once_each(server):
    met = met_of(server)
    meet(met, "u_ann", [EFFORT, dataclasses.replace(EFFORT, length=9), XHIGH, EFFORT])  # a part is its key
    meet(met, "u_bob", [EFFORT])
    assert len(met_rows(server)) == 3
    assert whom(met, place(EFFORT)) == {"u_ann": frozenset(), "u_bob": frozenset()}
    assert whom(met, place(EFFORT, wide=True)) == {"u_ann": frozenset(), "u_bob": frozenset()}
    meet(met, "u_ann", [])  # nothing met: nothing written
    assert len(met_rows(server)) == 3


def test_nothing_of_the_meeting_is_in_clear(server):
    """Spec test 13: after meetings with a known value, field name, place, profile and requester id, no table's rows
    (every column, as bytes and as text) hold any of them."""
    dan, _code = server.identities.add_person("Dan Okafor", "dan@example.com")
    key, _token = server.identities.add_key("Billing CI")
    server.edition.people.add_controller(key.id, dan.id, actor=BY_HAND)
    known = NewPart("value", "/reasoning/qz_field", "message:qz_holder", "string", "qz-value-71", 11, "member")
    other = dataclasses.replace(known, place="/metadata/qz_other", shown="qz-other-value")
    third = dataclasses.replace(known, place="/metadata/qz_third", shown="qz-third-value")
    own = Destination("qz-own-llm", "https://qz-llm.example:8443")
    profile = "qz.profile.responses.1"
    # A bound of 1: each requester's three parts of three fields make a value row, a field row, and close their record,
    # so every table holds their rows.
    met = met_of(server, bound=1)
    meet(met, dan.id, [known, other, third], destination=own, profile=profile)
    meet(
        met, key.id, [known, other, third], kind="key", scope=PartsScope("identity", dan.id), destination=own,
        profile=profile,
    )  # fmt: skip
    assert rows_of(server) == 2 and field_rows_of(server) == 2 and closed_of(server) == 2
    words = [
        "qz-value-71", "qz-other-value", "qz-third-value", "qz_field", "/reasoning/qz_field", "qz_other", "qz_third",
        "qz_holder", "message:qz_holder", "qz-own-llm", "qz-llm.example", profile, "company", dan.id, key.id,
    ]  # fmt: skip
    needles = [word.encode() for word in words]
    for table in ("ee_new_part_met", "ee_new_part_met_field", "ee_new_part_met_full"):
        for row in execute(server, f"SELECT * FROM {table}"):
            for column in row:
                kept = bytes(column) if isinstance(column, bytes | memoryview) else str(column).encode()
                assert not any(needle in kept for needle in needles), table
        for (text,) in execute(server, f"SELECT t::text FROM {table} t"):
            assert not any(word in text or word.encode().hex() in text for word in words), table


def test_a_row_counts_for_31_days_after_its_last_meeting(server):
    """Spec test 5: a row whose last meeting is 32 days old does not count, one 29 days old does, and a meeting moves
    its last meeting to the database's time."""
    assert timedelta(days=31) == WINDOW
    ticks = Ticks()
    met = met_of(server, monotonic=ticks)
    meet(met, "u_ann", [EFFORT])
    execute(server, "UPDATE ee_new_part_met SET last = last - interval '32 days'")
    assert whom(met, place(EFFORT)) == {} and whom(met, place(EFFORT, wide=True)) == {}
    execute(server, "UPDATE ee_new_part_met SET last = clock_timestamp() - interval '29 days'")
    assert whom(met, place(EFFORT)) == {"u_ann": frozenset()}
    ticks.now += REWRITE_SECONDS  # a day after the instance wrote it
    meet(met, "u_ann", [EFFORT])  # a meeting on its 29th day
    assert age_of(server) < timedelta(minutes=1)
    execute(server, "UPDATE ee_new_part_met SET last = last - interval '29 days'")
    assert whom(met, place(EFFORT)) == {"u_ann": frozenset()} == whom(met, place(EFFORT, wide=True))


def aged(server, seconds: float, *, fresh: bool = False) -> None:
    """Every value row and field row of the record last met ``seconds`` ago by the database's time (``fresh``: those met
    within the last hour alone)."""
    for table in ("ee_new_part_met", "ee_new_part_met_field"):
        which = " WHERE last > clock_timestamp() - interval '1 hour'" if fresh else ""
        execute(server, f"UPDATE {table} SET last = clock_timestamp() - make_interval(secs => %s){which}", (seconds,))


def test_the_window_is_counted_in_seconds_whatever_the_session_s_zone(server):
    """The 31 days a row counts are 31 times 86,400 seconds after its last meeting, whatever zone the database's
    sessions read (the server pins none): in one whose clocks went forward an hour within them, Ann's rows 10 seconds
    short of them count and Bob's 10 seconds past them do not, a value row by its value and by its field, and a field
    row. Counted in the zone's days, Ann's did not."""
    met = met_of(server)
    meet(met, "u_ann", [EFFORT], fields=[SUMMARY])
    aged(server, WINDOW.total_seconds() - 10)
    meet(met, "u_bob", [EFFORT], fields=[SUMMARY])
    aged(server, WINDOW.total_seconds() + 10, fresh=True)
    places = [place(EFFORT), place(XHIGH, wide=True), place(SUMMARY)]
    with server.db.transaction() as conn:
        in_zone(conn, zone_changed_lately(conn))
        found = met.found_in(conn, places)
    assert found.met(places[0]).requesters == {"u_ann": frozenset()} == found.met(places[1]).requesters
    assert found.met(places[2]).fields == {"u_ann": frozenset()}


def test_the_sweep_counts_the_window_in_seconds_whatever_zone_the_time_comes_in(server, monkeypatch):
    """The hourly sweep deletes a row 31 times 86,400 seconds after its last meeting, whatever zone the database's time
    comes to it in (psycopg gives it in the session's): in one whose clocks went forward an hour within the window, Ann's
    row 10 seconds short of it is kept and Bob's 10 seconds past it is deleted. With the window taken from the time as
    given, in that zone's days, Ann's went too."""
    met = met_of(server)
    meet(met, "u_ann", [EFFORT])
    aged(server, WINDOW.total_seconds() - 10)
    meet(met, "u_bob", [EFFORT])
    aged(server, WINDOW.total_seconds() + 10, fresh=True)
    [(now,)] = execute(server, "SELECT clock_timestamp()")
    zone, read = Forward(now - timedelta(days=15)), new_part_met.one_row

    def in_the_zone(conn: Any, statement: str, params: Any) -> tuple[Any, ...]:
        row = read(conn, statement, params)
        return (row[0].astimezone(zone),) if statement == new_part_met._NOW else row

    with monkeypatch.context() as patch:  # never ``undo``: it would take the fixtures' own patches away too
        patch.setattr(new_part_met, "one_row", in_the_zone)
        met._swept_now()
    assert rows_of(server) == 1 and whom(met, place(EFFORT)) == {"u_ann": frozenset()}


def test_a_key_s_row_keeps_who_controlled_it(server):
    """Spec §5.5: who controlled a key at any of its meetings stays behind it, the union of each meeting's."""
    people = server.edition.people
    dan, _code = server.identities.add_person("Dan", "dan@example.com")
    eve, _code = server.identities.add_person("Eve", "eve@example.com")
    key, _token = server.identities.add_key("Billing CI")
    people.add_controller(key.id, dan.id, actor=BY_HAND)
    met = met_of(server)
    meet(met, key.id, [EFFORT], kind="key")
    assert whom(met, place(EFFORT)) == {key.id: frozenset({dan.id})}
    people.remove_controller(key.id, dan.id, actor=BY_HAND)
    people.add_controller(key.id, eve.id, actor=BY_HAND)
    meet(met, key.id, [EFFORT], kind="key")
    assert whom(met, place(EFFORT)) == {key.id: frozenset({dan.id, eve.id})}
    assert whom(met, place(XHIGH, wide=True)) == {key.id: frozenset({dan.id, eve.id})}
    assert len(met_rows(server)) == 1
    people.remove_controller(key.id, eve.id, actor=BY_HAND)  # nobody controls it now: behind stays
    meet(met, key.id, [EFFORT], kind="key")
    assert whom(met, place(EFFORT)) == {key.id: frozenset({dan.id, eve.id})}


def test_rows_of_an_older_key_version_still_count(server):
    """Spec test 11: a version of the master key added, the rows of the older one still count; a meeting under the
    newer one writes a row of its own, and both are read."""
    one, two = bytes(range(32)), bytes(range(1, 33))
    before, after = met_of(server, Sealer([one], PURPOSE)), met_of(server, Sealer([one, two], PURPOSE))
    meet(before, "u_ann", [EFFORT])
    assert whom(after, place(EFFORT)) == {"u_ann": frozenset()} == whom(after, place(XHIGH, wide=True))
    meet(after, "u_ann", [EFFORT])
    assert sorted(row[3] for row in met_rows(server)) == [1, 2]
    assert whom(after, place(EFFORT)) == {"u_ann": frozenset()}
    execute(server, "DELETE FROM ee_new_part_met WHERE version = 1")
    assert whom(after, place(EFFORT)) == {"u_ann": frozenset()} == whom(after, place(XHIGH, wide=True))
    assert whom(before, place(EFFORT)) == {}  # a version it does not hold


def test_a_row_moved_to_another_place_opens_nowhere(server, caplog):
    """A row's data copied onto another row (another who, value or field) is not found there: what it is sealed with
    binds who, value, field and version. Reading it raises nothing, and is said in the log once a minute at most, by
    count alone."""
    caplog.set_level(logging.WARNING)
    met = met_of(server)
    ann = new_row(server, met, "u_ann", EFFORT)
    bob = new_row(server, met, "u_bob", EFFORT)  # another who
    ann_xhigh = new_row(server, met, "u_ann", XHIGH)  # another value, the same field
    ann_summary = new_row(server, met, "u_ann", SUMMARY)  # another field
    places = [place(EFFORT), place(XHIGH), place(SUMMARY), place(SUMMARY, wide=True)]
    with server.db.connection() as conn:
        found = met.found_in(conn, places)
    assert [found.met(at).requesters for at in places] == [
        {"u_ann": frozenset(), "u_bob": frozenset()},
        {"u_ann": frozenset()},
        {"u_ann": frozenset()},
        {"u_ann": frozenset()},
    ]
    for who, value in (bob[:2], ann_xhigh[:2], ann_summary[:2]):
        execute(server, "UPDATE ee_new_part_met SET data = %s WHERE who = %s AND value = %s", (ann[4], who, value))
    # Ann's own row of EFFORT keeps its data, its field another's.
    execute(server, "UPDATE ee_new_part_met SET field = %s WHERE who = %s AND value = %s", (ann_summary[2], *ann[:2]))
    with server.db.connection() as conn:
        found = met.found_in(conn, places)
        again = met.found_in(conn, places)
    assert [found.met(at).requesters for at in places] == [{}, {}, {}, {}]
    assert [again.met(at).requesters for at in places] == [{}, {}, {}, {}]
    [said] = [record.getMessage() for record in caplog.records if record.name == "latet.ee.new_part_met"]
    assert said.startswith("4 rows of the record of who met a new part cannot be read") and "u_ann" not in said


def test_a_closed_record_is_read_while_it_lasts(server):
    """``ee_new_part_met_full``'s rows, written by hand as the bound writes them: read while ``until`` is ahead, each
    opening where it is alone."""
    sealer = server.master.sealer(PURPOSE)
    met = met_of(server, sealer)

    def close(requester: str, behind: list[str], until: str) -> bytes:
        who = sealer.keyed_at(f'["who","{requester}"]', 1)
        data = sealer.seal_json({"requester": requester, "behind": behind}, f"new-part-met-full:{who.hex()}:1")
        execute(
            server,
            f"INSERT INTO ee_new_part_met_full (who, version, until, data) VALUES (%s, 1, {until}, %s)",
            (who, data),
        )
        return data

    close("u_ann", [], "clock_timestamp() + interval '1 day'")
    close("k_key", ["u_dan"], "clock_timestamp() + interval '1 day'")
    lapsed = close("u_old", [], "clock_timestamp() - interval '1 second'")
    found = asyncio.run(met.found([place(EFFORT)]))
    assert found.met(place(EFFORT)) == Met({}, {"u_ann": frozenset(), "k_key": frozenset({"u_dan"})})
    assert found.requesters() == {"u_ann", "k_key"}
    execute(
        server, "UPDATE ee_new_part_met_full SET data = %s, until = clock_timestamp() + interval '1 day'", (lapsed,)
    )
    assert asyncio.run(met.found([])).closed == {"u_old": frozenset()}  # its data opens under its own who alone


def test_last_never_moves_back(server):
    """A meeting moves a row's last meeting to the database's time, never back: one an hour ahead (another instance's
    clock, or a meeting of a later transaction that committed first) stays."""
    meet(met_of(server), "u_ann", [EFFORT])
    execute(server, "UPDATE ee_new_part_met SET last = last + interval '1 hour'")
    [(ahead,)] = execute(server, "SELECT last FROM ee_new_part_met")
    meet(met_of(server), "u_ann", [EFFORT])  # another instance's: it remembers nothing, and writes
    assert execute(server, "SELECT last FROM ee_new_part_met") == [(ahead,)]


def test_behind_is_joined_across_the_versions_of_the_master_key(server):
    """A key's row made under version 1 of the master key and its row made under version 2: who stood behind the key
    is the union of both, read by value and by field."""
    people = server.edition.people
    dan, _code = server.identities.add_person("Dan", "dan@example.com")
    eve, _code = server.identities.add_person("Eve", "eve@example.com")
    key, _token = server.identities.add_key("Billing CI")
    one, two = bytes(range(32)), bytes(range(1, 33))
    before, after = met_of(server, Sealer([one], PURPOSE)), met_of(server, Sealer([one, two], PURPOSE))
    people.add_controller(key.id, dan.id, actor=BY_HAND)
    meet(before, key.id, [EFFORT], kind="key")
    people.remove_controller(key.id, dan.id, actor=BY_HAND)
    people.add_controller(key.id, eve.id, actor=BY_HAND)
    meet(after, key.id, [EFFORT], kind="key")
    assert sorted(row[3] for row in met_rows(server)) == [1, 2]
    assert whom(after, place(EFFORT)) == {key.id: frozenset({dan.id, eve.id})} == whom(after, place(XHIGH, wide=True))


class Meanwhile:
    """``db``, where another transaction runs ``write`` and commits, the moment before the record runs the first
    statement that starts with ``before``."""

    def __init__(self, db: Any, before: str, write: Callable[[], None]) -> None:
        self.db, self.before, self.write, self.done = db, before, write, False

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        with self.db.transaction() as conn:
            yield _Before(conn, self)


class _Before:
    def __init__(self, conn: Any, meanwhile: Meanwhile) -> None:
        self._conn, self._meanwhile = conn, meanwhile

    def execute(self, statement: str, params: Any = ()) -> Any:
        if statement.startswith(self._meanwhile.before) and not self._meanwhile.done:
            self._meanwhile.done = True
            self._meanwhile.write()
        return self._conn.execute(statement, params)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conn, name)


class Holding:
    """``db``, where each transaction stops at the first statement that starts with ``before``, says so (``entered``)
    and waits for ``release``, holding what it took until then."""

    def __init__(self, db: Any, before: str) -> None:
        self.db, self.before = db, before
        self.entered, self.release = threading.Semaphore(0), threading.Event()

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        with self.db.transaction() as conn:
            yield _Before(conn, Meanwhile(None, self.before, self._hold))

    def _hold(self) -> None:
        self.entered.release()
        assert self.release.wait(30)


LOCKING = "SELECT value, data, last FROM ee_new_part_met "  # the record's look for the live rows of the pairs it writes
INSERTING = "INSERT INTO ee_new_part_met "  # its insert of the pairs it found not met
REQUESTER_LOCK = "SELECT pg_advisory_xact_lock"  # the first statement of a write that is the record's own
SWEEPING = "WITH lapsed AS (SELECT who, value FROM ee_new_part_met WHERE last"  # the sweep's delete of rows lapsed
KEPT = {"scope": COMPANY, "destination": CHATGPT, "profile": PROFILE}


def row_written(server, row: tuple[Any, ...], requester: str, behind: list[str], ago: str) -> Callable[[], None]:
    """What writes, in a transaction of its own, a row of ``row``'s who, value, field and version, sealed where it is
    for ``requester`` with ``behind``, last met ``ago`` before the database's time."""
    who, value, field, version = row[:4]
    aad = f"new-part-met:{who.hex()}:{value.hex()}:{field.hex()}:{version}"
    data = server.master.sealer(PURPOSE).seal_json({"requester": requester, "behind": behind}, aad)

    def write() -> None:
        execute(
            server,
            "INSERT INTO ee_new_part_met (who, value, field, version, last, data)"
            f" VALUES (%s, %s, %s, %s, clock_timestamp() - interval '{ago}', %s)",
            (who, value, field, version, data),
        )

    return write


def test_a_pair_another_transaction_inserted_meanwhile_is_moved_not_doubled(server):
    """The insert's conflict path: a row of the pair committed by another transaction after the record looked for it
    and before it inserts is left by the insert, then moved: one row, its last meeting now, its behind joined."""
    people = server.edition.people
    dan, _code = server.identities.add_person("Dan", "dan@example.com")
    key, _token = server.identities.add_key("Billing CI")
    people.add_controller(key.id, dan.id, actor=BY_HAND)
    row = new_row(server, met_of(server), key.id, EFFORT)  # the pair's hashes, learnt from a first meeting
    execute(server, "DELETE FROM ee_new_part_met")
    meanwhile = Meanwhile(server.db, INSERTING, row_written(server, row, key.id, ["u_fay"], "1 hour"))
    meet(met_of(server, db=meanwhile), key.id, [EFFORT], kind="key")
    assert meanwhile.done and rows_of(server) == 1
    assert age_of(server) < timedelta(minutes=1)
    assert whom(met_of(server), place(EFFORT)) == {key.id: frozenset({dan.id, "u_fay"})}


FIELD_INSERTING = "INSERT INTO ee_new_part_met_field "  # the record's insert of the field rows it found not met


def field_row_written(server, row: tuple[Any, ...], requester: str, behind: list[str], ago: str) -> Callable[[], None]:
    """What writes, in a transaction of its own, a field row of ``row``'s who, field and version, sealed where it is
    for ``requester`` with ``behind``, last met ``ago`` before the database's time."""
    who, field, version = row[:3]
    aad = f"new-part-met-field:{who.hex()}:{field.hex()}:{version}"
    data = server.master.sealer(PURPOSE).seal_json({"requester": requester, "behind": behind}, aad)

    def write() -> None:
        execute(
            server,
            "INSERT INTO ee_new_part_met_field (who, field, version, last, data)"
            f" VALUES (%s, %s, %s, clock_timestamp() - interval '{ago}', %s)",
            (who, field, version, data),
        )

    return write


@pytest.mark.parametrize(("ago", "joined"), [("1 hour", True), ("32 days", False)])
def test_a_field_row_another_transaction_made_meanwhile_is_moved_or_made_anew(server, ago, joined):
    """The field rows' insert takes the value rows' conflict path: a field row of the requester committed by another
    transaction after the record looked for it and before it inserts is left by the insert, then moved, its behind
    joined, where it is live; replaced, holding nothing of before, where it is past the window. One row, its last
    meeting now."""
    people = server.edition.people
    dan, _code = server.identities.add_person("Dan", "dan@example.com")
    key, _token = server.identities.add_key("Billing CI")
    people.add_controller(key.id, dan.id, actor=BY_HAND)
    meet(met_of(server), key.id, [], kind="key", fields=[EFFORT])  # the field row's hashes, learnt from a first meeting
    [row] = field_rows(server)
    execute(server, "DELETE FROM ee_new_part_met_field")
    meanwhile = Meanwhile(server.db, FIELD_INSERTING, field_row_written(server, row, key.id, ["u_fay"], ago))
    meet(met_of(server, db=meanwhile), key.id, [], kind="key", fields=[EFFORT])
    assert meanwhile.done and field_rows_of(server) == 1 and field_age_of(server) < timedelta(minutes=1)
    behind = {dan.id, "u_fay"} if joined else {dan.id}
    assert fields_of(met_of(server), place(XHIGH)) == {key.id: frozenset(behind)}


def test_a_lapsed_row_is_made_anew_never_revived(server):
    """A row past the window counts for nothing, so a meeting of its pair makes it anew, with who stands behind the key
    now alone, whenever the lapsed row came: before the meeting (deleted in its write), or from another transaction
    meanwhile, before the record looks for the pair's live row (not one) or before it inserts (replaced)."""
    people = server.edition.people
    dan, _code = server.identities.add_person("Dan", "dan@example.com")
    eve, _code = server.identities.add_person("Eve", "eve@example.com")
    key, _token = server.identities.add_key("Billing CI")
    people.add_controller(key.id, dan.id, actor=BY_HAND)
    row = new_row(server, met_of(server), key.id, EFFORT)
    execute(server, "UPDATE ee_new_part_met SET last = last - interval '32 days'")
    people.remove_controller(key.id, dan.id, actor=BY_HAND)
    people.add_controller(key.id, eve.id, actor=BY_HAND)
    meet(met_of(server), key.id, [EFFORT], kind="key")
    assert rows_of(server) == 1 and whom(met_of(server), place(EFFORT)) == {key.id: frozenset({eve.id})}
    for before in (LOCKING, INSERTING):
        execute(server, "DELETE FROM ee_new_part_met")
        meanwhile = Meanwhile(server.db, before, row_written(server, row, key.id, [dan.id], "32 days"))
        meet(met_of(server, db=meanwhile), key.id, [EFFORT], kind="key")
        assert meanwhile.done and rows_of(server) == 1, before
        assert whom(met_of(server), place(EFFORT)) == {key.id: frozenset({eve.id})}, before


def test_the_bound_counts_the_rows_of_every_key_version(server):
    """A requester's live rows under an older version of the master key, value rows and field rows, count toward the
    bounds, and those past the window are deleted in a write under the newer one."""
    one, two = bytes(range(32)), bytes(range(1, 33))
    before = met_of(server, Sealer([one], PURPOSE), bound=3)
    after = met_of(server, Sealer([one, two], PURPOSE), bound=3)
    meet(before, "u_ann", parts(3))
    meet(before, "u_ann", apart(3, start=10))  # past the bound of values: three field rows
    meet(after, "u_ann", [part_no(3)])  # past both bounds as version 1 counts them: closed
    assert (rows_of(server), field_rows_of(server)) == (3, 3) and closed(after) == {"u_ann": frozenset()}
    assert fields_of(after, place(part_no(0, field=10))) == {"u_ann": frozenset()}  # a field row of version 1, found
    execute(server, "DELETE FROM ee_new_part_met_full")
    execute(server, "UPDATE ee_new_part_met SET last = last - interval '32 days' WHERE version = 1")
    execute(server, "UPDATE ee_new_part_met_field SET last = last - interval '32 days' WHERE version = 1")
    meet(after, "u_ann", [part_no(4)])  # the rows of version 1 deleted: room for it
    assert sorted(row[3] for row in met_rows(server)) == [2] and field_rows_of(server) == 0 and closed(after) == {}
    assert whom(after, place(part_no(4))) == {"u_ann": frozenset()}


def test_past_the_bound_the_record_closes_and_says_so_once(server):
    """Spec test 6, with the addendum's A.2: past both bounds, a new part writes no row and closes the requester's
    record, said once in the administration log, by the server, of the requester, with nothing more; a closed record
    counts for every part."""
    many = apart(7)
    met = met_of(server, bound=3)
    meet(met, "u_ann", many)  # seven parts of seven fields: three value rows, three field rows, then closed
    assert (rows_of(server), field_rows_of(server)) == (3, 3)
    [entry] = server.audit.query(action=MET_FULL)
    assert (entry.actor, entry.target, entry.details) == ("server", "u_ann", {})
    unseen = MetPlace(COMPANY, CHATGPT, PROFILE, part_no(99))
    assert asyncio.run(met.found([unseen])).met(unseen).closed == {"u_ann": frozenset()}
    assert asyncio.run(met.found([unseen])).met(unseen).requesters == {}
    meet(met, "u_ann", [part_no(100)])  # still closed: no second entry, no row
    meet(met_of(server, bound=3), "u_ann", [part_no(101)])  # another instance's, which remembers nothing
    assert len(server.audit.query(action=MET_FULL)) == 1 and closed_of(server) == 1
    assert (rows_of(server), field_rows_of(server)) == (3, 3)
    assert len([part for part in many if whom(met, place(part))]) == 3  # its real rows count as before


def test_past_the_value_bound_a_new_part_writes_its_field_row(server):
    """Spec addendum A.2: past the bound of value rows, a new part writes the requester's row of its field (its scope,
    destination, profile and field: no value) instead of closing their record. It is found for every value of that
    field at that place, by value and as any text, as a field's requester, never as one of a value; nothing else finds
    it."""
    met = met_of(server, bound=3)
    meet(met, "u_ann", parts(3))  # three value rows
    meet(met, "u_ann", [part_no(10, field=7)])  # the fourth, by its field
    assert rows_of(server) == 3 and field_rows_of(server) == 1
    other_value = MetPlace(COMPANY, CHATGPT, PROFILE, part_no(11, field=7))  # same field, a value never met
    found = asyncio.run(met.found([other_value, dataclasses.replace(other_value, wide=True)]))
    assert found.met(other_value).fields == {"u_ann": frozenset()} and found.met(other_value).requesters == {}
    assert found.met(dataclasses.replace(other_value, wide=True)).fields == {"u_ann": frozenset()}
    assert found.met(dataclasses.replace(other_value, wide=True)).requesters == {}
    assert found.requesters() == {"u_ann"}
    assert server.audit.query(action=MET_FULL) == [] and closed(met) == {}
    assert fields_of(met, place(part_no(11, field=8))) == {}  # another field
    assert fields_of(met, place(part_no(11, field=7), scope=PartsScope("identity", "u_ann"))) == {}  # another scope


def test_the_record_closes_only_past_both_bounds(server):
    """Spec addendum A.2: ``bound`` value rows, then ``bound`` field rows (parts of new fields), then a part of yet
    another new field closes the record, said once; before that, new values of the fields held write no row and close
    nothing, on another instance too."""
    met = met_of(server, bound=3)
    meet(met, "u_ann", parts(3))  # three value rows
    meet(met, "u_ann", [part_no(10, field=n) for n in (1, 2, 3)])  # three new fields: three field rows
    assert (rows_of(server), field_rows_of(server)) == (3, 3) and closed(met) == {}
    meet(met, "u_ann", [part_no(20, field=n) for n in (1, 2, 3)])  # new values of the fields held
    meet(met_of(server, bound=3), "u_ann", [part_no(21, field=2)])  # another instance's, which remembers nothing
    assert (rows_of(server), field_rows_of(server)) == (3, 3)
    assert server.audit.query(action=MET_FULL) == [] and closed(met) == {}
    meet(met, "u_ann", [part_no(30, field=4)])  # a fourth new field: past both bounds
    assert (rows_of(server), field_rows_of(server)) == (3, 3) and closed(met) == {"u_ann": frozenset()}
    [entry] = server.audit.query(action=MET_FULL)
    assert (entry.actor, entry.target, entry.details) == ("server", "u_ann", {})


def test_field_rows_lapse_move_and_are_swept_like_value_rows(server):
    """Spec addendum A.2: a field row counts for 31 days after its last meeting, which a meeting moves to the database's
    time; one past the window counts for nothing, and is deleted by its requester's next write and by the hourly sweep
    of everyone's; a key's field row keeps who controlled the key at any of its meetings."""
    ticks = Ticks()
    met = met_of(server, monotonic=ticks)
    meet(met, "u_ann", [], fields=[EFFORT])
    execute(server, "UPDATE ee_new_part_met_field SET last = last - interval '32 days'")
    assert fields_of(met, place(XHIGH)) == {} == fields_of(met, place(XHIGH, wide=True))
    meet(met, "u_ann", [], fields=[SUMMARY])  # her next write: her lapsed field row deleted
    assert field_rows_of(server) == 1 and fields_of(met, place(SUMMARY)) == {"u_ann": frozenset()}
    execute(server, "UPDATE ee_new_part_met_field SET last = clock_timestamp() - interval '29 days'")
    assert fields_of(met, place(SUMMARY)) == {"u_ann": frozenset()}
    ticks.now += REWRITE_SECONDS  # a day after the instance wrote it
    meet(met, "u_ann", [], fields=[SUMMARY])  # met on its 29th day: moved to the database's time
    assert field_age_of(server) < timedelta(minutes=1)
    meet(met, "u_bob", [], fields=[EFFORT])
    execute(server, "UPDATE ee_new_part_met_field SET last = last - interval '32 days'")  # Ann's and Bob's
    ticks.now += SWEEP_SECONDS
    meet(met, "u_cy", [EFFORT])  # Cy's value row, then the hour's sweep
    assert (rows_of(server), field_rows_of(server)) == (1, 0)

    people = server.edition.people
    dan, _code = server.identities.add_person("Dan", "dan@example.com")
    eve, _code = server.identities.add_person("Eve", "eve@example.com")
    key, _token = server.identities.add_key("Billing CI")
    people.add_controller(key.id, dan.id, actor=BY_HAND)
    meet(met, key.id, [], kind="key", fields=[EFFORT])
    people.remove_controller(key.id, dan.id, actor=BY_HAND)
    people.add_controller(key.id, eve.id, actor=BY_HAND)
    meet(met, key.id, [], kind="key", fields=[EFFORT])  # Eve behind it now: written at once, within the day
    assert field_rows_of(server) == 1 and fields_of(met, place(XHIGH)) == {key.id: frozenset({dan.id, eve.id})}


def test_fields_given_are_recorded_by_their_field_alone(server):
    """Spec addendum A.2 and A.3: parts given as ``fields`` are recorded by their field alone, a field row for each
    distinct field and no value row, below the bound of values too; given again within a day, nothing is asked of the
    database; ``meet`` takes them too, beside parts met by their value."""
    counted = Counted(server.db)
    met = met_of(server, db=counted)
    meet(met, "u_ann", [], fields=[EFFORT, XHIGH])  # two values of one field
    assert (rows_of(server), field_rows_of(server)) == (0, 1)
    assert whom(met, place(EFFORT)) == {} == whom(met, place(EFFORT, wide=True))
    assert fields_of(met, place(part_no(1))) == {"u_ann": frozenset()}
    written = counted.transactions
    meet(met, "u_ann", [], fields=[part_no(2)])  # its field written within a day: nothing asked of the database
    assert counted.transactions == written
    asyncio.run(met.meet([SUMMARY], requester="u_bob", kind="identity", fields=[EFFORT], **KEPT))
    sweeps_done()
    assert (rows_of(server), field_rows_of(server)) == (1, 2)
    assert whom(met, place(SUMMARY)) == {"u_bob": frozenset()}
    assert fields_of(met, place(XHIGH)) == {"u_ann": frozenset(), "u_bob": frozenset()}


def test_fields_given_close_the_record_past_the_field_bound_alone(server):
    """Parts given as ``fields`` go to the field rows whatever the value rows hold: past the field bound, the record
    closes, said once, though the requester has no value row at all (the conservative choice for any text)."""
    met = met_of(server, bound=2)
    meet(met, "u_ann", [], fields=apart(3))
    assert (rows_of(server), field_rows_of(server)) == (0, 2) and closed(met) == {"u_ann": frozenset()}
    assert len(server.audit.query(action=MET_FULL)) == 1


def test_past_the_value_bound_the_memory_leaves_a_field_for_a_day(server):
    """Spec addendum A.2, the memory of what an instance wrote: a value written by its field is not written again within
    a day (nothing asked of the database); a new value of a field this instance wrote within a day leaves that field
    row where it is, and is itself left only until the field is due again, a day after the field row was written, so
    that the row still lasts 30 days after the value's last meeting."""
    ticks, counted = Ticks(), Counted(server.db)
    met = met_of(server, db=counted, bound=1, monotonic=ticks)
    meet(met, "u_ann", [EFFORT])  # her one value row
    meet(met, "u_ann", [XHIGH])  # past it: the field row of EFFORT's field
    execute(server, "UPDATE ee_new_part_met_field SET last = last - interval '1 hour'")
    written = counted.transactions
    meet(met, "u_ann", [XHIGH])
    assert counted.transactions == written
    ticks.now += 3_600
    meet(met, "u_ann", [part_no(1)])  # a new value of that field, an hour later: the field row stays
    assert field_age_of(server) > timedelta(minutes=59) and (rows_of(server), field_rows_of(server)) == (1, 1)
    ticks.now = 1_000.0 + REWRITE_SECONDS  # a day after the field row was written, not after that value
    meet(met, "u_ann", [part_no(1)])
    assert field_age_of(server) < timedelta(minutes=1)


def test_a_closed_record_lasts_a_day_past_the_window_moved_at_most_once_a_day(server):
    """A closed record lasts ``WINDOW`` and a day after the meeting that closed it; a later meeting past the bound moves
    it when it ends within ``WINDOW``, not before; a key's closed record joins who stands behind it at each."""
    people = server.edition.people
    dan, _code = server.identities.add_person("Dan", "dan@example.com")
    eve, _code = server.identities.add_person("Eve", "eve@example.com")
    key, _token = server.identities.add_key("Billing CI")
    people.add_controller(key.id, dan.id, actor=BY_HAND)
    meet(met_of(server, bound=1), key.id, apart(3), kind="key")  # a value row, a field row, then closed
    lasting = WINDOW + timedelta(days=1)
    [(left,)] = execute(server, "SELECT until - clock_timestamp() FROM ee_new_part_met_full")
    assert lasting - timedelta(minutes=1) < left <= lasting
    execute(server, "UPDATE ee_new_part_met_full SET until = until - interval '23 hours'")
    meet(met_of(server, bound=1), key.id, [part_no(2)], kind="key")  # within a day: not moved
    [(left,)] = execute(server, "SELECT until - clock_timestamp() FROM ee_new_part_met_full")
    assert left < lasting - timedelta(hours=22)
    execute(server, "UPDATE ee_new_part_met_full SET until = until - interval '2 hours'")
    meet(met_of(server, bound=1), key.id, [part_no(3)], kind="key")  # a day and more: moved
    [(left,)] = execute(server, "SELECT until - clock_timestamp() FROM ee_new_part_met_full")
    assert lasting - timedelta(minutes=1) < left <= lasting
    people.remove_controller(key.id, dan.id, actor=BY_HAND)
    people.add_controller(key.id, eve.id, actor=BY_HAND)
    meet(met_of(server, bound=1), key.id, [part_no(4)], kind="key")  # Eve behind it now: joined, though within a day
    assert closed(met_of(server)) == {key.id: frozenset({dan.id, eve.id})}
    assert len(server.audit.query(action=MET_FULL)) == 1


@pytest.mark.parametrize("ends", ["30 days 1 minute", "31 days 1 minute"])
def test_a_closed_record_lasts_30_days_after_the_last_meeting_past_the_bound(server, ends):
    """Spec Goals and §5.3: a part met past the bound counts for 30 days after its last meeting, whatever the memory
    leaves: met when the record ends just after ``WINDOW`` less a day, or just after ``WINDOW``, then 23 hours later
    again (left by the memory), the record still lasts 30 days."""
    ticks = Ticks()
    met = met_of(server, bound=1, monotonic=ticks)
    meet(met, "u_ann", apart(3))  # a value row, a field row, and closed
    execute(server, f"UPDATE ee_new_part_met_full SET until = clock_timestamp() + interval '{ends}'")
    meet(met, "u_ann", [part_no(2)])  # past the bound: the record moved or not, the pair remembered
    execute(server, "UPDATE ee_new_part_met_full SET until = until - interval '23 hours'")
    ticks.now += 23 * 3_600
    meet(met, "u_ann", [part_no(2)])  # left by the memory
    [(left,)] = execute(server, "SELECT until - clock_timestamp() FROM ee_new_part_met_full")
    assert left >= timedelta(days=30)


def test_a_closed_record_of_an_older_key_version_is_moved_not_made_again(server):
    """Spec §5.6 and §5.3: a closed record made under an older version of the master key is found under it; past the
    bound again under a newer version, it is moved (written again under the newer one, its behind joined), not made
    again: one closed record, one entry in the administration log."""
    people = server.edition.people
    dan, _code = server.identities.add_person("Dan", "dan@example.com")
    eve, _code = server.identities.add_person("Eve", "eve@example.com")
    key, _token = server.identities.add_key("Billing CI")
    one, two = bytes(range(32)), bytes(range(1, 33))
    before = met_of(server, Sealer([one], PURPOSE), bound=1)
    after = met_of(server, Sealer([one, two], PURPOSE), bound=1)
    people.add_controller(key.id, dan.id, actor=BY_HAND)
    meet(before, key.id, apart(3), kind="key")  # closed under version 1
    people.remove_controller(key.id, dan.id, actor=BY_HAND)
    people.add_controller(key.id, eve.id, actor=BY_HAND)
    meet(after, key.id, [part_no(2)], kind="key")  # past the bound again, under version 2
    assert len(server.audit.query(action=MET_FULL)) == 1
    assert execute(server, "SELECT version FROM ee_new_part_met_full") == [(2,)]
    assert closed(after) == {key.id: frozenset({dan.id, eve.id})}


def test_writes_under_two_key_versions_wait_for_each_other(server):
    """The lock per requester is taken under the first version of the master key, which every sealer holds: a write of
    an instance on a newer version waits for one of an instance on an older version, so that the bound holds while the
    instances change versions."""
    one, two = bytes(range(32)), bytes(range(1, 33))
    holding = Holding(server.db, LOCKING)
    older = met_of(server, Sealer([one], PURPOSE), db=holding)
    newer = met_of(server, Sealer([one, two], PURPOSE))
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(meet, older, "u_ann", [EFFORT])
        try:
            assert holding.entered.acquire(timeout=30)  # the older instance's write holds the lock
            second = pool.submit(meet, newer, "u_ann", [XHIGH])
            with pytest.raises(TimeoutError):
                second.result(timeout=1)
        finally:
            holding.release.set()
        first.result(timeout=30)
        second.result(timeout=30)
    assert rows_of(server) == 2


def test_a_sweep_that_fails_loses_no_meeting(server, caplog):
    """The hourly sweep runs after the write has committed, in a thread of its own: one that fails is logged on its
    own, by its exception's type alone, and the meeting is kept."""
    caplog.set_level(logging.WARNING)
    written: list[int] = []

    def fail() -> None:
        written.append(rows_of(server))  # what another connection sees as the sweep starts
        raise TimeoutError("u_ann ultra")

    swept = Meanwhile(server.db, SWEEPING, fail)
    meet(met_of(server, db=swept), "u_ann", [EFFORT])
    assert written == [1] and whom(met_of(server), place(EFFORT)) == {"u_ann": frozenset()}
    said = [record.getMessage() for record in caplog.records if record.name == "latet.ee.new_part_met"]
    assert said == ["the sweep of the record of who met a new part failed (TimeoutError)"]
    assert "u_ann" not in caplog.text and "ultra" not in caplog.text


def test_a_closed_record_that_lapsed_stops_counting_and_closes_anew(server):
    """Spec test 6, its last point: a closed record whose end passed counts for nothing; past the bound again, the
    record closes anew, said again in the administration log."""
    met = met_of(server, bound=3)
    meet(met, "u_ann", apart(7))
    assert closed(met) == {"u_ann": frozenset()}
    execute(server, "UPDATE ee_new_part_met_full SET until = clock_timestamp() - interval '1 second'")
    unseen = place(part_no(99))
    assert asyncio.run(met.found([unseen])).met(unseen) == Met.EMPTY
    meet(met, "u_ann", [part_no(4)])
    assert closed(met) == {"u_ann": frozenset()} and closed_of(server) == 1
    assert len(server.audit.query(action=MET_FULL)) == 2


def test_the_bound_counts_live_rows_alone(server):
    """Spec §5.6: a requester's rows past the window are deleted in their next write and do not count, so a lapsed row
    never holds anyone closed."""
    met = met_of(server, bound=3)
    meet(met, "u_ann", parts(3))
    meet(met, "u_bob", [EFFORT])
    execute(server, "UPDATE ee_new_part_met SET last = last - interval '32 days'")
    meet(met, "u_ann", [part_no(3)])
    assert rows_of(server) == 2  # Ann's new row, and Bob's lapsed one, which is not hers to delete
    assert server.audit.query(action=MET_FULL) == [] and closed(met) == {}
    assert whom(met, place(part_no(3))) == {"u_ann": frozenset()}
    assert whom(met, place(EFFORT)) == {}


def test_what_lapsed_is_swept_once_an_hour(server):
    """Once an hour at most, after an instance's meeting is written, a sweep deletes every row past the window, value
    rows and field rows, and every closed record that ended, of everyone."""
    ticks = Ticks()
    met = met_of(server, bound=2, monotonic=ticks)
    meet(met, "u_bob", apart(5))  # two value rows, two field rows, and closed
    execute(server, "UPDATE ee_new_part_met SET last = last - interval '32 days'")
    execute(server, "UPDATE ee_new_part_met_field SET last = last - interval '32 days'")
    execute(server, "UPDATE ee_new_part_met_full SET until = clock_timestamp() - interval '1 second'")
    ticks.now += 3_599
    meet(met, "u_ann", [EFFORT])
    assert (rows_of(server), field_rows_of(server), closed_of(server)) == (3, 2, 1)  # within the hour: Bob's are left
    ticks.now += 1
    meet(met, "u_ann", [XHIGH])
    assert (rows_of(server), field_rows_of(server), closed_of(server)) == (2, 0, 0)
    assert whom(met, place(EFFORT, wide=True)) == {"u_ann": frozenset()}


def test_a_known_pair_is_written_again_after_a_day_or_when_behind_grows(server):
    """Spec §5.2: an instance writes a pair it wrote again only a day after, or, for a key, at once when someone new
    stands behind it; meanwhile a person's meeting asks nothing of the database."""
    ticks, counted = Ticks(), Counted(server.db)
    met = met_of(server, db=counted, monotonic=ticks)
    meet(met, "u_ann", [EFFORT])
    execute(server, "UPDATE ee_new_part_met SET last = last - interval '1 hour'")
    written = counted.transactions
    ticks.now += REWRITE_SECONDS - 1
    meet(met, "u_ann", [EFFORT])  # within a day of its write: nothing asked of the database
    assert counted.transactions == written and ages(server)[0] > timedelta(minutes=59)
    meet(met, "u_ann", [XHIGH, EFFORT])  # a pair not written yet is written, alone
    youngest, oldest = ages(server)
    assert youngest < timedelta(minutes=1) and oldest > timedelta(minutes=59)
    assert counted.transactions == written + 2  # the write, then the hour's sweep
    ticks.now += 1
    meet(met, "u_ann", [EFFORT])  # a day after its write: written again
    assert ages(server)[1] < timedelta(minutes=1)

    people = server.edition.people
    dan, _code = server.identities.add_person("Dan", "dan@example.com")
    eve, _code = server.identities.add_person("Eve", "eve@example.com")
    key, _token = server.identities.add_key("Billing CI")
    people.add_controller(key.id, dan.id, actor=BY_HAND)
    meet(met, key.id, [SUMMARY], kind="key")
    execute(server, "UPDATE ee_new_part_met SET last = last - interval '1 hour'")
    meet(met, key.id, [SUMMARY], kind="key")  # nobody new behind it: nothing written
    assert ages(server)[0] > timedelta(minutes=59)
    people.add_controller(key.id, eve.id, actor=BY_HAND)
    meet(met, key.id, [SUMMARY], kind="key")  # Eve stands behind it now: written at once
    assert ages(server)[0] < timedelta(minutes=1)
    assert whom(met, place(SUMMARY)) == {key.id: frozenset({dan.id, eve.id})}
    people.remove_controller(key.id, dan.id, actor=BY_HAND)
    execute(server, "UPDATE ee_new_part_met SET last = last - interval '1 hour'")
    meet(met, key.id, [SUMMARY], kind="key")  # fewer behind it is nobody new: nothing written
    assert ages(server)[0] > timedelta(minutes=59)


def test_a_person_s_meeting_of_pairs_remembered_waits_for_no_thread(server):
    """A blocked request never queues behind the record's writes for nothing: with both of the meetings' threads busy,
    a person's meeting whose every pair this instance wrote within a day returns at once, the memory read on the event
    loop's side. One with a pair left gives that pair alone to the threads, and waits for them; a key's meeting, whose
    controllers are read in its write, goes to them whole."""
    people = server.edition.people
    dan, _code = server.identities.add_person("Dan", "dan@example.com")
    key, _token = server.identities.add_key("Billing CI")
    people.add_controller(key.id, dan.id, actor=BY_HAND)
    met = met_of(server)
    meet(met, "u_ann", [EFFORT, SUMMARY])
    meet(met, key.id, [EFFORT], kind="key")
    execute(server, "UPDATE ee_new_part_met SET last = last - interval '1 hour'")

    async def met_within(
        seconds: float, requester: str, met_parts: list[NewPart], kind: Literal["identity", "key"] = "identity"
    ) -> tuple[bool, asyncio.Future[None]]:
        """Whether the meeting returned within ``seconds``, and the meeting, which may still wait for a thread."""
        meeting = asyncio.ensure_future(met.meet(met_parts, requester=requester, kind=kind, **KEPT))
        done, _ = await asyncio.wait({meeting}, timeout=seconds)
        return bool(done), meeting

    async def held_then_let_go() -> tuple[bool, ...]:
        with meetings_held():
            remembered, first = await met_within(5, "u_ann", [SUMMARY, EFFORT])
            left, second = await met_within(0.5, "u_ann", [EFFORT, XHIGH])
            keyed, third = await met_within(0.5, key.id, [EFFORT], "key")
        await asyncio.gather(first, second, third)  # the threads let go: each written as it would be
        return remembered, left, keyed

    assert asyncio.run(held_then_let_go()) == (True, False, False)
    youngest, oldest = ages(server)
    assert youngest < timedelta(minutes=1) and oldest > timedelta(minutes=59)
    older = "SELECT count(*) FROM ee_new_part_met WHERE last < clock_timestamp() - interval '59 minutes'"
    assert execute(server, older) == [(3,)]  # Ann's two pairs and the key's, not written again; her new pair alone
    assert whom(met, place(XHIGH)) == {"u_ann": frozenset()}


def test_the_sweep_is_never_awaited_by_a_meeting(server, caplog):
    """The hourly sweep runs in a thread of its own once the write has committed: a meeting whose sweep is held is
    answered all the same, and while it lasts no other sweep starts on the instance, an hour later included; the next
    meeting due one once it ended starts it. One that fails is logged on its own, by its exception's type alone."""
    caplog.set_level(logging.WARNING)
    ticks = Ticks()
    holding = Holding(server.db, SWEEPING)
    met = met_of(server, db=holding, monotonic=ticks)

    async def answered() -> None:
        await asyncio.wait_for(met.meet([EFFORT], requester="u_ann", kind="identity", **KEPT), 5)

    try:
        asyncio.run(answered())  # its sweep held
        assert holding.entered.acquire(timeout=30)
        assert whom(met_of(server), place(EFFORT)) == {"u_ann": frozenset()}
        ticks.now += SWEEP_SECONDS
        meet(met, "u_bob", [EFFORT], swept=False)  # the first sweep held: nothing waits for it
    finally:
        holding.release.set()
    sweeps_done()
    # One sweep at a time: Bob's meeting, due one an hour later, asked none. One it asked would have waited behind the
    # first in the sweeps' one thread, and entered once that was released.
    assert not holding.entered.acquire(timeout=0)
    meet(met, "u_cy", [EFFORT])  # due since the first, which ended: another
    assert holding.entered.acquire(timeout=0)
    assert whom(met_of(server), place(EFFORT)) == {one: frozenset() for one in ("u_ann", "u_bob", "u_cy")}
    assert [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING] == []


def test_the_memory_of_pairs_written_forgets_the_oldest(server, monkeypatch):
    """An instance remembers ``REMEMBERED`` pairs at most, the oldest forgotten first: a forgotten pair is written
    again, a remembered one is not."""
    monkeypatch.setattr(new_part_met, "REMEMBERED", 2)
    counted = Counted(server.db)
    met = met_of(server, db=counted)
    meet(met, "u_ann", [part_no(0)])
    meet(met, "u_ann", [part_no(1)])
    meet(met, "u_ann", [part_no(0)])  # remembered: nothing written, and not made the newest
    meet(met, "u_ann", [part_no(2)])  # the oldest, part 0, forgotten
    written = counted.transactions
    meet(met, "u_ann", [part_no(1)])
    meet(met, "u_ann", [part_no(2)])
    assert counted.transactions == written
    meet(met, "u_ann", [part_no(0)])
    assert counted.transactions == written + 1


def test_one_request_is_remembered_for_the_bound_of_its_pairs_at_most(server):
    """One request of more new parts and fields than both bounds writes the bound's value rows, the bound's field rows,
    and closes the record: the instance remembers the values and the fields it wrote first alone (the bound's of each,
    in the order they are written), so that one large request never pushes more than that out of the memory of
    everyone's pairs."""
    met = met_of(server, bound=8)
    meet(met, "u_bob", [EFFORT])
    meet(met, "u_ann", apart(20))
    assert (rows_of(server), field_rows_of(server)) == (1 + 8, 8) and closed(met) == {"u_ann": frozenset()}
    written = {row[1] for row in met_rows(server)} | {row[1] for row in field_rows(server)}
    assert len(met._remembered) == 1 + 8 + 8
    assert {value for _requester, value in met._remembered} == written


def test_two_instances_meeting_at_once_leave_one_row_and_one_closed_record(server, instances):
    """Spec test 10: two instances meeting one pair at once leave one row; two past both bounds at once, with distinct
    parts of distinct fields, close the record once, said once, and leave no row over either bound."""
    other = instances.open()

    def at_once(*meetings: tuple[NewPartMet, str, list[NewPart]]) -> None:
        barrier = threading.Barrier(len(meetings))

        def one(met: NewPartMet, requester: str, met_parts: list[NewPart]) -> None:
            barrier.wait(timeout=30)
            meet(met, requester, met_parts)

        with ThreadPoolExecutor(len(meetings)) as pool:
            for done in [pool.submit(one, *meeting) for meeting in meetings]:
                done.result(timeout=60)

    at_once((met_of(server), "u_ann", [EFFORT]), (met_of(other), "u_ann", [EFFORT]))
    assert rows_of(server) == 1 and whom(met_of(server), place(EFFORT)) == {"u_ann": frozenset()}
    many = apart(10)
    at_once((met_of(server, bound=3), "u_bob", many[:5]), (met_of(other, bound=3), "u_bob", many[:4:-1]))
    assert (rows_of(server), field_rows_of(server)) == (1 + 3, 3)
    assert closed_of(server) == 1 and len(server.audit.query(action=MET_FULL)) == 1
    assert closed(met_of(server)) == {"u_bob": frozenset()}


def test_meetings_at_once_on_one_instance(server, caplog):
    """Review Focus 3: 32 meetings of 8 requesters at once on one instance, each requester's four meeting the same four
    parts in another order and one of their own: every pair is found, nothing is logged, and the memory kept every pair
    written (meeting them all again asks nothing of the database)."""
    caplog.set_level(logging.WARNING)
    counted = Counted(server.db)
    met = met_of(server, db=counted)
    requesters = [f"u_{n}" for n in range(8)]

    def of(call: int) -> list[NewPart]:
        theirs = [part_no(10 * (call % 8) + n) for n in range(4)]
        turn = call // 8
        return [*theirs[turn:], *theirs[:turn], part_no(100 + call)]

    async def together() -> None:
        await asyncio.gather(
            *(
                met.meet(of(call), requester=requesters[call % 8], kind="identity", scope=COMPANY, destination=CHATGPT,
                         profile=PROFILE)
                for call in range(32)
            )
        )  # fmt: skip

    asyncio.run(together())
    sweeps_done()
    assert [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING] == []
    assert rows_of(server) == 8 * 4 + 32
    found = asyncio.run(met.found([place(part) for call in range(32) for part in of(call)]))
    for call in range(32):
        for part in of(call):
            assert found.met(place(part)).requesters == {requesters[call % 8]: frozenset()}
    written = counted.transactions
    asyncio.run(together())
    assert counted.transactions == written


def test_an_oversized_request_writes_at_most_the_bound(server):
    """Review Focus 2: one request of 5,000 distinct new parts of as many fields writes ``BOUND`` value rows and
    ``BOUND`` field rows, closes the record once and says so once, in one transaction."""
    counted = Counted(server.db)
    met = met_of(server, db=counted)
    meet(met, "u_bob", [EFFORT])  # its write, and the hour's sweep, done
    written, started = counted.transactions, time.perf_counter()
    meet(met, "u_ann", apart(5_000))
    took = time.perf_counter() - started
    assert counted.transactions == written + 1
    assert (rows_of(server), field_rows_of(server)) == (BOUND + 1, BOUND) and closed_of(server) == 1
    assert len(server.audit.query(action=MET_FULL)) == 1
    assert closed(met) == {"u_ann": frozenset()}
    assert took < 30, took


def test_a_write_that_fails_is_logged_by_its_type_alone(server, caplog):
    """Spec test 12, its write side: ``meet`` never raises; a write that fails is lost, logged once at warning by its
    exception's type alone, whatever its words: a statement of the write that fails, and a key whose controllers cannot
    be read."""
    caplog.set_level(logging.WARNING)

    def fail() -> None:
        raise RuntimeError("u_ann ultra")

    failing = Meanwhile(server.db, REQUESTER_LOCK, fail)
    asyncio.run(met_of(server, db=failing).meet([EFFORT], requester="u_ann", kind="identity", **KEPT))
    said = [record.getMessage() for record in caplog.records if record.name == "latet.ee.new_part_met"]
    assert failing.done and said == ["the record of who met a new part could not be written (RuntimeError)"]
    assert "u_ann" not in caplog.text and "ultra" not in caplog.text
    assert rows_of(server) == 0

    def controlling(key_id: str, conn: Any) -> set[str]:
        raise LookupError(f"{key_id} ultra")

    caplog.clear()
    sealer = server.master.sealer(PURPOSE)
    keyed = NewPartMet(server.db, sealer, controlling=controlling, audit=lambda conn, requester: None)
    asyncio.run(keyed.meet([EFFORT], requester="k_ann", kind="key", **KEPT))
    said = [record.getMessage() for record in caplog.records if record.name == "latet.ee.new_part_met"]
    assert said == ["the record of who met a new part could not be written (LookupError)"]
    assert "ann" not in caplog.text and "ultra" not in caplog.text
    assert rows_of(server) == 0


def test_a_read_waits_for_no_meeting(server):
    """The deciders' reads have threads of their own: with both of the meetings' threads held in their writes, a read
    of the record is answered."""
    holding = Holding(server.db, LOCKING)
    writer = met_of(server, db=holding)

    async def both() -> None:
        await asyncio.gather(
            *(writer.meet([EFFORT], requester=who, kind="identity", **KEPT) for who in ("u_ann", "u_bob"))
        )

    with ThreadPoolExecutor(1) as pool:
        meetings = pool.submit(asyncio.run, both())
        try:
            assert holding.entered.acquire(timeout=30) and holding.entered.acquire(timeout=30)
            found = asyncio.run(asyncio.wait_for(met_of(server).found([place(EFFORT)]), 10))
            assert found.met(place(EFFORT)).requesters == {}
        finally:
            holding.release.set()
        meetings.result(timeout=30)
    sweeps_done()
    assert whom(met_of(server), place(EFFORT)) == {"u_ann": frozenset(), "u_bob": frozenset()}


class Unsettled:
    """``db``, where the record never finds a live row of the pairs it writes and never makes one: as if another
    transaction kept making and deleting them. It counts the record's inserts."""

    def __init__(self, db: Any) -> None:
        self.db, self.inserts = db, 0

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        with self.db.transaction() as conn:
            yield _Unsettled(conn, self)


class _Unsettled:
    def __init__(self, conn: Any, unsettled: Unsettled) -> None:
        self._conn, self._unsettled = conn, unsettled

    def execute(self, statement: str, params: Any = ()) -> Any:
        if statement.startswith(INSERTING):
            self._unsettled.inserts += 1
        if statement.startswith((LOCKING, INSERTING)):
            return _Answer()
        return self._conn.execute(statement, params)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conn, name)


class _Answer:
    def fetchall(self) -> list[Any]:
        return []


def test_a_write_that_never_settles_stops_after_its_rounds(server, caplog):
    """A write whose pairs are neither found nor made, round after round, stops after its rounds with a RuntimeError
    that names nothing of the meeting, rather than spin in a thread the requests wait on; ``meet`` logs it by its
    type."""
    unsettled = Unsettled(server.db)
    with pytest.raises(RuntimeError) as raised:
        meet(met_of(server, db=unsettled), "u_ann", [EFFORT])
    assert unsettled.inserts == new_part_met._ROUNDS
    assert "u_ann" not in str(raised.value) and "ultra" not in str(raised.value)
    caplog.set_level(logging.WARNING)
    asyncio.run(met_of(server, db=Unsettled(server.db)).meet([EFFORT], requester="u_ann", kind="identity", **KEPT))
    said = [record.getMessage() for record in caplog.records if record.name == "latet.ee.new_part_met"]
    assert said == ["the record of who met a new part could not be written (RuntimeError)"]
    assert rows_of(server) == 0


# --- a request let through by an approval of the requester's own (the addendum's A.3) ----------------------------------


class Pool(ThreadPoolExecutor):
    """A pool of one thread, counting the work given to it."""

    def __init__(self) -> None:
        super().__init__(1, thread_name_prefix="latet-test-pool")
        self.given = 0

    def submit(self, *args: Any, **kwargs: Any) -> Any:  # type: ignore[override]
        self.given += 1
        return super().submit(*args, **kwargs)


def passed(
    met: NewPartMet,
    requester: str,
    values: Iterable[NewPart],
    fields: Iterable[NewPart] = (),
    kind: Literal["identity", "key"] = "identity",
) -> None:
    """``requester``'s request let through by approvals of their own, carrying ``values`` (by their value) and
    ``fields`` (by their field alone), given to ``met`` (``passed``); then every sweep asked for so far ended."""
    asyncio.run(met.passed(list(values), list(fields), requester=requester, kind=kind, **KEPT))
    sweeps_done()


def test_a_person_s_passing_meeting_remembered_asks_no_thread(server, monkeypatch):
    """A.3 off the hot path: a person's passing request whose every pair and field this instance wrote within a day is
    left on the event loop's side, given to no thread and asking nothing of the database, and waits for none of their
    meetings in flight; one with a pair left gives the passing threads that write alone. One of more parts than the
    event loop reads is written whole in those threads. Nothing is left of the requester's turn once their meetings
    ended."""
    pool, counted = Pool(), Counted(server.db)
    monkeypatch.setattr(new_part_met, "_PASSING", pool)
    met = met_of(server, db=counted)
    try:
        passed(met, "u_ann", [EFFORT], [SUMMARY])
        assert whom(met, place(EFFORT)) == {"u_ann": frozenset()} and rows_of(server) == 1
        assert fields_of(met, place(dataclasses.replace(SUMMARY, shown="concise"))) == {"u_ann": frozenset()}
        given, written = pool.given, counted.transactions
        passed(met, "u_ann", [EFFORT], [dataclasses.replace(SUMMARY, shown="concise")])  # the same field, another value
        assert (pool.given, counted.transactions) == (given, written)
        passed(met, "u_ann", [EFFORT, XHIGH])
        assert pool.given == given + 1 and whom(met, place(XHIGH)) == {"u_ann": frozenset()}
        many = apart(100, start=10)
        passed(met, "u_bob", many)
        assert rows_of(server) == 2 + 100
        given, written = pool.given, counted.transactions
        passed(met, "u_bob", many)  # remembered, read in a thread: nothing written
        assert counted.transactions == written and pool.given == given + 1
        assert met._turns == {}

        entered, release = threading.Semaphore(0), threading.Event()
        real = met._write

        def held(*args: Any, **kwargs: Any) -> None:
            entered.release()
            assert release.wait(30)
            real(*args, **kwargs)

        monkeypatch.setattr(met, "_write", held)

        async def remembered_while_held() -> None:
            new = asyncio.ensure_future(met.passed([part_no(7)], [], requester="u_ann", kind="identity", **KEPT))
            assert await asyncio.to_thread(entered.acquire, True, 30)  # Ann's turn held in her write
            await asyncio.wait_for(met.passed([EFFORT], [], requester="u_ann", kind="identity", **KEPT), 5)
            assert not new.done()
            release.set()
            await new

        asyncio.run(remembered_while_held())
        sweeps_done()
        assert whom(met, place(part_no(7))) == {"u_ann": frozenset()} and met._turns == {}
    finally:
        pool.shutdown()


def test_a_key_s_controllers_are_read_once_every_few_seconds(server, monkeypatch):
    """A.3: for a key's passing request, who controls it is read with no transaction of the record's
    (``controlling_now``), kept ``CONTROLLERS_SECONDS``, and the write is given them, which joins them with those its
    own transaction finds, once for each write: a request within those seconds reads nothing more, and one with a pair
    it wrote within a day asks nothing of the database, so reads nothing in a write. At most ``CONTROLLERS_KEPT`` keys
    are kept, the oldest forgotten first."""
    ticks, read, written = Ticks(), [], []

    def controlling_now(key_id: str) -> set[str]:
        read.append(key_id)
        return {"u_dan"}

    def controlling(key_id: str, conn: Any) -> set[str]:
        written.append(key_id)
        return {"u_dan"}

    sealer = server.master.sealer(PURPOSE)
    met = NewPartMet(
        server.db, sealer, controlling=controlling, controlling_now=controlling_now,
        audit=lambda conn, requester: None, monotonic=ticks,
    )  # fmt: skip
    passed(met, "k_ci", [EFFORT], kind="key")
    assert read == written == ["k_ci"] and whom(met, place(EFFORT)) == {"k_ci": frozenset({"u_dan"})}
    ticks.now += CONTROLLERS_SECONDS - 1
    passed(met, "k_ci", [EFFORT], kind="key")  # its controllers kept, the pair remembered with them: no write
    assert read == written == ["k_ci"]
    passed(met, "k_ci", [XHIGH], kind="key")  # its controllers kept: written with them, and with its own read
    assert read == ["k_ci"] and written == ["k_ci", "k_ci"]
    assert whom(met, place(XHIGH)) == {"k_ci": frozenset({"u_dan"})}
    ticks.now += 1
    passed(met, "k_ci", [EFFORT], kind="key")
    assert read == ["k_ci", "k_ci"]
    monkeypatch.setattr(new_part_met, "CONTROLLERS_KEPT", 2)
    for key in ("k_a", "k_b", "k_c"):
        passed(met, key, [EFFORT], kind="key")
    read.clear()
    passed(met, "k_c", [EFFORT], kind="key")
    passed(met, "k_ci", [EFFORT], kind="key")  # forgotten: the two kept are the keys read last
    assert read == ["k_ci"] and met._turns == {}


@pytest.mark.parametrize("fails", [False, True], ids=["written", "failed"])
def test_a_passing_request_that_goes_holds_its_turn_until_its_write_ends(server, monkeypatch, caplog, fails):
    """A requester's turn passes only once their write's thread ended, even where the request that awaited it went
    meanwhile (cancelled, and cancelled again while it waits for the thread): so that requests that go never let one
    requester hold more than one of the passing threads. The request that went is cancelled once its write ended, which
    is kept and logs nothing; or, where that write fails, it is lost and logged by its exception's type alone."""
    caplog.set_level(logging.WARNING)
    met = met_of(server)
    entered, release = threading.Semaphore(0), threading.Event()
    real = met._write
    writes: list[bool] = []

    def held(*args: Any, **kwargs: Any) -> None:
        writes.append(True)
        entered.release()
        assert release.wait(30)
        if fails and len(writes) == 1:
            raise RuntimeError("u_ann ultra")
        real(*args, **kwargs)

    monkeypatch.setattr(met, "_write", held)

    async def gone_while_held() -> None:
        first = asyncio.ensure_future(met.passed([part_no(8)], [], requester="u_ann", kind="identity", **KEPT))
        assert await asyncio.to_thread(entered.acquire, True, 30)
        first.cancel()
        await asyncio.sleep(0.1)
        first.cancel()  # again, while it waits for its thread
        second = asyncio.ensure_future(met.passed([part_no(9)], [], requester="u_ann", kind="identity", **KEPT))
        await asyncio.sleep(0.3)
        assert not first.done() and not second.done()  # the first waits for its thread, the second for Ann's turn
        assert not entered.acquire(timeout=0)
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await first
        await second

    asyncio.run(gone_while_held())
    sweeps_done()
    assert whom(met, place(part_no(8))) == ({} if fails else {"u_ann": frozenset()})
    assert whom(met, place(part_no(9))) == {"u_ann": frozenset()} and met._turns == {}
    said = [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING]
    assert said == (["the record of who met a new part could not be written (RuntimeError)"] if fails else [])
    assert "u_ann" not in caplog.text and "ultra" not in caplog.text


def test_a_key_s_controllers_are_taken_again_once_its_turn_comes(server, monkeypatch):
    """A key's controllers fresh when its passing request asks for its turn, stale once the turn comes (the key's write
    before it held meanwhile): they are read again in the turn, so that what this instance remembers is checked against
    who controls the key then (a pair remembered with Dan alone behind it is written again, Eve made a controller
    since), never against controllers older than ``CONTROLLERS_SECONDS``; and the write held meanwhile, given Dan
    alone, joins Eve, whom its own transaction finds."""
    ticks, read, standing = Ticks(), [], {"u_dan"}

    def controlling_now(key_id: str) -> set[str]:
        read.append(key_id)
        return set(standing)

    def controlling(key_id: str, conn: Any) -> set[str]:
        return set(standing)

    sealer = server.master.sealer(PURPOSE)
    met = NewPartMet(
        server.db, sealer, controlling=controlling, controlling_now=controlling_now,
        audit=lambda conn, requester: None, monotonic=ticks,
    )  # fmt: skip
    passed(met, "k_ci", [EFFORT], kind="key")
    entered, release = threading.Semaphore(0), threading.Event()
    real = met._write

    def held(*args: Any, **kwargs: Any) -> None:
        entered.release()
        assert release.wait(30)
        real(*args, **kwargs)

    monkeypatch.setattr(met, "_write", held)

    async def late() -> None:
        first = asyncio.ensure_future(met.passed([XHIGH], [], requester="k_ci", kind="key", **KEPT))
        assert await asyncio.to_thread(entered.acquire, True, 30)  # the key's turn held in its write
        # A pair it wrote with Dan behind it, and a new one: it waits for its turn.
        second = asyncio.ensure_future(met.passed([EFFORT, SUMMARY], [], requester="k_ci", kind="key", **KEPT))
        await asyncio.sleep(0.2)
        assert read == ["k_ci"] and not second.done()  # its controllers fresh when it asked, waiting for its turn
        ticks.now += CONTROLLERS_SECONDS
        standing.add("u_eve")
        release.set()
        await first
        await second

    asyncio.run(late())
    sweeps_done()
    assert read == ["k_ci", "k_ci"]
    every = {"k_ci": frozenset({"u_dan", "u_eve"})}
    assert whom(met, place(XHIGH)) == every  # given Dan alone, Eve joined by its own read
    assert whom(met, place(EFFORT)) == every == whom(met, place(SUMMARY))


def test_a_key_s_passing_write_names_a_controller_added_once_its_controllers_were_kept(server, monkeypatch):
    """A key's controllers kept for its passing requests (Dan), and Eve made its controller afterwards, while its next
    write waits for the requester's lock: the write joins those its own transaction finds once it holds that lock, so
    the row names Eve too, though the controllers this instance kept, within ``CONTROLLERS_SECONDS``, say Dan alone."""
    people = server.edition.people
    dan, _code = server.identities.add_person("Dan", "dan@example.com")
    eve, _code = server.identities.add_person("Eve", "eve@example.com")
    key, _token = server.identities.add_key("Billing CI")
    people.add_controller(key.id, dan.id, actor=BY_HAND)
    read: list[str] = []

    def controlling_now(key_id: str) -> set[str]:
        read.append(key_id)
        return people.controlling(key_id)

    met = met_of(server, controlling_now=controlling_now, monotonic=Ticks())
    passed(met, key.id, [EFFORT], kind="key")
    assert whom(met, place(EFFORT)) == {key.id: frozenset({dan.id})}
    meanwhile = Meanwhile(server.db, REQUESTER_LOCK, lambda: people.add_controller(key.id, eve.id, actor=BY_HAND))
    monkeypatch.setattr(met, "_db", meanwhile)
    passed(met, key.id, [XHIGH], kind="key")  # the controllers kept: Dan alone
    assert meanwhile.done and read == [key.id]
    assert whom(met, place(XHIGH)) == {key.id: frozenset({dan.id, eve.id})}


def test_a_key_s_passing_requests_cross_both_bounds(server):
    """A.2 and A.3 together: a key's requests let through by its controllers' approval write value rows up to the
    bound, then the row of each new field, then, past that bound too, close its record, said once. Each row and the
    closed record name whom this instance kept behind the key (Dan, kept throughout) and whom each write's own
    transaction finds (Eve, once she took Dan's place)."""
    read: list[str] = []
    kept, found = {"u_dan"}, {"u_dan"}

    def controlling_now(key_id: str) -> set[str]:
        read.append(key_id)
        return set(kept)

    def controlling(key_id: str, conn: Any) -> set[str]:
        return set(found)

    met = NewPartMet(
        server.db, server.master.sealer(PURPOSE), controlling=controlling, controlling_now=controlling_now,
        audit=lambda conn, requester: server.audit.record("server", MET_FULL, requester, {}, conn=conn),
        bound=2, monotonic=Ticks(),
    )  # fmt: skip
    passed(met, "k_ci", parts(2), kind="key")  # two value rows
    found.clear()
    found.add("u_eve")
    passed(met, "k_ci", [part_no(10, field=1)], kind="key")  # past the value bound: the row of its field
    passed(met, "k_ci", [part_no(11, field=2)], kind="key")
    assert (rows_of(server), field_rows_of(server)) == (2, 2) and closed(met) == {}
    assert server.audit.query(action=MET_FULL) == []
    passed(met, "k_ci", [part_no(12, field=3)], kind="key")  # past both bounds: closed
    assert (rows_of(server), field_rows_of(server)) == (2, 2)
    [entry] = server.audit.query(action=MET_FULL)
    assert (entry.actor, entry.target, entry.details) == ("server", "k_ci", {})
    both = frozenset({"u_dan", "u_eve"})
    assert whom(met, place(part_no(0))) == {"k_ci": frozenset({"u_dan"})}
    assert fields_of(met, place(part_no(99, field=2))) == {"k_ci": both}
    assert closed(met) == {"k_ci": both}
    assert read == ["k_ci"]  # the controllers kept throughout


def test_the_record_s_writes_hold_its_bound_of_connections(server):
    """The record's write transactions hold ``connections`` of the pool at once at most: at one, Bob's write waits in
    its thread, before any transaction, while Ann's holds it (stopped at her lock); once hers ends, his is written."""
    holding = Holding(server.db, REQUESTER_LOCK)
    met = met_of(server, db=holding, connections=1)
    with ThreadPoolExecutor(2) as pool:
        ann = pool.submit(meet, met, "u_ann", [EFFORT], swept=False)
        try:
            assert holding.entered.acquire(timeout=30)  # Ann's write holds the one connection, at her lock
            bob = pool.submit(meet, met, "u_bob", [XHIGH], swept=False)
            assert not holding.entered.acquire(timeout=0.5)  # Bob's waits for it
            assert not bob.done() and rows_of(server) == 0
        finally:
            holding.release.set()
        ann.result(timeout=30)
        bob.result(timeout=30)
    sweeps_done()
    assert holding.entered.acquire(timeout=0)  # Bob's write reached his lock once Ann's ended
    assert whom(met_of(server), place(EFFORT)) == {"u_ann": frozenset()}
    assert whom(met_of(server), place(XHIGH)) == {"u_bob": frozenset()}


def test_a_key_s_controllers_read_shares_the_bound_of_connections(server):
    """A passing request's read of who controls a key (``controlling_now``, none kept) holds one of the record's
    ``connections`` for that read, as a write does: at one, while Ann's write holds it (stopped at her lock), the key's
    read waits in its thread, before it reads; once hers ends, it reads, and the key's meeting is written with them."""
    holding = Holding(server.db, REQUESTER_LOCK)
    read: list[str] = []

    def controlling_now(key_id: str) -> set[str]:
        read.append(key_id)
        return {"u_dan"}

    met = met_of(server, db=holding, connections=1, controlling_now=controlling_now)
    with ThreadPoolExecutor(2) as pool:
        ann = pool.submit(meet, met, "u_ann", [EFFORT], swept=False)
        try:
            assert holding.entered.acquire(timeout=30)  # Ann's write holds the one connection, at her lock
            key = pool.submit(passed, met, "k_ci", [XHIGH], kind="key")
            assert not wait([key], timeout=0.5).done and read == []  # the key's read waits for it
        finally:
            holding.release.set()
        ann.result(timeout=30)
        key.result(timeout=30)
    assert read == ["k_ci"]
    assert whom(met_of(server), place(XHIGH)) == {"k_ci": frozenset({"u_dan"})}


def test_the_sweep_shares_the_bound_of_connections(server):
    """The hourly sweep's transaction holds one of the record's ``connections``, as a write does: at one, while the
    sweep Ann's meeting asked for is held, Bob's write waits for it, and is written once it ends."""
    holding = Holding(server.db, SWEEPING)
    met = met_of(server, db=holding, connections=1)
    meet(met, "u_ann", [EFFORT], swept=False)  # written; the first sweep asked for, and held
    with ThreadPoolExecutor(1) as pool:
        try:
            assert holding.entered.acquire(timeout=30)
            bob = pool.submit(meet, met, "u_bob", [XHIGH], swept=False)
            assert not wait([bob], timeout=0.5).done  # Bob's write waits for the sweep's connection
            assert rows_of(server) == 1
        finally:
            holding.release.set()
        bob.result(timeout=30)
    sweeps_done()
    assert whom(met_of(server), place(XHIGH)) == {"u_bob": frozenset()}


def test_one_requester_s_blocked_meetings_never_delay_another_s(server, monkeypatch):
    """Blocked meetings take the requester's turn too, as passing ones do: three of Ann's at once, her first write
    held, run one at a time (one of the meetings' two threads busy), so Bob's blocked meeting is written and answered
    meanwhile; once Ann's write is let go, each of hers is written. Nothing is left of the turns."""
    met = met_of(server)
    entered, release = threading.Semaphore(0), threading.Event()
    real = met._write

    def held(requester: str, *args: Any, **kwargs: Any) -> None:
        if requester == "u_ann":
            entered.release()
            assert release.wait(30)
        real(requester, *args, **kwargs)

    monkeypatch.setattr(met, "_write", held)

    async def flooded() -> None:
        hers = [
            asyncio.ensure_future(met.meet([part_no(n)], requester="u_ann", kind="identity", **KEPT)) for n in range(3)
        ]
        try:
            assert await asyncio.to_thread(entered.acquire, True, 30)  # her first write held
            await asyncio.wait_for(met.meet([XHIGH], requester="u_bob", kind="identity", **KEPT), 10)
            assert rows_of(server) == 1  # Bob's
            assert not entered.acquire(timeout=0) and not any(one.done() for one in hers)  # hers wait for her turn
        finally:
            release.set()
        await asyncio.gather(*hers)

    asyncio.run(flooded())
    sweeps_done()
    assert whom(met, place(XHIGH)) == {"u_bob": frozenset()}
    for n in range(3):
        assert whom(met, place(part_no(n))) == {"u_ann": frozenset()}
    assert met._turns == {}
