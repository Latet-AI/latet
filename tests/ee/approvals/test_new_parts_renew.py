"""The security team renews an approval of something new from *Approved by your security team*: a person of the security
role, while the company's cards go to it (central approvals), under the requesters' rule (the approval's kept
requesters and the record of who met each company field in the last 30 days, weighed again in the write's own
transaction), for 90 days from the database's clock, in the administration log as ``approval.new_part`` with the
decision ``renew``; the company's approvals and those it made for one person alone, in use alone. Emily asks; Mark
and Daniel are security; Alice is an auditor (the ``company`` fixture of ``test_routes.py``)."""

from __future__ import annotations

import functools
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from latet.ee.roles import Role
from latet.gateway import approved_parts
from latet.gateway.approved_parts import APPROVAL_DAYS, ApprovedPart, Destination
from latet.gateway.declared_parts import Declared
from latet.gateway.new_parts import NewPart
from latet.server.spaces import database_now

from ..events.servers import company_session
from ..people.server_support import API, BY_HAND, SERVER_TESTS, UI, add_person, as_admin, settle
from .test_met_rule_routes import Q, V, W, X, Z, between_the_reads, blocked, limits, meet, waits
from .test_new_parts_company import (
    ADMIN,
    APPROVED,
    CHATGPT,
    EFFORT,
    NEW_PARTS,
    PROFILE,
    _blocked,
    _parts_of,
    a_key,
    everything_logged,
    listed,
    on_a,
)
from .test_routes import company  # noqa: F401 - the fixture: Emily asks, Mark and Daniel are security, Alice audits

pytestmark = SERVER_TESTS
DAYS = timedelta(seconds=APPROVAL_DAYS * 86_400)


def held_back(cluster, *people: str, part: NewPart = V) -> str:
    """The company's card that a request of each of ``people`` (ids) carrying ``part`` was held back on: its id."""
    [card] = {waits(blocked(cluster, person, part)) for person in people}
    return card


def signed_in(cluster, who) -> None:
    """``who``'s dashboard session, opened a second after the one before: each ends later than the last, so that the
    sessions a person keeps (``SESSIONS_KEPT``, all ending at once under the tests' still clock otherwise) never let the
    newest go (as ``test_two_instances.py`` says)."""
    cluster.clock.now += 1
    company_session(cluster, who, "code")


def approved_by(cluster, who, card_id: str, *, any_text: bool = False) -> str:
    """``who`` approves the card ``card_id`` (its one part as any text, ``any_text``): the approval's id."""
    signed_in(cluster, who)
    body: dict[str, Any] = {"action": "approve", **({"any_text": [0]} if any_text else {})}
    done = cluster.a.post(f"{NEW_PARTS}/{card_id}", json=body, headers=UI)
    assert done.status_code == 200 and done.json()["state"] == "approved", done.text
    [approval] = done.json()["approvals"]
    return approval


def renew(cluster, who, approval: str) -> httpx.Response:
    signed_in(cluster, who)
    return cluster.a.post(f"{NEW_PARTS}/approved/{approval}/renew", headers=UI)


def renewals(cluster) -> list[Any]:
    """The renewals in the administration log, but those a test wrote by hand."""
    found = cluster.server.audit.query(action=APPROVED)
    return [entry for entry in found if entry.details["decision"] == "renew" and entry.actor != BY_HAND]


def refused(answer: httpx.Response, status: int, code: str) -> None:
    assert answer.status_code == status and answer.json()["code"] == code, answer.text


async def _kept(server, approval: str) -> ApprovedPart | None:
    parts = server.edition.new_parts
    await parts.refresh()
    return parts.approved.get(approval)


def kept(cluster, approval: str) -> ApprovedPart:
    """The approval as the company's store keeps it now, read on the first instance."""
    row = on_a(cluster, _kept, cluster.server, approval)
    assert row is not None
    return row


async def _inputs(server, approval: str) -> approved_parts.Weighed:
    parts = server.edition.new_parts
    row = await _kept(server, approval)
    assert row is not None
    return await parts.weighed(row)


def inputs(cluster, approval: str) -> approved_parts.Weighed:
    """What the decision of ``approval`` weighed, as a renewal reads it from the company's store (kept apart from the
    approval, which names it by digest alone)."""
    return on_a(cluster, _inputs, cluster.server, approval)


async def _ending(server, approval: str, seconds: float) -> None:
    parts = server.edition.new_parts
    await parts.backend.renew(approval, database_now(server.db) + timedelta(seconds=seconds), actor=BY_HAND)
    await parts.refresh()


def ending(cluster, approval: str, seconds: float) -> None:
    """The approval made to end ``seconds`` from the database's time (none: now), written by hand in the store."""
    on_a(cluster, _ending, cluster.server, approval, seconds)


def listing(cluster, who) -> dict[str, Any]:
    signed_in(cluster, who)
    answer = cluster.a.get(f"{NEW_PARTS}/approved")
    assert answer.status_code == 200, answer.text
    return answer.json()


# --- renewed by the security team ---------------------------------------------------------------------------------


def test_the_security_team_renews_a_company_approval_for_90_days(company):  # noqa: F811
    """Mark approved Emily's card for everyone, which has an hour left: his renewal grants it anew at the database's
    clock for 90 days, the list says it, and the administration log keeps it as ``approval.new_part``, decision
    ``renew``, by kind alone (a new field's name is the client's), never its value."""
    cluster, emily, mark, _, _ = company
    approval = approved_by(cluster, mark, held_back(cluster, emily.id))
    ending(cluster, approval, 3600)
    before = listing(cluster, mark)
    assert before["renewable"] is True and [row["state"] for row in before["approved"]] == ["active"]
    read = database_now(cluster.server.db)
    done = renew(cluster, mark, approval)
    assert done.status_code == 200 and done.json()["ok"] is True, done.text
    row = kept(cluster, approval)
    granted, ends = row.granted.astimezone(UTC), row.ends.astimezone(UTC)
    assert granted >= read and DAYS - timedelta(minutes=1) < ends - granted <= DAYS, (granted, ends)
    assert datetime.fromisoformat(done.json()["ends"]) == row.ends and row.state == "active"
    [shown] = listing(cluster, mark)["approved"]
    assert (shown["state"], datetime.fromisoformat(shown["ends"])) == ("active", row.ends)
    [entry] = renewals(cluster)
    assert (entry.actor, entry.target) == (mark.id, None)
    assert entry.details == {
        "approval": approval, "kind": "member", "destination": "chatgpt", "profile": PROFILE, "scope": "company",
        "issuer": "security", "decision": "renew",
    }  # fmt: skip
    assert "m1" not in everything_logged(cluster.server)


def test_the_security_team_renews_its_approval_for_one_person_alone(company):  # noqa: F811
    """A card of a destination of Emily's own, which the security team approved for her alone, is on the same list and
    renewed the same way: its entry names her as its target, its scope hers."""
    cluster, emily, mark, _, _ = company
    own = Destination("relay", "https://relay.example.test:443")
    assert on_a(cluster, _blocked, cluster.server, emily.id, own, True)[0] == "waiting"
    [card] = listed(cluster, mark)
    approval = approved_by(cluster, mark, card["id"])
    done = renew(cluster, mark, approval)
    assert done.status_code == 200, done.text
    [entry] = renewals(cluster)
    assert (entry.actor, entry.target, entry.details["scope"]) == (mark.id, emily.id, "identity")


def test_a_renewal_on_one_instance_applies_on_the_other(company):  # noqa: F811
    """The approval ends in an hour; Mark renews it through the first instance: Emily's space on the second reads it
    at its next freshness read, and admits her part two hours from now, which it did not before."""
    cluster, emily, mark, _, _ = company
    approval = approved_by(cluster, mark, held_back(cluster, emily.id))
    ending(cluster, approval, 3600)

    async def later_on_b() -> tuple[str, ...]:
        parts = await _parts_of(cluster.servers[1], emily.id)
        found = parts.admission(
            [V], requester=emily.id, destination=CHATGPT, profile=PROFILE, now=parts.now() + timedelta(hours=2)
        )
        return found.company

    assert cluster.b.portal.call(later_on_b) == ()
    assert renew(cluster, mark, approval).status_code == 200
    assert cluster.b.portal.call(later_on_b) == (approval,)


# --- nobody else, nor without central approvals, nor after a trial -----------------------------------------------


def test_the_list_offers_no_renewal_where_whom_the_cards_go_to_cannot_be_read(company, monkeypatch, caplog):  # noqa: F811
    """Whether the company's cards go to the security team read with a failure (the settings or the license): the list
    still answers, its approvals with it (and so their Revoke), and says nothing is renewed (``renewable`` false: it
    fails closed for Renew alone); no line of the log carries the failure's words."""
    cluster, emily, mark, _, _ = company
    approval = approved_by(cluster, mark, held_back(cluster, emily.id))

    def unread() -> bool:
        raise OSError("the settings at db.example.test:5432 cannot be read")

    for server in cluster.servers:
        monkeypatch.setattr(server.edition.new_parts_api.central, "company_routes", unread)
    with caplog.at_level(logging.DEBUG):
        shown = listing(cluster, mark)
    assert shown["renewable"] is False and [row["id"] for row in shown["approved"]] == [approval]
    assert "db.example.test" not in caplog.text


def test_nobody_but_the_security_role_renews(company):  # noqa: F811
    """Emily, whom it lets through, Alice, an auditor, Carol, an administrator, and Bob, an API key's controller, renew
    nothing through the security team's route (403 ``not-yours``); Emily's own route keeps answering 403 ``not-yours``
    for it, and the administration's API has no such route. Nothing is written."""
    cluster, emily, mark, _, alice = company
    carol = add_person(cluster, "Carol Diaz", "carol.diaz@acme.com", Role.ADMIN)
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    key, _secret = a_key(cluster)
    cluster.people.add_controller(key.id, bob.id, actor=BY_HAND)
    approval = approved_by(cluster, mark, held_back(cluster, emily.id))
    granted = kept(cluster, approval).granted
    for who in (emily, alice, carol, bob):
        refused(renew(cluster, who, approval), 403, "not-yours")
    signed_in(cluster, emily)
    refused(cluster.a.post(f"{API}/approved-parts/{approval}/renew", headers=UI), 403, "not-yours")
    by_token = cluster.a.post(f"{ADMIN}/new-parts/approved/{approval}/renew", headers=as_admin(cluster))
    assert by_token.status_code in (404, 405), by_token.text
    assert renewals(cluster) == [] and kept(cluster, approval).granted == granted


def test_nothing_is_renewed_while_central_approvals_are_off(company, monkeypatch):  # noqa: F811
    """With the company's cards no longer going to the security team (who decides changed by hand), a renewal widens
    what nobody of the team decides now: 403 ``not-routed``, as a decision, weighed again in the write's own
    transaction (turned off after the route weighed it, no instance told yet), and the list says nothing is renewed;
    a revoke stays the team's (R49)."""
    cluster, emily, mark, _, _ = company
    approval = approved_by(cluster, mark, held_back(cluster, emily.id))
    settings = cluster.server.edition.settings_store
    between_the_reads(monkeypatch, lambda: settings.set_section("approvals", {"changes": "self"}, actor=BY_HAND))
    refused(renew(cluster, mark, approval), 403, "not-routed")
    assert renewals(cluster) == []
    for server in cluster.servers:
        server.edition.refresh()
    refused(renew(cluster, mark, approval), 403, "not-routed")
    assert listing(cluster, mark)["renewable"] is False and renewals(cluster) == []
    assert cluster.a.delete(f"{NEW_PARTS}/approved/{approval}", headers=UI).status_code == 200


def test_nothing_is_renewed_once_a_trial_ended(company):  # noqa: F811
    from ..people.server_support import end_trial, on_trial

    cluster, emily, mark, _, _ = company
    on_trial(cluster)
    approval = approved_by(cluster, mark, held_back(cluster, emily.id))
    end_trial(cluster)
    refused(renew(cluster, mark, approval), 403, "trial-ended")
    assert renewals(cluster) == []


# --- the requesters' rule --------------------------------------------------------------------------------------------


def test_a_renewal_weighs_the_requesters_rule(company, monkeypatch):  # noqa: F811
    """As a decision does, over the approval's kept requesters and the record of who met each company field, read
    first and again in the write's own transaction: Mark met V with Emily alone, Daniel approved it, and only Daniel
    renews it; Daniel met W after Mark approved it (the record keeps it), and only Mark renews it; Mark meets Z between
    his renewal's two reads, and it is refused, nothing written, Daniel renewing it then."""
    cluster, emily, mark, daniel, _ = company
    kept_rule = approved_by(cluster, daniel, held_back(cluster, emily.id, mark.id))
    refused(renew(cluster, mark, kept_rule), 403, "requesters")
    assert renew(cluster, daniel, kept_rule).status_code == 200
    recorded = approved_by(cluster, mark, held_back(cluster, emily.id, part=W))
    meet(cluster, daniel.id, [W])
    refused(renew(cluster, daniel, recorded), 403, "requesters")
    assert renew(cluster, mark, recorded).status_code == 200
    between = approved_by(cluster, mark, held_back(cluster, emily.id, part=Z))
    granted = kept(cluster, between).granted
    asked = between_the_reads(monkeypatch, lambda: meet(cluster, mark.id, [Z]))
    refused(renew(cluster, mark, between), 403, "requesters")
    assert asked == [{emily.id}] and kept(cluster, between).granted == granted
    assert renew(cluster, daniel, between).status_code == 200
    assert {(entry.actor, entry.details["approval"]) for entry in renewals(cluster)} == {
        (daniel.id, kept_rule), (mark.id, recorded), (daniel.id, between),
    }  # fmt: skip


def test_keys_nobody_controls_are_one_other_at_a_renewal(company):  # noqa: F811
    """R39(3) at a renewal: Mark met V with his identity and with two API keys nobody controls, and Daniel, who never
    met it, approved it. The keys count together as one other, so Mark may not renew it (before, two others: renewed);
    Daniel does."""
    cluster, _, mark, daniel, _ = company
    keys = [a_key(cluster, name)[0] for name in ("CI docs", "CI test")]
    approval = approved_by(cluster, daniel, held_back(cluster, mark.id, *(key.id for key in keys)))
    refused(renew(cluster, mark, approval), 403, "requesters")
    assert renewals(cluster) == []
    assert renew(cluster, daniel, approval).status_code == 200


def lapsed(cluster) -> None:
    """Every row of the record of who met each company field aged past its 31 days (its last meeting 32 days ago, in
    elapsed time): what a renewal reads of it 90 days on."""
    with cluster.server.db.transaction() as conn:
        for table in ("ee_new_part_met", "ee_new_part_met_field"):
            conn.execute(f"UPDATE {table} SET last = last - make_interval(secs => %s)", (32 * 86_400,))


def leaves_the_key(cluster, key, mark, how: str) -> None:
    """Mark no longer stands behind ``key``: it is deleted, he no longer controls it, or its control goes to Bob."""
    if how == "deleted":
        assert cluster.server.identities.remove(key.id)
    else:
        if how == "handed to Bob":
            bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
            cluster.people.add_controller(key.id, bob.id, actor=BY_HAND)
        assert cluster.people.remove_controller(key.id, mark.id, actor=BY_HAND)
    directory = cluster.server.edition.approvals.directory
    settle(lambda: directory.controlled(mark.id) == [])


@pytest.mark.parametrize("how", ["deleted", "no longer his", "handed to Bob"])
def test_who_stood_behind_a_key_is_kept_with_the_approval(company, how):  # noqa: F811
    """Mark controls the API key Billing CI and sends V through it alone; Daniel, who never met it, approves it. Mark
    then leaves the key (it is deleted, he no longer controls it, or its control goes to Bob), and the record of who met
    V lapses. The approval kept who stood behind the key when it was approved, so Mark still may not renew it alone:
    403 ``requesters``, nothing written. Daniel renews it, and the renewal writes that forward: Mark may not after it
    either."""
    cluster, _, mark, daniel, _ = company
    key, _secret = a_key(cluster)
    cluster.people.add_controller(key.id, mark.id, actor=BY_HAND)
    approval = approved_by(cluster, daniel, held_back(cluster, key.id))
    assert kept(cluster, approval).requesters == (key.id,)
    leaves_the_key(cluster, key, mark, how)
    lapsed(cluster)
    refused(renew(cluster, mark, approval), 403, "requesters")
    assert renewals(cluster) == []
    assert renew(cluster, daniel, approval).status_code == 200
    refused(renew(cluster, mark, approval), 403, "requesters")
    assert [entry.actor for entry in renewals(cluster)] == [daniel.id]
    assert (key.id, frozenset({mark.id})) in inputs(cluster, approval).people


def unweighed(store: Any, approval: str) -> None:
    """The approval written back in the store as one made by 0.17.0 or earlier (or rewritten by such an instance): it
    keeps nothing of what its decision weighed."""
    store._change(approval, lambda row, _now: replace(row, weighed=None), lambda *_: None, None)


def written_before_it_kept_them(cluster, approval: str) -> None:
    """The approval written back as one made before approvals kept what their decision weighed."""
    unweighed(cluster.server.edition.new_parts.backend, approval)
    assert kept(cluster, approval).weighed is None


def renewable_rows(cluster, who) -> dict[str, bool]:
    """Whether the security team's list says each approval can be renewed, by id."""
    return {row["id"]: row["renewable"] for row in listing(cluster, who)["approved"]}


def test_an_approval_that_kept_nothing_of_its_decision_is_renewed_by_nobody(company, monkeypatch):  # noqa: F811
    """An approval made by 0.17.0 or earlier keeps nothing of what its decision weighed: nobody renews it (409
    ``not-renewable``), whoever met it or not, and the list says it cannot be renewed; it ends, and a new card opens.
    Daniel's card of V was dropped as his oldest and Mark approved Emily's card of it; Billing CI met W alone, Mark
    behind it, and Daniel approved it. One that kept its decision is listed as renewable, and one an older instance
    rewrote between the renewal's first read and its write is refused there, nothing written."""
    cluster, emily, mark, daniel, _ = company
    limits(cluster, monkeypatch, per_requester=1)
    waits(blocked(cluster, daniel.id, V))
    waits(blocked(cluster, daniel.id, Q))  # his card of V dropped, its tally with it
    record_alone = approved_by(cluster, mark, held_back(cluster, emily.id))
    key, _secret = a_key(cluster)
    cluster.people.add_controller(key.id, mark.id, actor=BY_HAND)
    keys_alone = approved_by(cluster, daniel, held_back(cluster, key.id, part=W))
    kept_one = approved_by(cluster, mark, held_back(cluster, emily.id, part=Z))
    for approval in (record_alone, keys_alone):
        written_before_it_kept_them(cluster, approval)
    lapsed(cluster)
    for approval in (record_alone, keys_alone):
        for who in (daniel, mark):
            refused(renew(cluster, who, approval), 409, "not-renewable")
    assert renewals(cluster) == []
    assert renewable_rows(cluster, mark) == {record_alone: False, keys_alone: False, kept_one: True}
    store = cluster.server.edition.new_parts.backend
    between_the_reads(monkeypatch, lambda: unweighed(store, kept_one))
    refused(renew(cluster, daniel, kept_one), 409, "not-renewable")
    assert renewals(cluster) == [] and kept(cluster, kept_one).weighed is None


def test_who_stood_behind_a_key_by_its_field_alone_is_kept_too(company, monkeypatch):  # noqa: F811
    """Mark controls Billing CI, whose record is past its bound of values (narrowed here to one, met at another field),
    so that its meeting of V is kept by V's field alone, Mark behind it. Mark leaves the key before the decision, and
    Daniel approves V, which only the key met. The approval keeps Mark as someone who stood behind the key, apart from
    those it counts: once the record lapsed, Mark may not renew it alone; Daniel may."""
    cluster, _, mark, daniel, _ = company
    key, _secret = a_key(cluster)
    cluster.people.add_controller(key.id, mark.id, actor=BY_HAND)
    monkeypatch.setattr(cluster.server.edition.new_part_met, "_bound", 1)
    meet(cluster, key.id, [W], "key")  # the key's one value row, at another field
    card = held_back(cluster, key.id)
    leaves_the_key(cluster, key, mark, "no longer his")
    approval = approved_by(cluster, daniel, card)
    lapsed(cluster)
    refused(renew(cluster, mark, approval), 403, "requesters")
    assert renewals(cluster) == []
    assert renew(cluster, daniel, approval).status_code == 200
    refused(renew(cluster, mark, approval), 403, "requesters")


def test_a_renewal_counts_for_a_key_whom_the_decision_counted(company):  # noqa: F811
    """Billing CI met V with Mark controlling it; then its control went to Bob, and Daniel met V himself. The decision
    counted the key as Bob, who controlled it then (Mark, behind it in the record, only finds himself): Daniel, among
    the requesters, had one other and was refused; Sara, who never met it, approved it. Once the key stands for nobody
    and the record lapsed, a renewal counts it as Bob alone too: Daniel is refused as the decision refused him, Mark
    finds himself among its requesters, and Sara renews it."""
    cluster, _, mark, daniel, _ = company
    sara = add_person(cluster, "Sara Lind", "sara.lind@acme.com", Role.SECURITY)
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    key, _secret = a_key(cluster)
    cluster.people.add_controller(key.id, mark.id, actor=BY_HAND)
    card = held_back(cluster, key.id)
    cluster.people.add_controller(key.id, bob.id, actor=BY_HAND)
    assert cluster.people.remove_controller(key.id, mark.id, actor=BY_HAND)
    directory = cluster.server.edition.approvals.directory
    settle(lambda: directory.controlled(mark.id) == [])
    assert held_back(cluster, daniel.id) == card
    signed_in(cluster, daniel)
    refused(cluster.a.post(f"{NEW_PARTS}/{card}", json={"action": "approve"}, headers=UI), 403, "requesters")
    approval = approved_by(cluster, sara, card)
    assert cluster.people.remove_controller(key.id, bob.id, actor=BY_HAND)
    settle(lambda: directory.controlled(bob.id) == [])
    lapsed(cluster)
    for who in (daniel, mark):
        refused(renew(cluster, who, approval), 403, "requesters")
    assert renewals(cluster) == []
    assert renew(cluster, sara, approval).status_code == 200


def test_a_requester_known_from_the_record_alone_never_renews_alone(company, monkeypatch):  # noqa: F811
    """Daniel met V, and his card of it was dropped as his oldest (one card each here) when he opened one at another
    field: no tally keeps him, the record of who met each company field does. Emily's card of V waits, and Mark, who
    never met it, approves it. Once the record lapsed, Daniel renews it as the decision would have weighed him then:
    among its requesters, with Emily alone besides him, 403 ``requesters``; Mark renews it."""
    cluster, emily, mark, daniel, _ = company
    limits(cluster, monkeypatch, per_requester=1)
    waits(blocked(cluster, daniel.id, V))
    waits(blocked(cluster, daniel.id, W))  # his card of V dropped, its tally with it
    hers = held_back(cluster, emily.id)
    approval = approved_by(cluster, mark, hers)
    assert kept(cluster, approval).requesters == (emily.id,)
    lapsed(cluster)
    refused(renew(cluster, daniel, approval), 403, "requesters")
    assert renewals(cluster) == []
    assert renew(cluster, mark, approval).status_code == 200
    refused(renew(cluster, daniel, approval), 403, "requesters")


def test_an_approval_whose_inputs_overflowed_is_renewed_by_nobody(company, monkeypatch):  # noqa: F811
    """What the rule weighed of a part is kept whole or not at all: past its bound (narrowed here to one identity),
    the approval keeps only that it overflowed, the list says it cannot be renewed, and nobody renews it (409
    ``not-renewable``, as one that kept nothing), Daniel neither, who never met it; it ends and a new card opens. A
    decision of another part, the bound as it is, keeps its inputs and is renewed."""
    cluster, emily, mark, daniel, _ = company
    most = approved_parts.WEIGHED_MOST
    monkeypatch.setattr(approved_parts, "WEIGHED_MOST", 1)
    approval = approved_by(cluster, mark, held_back(cluster, emily.id))
    weighed = kept(cluster, approval).weighed
    assert weighed is not None and weighed.overflowed
    for who in (mark, daniel):
        refused(renew(cluster, who, approval), 409, "not-renewable")
    assert renewals(cluster) == []
    monkeypatch.setattr(approved_parts, "WEIGHED_MOST", most)
    whole = approved_by(cluster, mark, held_back(cluster, emily.id, part=W))
    weighed = kept(cluster, whole).weighed
    assert weighed is not None and not weighed.overflowed
    assert (emily.id, frozenset({emily.id})) in inputs(cluster, whole).people
    assert renewable_rows(cluster, mark) == {approval: False, whole: True}
    assert renew(cluster, daniel, whole).status_code == 200


def test_an_approval_of_any_text_weighs_whoever_met_its_field(company):  # noqa: F811
    """An approval of any text lets every value of its field through, so its renewal reads the record by the field, as
    its decision did: Daniel met another value of that field after Mark approved it (the record keeps it), so Daniel
    may not renew it and Mark may. Read by its value alone, Daniel would not be found."""
    cluster, emily, mark, daniel, _ = company
    approval = approved_by(cluster, mark, held_back(cluster, emily.id), any_text=True)
    assert kept(cluster, approval).any_text
    meet(cluster, daniel.id, [X])  # another value at V's field, never V itself
    refused(renew(cluster, daniel, approval), 403, "requesters")
    assert renewals(cluster) == []
    assert renew(cluster, mark, approval).status_code == 200
    [entry] = renewals(cluster)
    assert (entry.actor, entry.details["any_text"], entry.details["decision"]) == (mark.id, True, "renew")


# --- in use alone -----------------------------------------------------------------------------------------------------


def test_only_an_approval_in_use_is_renewed(company, monkeypatch):  # noqa: F811
    """One that ended, was revoked, was declared by a release or is suspended answers 409 ``stale``, nothing written;
    so does one the route read in use and its write finds revoked (another instance's revoke between the two)."""
    cluster, emily, mark, _, _ = company
    ended = approved_by(cluster, mark, held_back(cluster, emily.id))
    ending(cluster, ended, 0)
    revoked = approved_by(cluster, mark, held_back(cluster, emily.id, part=W))
    signed_in(cluster, mark)
    assert cluster.a.delete(f"{NEW_PARTS}/approved/{revoked}", headers=UI).status_code == 200
    declared = approved_by(cluster, mark, held_back(cluster, emily.id, part=Z))
    effort = approved_by(cluster, mark, held_back(cluster, emily.id, part=EFFORT))
    store = cluster.server.edition.new_parts.backend
    known = Declared(PROFILE, "chatgpt", "member", Z.place, "z1", "0.17.1")
    on_a(cluster, functools.partial(store.declare, actor="test"), [known])
    on_a(cluster, store.set_state, effort, "suspended")
    states = {row["id"]: row["state"] for row in listing(cluster, mark)["approved"]}
    assert [states[one] for one in (ended, revoked, declared, effort)] == ["ended", "revoked", "declared", "suspended"]
    for approval in (ended, revoked, declared, effort):
        refused(renew(cluster, mark, approval), 409, "stale")
    raced = approved_by(cluster, mark, held_back(cluster, emily.id, part=Q))
    between_the_reads(monkeypatch, lambda: store._set_state(raced, "revoked", BY_HAND, None))
    refused(renew(cluster, mark, raced), 409, "stale")
    row = kept(cluster, raced)
    assert row.state == "revoked" and row.ends - row.granted < timedelta(days=1)  # its revoke's end, not moved
    assert renewals(cluster) == []


async def _own_store(server, identity_id: str) -> Any:
    return (await _parts_of(server, identity_id)).backend


def test_a_person_s_own_renewal_is_refused_when_its_write_finds_it_revoked(company, monkeypatch):  # noqa: F811
    """Each person decides their own: Emily approved her own card, and renews it from her own list
    (``POST /approved-parts/{id}/renew``). Another instance's revoke commits after her space read it in use and before
    the renewal's write: the write finds it revoked, 409 ``stale``, nothing written (it stays revoked, its end the
    revoke's, and no renewal in the administration log)."""
    cluster, emily, _, _, _ = company
    settings = cluster.server.edition.settings_store
    settings.set_section("approvals", {"changes": "self"}, actor=BY_HAND)
    for server in cluster.servers:
        server.edition.refresh()
    card = waits(blocked(cluster, emily.id, V))
    signed_in(cluster, emily)
    done = cluster.a.post(f"{API}/new-parts/{card}", json={"action": "approve"}, headers=UI)
    assert done.status_code == 200 and done.json()["state"] == "approved", done.text
    [own] = cluster.a.get(f"{API}/approved-parts").json()["approved"]
    assert (own["scope_kind"], own["issued_by"], own["state"]) == ("identity", "you", "active")
    approval = own["id"]
    store = on_a(cluster, _own_store, cluster.server, emily.id)
    write = store.renew

    async def revoked_first(id: str, ends: datetime, **asked: Any) -> Any:
        await store.set_state(id, "revoked", actor=BY_HAND)  # committed before the renewal's write
        return await write(id, ends, **asked)

    monkeypatch.setattr(store, "renew", revoked_first)
    refused(cluster.a.post(f"{API}/approved-parts/{approval}/renew", headers=UI), 409, "stale")
    [row] = [one for one in (on_a(cluster, store.load))[0] if one.id == approval]
    assert row.state == "revoked" and row.ends - row.granted < timedelta(days=1)  # its revoke's end, not moved
    assert renewals(cluster) == []
