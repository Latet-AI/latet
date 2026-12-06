"""Every request a server with Latet Enterprise holds back is in the record of who met each company field
(``notes/company-met-record-design.md`` §5.2): the edition's record (``EnterpriseEdition.new_part_met``) holds its
requester for each of its new parts, under the scope the company's card of it would have, before the request is
answered, whoever decides its cards now; a key's row names who controlled it then, and its controllers' list and
decision are as before (spec test 14); a record it closes is in the administration log. Emily asks; Mark and Daniel
are security (the ``company`` fixture of ``test_routes.py``)."""

from __future__ import annotations

import asyncio
import dataclasses
from collections.abc import Mapping

from latet.ee.new_part_met import MET_FULL, MetPlace, write_connections
from latet.gateway.approved_parts import PartsScope

from ...server.test_new_parts_space import provider
from ..people.server_support import BY_HAND, SERVER_TESTS
from .test_new_parts_company import (
    CHATGPT,
    EFFORT,
    PROFILE,
    _who_decides,
    a_key,
    asking,
    codex,
    decide,
    listed,
    machine,
    waited,
)
from .test_routes import company  # noqa: F401 - the fixture: Emily asks, Mark and Daniel are security, Alice audits

pytestmark = SERVER_TESTS
COMPANY = PartsScope("company", "")


def met_by(cluster) -> Mapping[str, frozenset[str]]:
    """Who met Codex's new reasoning effort at ChatGPT's backend, in the company's scope, each with who stood behind
    them, as the edition's record finds them."""
    record = cluster.server.edition.new_part_met
    assert record is not None
    place = MetPlace(COMPANY, CHATGPT, PROFILE, EFFORT)
    return asyncio.run(record.found([place])).met(place).requesters


def test_a_request_held_back_is_in_the_record(company, monkeypatch):  # noqa: F811
    """Emily's Codex request with a new value waits for the security team: once it is answered, the record holds her
    for that value, nobody behind her (a person)."""
    cluster, emily, _, _, _ = company
    sent = provider(monkeypatch)
    token = machine(cluster, emily)
    asking(cluster, emily)
    assert met_by(cluster) == {}
    waited(codex(cluster, token))
    assert sent == [] and met_by(cluster) == {emily.id: frozenset()}


def test_a_key_whose_cards_go_to_its_controllers_is_recorded(company, monkeypatch):  # noqa: F811
    """Spec test 14: a key whose cards go to its controllers (each person deciding their own), controlled by Mark, waits
    for him: the record holds the key under the company's scope with Mark behind it. Its controllers' list and decision
    are as before: no requesters' rule there, so Mark, behind the key that met it, approves it for that key alone."""
    cluster, _, mark, _, _ = company
    sent = provider(monkeypatch)
    _who_decides(cluster, "self")
    key, secret = a_key(cluster)
    cluster.people.add_controller(key.id, mark.id, actor=BY_HAND)
    waited(codex(cluster, secret), security=False, controllers=True)
    assert met_by(cluster) == {key.id: frozenset({mark.id})}
    [card] = [card for card in listed(cluster, mark) if card["owner"] == key.id]
    assert (card["scope_kind"], card["waiting_for"]) == ("key", "controllers") and card["parts"][0]["may_approve"]
    done = decide(cluster, mark, card["id"])
    assert done.status_code == 200 and done.json()["state"] == "approved", done.text
    assert codex(cluster, secret).status_code == 200 and len(sent) == 1


def test_a_record_closed_through_the_edition_is_in_the_administration_log(company, monkeypatch):  # noqa: F811
    """Spec test 6, the edition's own record (``make_new_part_met``'s entry), its bounds narrowed to one row: Emily's
    first new part makes a value row, her second, of another field, a field row, and her third, of a third field,
    closes her record, which the administration log says once, by the server, of her, with nothing of the part;
    another part past both bounds writes no other entry."""
    cluster, emily, _, _, _ = company
    record = cluster.server.edition.new_part_met
    assert record is not None
    monkeypatch.setattr(record, "_bound", 1)

    def meet(shown: str, place: str = EFFORT.place) -> None:
        part = dataclasses.replace(EFFORT, place=place, shown=shown, length=len(shown))
        record.meet_now(
            [part], requester=emily.id, kind="identity", scope=COMPANY, destination=CHATGPT, profile=PROFILE
        )

    meet("ultra")
    meet("mega", "/reasoning/summary")
    assert cluster.server.audit.query(action=MET_FULL) == []
    meet("giga", "/reasoning/budget")
    meet("tera", "/reasoning/depth")
    [entry] = cluster.server.audit.query(action=MET_FULL)
    assert (entry.actor, entry.action, entry.target, entry.details) == ("server", MET_FULL, emily.id, {})


def test_the_edition_s_record_writes_within_its_share_of_the_pool(company):  # noqa: F811
    """The edition's record holds a third of the server's pool past two at once at most for its write transactions
    (``write_connections`` of ``database_pool``), one at least: 2 of the default 10, 1 of the least the setting allows
    (4), beside its two reads."""
    cluster, _, _, _, _ = company
    record = cluster.server.edition.new_part_met
    assert record is not None
    assert record._connections == write_connections(cluster.server.settings.database_pool)
    assert [write_connections(pool) for pool in (4, 5, 8, 10, 11, 100)] == [1, 1, 2, 2, 3, 32]
