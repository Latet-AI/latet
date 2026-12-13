"""What a company approval keeps of its decision's inputs (``ApprovedPart.weighed``, ruling 21 of
``notes/drift-and-minors-rulings.md``) is kept apart from its record: the approvals are read at every refresh, and the
inputs only by the security team's Renew, which weighs the requesters' rule on them. Emily asks; Mark and Daniel are
security (the ``company`` fixture of ``test_routes.py``)."""

from __future__ import annotations

import functools
import gc
import logging
import time
from dataclasses import replace
from typing import Any

import pytest

from latet.gateway import approved_parts
from latet.gateway.approved_parts import ApprovedPart, Weighed, WeighedApart, approval_id, weighed_text
from latet.gateway.declared_parts import Declared

from ..people.server_support import BY_HAND, SERVER_TESTS
from .test_met_rule_routes import Z, between_the_reads
from .test_new_parts_company import PROFILE, on_a
from .test_new_parts_renew import approved_by, held_back, kept, refused, renew, renewable_rows, renewals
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
    record holds any id in clear, and the record, opened, names the inputs by their digest alone. Daniel's renewal reads
    the decision's inputs and seals them again, padded as before: the very same text, under the same digest."""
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
    assert (emily.id, frozenset({emily.id})) in weighed.people and weighed_text(weighed) == text.rstrip(" ")
    assert renew(cluster, daniel, approval).status_code == 200
    again = column(cluster, approval)
    assert again is not None and again != kept  # sealed anew
    assert sealer.open(again, f"new-parts-weighed:company:{approval}").decode() == text
    assert on_a(cluster, _refreshed, cluster.server)[0].weighed == row.weighed  # the record names the same digest


def _another(text: str) -> str:
    """Other inputs than those of ``text`` (as opened: padded): whom its first requester stands for is changed."""
    weighed = approved_parts.weighed_opened(text, WeighedApart(approved_parts._digest(text.rstrip(" "))))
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


def test_the_kept_inputs_are_bound_to_their_approval_s_id(company):  # noqa: F811
    """Two approvals keep the very same inputs (the same text, so the same digest in their records). Someone with the
    database alone puts the column of one in the other's: it does not open there, since it is sealed for its own
    approval's id, and nobody renews the approval (409 ``not-renewable``, nothing written); put back, it renews."""
    cluster, emily, mark, daniel, _ = company
    approval = approved_by(cluster, mark, held_back(cluster, emily.id))
    one, other = copies(cluster, approval, 2, 3)
    assert kept(cluster, one).weighed == kept(cluster, other).weighed  # the same digest: only the id tells them apart
    own = column(cluster, one)
    written(cluster, one, column(cluster, other))
    refused(renew(cluster, daniel, one), 409, "not-renewable")
    assert renewals(cluster) == []
    written(cluster, one, own)
    assert renew(cluster, daniel, one).status_code == 200


def test_kept_inputs_the_database_cannot_give_answer_503(company, monkeypatch):  # noqa: F811
    """The company's store fails as the renewal reads what the decision weighed: 503 ``unread``, nothing written, the
    column as it was."""
    cluster, emily, mark, daniel, _ = company
    approval = approved_by(cluster, mark, held_back(cluster, emily.id))
    own = column(cluster, approval)
    store = cluster.server.edition.new_parts.backend
    failing = replace(store.statements, weighed="SELECT no_such_column FROM ee_approved_parts WHERE approval = %s")
    monkeypatch.setattr(store, "statements", failing)
    refused(renew(cluster, daniel, approval), 503, "unread")
    assert renewals(cluster) == [] and column(cluster, approval) == own


def test_an_approval_pruned_between_the_list_and_the_read_is_not_found(company, monkeypatch):  # noqa: F811
    """The approval is gone from the company's store (pruned by another instance) after the renewal found it in the
    index and before it read what its decision weighed: 404, as for any approval no longer kept, nothing written."""
    cluster, emily, mark, daniel, _ = company
    approval = approved_by(cluster, mark, held_back(cluster, emily.id))
    store = cluster.server.edition.new_parts.backend
    read = store._weighed

    def pruned_first(gone: str, *args: Any) -> Any:
        with cluster.server.db.transaction() as conn:
            conn.execute("DELETE FROM ee_approved_parts WHERE approval = %s", (gone,))
            conn.execute("DELETE FROM ee_new_part_counters WHERE id = %s", (gone,))
        return read(gone, *args)

    monkeypatch.setattr(store, "_weighed", pruned_first)
    answer = renew(cluster, daniel, approval)
    assert answer.status_code == 404, answer.text
    assert renewals(cluster) == []


def test_the_write_renews_only_the_inputs_the_renewal_weighed(company, monkeypatch):  # noqa: F811
    """Between the renewal's read of what the decision weighed and its write, the approval is written again with other
    inputs (no path of this version does so: a later one might). The write finds a record that names other inputs than
    those the rule was weighed on: 409 ``not-renewable``, nothing written."""
    cluster, emily, mark, daniel, _ = company
    approval = approved_by(cluster, mark, held_back(cluster, emily.id))
    store = cluster.server.edition.new_parts.backend
    before = kept(cluster, approval).weighed

    def rewritten() -> None:
        store._change(approval, lambda row, _now: replace(row, weighed=inputs(3)), lambda *_: None, None)

    between_the_reads(monkeypatch, rewritten)
    refused(renew(cluster, daniel, approval), 409, "not-renewable")
    assert renewals(cluster) == []
    after = kept(cluster, approval).weighed
    assert type(after) is WeighedApart and after != before  # the write moved, the renewal did not


def _changed(cluster, store, approval: str, how: str) -> None:
    if how == "revoke":
        on_a(cluster, functools.partial(store.set_state, actor=BY_HAND), approval, "revoked")
    elif how == "refuse for oneself":
        on_a(cluster, store.refuse_for, approval, "u_aaaaaaaaaa")
    else:
        known = Declared(PROFILE, "chatgpt", "member", Z.place, "z1", "0.17.1")
        on_a(cluster, functools.partial(store.declare, actor=BY_HAND), [known])


@pytest.mark.parametrize("how", ["revoke", "refuse for oneself", "declare"])
def test_every_later_write_leaves_the_kept_inputs_as_they_are(company, how):  # noqa: F811
    """A revoke, a refusal for oneself and a declaration by a release write the approval again: what its decision
    weighed stays in its column, byte for byte, and its record still names it."""
    cluster, emily, mark, _, _ = company
    approval = approved_by(cluster, mark, held_back(cluster, emily.id, part=Z))
    own = column(cluster, approval)
    digest = kept(cluster, approval).weighed
    _changed(cluster, cluster.server.edition.new_parts.backend, approval, how)
    row = kept(cluster, approval)
    assert (row.state, row.refused_by) != ("active", frozenset())  # written again
    assert column(cluster, approval) == own and row.weighed == digest


def opened(cluster, approval: str) -> bytes:
    """The column of ``approval``, opened as the company's store opens it (the test holds the master key)."""
    sealed = column(cluster, approval)
    assert sealed is not None
    return cluster.server.master.sealer(b"new-parts").open(sealed, f"new-parts-weighed:company:{approval}")


def sealed_as(cluster, approval: str, text: bytes) -> None:
    """The column of ``approval`` sealed by hand for that approval, as an older build sealed it (``text``)."""
    sealer = cluster.server.master.sealer(b"new-parts")
    written(cluster, approval, sealer.seal(text, f"new-parts-weighed:company:{approval}"))


def test_the_kept_inputs_fill_one_size(company):  # noqa: F811
    """The column's length does not tell how many people met a part: inputs of one person, of 200, of 300 and of 1,024
    (2,048 identities, the bound) are each sealed padded to 256 KiB, and each renews as the decision weighed."""
    cluster, emily, mark, daniel, _ = company
    approval = approved_by(cluster, mark, held_back(cluster, emily.id))
    others = [copies(cluster, approval, 1, people)[0] for people in (1, 200, 300, 1_024)]
    assert {len(column(cluster, one) or b"") for one in (approval, *others)} == {len(column(cluster, approval) or b"")}
    for one in (approval, *others):
        assert len(opened(cluster, one)) == approved_parts.WEIGHED_SIZE == 262_144
    for one in (approval, others[-1]):
        assert renew(cluster, daniel, one).status_code == 200
        assert len(opened(cluster, one)) == approved_parts.WEIGHED_SIZE


@pytest.mark.parametrize("before", ["bare (0.18.0)", "at 16 KiB"])
def test_a_column_sealed_before_reads_and_its_renewal_seals_it_at_256_kib(company, before):  # noqa: F811
    """A column sealed bare by 0.18.0, or padded to 16 KiB by a build before the one size, still reads: Daniel renews
    the approval, and the renewal seals the very same text again padded to 256 KiB, so that its length tells no more
    than any other's. The record still names the inputs by the same digest; a second renewal reads them so."""
    cluster, emily, mark, daniel, _ = company
    approval = approved_by(cluster, mark, held_back(cluster, emily.id))
    bare = opened(cluster, approval).rstrip(b" ")
    digest = kept(cluster, approval).weighed
    sealed_as(cluster, approval, bare if before.startswith("bare") else bare + b" " * (16_384 - len(bare)))
    assert renew(cluster, daniel, approval).status_code == 200
    assert opened(cluster, approval) == approved_parts.weighed_padded(bare.decode())
    assert kept(cluster, approval).weighed == digest
    assert renew(cluster, daniel, approval).status_code == 200
    assert [entry.details["approval"] for entry in renewals(cluster)] == [approval, approval]


@pytest.mark.parametrize("spaces", [16_383, 16_385, 262_143, 2 * 262_144])
def test_a_column_padded_otherwise_than_exactly_renews_nothing(company, spaces):  # noqa: F811
    """The decision's very text, sealed for its own approval but padded otherwise than exactly to a size Latet seals
    it at (one space short or over, or twice the size): nobody renews the approval (409 ``not-renewable``), nothing
    written, the column as it was."""
    cluster, emily, mark, daniel, _ = company
    approval = approved_by(cluster, mark, held_back(cluster, emily.id))
    bare = opened(cluster, approval).rstrip(b" ")
    sealed_as(cluster, approval, bare + b" " * (spaces - len(bare)))
    wrong = column(cluster, approval)
    refused(renew(cluster, daniel, approval), 409, "not-renewable")
    assert renewals(cluster) == [] and column(cluster, approval) == wrong


def test_unreadable_kept_inputs_are_logged_with_their_approval(company, caplog):  # noqa: F811
    """Kept inputs that do not open (a sign that someone changed the database) are logged with the approval's id, so
    that its row can be found; never with what they hold."""
    cluster, emily, mark, daniel, _ = company
    approval = approved_by(cluster, mark, held_back(cluster, emily.id))
    written(cluster, approval, b"not sealed")
    with caplog.at_level(logging.WARNING):
        refused(renew(cluster, daniel, approval), 409, "not-renewable")
    assert any(approval in record.getMessage() for record in caplog.records), caplog.text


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
