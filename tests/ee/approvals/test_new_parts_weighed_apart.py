"""What a company approval keeps of its decision's inputs (``ApprovedPart.weighed``, ruling 21 of
``notes/drift-and-minors-rulings.md``) is kept apart from its record: the approvals are read at every refresh, and the
inputs only by the security team's Renew, which weighs the requesters' rule on them. Emily asks; Mark and Daniel are
security (the ``company`` fixture of ``test_routes.py``)."""

from __future__ import annotations

import gc
import time
from dataclasses import replace
from typing import Any

import pytest

from latet.gateway import approved_parts
from latet.gateway.approved_parts import ApprovedPart, Weighed, WeighedApart, approval_id, weighed_text

from ..people.server_support import SERVER_TESTS
from .test_new_parts_company import on_a
from .test_new_parts_renew import approved_by, held_back, renew, renewable_rows, renewals
from .test_routes import company  # noqa: F401 - the fixture: Emily asks, Mark and Daniel are security, Alice audits

pytestmark = SERVER_TESTS


def inputs(identities: int) -> Weighed:
    """Inputs of the requesters' rule as a part met by ``identities`` people keeps them: each in ``people`` standing
    for themselves, and each in the record's ``met`` with themselves behind it (``2 * identities`` kept in all)."""
    met = tuple((f"u_m{n:09d}", frozenset({f"u_m{n:09d}"})) for n in range(identities))
    return Weighed(people=met, met=met)


async def _copies(server, approval: str, count: int, identities: int) -> list[str]:
    """``count`` copies of the company's approval ``approval``, each keeping ``inputs(identities)``, written through
    the company's store: their ids."""
    parts = server.edition.new_parts
    await parts.refresh()
    row = parts.approved.get(approval)
    assert row is not None
    made = [replace(row, id=approval_id(), weighed=inputs(identities)) for _ in range(count)]
    await parts.backend.write_approvals(made)
    return [one.id for one in made]


def copies(cluster, approval: str, count: int, identities: int) -> list[str]:
    return on_a(cluster, _copies, cluster.server, approval, count, identities)


def counted_parses(monkeypatch) -> list[int]:
    """Each list of kept inputs read from a record (``approved_parts._weighs_from``), counted."""
    parse = approved_parts._weighs_from
    counted: list[int] = []

    def counting(value: object) -> Any:
        counted.append(1)
        return parse(value)

    monkeypatch.setattr(approved_parts, "_weighs_from", counting)
    return counted


async def _refreshed(server) -> list[ApprovedPart]:
    parts = server.edition.new_parts
    await parts.refresh()
    rows, _counter = await parts.backend.load()
    return rows


def test_the_approvals_are_read_without_their_kept_inputs(company, monkeypatch):  # noqa: F811
    """Mark approves Emily's card, and 8 approvals more each keep the inputs of a part a thousand people met. A refresh
    of the approvals, and a read of the company's store, read none of their kept inputs (each list of them would be
    counted): the index holds what says whether each can be renewed, never the inputs. Daniel, who never met the part,
    renews one of them: its inputs are read then, for that renewal alone, and the rule passes on them."""
    cluster, emily, mark, daniel, _ = company
    approval = approved_by(cluster, mark, held_back(cluster, emily.id))
    made = copies(cluster, approval, 8, 1_000)
    parsed = counted_parses(monkeypatch)
    rows = on_a(cluster, _refreshed, cluster.server)
    assert len(rows) == 9 and parsed == []
    assert all(approved_parts.renewable(row) for row in rows)
    assert all(type(row.weighed) is not Weighed for row in rows)  # never the inputs themselves
    answer = renew(cluster, daniel, made[0])
    assert answer.status_code == 200, answer.text
    assert [entry.details["approval"] for entry in renewals(cluster)] == [made[0]]
    assert 0 < len(parsed) <= 4  # people, met, fields, closed: one approval's lists, once


def column(cluster, approval: str) -> bytes | None:
    """What the company's store keeps apart of ``approval``'s decision, as its column holds it."""
    with cluster.server.db.transaction() as conn:
        row = conn.execute("SELECT weighed FROM ee_approved_parts WHERE approval = %s", (approval,)).fetchone()
    assert row is not None
    return None if row[0] is None else bytes(row[0])


def written(cluster, approval: str, value: bytes | None) -> None:
    """The column of ``approval`` set by hand, as someone with the database alone could set it."""
    with cluster.server.db.transaction() as conn:
        conn.execute("UPDATE ee_approved_parts SET weighed = %s WHERE approval = %s", (value, approval))


def data(cluster, approval: str) -> bytes:
    with cluster.server.db.transaction() as conn:
        row = conn.execute("SELECT data FROM ee_approved_parts WHERE approval = %s", (approval,)).fetchone()
    assert row is not None
    return bytes(row[0])


def test_the_kept_inputs_are_sealed_apart_and_named_by_their_digest(company):  # noqa: F811
    """What Mark's decision weighed is kept in its approval's own column, sealed: neither it nor the approval's sealed
    record holds any id in clear, and the record, opened, names the inputs by their digest alone. A later write of the
    approval (Daniel's renewal) leaves the column as it is, and the inputs the renewal read are the decision's."""
    cluster, emily, mark, daniel, _ = company
    approval = approved_by(cluster, mark, held_back(cluster, emily.id))
    kept = column(cluster, approval)
    assert kept is not None
    for one in (emily.id, mark.id, daniel.id):
        assert one.encode() not in kept and one.encode() not in data(cluster, approval)
    sealer = cluster.server.master.sealer(b"new-parts")
    text = sealer.open(kept, f"new-parts-weighed:company:{approval}").decode()
    row = on_a(cluster, _refreshed, cluster.server)[0]
    assert type(row.weighed) is WeighedApart and not row.weighed.overflowed
    weighed = approved_parts.weighed_opened(text, row.weighed)
    assert (emily.id, frozenset({emily.id})) in weighed.people and weighed_text(weighed) == text
    assert renew(cluster, daniel, approval).status_code == 200
    assert column(cluster, approval) == kept


def _another(text: str) -> str:
    """Other inputs than those of ``text``: whom its first requester stands for is changed."""
    weighed = approved_parts.weighed_opened(text, WeighedApart(approved_parts._digest(text)))
    (one, _whom), *rest = weighed.people
    return weighed_text(replace(weighed, people=((one, frozenset({"u_someoneelse"})), *rest)))


@pytest.mark.parametrize("how", ["none", "another approval's", "another text", "not sealed"])
def test_kept_inputs_that_do_not_read_as_the_record_names_them_renew_nothing(company, how):  # noqa: F811
    """Someone with the database alone changes what an approval keeps apart: removes it, puts another approval's there,
    puts other inputs sealed for this very approval (they cannot without the master key: the test can), or bytes that
    were never sealed. The approval is still listed as renewable (its record says it keeps them, and the list reads
    no inputs), but nobody renews it: 409 ``not-renewable``, nothing written."""
    cluster, emily, mark, daniel, _ = company
    approval = approved_by(cluster, mark, held_back(cluster, emily.id))
    other = copies(cluster, approval, 1, 3)[0]
    sealer = cluster.server.master.sealer(b"new-parts")
    aad = f"new-parts-weighed:company:{approval}"
    kept = column(cluster, approval)
    assert kept is not None
    changed = {
        "none": None,
        "another approval's": column(cluster, other),
        "another text": sealer.seal(_another(sealer.open(kept, aad).decode()).encode(), aad),
        "not sealed": sealer.open(kept, aad),
    }[how]
    written(cluster, approval, changed)
    assert renewable_rows(cluster, daniel)[approval] is True
    answer = renew(cluster, daniel, approval)
    assert answer.status_code == 409 and answer.json()["code"] == "not-renewable", answer.text
    assert renewals(cluster) == []
    written(cluster, approval, kept)  # as it was: renewed
    assert renew(cluster, daniel, approval).status_code == 200


async def _timed_refreshes(server, approval: str) -> float:
    """The shortest of three refreshes of the company's approvals, each after a write that moved its counter (a
    renewal by hand), the collector off while they are timed."""
    parts = server.edition.new_parts
    took = []
    collecting = gc.isenabled()
    gc.collect()
    gc.disable()
    try:
        for _ in range(3):
            row = parts.approved.get(approval)
            assert row is not None
            await parts.backend.renew(approval, row.ends, actor="tests")
            started = time.perf_counter()
            assert await parts.refresh()
            took.append(time.perf_counter() - started)
    finally:
        if collecting:
            gc.enable()
    return min(took)


@pytest.mark.timing
def test_a_refresh_costs_about_the_same_whatever_inputs_the_approvals_keep(company):  # noqa: F811
    """The measure of the release report, smaller: 64 approvals keeping one person each are read again, then those and
    63 more, each keeping the inputs of a part a thousand people met, within a few times that (when each refresh read
    every approval's inputs whole, 64 such took 540 ms, against about 10 ms)."""
    cluster, emily, mark, _, _ = company
    approval = approved_by(cluster, mark, held_back(cluster, emily.id))
    copies(cluster, approval, 63, 1)
    small = on_a(cluster, _timed_refreshes, cluster.server, approval)
    copies(cluster, approval, 63, 1_000)
    large = on_a(cluster, _timed_refreshes, cluster.server, approval)
    assert large < 4 * small + 0.02, (large, small)
