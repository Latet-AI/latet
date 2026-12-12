"""The deciders' list and the decision read the record of who met each company field
(``notes/company-met-record-design.md`` §5.4, §5.7): a decider whose own trace of a part is gone today (a card dropped
as their oldest or 30 days after it opened, a refused part's record pushed out, a value asked about again, a request no
card was opened for, a key they controlled when it met the part) is still among its requesters, for one value and for
any text, and a card the whole security team met that way says nobody may; past the bound of values, the record keeps
the field, which finds the decider for every value of it and for nothing else (the addendum's A.2); a key that stands
for nobody now counts as the people who stood behind it, and one that stands for someone now as them; keys that stand
for nobody, with nobody behind them, are one other however many they are (R39(3)); the decision weighs the rule again on
the record as its own transaction reads it, and only there, so that a meeting between its two reads refuses it where the
rule then says no (and only there), and a meeting after it changes nothing written; a record that cannot be read refuses
the list and an approval, never a refusal, nor opens a card's values; and a list reads it in three statements, whatever
the number of cards. Mark is the decider; Emily asks; Daniel is security too; Alice audits (the ``company`` fixture of
``test_routes.py``)."""

from __future__ import annotations

import asyncio
import dataclasses
from collections.abc import Callable, Collection, Iterable
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import pytest

from latet.ee.new_part_met import MetPlace
from latet.ee.new_parts import NOBODY_MAY
from latet.ee.new_parts_api import Decider, NewPartsApi
from latet.ee.routes import Refused
from latet.gateway.approved_parts import PartsScope
from latet.gateway.cards import DEFAULT_LIMITS, NotWithoutOthers, Tally
from latet.gateway.new_parts import NewPart
from latet.gateway.parts_service import PARTS_MOST

from ...unit.test_any_text import _member
from ..events.servers import company_session
from ..people.server_support import BY_HAND, SERVER_TESTS, UI, add_person, settle
from .test_new_parts_company import (
    APPROVED,
    CHATGPT,
    EFFORT,
    NEW_PARTS,
    PROFILE,
    _parts_of,
    a_key,
    decide,
    listed,
    on_a,
)
from .test_routes import company  # noqa: F401 - the fixture: Emily asks, Mark and Daniel are security, Alice audits

pytestmark = SERVER_TESTS
COMPANY = PartsScope("company", "")
OPENED = "approval.opened"  # the security team's opening of a card's values, in the administration log
V = _member("m1")  # the value the decider met: a new field's text, which may be approved as any text too
X = _member("e1")  # another value at V's field
W = _member("w1", place="/y_flag")  # a value at another field
Z = _member("z1", place="/z_flag")  # and at a third
Q = _member("q1", place="/q_flag")  # and at a fourth
# The Billing CI key's customer names (the addendum's A.2 example): five values of one field.
NAMES = tuple(_member(f"n{n}", place="/customer_name") for n in range(5))


# --- requests held back, the decider's list and decision -------------------------------------------------------------


async def _held_back(server, identity_id: str, parts: tuple[NewPart, ...]) -> Any:
    space = await _parts_of(server, identity_id)
    return await space.blocked(list(parts), requester=identity_id, destination=CHATGPT, profile=PROFILE, label="Codex")


def blocked(cluster, identity_id: str, *parts: NewPart) -> tuple[str, str | None]:
    """A request of ``identity_id`` (a person's or an API key's) carrying ``parts`` to ChatGPT's backend, held back on
    the first instance: its answer and its card's (or refused record's) id, or its limit's cause."""
    return on_a(cluster, _held_back, cluster.server, identity_id, parts)


async def _asked_again(server, identity_id: str, refused_id: str) -> bool:
    space = await _parts_of(server, identity_id)
    return await space.ask_again(refused_id, requester=identity_id)


def limits(cluster, monkeypatch, **changes: Any) -> None:
    """The company's cards' limits on the first instance, ``changes`` from the defaults (none: the defaults again)."""
    monkeypatch.setattr(
        cluster.server.edition.new_parts.cards, "limits", dataclasses.replace(DEFAULT_LIMITS, **changes)
    )


def _flag(wide: bool) -> str:
    return "may_any_text" if wide else "may_approve"


def _decided(cluster, who, card_id: str, wide: bool) -> Any:
    """``who`` approves the card ``card_id``, its one part as any text where ``wide``."""
    return decide(cluster, who, card_id, any_text=[0]) if wide else decide(cluster, who, card_id)


def refused_to(cluster, who, card_id: str, *, wide: bool = False) -> None:
    """``who``'s list says they may not approve the card's part (as any text, ``wide``), and their decision answers
    403 ``requesters``: nothing is approved."""
    [card] = [card for card in listed(cluster, who) if card["id"] == card_id]
    assert card["parts"][0][_flag(wide)] is False, card
    refused = _decided(cluster, who, card_id, wide)
    assert refused.status_code == 403 and refused.json()["code"] == "requesters", refused.text
    assert cluster.server.audit.query(action=APPROVED) == []


def approved_by(cluster, who, card_id: str, *, wide: bool = False) -> None:
    """``who``'s list says they may approve the card's part (as any text, ``wide``), and their decision approves it."""
    [card] = [card for card in listed(cluster, who) if card["id"] == card_id]
    assert card["parts"][0][_flag(wide)] is True, card
    done = _decided(cluster, who, card_id, wide)
    assert done.status_code == 200 and done.json()["state"] == "approved", done.text


def waits(answer: tuple[str, str | None]) -> str:
    """The card a request held back waits on."""
    assert answer[0] == "waiting" and answer[1] is not None, answer
    return answer[1]


# --- the gaps of today: the decider's own trace gone ---------------------------------------------------------------


@pytest.mark.parametrize("wide", [False, True])
def test_a_card_dropped_as_its_requester_s_oldest_still_counts_them(company, monkeypatch, wide):  # noqa: F811
    """Spec test 1: Mark's card of V is dropped as his oldest (one card each here) when he opens one at another field;
    Emily's card of V (wide: of another value at V's field, decided as any text) has a tally of her alone. Mark is
    still among its requesters: his list says he may not, his decision answers 403; once Bob meets V too, Emily and Bob
    are two others, and he may."""
    cluster, emily, mark, _, _ = company
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    limits(cluster, monkeypatch, per_requester=1)
    waits(blocked(cluster, mark.id, V))
    waits(blocked(cluster, mark.id, W))  # his card of V dropped, its tally with it
    assert len(listed(cluster, mark)) == 1  # his card of W alone
    hers = waits(blocked(cluster, emily.id, X if wide else V))
    refused_to(cluster, mark, hers, wide=wide)
    waits(blocked(cluster, bob.id, V))
    approved_by(cluster, mark, hers, wide=wide)


@pytest.mark.parametrize("wide", [False, True])
def test_a_refused_record_pushed_out_still_counts_them(company, monkeypatch, wide):  # noqa: F811
    """Spec test 2: Mark's card of V is refused (its record keeps him), and a newer refusal pushes that record out (one
    kept here); Emily's request of V (wide: of another value at V's field) then opens a card of hers alone. Mark is still
    among its requesters; once Bob meets V too, he may."""
    cluster, emily, mark, daniel, _ = company
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    limits(cluster, monkeypatch, refused_most=1)
    marks = waits(blocked(cluster, mark.id, V))
    assert decide(cluster, daniel, marks, "refuse").status_code == 200
    others = waits(blocked(cluster, emily.id, W))
    assert decide(cluster, daniel, others, "refuse").status_code == 200  # V's record pushed out
    hers = waits(blocked(cluster, emily.id, X if wide else V))  # no record of V lasts: a card opens
    refused_to(cluster, mark, hers, wide=wide)
    waits(blocked(cluster, bob.id, X if wide else V))
    approved_by(cluster, mark, hers, wide=wide)


def test_one_value_after_an_ask_again_counts_who_met_it_before(company, monkeypatch):  # noqa: F811
    """Spec test 3: Mark and Bob meet V, Daniel refuses it, Bob asks again, and Bob's next request opens a card of V
    with a tally of Bob alone. One value reads no refused record, but the record still has Mark: he may not approve it
    with Bob alone; once Emily meets it too, he may."""
    cluster, emily, mark, daniel, _ = company
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    first = waits(blocked(cluster, mark.id, V))
    assert waits(blocked(cluster, bob.id, V)) == first
    assert decide(cluster, daniel, first, "refuse").status_code == 200
    answer, record = blocked(cluster, bob.id, V)
    assert answer == "refused" and record is not None
    assert on_a(cluster, _asked_again, cluster.server, bob.id, record)
    his = waits(blocked(cluster, bob.id, V))
    [card] = [card for card in listed(cluster, mark) if card["id"] == his]
    assert card["parts"][0]["people"] == 1  # his tally alone
    refused_to(cluster, mark, his)
    assert waits(blocked(cluster, emily.id, V)) == his
    approved_by(cluster, mark, his)


@pytest.mark.parametrize("cause", ["refused", "hour", "full", "request"])
def test_a_request_no_card_was_opened_for_still_counts_its_requester(company, monkeypatch, cause):  # noqa: F811
    """Spec test 4: Mark's request carrying V opens no card (one of its parts refused by a record that lasts, past the
    hour's cards, past the company's, or too large): no tally keeps him. Emily's card of V then has a tally of her
    alone, and Mark is still among its requesters: he may not approve it alone, Daniel may."""
    cluster, emily, mark, daniel, _ = company
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    sent: tuple[NewPart, ...] = (V,)
    if cause == "refused":
        bobs = waits(blocked(cluster, bob.id, W))
        assert decide(cluster, daniel, bobs, "refuse").status_code == 200
        sent = (V, W)
    elif cause == "hour":
        limits(cluster, monkeypatch, per_hour=0)
    elif cause == "full":
        limits(cluster, monkeypatch, company=0)
    else:
        sent = (V, *(_member(f"r{n}") for n in range(PARTS_MOST)))
    answer, held = blocked(cluster, mark.id, *sent)
    assert answer == "refused" if cause == "refused" else (answer, held) == ("limit", cause)
    limits(cluster, monkeypatch)
    hers = waits(blocked(cluster, emily.id, V))
    [card] = [card for card in listed(cluster, mark) if card["id"] == hers]
    assert card["parts"][0]["people"] == 1 and card["nobody"] is None  # Daniel may
    refused_to(cluster, mark, hers)


def test_nobody_may_counts_whom_the_record_holds(company, monkeypatch):  # noqa: F811
    """The whole security team met V and nobody else did: Daniel in a request no card was opened for (past the hour's
    cards), Mark in the one that opened its card, whose tally holds him alone. Each has one other, not two: the card
    says that nobody of the security team may approve it, and Daniel's decision answers 403 too."""
    cluster, _, mark, daniel, _ = company
    limits(cluster, monkeypatch, per_hour=0)
    assert blocked(cluster, daniel.id, V) == ("limit", "hour")
    limits(cluster, monkeypatch)
    his = waits(blocked(cluster, mark.id, V))
    [card] = listed(cluster, daniel)
    assert card["nobody"] == NOBODY_MAY and card["parts"][0]["nobody"] is True
    assert card["parts"][0]["people"] == 1  # Mark's tally alone
    refused_to(cluster, daniel, his)


def test_a_key_the_record_adds_counts_as_whom_it_stands_for_now(company, monkeypatch):  # noqa: F811
    """Spec §5.5 (R39): a key that stands for someone now counts as them, whoever stood behind it at its meetings. The
    Billing CI key met V while Bob controlled it, in a request no card was opened for, and Mark did too; the key is
    Emily's now. On Emily's card of V, the key and Emily are one other, so Mark may not approve it (counted as Bob, the
    key would make a second)."""
    cluster, emily, mark, _, _ = company
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    key, _secret = a_key(cluster)
    cluster.people.add_controller(key.id, bob.id, actor=BY_HAND)
    limits(cluster, monkeypatch, per_hour=0)
    for requester in (key.id, mark.id):
        assert blocked(cluster, requester, V) == ("limit", "hour")
    limits(cluster, monkeypatch)
    assert cluster.people.remove_controller(key.id, bob.id, actor=BY_HAND)
    cluster.people.add_controller(key.id, emily.id, actor=BY_HAND)
    hers = waits(blocked(cluster, emily.id, V))
    [card] = listed(cluster, mark)
    assert card["parts"][0]["people"] == 1  # the record alone holds the key and Mark
    refused_to(cluster, mark, hers)


@pytest.mark.parametrize("how", ["stops", "deleted", "one-request"])
def test_a_key_the_decider_controlled_at_its_meeting_still_finds_them(company, monkeypatch, how):  # noqa: F811
    """Spec test 7: Mark controls the Billing CI key while it meets V, then stops controlling it, or the key is
    deleted, or (one request) he controlled it for that one request alone, Bob controlling it all along. Mark is still
    among the requesters of Emily's card of V, which the key joined: he may not approve it with Emily alone."""
    cluster, emily, mark, _, _ = company
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    key, _secret = a_key(cluster)
    hers = waits(blocked(cluster, emily.id, V))
    if how == "one-request":
        cluster.people.add_controller(key.id, bob.id, actor=BY_HAND)
        assert waits(blocked(cluster, key.id, V)) == hers  # Bob behind it
    cluster.people.add_controller(key.id, mark.id, actor=BY_HAND)
    assert waits(blocked(cluster, key.id, V)) == hers  # Mark behind it, for this request
    if how == "deleted":
        assert cluster.server.identities.remove(key.id)
    else:
        assert cluster.people.remove_controller(key.id, mark.id, actor=BY_HAND)
    directory = cluster.server.edition.approvals.directory
    settle(lambda: directory.controlled(mark.id) == [])  # no key of his now, as his decision reads it
    refused_to(cluster, mark, hers)


def listed_on(client: Any, cluster, who) -> list[dict[str, Any]]:
    """The cards ``who`` may decide, as the decider's list shows them through ``client``'s instance."""
    company_session(cluster, who, "code")
    answer = client.get(NEW_PARTS)
    assert answer.status_code == 200, answer.text
    return answer.json()["cards"]


def test_a_card_that_ended_after_30_days_still_counts_its_requester(company, monkeypatch):  # noqa: F811
    """A card past its 30 days, on two instances: Mark's card of V opened 31 days ago by the first instance's company
    book, and his requests met V since (the record of who met each company field keeps his meeting at the database's
    time). The second instance lists it no more, though no instance dropped it yet, and Daniel's decision on it there
    decides nothing: no card of that id waits, as for any card gone. Emily's request of V on the first instance drops
    it, its row and Mark's tally gone from PostgreSQL, and opens a new card of her tally alone. Mark is still among its
    requesters by the record: on the second instance, he may not approve it with Emily alone, and may once Bob meets V
    too."""
    cluster, emily, mark, daniel, _ = company
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    book = cluster.server.edition.new_parts.cards  # the first instance's company book
    clock = book._clock
    monkeypatch.setattr(book, "_clock", lambda: clock() - timedelta(days=31))
    his = waits(blocked(cluster, mark.id, V))
    monkeypatch.setattr(book, "_clock", clock)
    assert listed_on(cluster.b, cluster, daniel) == []
    gone = cluster.b.post(f"{NEW_PARTS}/{his}", json={"action": "approve"}, headers=UI)
    assert gone.status_code == 404, gone.text
    hers = waits(blocked(cluster, emily.id, V))
    assert hers != his
    with cluster.server.db.connection() as conn:
        assert [row[0] for row in conn.execute("SELECT card FROM ee_new_part_cards").fetchall()] == [hers]
        assert conn.execute("SELECT count(*) FROM ee_new_part_tally").fetchone()[0] == 1  # hers alone
    [card] = listed_on(cluster.b, cluster, mark)
    assert card["id"] == hers and card["parts"][0]["people"] == 1 and card["parts"][0]["may_approve"] is False
    refused = cluster.b.post(f"{NEW_PARTS}/{hers}", json={"action": "approve"}, headers=UI)
    assert refused.status_code == 403 and refused.json()["code"] == "requesters", refused.text
    assert cluster.server.audit.query(action=APPROVED) == []
    assert waits(blocked(cluster, bob.id, V)) == hers
    [card] = listed_on(cluster.b, cluster, mark)
    assert card["parts"][0]["may_approve"] is True
    done = cluster.b.post(f"{NEW_PARTS}/{hers}", json={"action": "approve"}, headers=UI)
    assert done.status_code == 200 and done.json()["state"] == "approved", done.text


@pytest.mark.parametrize("past_its_bound", [False, True], ids=["value-row", "field-row"])
@pytest.mark.parametrize("how", ["deleted", "uncontrolled"])
def test_a_deleted_key_counts_as_the_people_behind_it(company, monkeypatch, how, past_its_bound):  # noqa: F811
    """Spec test 7b: Bob meets V himself and through his key, the key is deleted (or loses its last controller, Bob),
    and Mark meets V: the key stands for nobody now and counts as Bob, who stood behind it, so Mark may not approve
    with Bob and the key alone (before the record, the key counted as itself, a second other). The same with the key
    past a bound of values narrowed to one (the addendum's A.2), so that the record keeps its meeting of V by V's field
    alone: the key folds into Bob, whom its field row names."""
    cluster, _, mark, _, _ = company
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    key, _secret = a_key(cluster)
    cluster.people.add_controller(key.id, bob.id, actor=BY_HAND)
    if past_its_bound:
        monkeypatch.setattr(cluster.server.edition.new_part_met, "_bound", 1)
        meet(cluster, key.id, [W], "key")  # the key's one value row, at another field
    his = waits(blocked(cluster, bob.id, V))
    assert waits(blocked(cluster, key.id, V)) == his
    assert waits(blocked(cluster, mark.id, V)) == his
    if past_its_bound:  # the key's meeting of V kept by V's field alone, Bob behind it
        at_v = MetPlace(COMPANY, CHATGPT, PROFILE, V)
        of_v = asyncio.run(cluster.server.edition.new_part_met.found([at_v])).met(at_v)
        assert key.id not in of_v.requesters and of_v.fields == {key.id: frozenset({bob.id})}
    if how == "deleted":
        assert cluster.server.identities.remove(key.id)
    else:
        assert cluster.people.remove_controller(key.id, bob.id, actor=BY_HAND)
    [card] = listed(cluster, mark)
    assert card["parts"][0]["people"] == 3  # Bob, the key and Mark in its tally
    refused_to(cluster, mark, his)


@pytest.mark.parametrize("wide", [False, True])
def test_keys_nobody_controls_are_one_other_however_many(company, wide):  # noqa: F811
    """R39(3): the administration made two API keys nobody controls ("CI docs" and
    "CI test"), whose tokens Mark holds, and Mark meets V with his identity and with both keys (wide: the keys meet
    another value at V's field, and Mark decides their card as any text, which weighs whoever met that field). The keys
    stand for nobody and nobody stood behind them: they count together as one other, so Mark may not approve it alone
    (403 ``requesters``; before, two others, and approved). Daniel, who never met it, may; once Bob meets it too, Mark
    has two others, Bob and the keys together, and may."""
    cluster, _, mark, daniel, _ = company
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    keys = [a_key(cluster, name)[0] for name in ("CI docs", "CI test")]
    part = X if wide else V
    his = waits(blocked(cluster, mark.id, V))
    [theirs] = {waits(blocked(cluster, key.id, part)) for key in keys}
    assert (theirs == his) is not wide
    [card] = [card for card in listed(cluster, mark) if card["id"] == theirs]
    assert card["parts"][0]["people"] == (2 if wide else 3) and card["nobody"] is None  # Daniel may
    refused_to(cluster, mark, theirs, wide=wide)
    [card] = [card for card in listed(cluster, daniel) if card["id"] == theirs]
    assert card["parts"][0][_flag(wide)] is True
    assert waits(blocked(cluster, bob.id, part)) == theirs
    approved_by(cluster, mark, theirs, wide=wide)


def test_billing_ci_needs_two_others_for_customer_names_only(company, monkeypatch):  # noqa: F811
    """The addendum's A.2 example, the edition's bound narrowed to three: the Billing CI key, which Mark controls, meets
    four customer names, the fourth past the bound of values, so the record keeps the customer name's field for it,
    Mark behind it, and closes nothing. On Emily's card of a fifth name, Mark is among the requesters: he may not
    approve it with Emily alone, and may once Bob and Alice meet it too; on her card of another field, he decides as
    before."""
    cluster, emily, mark, _, alice = company
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    record = cluster.server.edition.new_part_met
    monkeypatch.setattr(record, "_bound", 3)
    key, _secret = a_key(cluster)
    cluster.people.add_controller(key.id, mark.id, actor=BY_HAND)
    directory = cluster.server.edition.approvals.directory
    settle(lambda: [found.id for found in directory.controlled(mark.id)] == [key.id])
    waits(blocked(cluster, key.id, *NAMES[:4]))
    assert asyncio.run(record.found([])).closed == {}
    hers = waits(blocked(cluster, emily.id, NAMES[4]))
    refused_to(cluster, mark, hers)
    for other in (bob, alice):
        assert waits(blocked(cluster, other.id, NAMES[4])) == hers
    approved_by(cluster, mark, hers)
    approved_by(cluster, mark, waits(blocked(cluster, emily.id, W)))


# --- the decision weighs the rule again, on the record as its own transaction reads it --------------------------------


def meet(cluster, requester: str, parts: Iterable[NewPart], kind: Literal["identity", "key"] = "identity") -> None:
    """That ``requester`` (a person, or an API key: ``kind``) met ``parts`` in the company's scope, written in the
    edition's record now (a key with whoever controls it now behind it)."""
    record = cluster.server.edition.new_part_met
    record.meet_now(list(parts), requester=requester, kind=kind, scope=COMPANY, destination=CHATGPT, profile=PROFILE)


def between_the_reads(monkeypatch, work: Callable[[], None]) -> list[set[str]]:
    """``work``, done once, in the next decision, right after it read the record and whom each requester stands for
    (``NewPartsApi._people``): between its first read of the record, which the rule is weighed on before the re-check
    and before the write, and the second, in its own transaction. Gives the requesters each read of whom they stand
    for named, in turn."""
    named = NewPartsApi._people
    asked: list[set[str]] = []

    def people(self: NewPartsApi, requesters: Collection[str]) -> Any:
        found = named(self, requesters)
        if not asked:
            work()
        asked.append(set(requesters))
        return found

    monkeypatch.setattr(NewPartsApi, "_people", people)
    return asked


def approved(answer: Any, state: str = "approved") -> None:
    assert answer.status_code == 200 and answer.json()["state"] == state, answer.text


def refused_between(cluster, mark, card_id: str) -> None:
    """Mark's approval of ``card_id``, with what ``between_the_reads`` does, answers 403 ``requesters``: nothing is
    written, the card still waits, and his list, weighed on the record as it is now, says he may not."""
    answer = decide(cluster, mark, card_id)
    assert answer.status_code == 403 and answer.json()["code"] == "requesters", answer.text
    assert cluster.server.audit.query(action=APPROVED) == []
    [card] = [card for card in listed(cluster, mark) if card["id"] == card_id]
    assert card["parts"][0]["may_approve"] is False


def test_a_third_person_meeting_the_part_between_the_two_reads_changes_nothing(company, monkeypatch):  # noqa: F811
    """Spec test 9, the meeting of someone who is not the decider's: Mark may approve Emily's card of V (he never met
    it); Alice meets V after the decision read the record and before its own transaction reads it again. Weighed again
    on that read, the rule still lets Mark approve (Alice is a second other, never his), and it is approved."""
    cluster, emily, mark, _, alice = company
    hers = waits(blocked(cluster, emily.id, V))
    asked = between_the_reads(monkeypatch, lambda: meet(cluster, alice.id, [V]))
    approved(decide(cluster, mark, hers))
    assert asked == [{emily.id}]


def test_an_unrelated_closed_record_between_the_two_reads_changes_nothing(company, monkeypatch):  # noqa: F811
    """Alice's record closes between the decision's two reads (bounds of one row, her three new parts of three fields
    past both): a closed record only finds the decider among a part's requesters, and Alice is not Mark's, so it is
    approved."""
    cluster, emily, mark, _, alice = company
    hers = waits(blocked(cluster, emily.id, V))
    record = cluster.server.edition.new_part_met
    monkeypatch.setattr(record, "_bound", 1)
    between_the_reads(monkeypatch, lambda: meet(cluster, alice.id, [W, Z, Q]))
    approved(decide(cluster, mark, hers))
    assert asyncio.run(record.found([])).closed == {alice.id: frozenset()}


async def _waiting_card(server, card_id: str) -> Any:
    return (await server.edition.new_parts.cards.waiting())[card_id]


def test_a_meeting_at_a_part_not_approved_changes_nothing(company, monkeypatch):  # noqa: F811
    """Emily's card holds V and W; Mark approves V alone, and meets W between the decision's two reads: the rule is
    weighed again for the parts the approval writes, V alone, which Mark never met, so V is approved (the card
    partly)."""
    cluster, emily, mark, _, _ = company
    hers = waits(blocked(cluster, emily.id, V, W))
    card = on_a(cluster, _waiting_card, cluster.server, hers)
    [at_v] = [index for index, part in enumerate(card.parts) if part.key() == V.key()]
    between_the_reads(monkeypatch, lambda: meet(cluster, mark.id, [W]))
    approved(decide(cluster, mark, hers, parts=[at_v]), "partly")


def test_the_decider_meeting_the_part_between_the_two_reads_refuses_it(company, monkeypatch):  # noqa: F811
    """Spec test 9: Mark may approve Emily's card of V; he meets V himself between the decision's two reads. Weighed
    again on the second read, he is among its requesters with Emily alone: 403 ``requesters``, nothing written."""
    cluster, emily, mark, _, _ = company
    hers = waits(blocked(cluster, emily.id, V))
    between_the_reads(monkeypatch, lambda: meet(cluster, mark.id, [V]))
    refused_between(cluster, mark, hers)


def test_a_key_the_decider_controls_meeting_the_part_between_the_two_reads_refuses_it(company, monkeypatch):  # noqa: F811
    """The Billing CI key, which Mark controls, meets V between the decision's two reads: it is his, so he is among
    the requesters with Emily alone: 403."""
    cluster, emily, mark, _, _ = company
    key, _secret = a_key(cluster)
    cluster.people.add_controller(key.id, mark.id, actor=BY_HAND)
    directory = cluster.server.edition.approvals.directory
    settle(lambda: [found.id for found in directory.controlled(mark.id)] == [key.id])
    hers = waits(blocked(cluster, emily.id, V))
    between_the_reads(monkeypatch, lambda: meet(cluster, key.id, [V], "key"))
    refused_between(cluster, mark, hers)


def test_a_key_whose_behind_gains_the_decider_between_the_two_reads_refuses_it(company, monkeypatch):  # noqa: F811
    """The Billing CI key met V while Bob controlled it, on Emily's card. Between the decision's two reads, Mark comes
    to control it too and it meets V again: Mark stood behind it when it met the part, so it is his, and he is among
    the requesters with Emily alone: 403."""
    cluster, emily, mark, _, _ = company
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    key, _secret = a_key(cluster)
    cluster.people.add_controller(key.id, bob.id, actor=BY_HAND)
    hers = waits(blocked(cluster, emily.id, V))
    assert waits(blocked(cluster, key.id, V)) == hers

    def mark_behind_it() -> None:
        cluster.people.add_controller(key.id, mark.id, actor=BY_HAND)
        meet(cluster, key.id, [V], "key")

    between_the_reads(monkeypatch, mark_behind_it)
    refused_between(cluster, mark, hers)


def test_the_decider_s_own_closed_record_between_the_two_reads_refuses_it(company, monkeypatch):  # noqa: F811
    """Mark's record closes between the decision's two reads (bounds of one row, his three new parts of three fields
    past both, none of them at V's field): he counts as having met every part, so he is among V's requesters with Emily
    alone: 403."""
    cluster, emily, mark, _, _ = company
    hers = waits(blocked(cluster, emily.id, V))
    monkeypatch.setattr(cluster.server.edition.new_part_met, "_bound", 1)
    between_the_reads(monkeypatch, lambda: meet(cluster, mark.id, [W, Z, Q]))
    refused_between(cluster, mark, hers)


def test_the_decider_s_field_row_between_the_two_reads_refuses_it(company, monkeypatch):  # noqa: F811
    """The addendum's A.2 at the decision: Mark, past a bound of values narrowed to one row, meets another value of V's
    field between the decision's two reads, so the record keeps that field for him, and closes nothing: the field finds
    him among the requesters of every value of it, V included, with Emily alone: 403."""
    cluster, emily, mark, _, _ = company
    hers = waits(blocked(cluster, emily.id, V))
    record = cluster.server.edition.new_part_met
    monkeypatch.setattr(record, "_bound", 1)
    meet(cluster, mark.id, [W])  # his one value row, at another field
    between_the_reads(monkeypatch, lambda: meet(cluster, mark.id, [X]))
    refused_between(cluster, mark, hers)
    assert asyncio.run(record.found([])).closed == {}


def test_a_key_that_comes_to_stand_for_an_other_between_the_two_reads_refuses_it(company, monkeypatch):  # noqa: F811
    """Bob, the Billing CI key (nobody controls it, nor did when it met V) and Mark met V: the key counts as itself, so
    Mark has two others, Bob and the key, and may approve. Between the decision's two reads, Bob comes to control the
    key and it meets V again, Bob behind it: weighed again on the second read, the key counts as Bob, Mark has one
    other: 403, nothing written."""
    cluster, _, mark, _, _ = company
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    key, _secret = a_key(cluster)
    his = waits(blocked(cluster, bob.id, V))
    assert waits(blocked(cluster, key.id, V)) == his
    assert waits(blocked(cluster, mark.id, V)) == his
    [card] = listed(cluster, mark)
    assert card["parts"][0]["people"] == 3 and card["parts"][0]["may_approve"] is True

    def bob_behind_it() -> None:
        cluster.people.add_controller(key.id, bob.id, actor=BY_HAND)
        meet(cluster, key.id, [V], "key")

    between_the_reads(monkeypatch, bob_behind_it)
    refused_between(cluster, mark, his)


def test_an_approval_whose_re_check_leaves_no_part_ends_the_card_whatever_was_met_meanwhile(company, monkeypatch):  # noqa: F811
    """Ruling 13: Mark approves V on Emily's card, and meets V himself between the decision's two reads; the re-check
    then finds that a detector stops V now, so nothing is left to approve and the decision only ends the card. Its own
    transaction weighs the rule on nothing (no part is written): 200, refused, no approval kept nor logged, and the card
    no longer waits (before: 403 ``requesters``, the card still waiting though no part of it was left to approve)."""
    cluster, emily, mark, _, _ = company
    hers = waits(blocked(cluster, emily.id, V))

    async def stopped(card: Any, chosen: Any) -> tuple[NewPart, ...]:
        return ()  # a detector stops every part now

    monkeypatch.setattr(cluster.server.edition.new_parts, "_recheck", stopped)
    asked = between_the_reads(monkeypatch, lambda: meet(cluster, mark.id, [V]))
    ended = decide(cluster, mark, hers, parts=[0])  # by its index: "approve all" would ask the list first
    assert ended.status_code == 200, ended.text
    assert ended.json() == {"ok": True, "state": "refused", "approvals": []}
    assert asked == [{emily.id}]  # the decision weighed the rule before the re-check, on its first read
    assert cluster.server.audit.query(action=APPROVED) == []
    with cluster.server.db.connection() as conn:  # its row gone: it waits on no instance
        assert conn.execute("SELECT count(*) FROM ee_new_part_cards").fetchone()[0] == 0


def _tally(requesters: tuple[str, ...]) -> Tally:
    """A tally of V in the company's scope, of ``requesters``."""
    return Tally("t0123456789", COMPANY, CHATGPT, PROFILE, V, requesters, len(requesters), (), (), 1)


def test_the_record_is_weighed_in_the_decision_s_own_transaction_only(company, monkeypatch):  # noqa: F811
    """Review Focus 1: the decision's check (``NewPartsApi._met_held``) reads the record in the first transaction it is
    given, the decision's own write, every time it is called there, and weighs the rule again on it for the parts
    weighed last: it passes while the rule still lets Daniel approve, and refuses once a meeting committed meanwhile
    makes it say no (Daniel's own). In any later transaction (another write of the same request, after the decision
    committed) it reads nothing and passes, whatever was met since, so that a written decision is never answered 403. A
    first read that fails refuses as 503 ``unread``."""
    cluster, emily, _, daniel, _ = company
    api, record, db = cluster.server.edition.new_parts_api, cluster.server.edition.new_part_met, cluster.server.db
    meet(cluster, emily.id, [V])
    me = Decider(daniel.id, True, frozenset())
    named = {emily.id: frozenset({emily.id})}
    weighed = [(MetPlace(COMPANY, CHATGPT, PROFILE, V), _tally((emily.id,)))]
    check = api._met_held(me, named, lambda: weighed)
    with db.transaction() as conn:
        check(conn)
        check(conn)
        meet(cluster, daniel.id, [V])  # committed meanwhile
        with pytest.raises(NotWithoutOthers):
            check(conn)
    with db.transaction() as conn:
        check(conn)  # another transaction: nothing read

    def broken(conn: Any, places: Any) -> Any:
        raise OSError("the database is gone")

    monkeypatch.setattr(record, "found_in", broken)
    with db.transaction() as conn:
        check(conn)  # nothing read there, so nothing that fails
        with pytest.raises(Refused) as unread:
            api._met_held(me, named, lambda: weighed)(conn)
    assert (unread.value.status, unread.value.extra) == (503, {"code": "unread"})


def test_a_meeting_after_the_decision_was_written_changes_nothing_of_it(company, monkeypatch):  # noqa: F811
    """Review Focus 1, through the route: once Mark's approval of Emily's card is written, Mark meets V himself, and
    the same request makes another write of the company's new parts under the decision's check (a prune of the
    approvals, as a reading after a decision may make): the check reads nothing there, and the decision answers 200,
    approved."""
    cluster, emily, mark, _, _ = company
    hers = waits(blocked(cluster, emily.id, V))
    company_parts = cluster.server.edition.new_parts
    record = cluster.server.edition.new_part_met
    deciding = company_parts.cards.decide
    later: list[int] = []

    async def decided_then_more(*args: Any, **kwargs: Any) -> Any:
        done = await deciding(*args, **kwargs)  # written and committed
        where = {"kind": "identity", "scope": COMPANY, "destination": CHATGPT, "profile": PROFILE}
        await record.meet([V], requester=mark.id, **where)
        later.append(await company_parts.backend.prune(datetime(2000, 1, 1, tzinfo=UTC)))
        return done

    monkeypatch.setattr(company_parts.cards, "decide", decided_then_more)
    done = decide(cluster, mark, hers)
    assert done.status_code == 200 and done.json()["state"] == "approved", done.text
    assert len(later) == 1 and [entry.actor for entry in cluster.server.audit.query(action=APPROVED)] == [mark.id]


# --- a record that cannot be read, and what a list asks of it ---------------------------------------------------------


def test_a_record_that_cannot_be_read_refuses_the_list_and_the_approval(company, monkeypatch):  # noqa: F811
    """Spec test 12, the reading's side: the record not read (its read fails, or the decision's own read in its
    transaction fails, or the deciders' routes hold no record at all), the security team's list and an approval answer
    503 ``unread``, and the approval writes nothing: the card still waits, no approval made. A refusal weighs no rule
    and reads no record: it goes through all the same."""
    cluster, emily, mark, _, _ = company
    hers = waits(blocked(cluster, emily.id, V))
    other, third = waits(blocked(cluster, emily.id, W)), waits(blocked(cluster, emily.id, Z))
    record, api = cluster.server.edition.new_part_met, cluster.server.edition.new_parts_api
    read = record.found_in
    calls: list[int] = []

    def broken(conn: Any, places: Any) -> Any:
        raise OSError("the database is gone")

    def second_broken(conn: Any, places: Any) -> Any:  # the decision's first read passes, its own fails
        calls.append(1)
        if len(calls) > 1:
            raise OSError("the database is gone")
        return read(conn, places)

    def unread(answer: Any) -> None:
        assert answer.status_code == 503 and answer.json()["code"] == "unread", answer.text

    for how in ("found", "in its transaction", "no record"):
        if how == "found":
            monkeypatch.setattr(record, "found_in", broken)
        elif how == "in its transaction":
            monkeypatch.setattr(record, "found_in", second_broken)
        else:
            monkeypatch.setattr(record, "found_in", read)
            monkeypatch.setattr(api, "met", None)
        if how != "in its transaction":
            company_session(cluster, mark, "code")
            unread(cluster.a.get(NEW_PARTS))
        unread(decide(cluster, mark, hers))
        assert how != "in its transaction" or len(calls) == 2
    for card_id in (other, third):  # the deciders' routes hold no record; then one whose read fails
        refused = decide(cluster, mark, card_id, "refuse")
        assert refused.status_code == 200 and refused.json()["state"] == "refused", refused.text
        monkeypatch.setattr(api, "met", record)
        monkeypatch.setattr(record, "found_in", broken)
    monkeypatch.setattr(record, "found_in", read)
    [card] = listed(cluster, mark)
    assert card["id"] == hers and cluster.server.audit.query(action=APPROVED) == []
    done = decide(cluster, mark, hers)  # the record read again: Mark never met it
    assert done.status_code == 200, done.text


def test_a_card_s_values_are_not_opened_where_the_record_cannot_be_read(company, monkeypatch):  # noqa: F811
    """The security team's opening of a card's values weighs who may approve it as the list does: where the record
    cannot be read, it answers 503 ``unread``, nothing of the card in its body, and writes no ``approval.opened``
    entry; once it can be, the values show, the opening written once."""
    cluster, emily, mark, _, _ = company
    hers = waits(blocked(cluster, emily.id, V))
    record = cluster.server.edition.new_part_met

    def broken(conn: Any, places: Any) -> Any:
        raise OSError("the database is gone")

    company_session(cluster, mark, "sso")
    with monkeypatch.context() as patch:  # never ``undo``: it would take the tests' license key away too
        patch.setattr(record, "found_in", broken)
        refused = cluster.a.get(f"{NEW_PARTS}/{hers}/values")
    assert refused.status_code == 503 and refused.json()["code"] == "unread", refused.text
    assert hers not in refused.text and "m1" not in refused.text
    assert cluster.server.audit.query(action=OPENED) == []
    shown = cluster.a.get(f"{NEW_PARTS}/{hers}/values")
    assert shown.status_code == 200 and shown.json()["parts"][0]["shown"] == "m1", shown.text
    [entry] = cluster.server.audit.query(action=OPENED)
    assert (entry.actor, entry.details["item"]) == (mark.id, hers)


class _Counted:
    """A connection, each statement it executes noted in ``said``."""

    def __init__(self, conn: Any, said: list[str]) -> None:
        self._conn, self._said = conn, said

    def execute(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        self._said.append(str(statement))
        return self._conn.execute(statement, *args, **kwargs)


def test_the_list_reads_the_record_in_bounded_queries(company, monkeypatch):  # noqa: F811
    """Review Focus 5: 40 cards wait, 20 of a value and 20 of a new field's text: the security team's list reads the
    record once, for every part of every card by its value and every new field's text by its field (60 places), in three
    statements (the value rows, the field rows, the closed records)."""
    cluster, emily, mark, _, _ = company
    limits(cluster, monkeypatch, per_requester=64, per_hour=64)
    for n in range(20):
        waits(blocked(cluster, emily.id, dataclasses.replace(EFFORT, shown=f"v{n}", length=len(f"v{n}"))))
        waits(blocked(cluster, emily.id, _member(f"m{n}")))
    record = cluster.server.edition.new_part_met
    found, found_in = record.found, record.found_in
    asked: list[int] = []
    said: list[str] = []

    async def reading(places: Any) -> Any:
        asked.append(len(places))
        return await found(places)

    def reading_in(conn: Any, places: Any) -> Any:
        return found_in(_Counted(conn, said), places)

    monkeypatch.setattr(record, "found", reading)
    monkeypatch.setattr(record, "found_in", reading_in)
    assert len(listed(cluster, mark)) == 40
    assert asked == [60] and len(said) == 3, (asked, said)
