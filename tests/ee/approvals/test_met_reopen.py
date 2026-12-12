"""`latet server approvals reopen PERSON_OR_KEY` (``notes/company-met-record-design.md``, the addendum's A.4): a
requester's closed record ends 25 hours after the reopen at the latest, under every version of the master key, and from
then their bounds count only the rows met since (a hard cap of twice the bound of each kind, whatever the reopens); rows
met before still count for the rule until they lapse. The reopen takes the requester's lock, so that a meeting in flight
never moves their record back; a record that closes again says so again; with nothing to reopen, nothing is written. The
route is the administration's alone: it takes a person by e-mail, user name or id and an API key by name or id (one
since deleted, by its id), and keeps every reopen in the administration log, naming nothing of a part."""

from __future__ import annotations

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from latet.ee import new_part_met, new_parts
from latet.ee.events.admin import ADMINISTERING, PERMISSIONS
from latet.ee.new_part_met import (
    BOUND,
    HARD,
    HARD_TIMES,
    MET_FULL,
    MET_REOPENED,
    PURPOSE,
    REOPENED,
    WINDOW,
    MetPlace,
    NewPartMet,
    Reopened,
)
from latet.gateway.cards import Tally
from latet.gateway.new_parts import NewPart
from latet.server.sealing import Sealer

from ..events.servers import company_session
from ..people.server_support import ADMIN_EE, API, BY_HAND, SERVER_TESTS, UI, as_admin, settle
from .test_new_part_met import (
    COMPANY,
    apart,
    closed,
    closed_of,
    execute,
    field_rows_of,
    meet,
    met_of,
    part_no,
    parts,
    place,
    rows_of,
    sweeps_done,
    whom,
)
from .test_new_parts_company import CHATGPT, PROFILE
from .test_routes import company  # noqa: F401 - the fixture: Emily asks, Mark and Daniel are security, Alice audits

pytestmark = SERVER_TESTS
DAY = timedelta(days=1)
MINUTE = timedelta(minutes=1)
REOPEN = f"{ADMIN_EE}/approvals/met/reopen"


def reopen(server, met: NewPartMet, requester: str) -> Reopened | None:
    """``requester``'s record reopened by ``met`` in a transaction of its own, as the route's is."""
    with server.db.transaction() as conn:
        return met.reopen_in(conn, requester)


def left_of(server) -> list[timedelta]:
    """How long each closed record has left, by the database's time, the longest first."""
    rows = execute(server, "SELECT until - clock_timestamp() FROM ee_new_part_met_full ORDER BY until DESC")
    return [left for (left,) in rows]


def left_by_version(server) -> dict[int, timedelta]:
    rows = execute(server, "SELECT version, until - clock_timestamp() FROM ee_new_part_met_full")
    return dict(rows)


def reopens_of(server) -> list[int]:
    """The version of each reopen row, in order."""
    return sorted(version for (version,) in execute(server, "SELECT version FROM ee_new_part_met_reopened"))


def ends_of(server) -> datetime:
    [(ends,)] = execute(server, "SELECT until FROM ee_new_part_met_full")
    return ends


def valued(met: NewPartMet, requester: str, among: list[NewPart]) -> list[NewPart]:
    """Those of ``among`` the record holds a value row of for ``requester`` (the first pairs by their hash get them)."""
    return [part for part in among if requester in whom(met, place(part))]


def held_met(server, audit: Any, **options: Any) -> NewPartMet:
    """The record over ``server``'s database, ``audit`` writing its closed records' entries."""
    people = server.edition.people
    return NewPartMet(
        server.db,
        server.master.sealer(PURPOSE),
        controlling=lambda key_id, conn: people.controlling(key_id, conn=conn),
        audit=audit,
        **options,
    )


def test_a_reopened_record_counts_after_25_hours(server):
    """The addendum's A.6: a key's closed record reopened ends 25 hours later: within them Dan, behind the key, still
    needs two others for every value; after them he approves alone a value the key never met, and a value it met still
    finds him through its row."""
    assert timedelta(hours=25) == REOPENED
    people = server.edition.people
    dan, _code = server.identities.add_person("Dan Okafor", "dan@example.com")
    key, _token = server.identities.add_key("Billing CI")
    people.add_controller(key.id, dan.id, actor=BY_HAND)
    met = met_of(server, bound=3)
    meet(met, key.id, apart(7), kind="key")  # three value rows, three field rows, then closed
    ends = ends_of(server)
    assert reopen(server, met, key.id) == Reopened(ends, 6, 3, 3)  # three new values, three new fields
    [left] = left_of(server)
    assert REOPENED - MINUTE < left <= REOPENED
    [met_before, *_] = [place(part) for part in valued(met, key.id, apart(7))]
    never = place(part_no(99, field=99))

    def may(at: MetPlace) -> bool:
        """Whether Dan may approve ``at``, which Carl met too, as the record finds it now."""
        tally = Tally("t0123456789", COMPANY, CHATGPT, PROFILE, at.part, ("u_carl",), 1, (), (), 1)
        standing = {"u_carl": frozenset({"u_carl"}), key.id: frozenset({dan.id})}
        return new_parts.may_approve(dan.id, tally, {key.id}, standing, asyncio.run(met.found([at])).met(at))

    execute(server, "UPDATE ee_new_part_met_full SET until = until - interval '24 hours'")
    assert closed(met) == {key.id: frozenset({dan.id})}
    assert not may(never)  # within the 25 hours: the closed record still finds Dan for every value
    execute(server, "UPDATE ee_new_part_met_full SET until = until - interval '2 hours'")
    assert closed(met) == {}
    assert may(never)  # after them: a value the key never met, Dan approves alone
    assert whom(met, met_before) == {key.id: frozenset({dan.id})} and not may(met_before)  # one it met still finds him


def test_a_meeting_in_flight_cannot_undo_a_reopen(server):
    """A meeting that closes Ann's record holds her lock (its entry held back) while the reopen waits for it: once
    both have committed, her record ends when the reopen says, never moved back by the meeting."""
    entered, release = threading.Semaphore(0), threading.Event()

    def audit(conn: Any, requester: str) -> None:
        entered.release()
        assert release.wait(30)
        server.audit.record("server", MET_FULL, requester, {}, conn=conn)

    met = held_met(server, audit, bound=3)
    meet(met, "u_ann", apart(6))  # three value rows, three field rows: full, not closed yet
    with ThreadPoolExecutor(2) as pool:
        meeting = pool.submit(meet, met, "u_ann", [part_no(6, field=6)])
        try:
            assert entered.acquire(timeout=30)  # the meeting closes her record, holding her lock
            reopening = pool.submit(reopen, server, met, "u_ann")
            with pytest.raises(TimeoutError):
                reopening.result(timeout=1)  # the reopen waits for the meeting
        finally:
            release.set()
        meeting.result(timeout=30)
        reopened = reopening.result(timeout=30)
    sweeps_done()
    assert reopened is not None and reopened.until is not None  # the record the meeting closed
    [left] = left_of(server)
    assert REOPENED - MINUTE < left <= REOPENED  # the reopen's
    assert len(server.audit.query(action=MET_FULL)) == 1


def test_the_bounds_count_from_the_reopen_and_the_hard_cap_holds(server):
    """The addendum's A.4: after a reopen, three new values (the bound) write value rows, six live with those before
    (the hard cap), which still count for the rule; past the bound of values met since, a new value goes to its field;
    at six live value rows a new value goes to its field even after another reopen, and at six live field rows a new
    field closes the record."""
    assert HARD == HARD_TIMES * BOUND == 2 * BOUND == 2048
    met = met_of(server, bound=3)
    meet(met, "u_ann", apart(7))  # three value rows, three field rows, then closed
    assert reopen(server, met, "u_ann") is not None
    before = valued(met, "u_ann", apart(7))
    meet(met, "u_ann", apart(3, start=20))  # three new values since the reopen: value rows
    assert (rows_of(server), field_rows_of(server)) == (6, 3)
    assert len(before) == 3 and valued(met, "u_ann", before) == before  # the rows met before still count
    meet(met, "u_ann", [part_no(30, field=30)])  # past the bound of values met since the reopen: its field
    assert (rows_of(server), field_rows_of(server)) == (6, 4)
    ends = ends_of(server)
    # The bound of values reached since: reopened again, with room for no value row (six live: the hard cap) and two
    # field rows (four live).
    assert reopen(server, met, "u_ann") == Reopened(ends, 10, 0, 2)
    assert ends_of(server) == ends  # it ends within 25 hours already: left as it is
    meet(met, "u_ann", [part_no(40, field=40)])  # six live value rows, the hard cap: its field, whatever the reopen
    assert (rows_of(server), field_rows_of(server)) == (6, 5)
    meet(met, "u_ann", [part_no(41, field=41)])
    assert (rows_of(server), field_rows_of(server)) == (6, 6)
    meet(met, "u_ann", [part_no(42, field=42)])  # six live field rows, the hard cap: closed again
    assert (rows_of(server), field_rows_of(server)) == (6, 6)
    [left] = left_of(server)
    assert left > WINDOW and len(server.audit.query(action=MET_FULL)) == 2


def test_the_hard_cap_is_hard_times_the_bound(server, monkeypatch):
    """The cap is said once (``HARD_TIMES``): at one bound, a reopen leaves Ann, whose rows fill it, no room of either
    kind, and her next new part closes her record again."""
    met = met_of(server, bound=3)
    meet(met, "u_ann", apart(7))  # three value rows, three field rows, then closed
    monkeypatch.setattr(new_part_met, "HARD_TIMES", 1)
    ends = ends_of(server)
    assert reopen(server, met, "u_ann") == Reopened(ends, 6, 0, 0)
    meet(met, "u_ann", [part_no(20, field=20)])
    assert (rows_of(server), field_rows_of(server)) == (3, 3) and len(server.audit.query(action=MET_FULL)) == 2


def test_a_value_met_before_the_reopen_and_again_counts_as_met_since(server):
    """The bounds count the rows whose last meeting is at or after the reopen: a value met before it and met again is
    one of them, in the same write as new ones too."""
    met = met_of(server, bound=3)
    meet(met, "u_ann", apart(7))  # three value rows, three field rows, then closed
    assert reopen(server, met, "u_ann") is not None
    again = valued(met, "u_ann", apart(7))[:2]
    meet(met_of(server, bound=3), "u_ann", [*again, part_no(20, field=20), part_no(21, field=21)])
    # Two values met before (moved), then one new value row: the third since the reopen; the fourth goes to its field.
    assert (rows_of(server), field_rows_of(server)) == (4, 4)


def test_a_record_closed_again_after_a_reopen_says_so_again(server):
    """The addendum's A.4: a record that closes again within the 25 hours of its reopen writes ``MET_FULL`` anew and
    lasts ``WINDOW`` and a day again; past the bounds once more, it says nothing more."""
    met = met_of(server, bound=3)
    meet(met, "u_ann", apart(7))  # closed, said once
    assert reopen(server, met, "u_ann") is not None
    meet(met, "u_ann", apart(6, start=20))  # three value rows and three field rows since the reopen: full again
    assert len(server.audit.query(action=MET_FULL)) == 1
    meet(met, "u_ann", [part_no(26, field=26)])  # past both bounds met since the reopen: closed again
    entries = server.audit.query(action=MET_FULL)
    assert [(entry.actor, entry.target, entry.details) for entry in entries] == [("server", "u_ann", {})] * 2
    [left] = left_of(server)
    assert WINDOW + DAY - MINUTE < left <= WINDOW + DAY
    meet(met_of(server, bound=3), "u_ann", [part_no(27, field=27)])  # another instance's, past the bounds again
    assert len(server.audit.query(action=MET_FULL)) == 2 and closed_of(server) == 1


def test_a_key_s_record_under_two_versions_reopens_under_both(server):
    """Spec §5.6 and the addendum's A.4: a key's closed records under two versions of the master key (an instance on
    the older version closed its own) both end 25 hours after a reopen on the newer version. A reopen on an instance
    that holds only the older version cuts only the record it can find: the newer version's lasts as it was (the
    record stays closed, never opened, until every instance holds the newer version or one that does reopens it). The
    reopen is kept under the first version, which every instance holds, whichever version made it."""
    people = server.edition.people
    dan, _code = server.identities.add_person("Dan Okafor", "dan@example.com")
    key, _token = server.identities.add_key("Billing CI")
    people.add_controller(key.id, dan.id, actor=BY_HAND)
    one, two = bytes(range(32)), bytes(range(1, 33))
    before = met_of(server, Sealer([one], PURPOSE), bound=1)
    after = met_of(server, Sealer([one, two], PURPOSE), bound=1)
    meet(after, key.id, apart(3), kind="key")  # a value row, a field row, then closed under version 2
    meet(before, key.id, apart(3, start=10), kind="key")  # version 1 counts its own rows alone: closed under it too
    assert sorted(left_by_version(server)) == [1, 2]
    assert reopen(server, before, key.id) is not None  # an instance on version 1 cuts the record it can find
    left = left_by_version(server)
    assert REOPENED - MINUTE < left[1] <= REOPENED and left[2] > WINDOW
    assert reopens_of(server) == [1]
    assert reopen(server, after, key.id) is not None  # one on version 2 cuts both
    assert all(REOPENED - MINUTE < left <= REOPENED for left in left_by_version(server).values())
    assert reopens_of(server) == [1]
    assert closed(after) == {key.id: frozenset({dan.id})}  # within the 25 hours, still closed


def test_a_reopen_on_a_newer_version_is_read_on_the_older(server):
    """A reopen made by an instance that holds a newer version of the master key is kept under the first, so that an
    instance that holds only the first, during a rotation, counts Ann's bounds from it, and closes her record again,
    said again, rather than move the record the reopen cut back to 31 days and a day unsaid."""
    one, two = bytes(range(32)), bytes(range(1, 33))
    before = met_of(server, Sealer([one], PURPOSE), bound=3)
    after = met_of(server, Sealer([one, two], PURPOSE), bound=3)
    meet(before, "u_ann", apart(7))  # three value rows, three field rows, then closed, all under version 1
    assert reopen(server, after, "u_ann") is not None
    assert reopens_of(server) == [1]
    meet(before, "u_ann", apart(3, start=20))  # three new values since the reopen, as version 1 counts them too
    assert (rows_of(server), field_rows_of(server)) == (6, 3)
    [left] = left_of(server)
    assert REOPENED - MINUTE < left <= REOPENED and len(server.audit.query(action=MET_FULL)) == 1
    meet(before, "u_ann", apart(4, start=30))  # three new fields, then past both bounds met since: closed again
    [left] = left_of(server)
    assert left > WINDOW and len(server.audit.query(action=MET_FULL)) == 2


def test_nothing_to_reopen_writes_nothing(server):
    """The addendum's A.4: no closed record that lasts and neither bound reached since the last reopen: None, and
    nothing written."""
    met = met_of(server, bound=3)
    assert reopen(server, met, "u_ann") is None  # nothing met
    meet(met, "u_ann", parts(2))  # two value rows: under the bound
    assert reopen(server, met, "u_ann") is None
    assert reopens_of(server) == [] and closed_of(server) == 0
    meet(met, "u_bob", apart(7))  # Bob's record closed
    assert reopen(server, met, "u_bob") is not None
    execute(server, "UPDATE ee_new_part_met_full SET until = clock_timestamp() - interval '1 second'")  # it ended
    kept = execute(server, "SELECT who, version, at, data FROM ee_new_part_met_reopened")
    assert reopen(server, met, "u_bob") is None  # his rows were all met before the reopen
    assert execute(server, "SELECT who, version, at, data FROM ee_new_part_met_reopened") == kept
    assert server.audit.query(action=MET_REOPENED) == []  # the route writes the entry, never the record


def test_a_reopen_is_kept_31_days_then_swept(server):
    """A reopen counts for ``WINDOW``: past it, the bounds count every live row again, and the sweep deletes it."""
    met = met_of(server, bound=3)
    meet(met, "u_ann", apart(7))  # closed
    assert reopen(server, met, "u_ann") is not None
    execute(server, "UPDATE ee_new_part_met_full SET until = clock_timestamp() - interval '1 second'")
    execute(server, "UPDATE ee_new_part_met_reopened SET at = at - interval '30 days'")
    meet(met_of(server), "u_bob", [part_no(1)])  # another instance's first write sweeps: the reopen is kept
    assert reopens_of(server) == [1]
    execute(server, "UPDATE ee_new_part_met SET last = last - interval '30 days' WHERE true")
    execute(server, "UPDATE ee_new_part_met_field SET last = last - interval '30 days' WHERE true")
    execute(server, "UPDATE ee_new_part_met_reopened SET at = at - interval '2 days'")  # 32 days old: past the window
    meet(met, "u_ann", [part_no(50, field=50)])  # the rows of 30 days count again: past both bounds, closed
    assert closed(met) == {"u_ann": frozenset()}
    meet(met_of(server), "u_bob", [part_no(2)])  # another instance's first write sweeps: the reopen is gone
    assert reopens_of(server) == []


def test_a_reopen_moved_to_another_requester_counts_for_nothing(server):
    """A reopen is sealed to its requester's who: Ann's reopen moved by hand to Bob's who opens nowhere, so that Bob's
    bounds still count every live row, and his record closes."""
    sealer = server.master.sealer(PURPOSE)
    met = met_of(server, sealer, bound=3)
    meet(met, "u_ann", apart(7))  # closed
    meet(met, "u_bob", apart(6, start=10))  # three value rows, three field rows: full
    assert reopen(server, met, "u_ann") is not None
    bob = sealer.keyed_at('["who","u_bob"]', 1)
    execute(server, "UPDATE ee_new_part_met_reopened SET who = %s", (bob,))
    meet(met, "u_bob", [part_no(20, field=20)])  # past both bounds as his live rows count: closed
    assert set(closed(met)) == {"u_ann", "u_bob"}
    assert (rows_of(server), field_rows_of(server)) == (6, 6)


def _waiting_on_a_lock(server) -> bool:
    """Whether a transaction waits for an advisory lock (a requester's, the record's)."""
    [(count,)] = execute(server, "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted")
    return count > 0


def test_the_route_waits_for_a_meeting_in_flight_and_never_deadlocks(company, monkeypatch):  # noqa: F811
    """The lock order: a meeting closing Emily's record holds her lock, its entry in the administration log held
    back, while the route's change (the token's row, the license's, then her lock, then its own entry) waits for it;
    once released, both commit, and her record ends when the reopen says."""
    cluster, emily, _, _, _ = company
    record = cluster.server.edition.new_part_met
    assert record is not None
    monkeypatch.setattr(record, "_bound", 1)
    kept = {"scope": COMPANY, "destination": CHATGPT, "profile": PROFILE}
    record.meet_now(apart(2), requester=emily.id, kind="identity", **kept)  # a value row, a field row: full
    sweeps_done()
    entered, release = threading.Semaphore(0), threading.Event()
    audit = record._audit

    def held(conn: Any, requester: str) -> None:
        entered.release()
        assert release.wait(30)
        audit(conn, requester)

    monkeypatch.setattr(record, "_audit", held)
    with ThreadPoolExecutor(2) as pool:
        meeting = pool.submit(record.meet_now, [part_no(2, field=2)], requester=emily.id, kind="identity", **kept)
        try:
            assert entered.acquire(timeout=30)  # her record closed, her lock held
            answer = pool.submit(cluster.a.post, REOPEN, json={"requester": emily.id}, headers=as_admin(cluster))
            settle(lambda: _waiting_on_a_lock(cluster.server), seconds=10.0)  # the reopen waits for her lock
        finally:
            release.set()
        meeting.result(timeout=30)
        reopened = answer.result(timeout=30)
    sweeps_done()
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["reopened"] is True and reopened.json()["until"] is not None
    [left] = left_of(cluster.server)
    assert REOPENED - MINUTE < left <= REOPENED
    assert len(cluster.server.audit.query(action=MET_FULL)) == 1
    assert len(cluster.server.audit.query(action=MET_REOPENED)) == 1


def test_the_route_resolves_and_logs(company, monkeypatch):  # noqa: F811
    """The addendum's A.6: a person by e-mail and by id, an API key by name and a key since deleted by its id: each
    reopened, one entry each (the administration token its actor, the requester's id its target, the previous end and
    the live rows, nothing of a part); an e-mail or a name of nobody: 404; a name of two: 409; nothing to reopen: said,
    no entry; a dashboard session, and a request without the administration's token, are refused."""
    cluster, emily, mark, _, alice = company
    server = cluster.server
    record = server.edition.new_part_met
    assert record is not None
    monkeypatch.setattr(record, "_bound", 1)
    key, _token = server.identities.add_key("Billing CI")
    old, _token = server.identities.add_key("Old CI")
    kept = {"scope": COMPANY, "destination": CHATGPT, "profile": PROFILE}
    for requester, kind in ((emily.id, "identity"), (key.id, "key"), (old.id, "key")):
        record.meet_now(apart(3), requester=requester, kind=kind, **kept)  # a value row, a field row, closed
    sweeps_done()
    server.identities.remove(old.id)
    headers = as_admin(cluster)

    def reopened(requester: Any) -> Any:
        return cluster.a.post(REOPEN, json={"requester": requester}, headers=headers)

    expected = (
        ("Emily.Carter@acme.com", emily.id, "person", "Emily Carter"),
        (emily.id, emily.id, "person", "Emily Carter"),
        ("billing ci", key.id, "key", "Billing CI"),
        (old.id, old.id, None, None),
    )
    for count, (given, whose, kind, name) in enumerate(expected, start=1):
        answer = reopened(given)
        assert answer.status_code == 200, answer.text
        body = answer.json()
        assert (body["reopened"], body["rows"], body["new_values"], body["new_fields"]) == (True, 2, 1, 1)
        assert body["requester"] == {"id": whose, "kind": kind, "name": name}
        assert datetime.fromisoformat(body["until"]) > datetime.now(UTC)  # ISO 8601, with its offset
        entry, *before = server.audit.query(action=MET_REOPENED)
        assert len(before) == count - 1
        assert entry.actor.startswith("admin:") and entry.target == whose
        assert entry.details == {"until": body["until"], "rows": 2, "status": 200}
    # The first reopen of Emily's said when her record closed by itself, the second the end the first gave it.
    [second, first, *_] = server.audit.query(action=MET_REOPENED)[2:]
    assert datetime.fromisoformat(first.details["until"]) - datetime.fromisoformat(second.details["until"]) > DAY * 30
    assert reopened("nobody@acme.com").status_code == 404
    assert reopened("Nobody CI").status_code == 404
    assert reopened({"id": emily.id}).status_code == 400 and reopened("").status_code == 400
    assert cluster.a.post(REOPEN, json={}, headers=headers).status_code == 400
    server.identities.add_key("Twin CI")
    server.identities.add_key("twin ci")
    twins = reopened("Twin CI")
    assert twins.status_code == 409 and "Twin" not in twins.text
    nothing = reopened("alice.wong@acme.com")
    assert nothing.status_code == 200, nothing.text
    assert nothing.json() == {
        "reopened": False, "until": None, "rows": None, "new_values": None, "new_fields": None,
        "requester": {"id": alice.id, "kind": "person", "name": "Alice Wong"},
    }  # fmt: skip
    assert len(server.audit.query(action=MET_REOPENED)) == len(expected)
    # The security role's matter, done by the administration, named in the SIEM as who decides is.
    assert PERMISSIONS[MET_REOPENED] == "approvals.decide" and MET_REOPENED in ADMINISTERING
    assert cluster.a.post(REOPEN, json={"requester": emily.id}).status_code == 401  # no administration token
    company_session(cluster, mark, "sso")  # the security team's own dashboard has no such route
    assert cluster.a.post(f"{API}/ee/approvals/met/reopen", json={"requester": emily.id}, headers=UI).status_code in (
        404,
        405,
    )
    assert len(server.audit.query(action=MET_REOPENED)) == len(expected)


def test_a_reopen_names_a_person_scim_manages_by_their_id(company, monkeypatch):  # noqa: F811
    """The re-review's R2, for the reopen: Emily, handed to SCIM, is named by her id alone, since a SCIM token sets her
    e-mail and user name and a leaked one could move them to an impostor account. By either, the route refuses (409,
    naming no id), reopens nothing and writes no entry; by her id, her record reopens."""
    cluster, emily, _, _, _ = company
    server = cluster.server
    record = server.edition.new_part_met
    assert record is not None
    monkeypatch.setattr(record, "_bound", 1)
    cluster.people.link(emily.id, source="scim", user_name="emily.carter", scim_managed=True, actor=BY_HAND)
    record.meet_now(apart(3), requester=emily.id, kind="identity", scope=COMPANY, destination=CHATGPT, profile=PROFILE)
    sweeps_done()
    ends = ends_of(server)
    for named in ("Emily.Carter@acme.com", "EMILY.CARTER"):
        refused = cluster.a.post(REOPEN, json={"requester": named}, headers=as_admin(cluster))
        assert refused.status_code == 409 and "by their id" in refused.json()["error"], refused.text
        assert "SCIM" in refused.json()["error"] and emily.id not in refused.text
    assert ends_of(server) == ends and reopens_of(server) == []
    assert server.audit.query(action=MET_REOPENED) == []
    by_id = cluster.a.post(REOPEN, json={"requester": emily.id}, headers=as_admin(cluster))
    assert by_id.status_code == 200 and by_id.json()["reopened"] is True, by_id.text
    assert len(server.audit.query(action=MET_REOPENED)) == 1
