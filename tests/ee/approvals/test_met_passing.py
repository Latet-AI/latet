"""A request let through by an approval of the requester's own is in the record of who met each company field (the
addendum's A.3 of ``notes/company-met-record-design.md``): before it leaves, each part such an approval admitted is
recorded under the scope the company's card of it would have, by its value, or by its field where the approval is of
any text, and a key's with whoever controls it; a part a company approval admitted is not. So a decider who sent a
value under an approval of their own is among its requesters when the company's card of it comes to them. A person's
meeting the instance remembers writes nothing; a record that fails never stops the send; one requester's flood waits
behind itself, never in front of another's request. Emily asks; Mark and Daniel are security; Alice audits (the
``company`` fixture of ``test_routes.py``)."""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import threading
from collections.abc import Mapping
from typing import Any

from latet.ee.new_part_met import MetPlace, NewPartMet
from latet.gateway.approved_parts import PartsScope
from latet.gateway.new_parts import NewPart

from ...server.test_new_parts_space import provider
from ..events.servers import company_session
from ..people.server_support import API, BY_HAND, SERVER_TESTS, UI, add_person, settle
from .test_met_rule_routes import blocked, waits
from .test_new_part_met import Counted, sweeps_done
from .test_new_parts_company import (
    APPROVED,
    CHATGPT,
    EFFORT,
    PROFILE,
    _parts_of,
    _who_decides,
    a_key,
    asking,
    codex,
    decide,
    flagged,
    listed,
    machine,
    on_a,
    waited,
)
from .test_routes import company  # noqa: F401 - the fixture: Emily asks, Mark and Daniel are security, Alice audits

pytestmark = SERVER_TESTS
COMPANY = PartsScope("company", "")


def flag(shown: str) -> NewPart:
    """Codex's new field ``x_flag`` (``flagged``) with the value ``shown``, as a request carries it."""
    return NewPart("member", "/x_flag", "", "string", shown, len(shown), "member")


def record_of(cluster) -> NewPartMet:
    """The first instance's record of who met each company field (the edition's)."""
    record = cluster.server.edition.new_part_met
    assert record is not None
    return record


def met_by(cluster, part: NewPart = EFFORT) -> Mapping[str, frozenset[str]]:
    """Who met ``part`` (Codex's new reasoning effort, by default) at ChatGPT's backend, by its value, in the company's
    scope, each with who stood behind them, as the edition's record finds them."""
    place = MetPlace(COMPANY, CHATGPT, PROFILE, part)
    return asyncio.run(record_of(cluster).found([place])).met(place).requesters


def kept_by_field(cluster, part: NewPart) -> Mapping[str, frozenset[str]]:
    """Whom the edition's record keeps by the field of ``part`` alone, in the company's scope."""
    place = MetPlace(COMPANY, CHATGPT, PROFILE, part)
    return asyncio.run(record_of(cluster).found([place])).met(place).fields


def rows_of(cluster) -> tuple[int, int]:
    """How many value rows and field rows the record holds."""
    with cluster.server.db.connection() as conn:
        [(values,)] = conn.execute("SELECT count(*) FROM ee_new_part_met").fetchall()
        [(fields,)] = conn.execute("SELECT count(*) FROM ee_new_part_met_field").fetchall()
    return values, fields


def deciding_their_own(cluster, monkeypatch, *people: Any) -> None:
    """``people``'s cards go to themselves (each decides their own, central approvals not applying to them), everyone
    else's as the company says (the security team's here), on every instance."""
    ids = {person.id for person in people}
    for server in cluster.servers:
        real = server.edition.parts_go_to

        def routed(identity: Any, _real: Any = real) -> Any:
            return "self" if identity is not None and identity.id in ids else _real(identity)

        monkeypatch.setattr(server.edition, "parts_go_to", routed)


async def _opened(server, identity_id: str, part: NewPart) -> str:
    space = await _parts_of(server, identity_id)
    found, card = await space.cards.blocked(
        [part], requester=identity_id, scope=space.scope_of(identity_id), destination=CHATGPT, profile=PROFILE,
        label="Codex",
    )  # fmt: skip
    assert found == "waiting" and card is not None
    return card


def opened(cluster, identity_id: str, part: NewPart) -> str:
    """A card of ``identity_id``'s own (a person's or an API key's) of ``part`` at ChatGPT's backend, opened in their
    space's book as before the record: no meeting of theirs is in it. Its id."""
    return on_a(cluster, _opened, cluster.server, identity_id, part)


def approved_for_themselves(cluster, person: Any, card: str, **body: Any) -> None:
    """``person`` approves a card of their own from their dashboard (``any_text`` as ``body`` says)."""
    company_session(cluster, person, "code")
    done = cluster.a.post(f"{API}/new-parts/{card}", json={"action": "approve", **body}, headers=UI)
    assert done.status_code == 200 and done.json()["state"] == "approved", done.text


def company_approvals(cluster) -> list[Any]:
    """The approvals for the whole company in the administration log."""
    return [entry for entry in cluster.server.audit.query(action=APPROVED) if entry.details["scope"] == "company"]


def test_mark_s_own_approval_records_his_requests(company, monkeypatch):  # noqa: F811
    """The addendum's A.3 example: Mark is security, but his own cards go to himself. He approves Codex's new value for
    himself, and his request carrying it passes: the record holds him for that value, under the company's scope, before
    it left. Emily's request with it waits for the security team; Mark is among its requesters, so he may not approve it
    for everyone with her alone (403 ``requesters``), and may once Bob and Alice met it too."""
    cluster, emily, mark, _, alice = company
    sent = provider(monkeypatch)
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    deciding_their_own(cluster, monkeypatch, mark)
    his, hers = machine(cluster, mark), machine(cluster, emily)
    asking(cluster, mark)
    asking(cluster, emily)
    approved_for_themselves(cluster, mark, opened(cluster, mark.id, EFFORT))
    assert met_by(cluster) == {}
    assert codex(cluster, his).status_code == 200 and len(sent) == 1
    assert met_by(cluster) == {mark.id: frozenset()}
    waited(codex(cluster, hers))
    [card] = listed(cluster, mark)
    assert card["parts"][0]["may_approve"] is False and card["parts"][0]["people"] == 1
    refused = decide(cluster, mark, card["id"])
    assert refused.status_code == 403 and refused.json()["code"] == "requesters", refused.text
    assert company_approvals(cluster) == []
    for other in (bob, alice):
        assert waits(blocked(cluster, other.id, EFFORT)) == card["id"]
    done = decide(cluster, mark, card["id"])
    assert done.status_code == 200 and done.json()["state"] == "approved", done.text
    assert len(company_approvals(cluster)) == 1


def test_a_key_s_request_let_through_by_its_controllers_approval_is_recorded(company, monkeypatch):  # noqa: F811
    """A key whose cards go to its controllers, Mark controlling it: he approves Codex's new value for the key, and the
    key's request carrying it passes: the record holds the key for that value, under the company's scope, Mark behind
    it."""
    cluster, _, mark, _, _ = company
    sent = provider(monkeypatch)
    _who_decides(cluster, "self")
    key, secret = a_key(cluster)
    cluster.people.add_controller(key.id, mark.id, actor=BY_HAND)
    directory = cluster.server.edition.approvals.directory
    settle(lambda: [found.id for found in directory.controlled(mark.id)] == [key.id])
    done = decide(cluster, mark, opened(cluster, key.id, EFFORT))
    assert done.status_code == 200 and done.json()["state"] == "approved", done.text
    assert met_by(cluster) == {}
    assert codex(cluster, secret).status_code == 200 and len(sent) == 1
    assert met_by(cluster) == {key.id: frozenset({mark.id})}


async def _passed_each(server, identity_id: str, values: list[str]) -> None:
    space = await _parts_of(server, identity_id)
    where = {"requester": identity_id, "destination": CHATGPT, "profile": PROFILE}
    for shown in values:
        admission = space.admission([flag(shown)], now=space.now(), **where)
        assert admission.missing == () and len(admission.admitted) == 1
        await space.passed(admission, **where)


def test_an_any_text_approval_of_one_s_own_writes_one_field_row(company, monkeypatch):  # noqa: F811
    """Review Focus 4: Mark approves a new field of his own as any text. His requests with other values there pass, and
    so do 2,000 more values through his space: the record keeps the field for him, one field row and no value row,
    written once (the instance remembers the field, and asks nothing of the database for the others)."""
    cluster, _, mark, _, _ = company
    sent = provider(monkeypatch)
    deciding_their_own(cluster, monkeypatch, mark)
    token = machine(cluster, mark)
    asking(cluster, mark)
    approved_for_themselves(cluster, mark, opened(cluster, mark.id, flag("ab12cd34")), any_text=[0])
    record = record_of(cluster)
    counted = Counted(record._db)
    monkeypatch.setattr(record, "_db", counted)
    assert flagged(cluster, token, "turn-1").status_code == 200
    sweeps_done()
    written = counted.transactions
    assert written >= 1 and rows_of(cluster) == (0, 1)
    assert flagged(cluster, token, "turn-2").status_code == 200 and len(sent) == 2
    on_a(cluster, _passed_each, cluster.server, mark.id, [f"turn-{n}" for n in range(3, 2_003)])
    assert counted.transactions == written and rows_of(cluster) == (0, 1)
    assert kept_by_field(cluster, flag("never-sent")) == {mark.id: frozenset()}
    assert met_by(cluster, flag("turn-1")) == {}


def test_a_company_approval_writes_nothing(company, monkeypatch):  # noqa: F811
    """A part a company approval admitted is not recorded: everyone may send it. Emily's request held back is, and once
    Daniel approves it for everyone, her request and Bob's pass and ask nothing of the record: Bob, who never met it held
    back, is not in it."""
    cluster, emily, _, daniel, _ = company
    sent = provider(monkeypatch)
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    hers, his = machine(cluster, emily), machine(cluster, bob)
    asking(cluster, emily)
    asking(cluster, bob)
    waited(codex(cluster, hers))
    [card] = listed(cluster, daniel)
    assert decide(cluster, daniel, card["id"]).status_code == 200
    sweeps_done()
    record = record_of(cluster)
    counted = Counted(record._db)
    monkeypatch.setattr(record, "_db", counted)
    for token in (hers, his):
        assert codex(cluster, token).status_code == 200
    assert len(sent) == 2 and counted.transactions == 0
    assert met_by(cluster) == {emily.id: frozenset()}


def test_the_same_value_twice_in_a_day_writes_once(company, monkeypatch):  # noqa: F811
    """Spec §5.2 on the passing path: Mark's second request with the value his own approval lets through, within a day
    of the first, asks nothing of the database (the instance remembers the pair, read on the event loop)."""
    cluster, _, mark, _, _ = company
    sent = provider(monkeypatch)
    deciding_their_own(cluster, monkeypatch, mark)
    token = machine(cluster, mark)
    asking(cluster, mark)
    approved_for_themselves(cluster, mark, opened(cluster, mark.id, EFFORT))
    record = record_of(cluster)
    counted = Counted(record._db)
    monkeypatch.setattr(record, "_db", counted)
    assert codex(cluster, token).status_code == 200
    sweeps_done()
    written = counted.transactions
    assert written >= 1
    assert codex(cluster, token).status_code == 200 and len(sent) == 2
    assert counted.transactions == written
    assert met_by(cluster) == {mark.id: frozenset()}


def test_a_passing_record_that_fails_still_sends(company, monkeypatch, caplog):  # noqa: F811
    """Review Focus 1: the record's write fails (its words naming Mark and the value): Mark's request his own approval
    lets through is sent all the same, and the log says so once, by the error's type alone. That meeting is lost."""
    caplog.set_level(logging.WARNING)
    cluster, _, mark, _, _ = company
    sent = provider(monkeypatch)
    deciding_their_own(cluster, monkeypatch, mark)
    token = machine(cluster, mark)
    asking(cluster, mark)
    approved_for_themselves(cluster, mark, opened(cluster, mark.id, EFFORT))
    record = record_of(cluster)

    def failing(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError(f"{mark.id} ultra")

    monkeypatch.setattr(record, "_write", failing)
    caplog.clear()
    assert codex(cluster, token).status_code == 200 and len(sent) == 1
    said = [
        line.getMessage()
        for line in caplog.records
        if line.name in ("latet.ee.new_part_met", "latet.gateway.parts_service")
    ]
    assert said == ["the record of who met a new part could not be written (RuntimeError)"]
    assert mark.id not in caplog.text and "ultra" not in caplog.text
    assert met_by(cluster) == {}


def test_a_key_s_request_whose_controllers_cannot_be_read_still_sends(company, monkeypatch, caplog):  # noqa: F811
    """A key whose cards go to its controllers, Mark controlling it, its request let through by his approval: who
    controls it cannot be read (``controlling_now``, its words naming the key). The request is sent all the same, and
    the log says so once, by the error's type alone. That meeting is lost."""
    caplog.set_level(logging.WARNING)
    cluster, _, mark, _, _ = company
    sent = provider(monkeypatch)
    _who_decides(cluster, "self")
    key, secret = a_key(cluster)
    cluster.people.add_controller(key.id, mark.id, actor=BY_HAND)
    directory = cluster.server.edition.approvals.directory
    settle(lambda: [found.id for found in directory.controlled(mark.id)] == [key.id])
    done = decide(cluster, mark, opened(cluster, key.id, EFFORT))
    assert done.status_code == 200 and done.json()["state"] == "approved", done.text
    record = record_of(cluster)

    def unreadable(key_id: str) -> set[str]:
        raise LookupError(f"{key_id} ultra")

    monkeypatch.setattr(record, "_controlling_now", unreadable)
    caplog.clear()
    assert codex(cluster, secret).status_code == 200 and len(sent) == 1
    said = [
        line.getMessage()
        for line in caplog.records
        if line.name in ("latet.ee.new_part_met", "latet.gateway.parts_service")
    ]
    assert said == ["the record of who met a new part could not be written (LookupError)"]
    assert key.id not in caplog.text and "ultra" not in caplog.text
    assert met_by(cluster) == {}


async def _flooded(record: NewPartMet, requester: str, count: int) -> None:
    await asyncio.gather(
        *(
            record.passed(
                [dataclasses.replace(EFFORT, shown=f"flood-{n}")], [], requester=requester, kind="identity",
                scope=COMPANY, destination=CHATGPT, profile=PROFILE,
            )
            for n in range(count)
        )
    )  # fmt: skip


def test_one_requester_s_flood_does_not_delay_another_s(company, monkeypatch):  # noqa: F811
    """Review Focus 2: eight of Mark's passing requests at once, each with a value of its own, his first write held:
    his meetings run one at a time (one of the passing threads busy), so Emily's request her own approval lets through
    is recorded and sent meanwhile; once Mark's write is let go, each of his values is recorded."""
    cluster, emily, mark, _, _ = company
    sent = provider(monkeypatch)
    _who_decides(cluster, "self")
    token = machine(cluster, emily)
    asking(cluster, emily)
    approved_for_themselves(cluster, emily, opened(cluster, emily.id, EFFORT))
    record = record_of(cluster)
    entered, release = threading.Semaphore(0), threading.Event()
    real = record._write

    def held(requester: str, *args: Any, **kwargs: Any) -> None:
        if requester == mark.id:
            entered.release()
            assert release.wait(30)
        real(requester, *args, **kwargs)

    monkeypatch.setattr(record, "_write", held)
    flood = cluster.a.portal.start_task_soon(_flooded, record, mark.id, 8)
    try:
        assert entered.acquire(timeout=30)
        assert codex(cluster, token).status_code == 200 and len(sent) == 1
        assert met_by(cluster) == {emily.id: frozenset()}
        assert not flood.done() and not entered.acquire(timeout=0)  # his first still held, the others waiting on it
    finally:
        release.set()
    flood.result(timeout=60)
    for n in range(8):
        assert met_by(cluster, dataclasses.replace(EFFORT, shown=f"flood-{n}")) == {mark.id: frozenset()}
