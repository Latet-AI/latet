"""What the security team sees of a company card (``notes/unknown-values-design.md`` §6 and Security 6, Task 15 of
``notes/unknown-values-plan.md``): the values a card holds open only under the Live Reviewer's safeguards, to a person
of the security role in a session the company's sign-in opened, once `approval.opened` is in the administration log
(written once an hour at most for each decider and card, and nothing shown when it cannot be). Anywhere else the
security team, the administrators and a key's controllers see kinds, places and counts: a new field says so, and
never its name nor its parent's (a new member's leaves sit below it). Each person is told that what their agents send
goes to the security team. No value nor field name reaches the administration log, its entries or a log line. Emily
asks; Mark and Daniel are security; Alice is an auditor (the ``company`` fixture of ``test_routes.py``)."""

from __future__ import annotations

import json
import logging
from typing import Any

from latet.ee.approvals_api import UNLOGGED
from latet.ee.roles import Role
from latet.gateway import forward
from latet.gateway.profile_ids import agent_label
from latet.server.tokens import route_key

from ...unit.test_mediate_new_parts import CODEX_PATH
from ...unit.test_request_codex_body import CODEX_HEADERS, codex_body
from ..events.servers import company_session
from ..people.server_support import API, BY_HAND, SERVER_TESTS, UI, add_person, as_admin, end_trial, on_trial
from .test_new_parts_company import (
    ADMIN,
    NEW_PARTS,
    PROFILE,
    _who_decides,
    a_key,
    asking,
    codex,
    decide,
    listed,
    machine,
    provider,
    waited,
)
from .test_routes import company  # noqa: F401 - the fixture: Emily asks, Mark and Daniel are security, Alice audits

pytestmark = SERVER_TESTS
OPENED = "approval.opened"
# A request whose body carries a new field inside a known object (``/reasoning/zephyr_mode``) and a new object of its
# own (``/quill_hint``, whose one leaf is ``/quill_hint/marigold``): the names and the values the client chose.
NAMES = ("zephyr_mode", "quill_hint", "marigold")
VALUES = ("lattice", "copper-dawn")


def _fields_body() -> bytes:
    body = codex_body()
    body["reasoning"] = {**body.get("reasoning", {}), "zephyr_mode": "lattice"}
    body["quill_hint"] = {"marigold": "copper-dawn"}
    return json.dumps(body).encode()


def _fields(cluster, token: str):
    return cluster.a.post(f"/u/{route_key(token)}{CODEX_PATH}", content=_fields_body(), headers=CODEX_HEADERS)


def _values(client, card: str, **headers: str):
    return client.get(f"{NEW_PARTS}/{card}/values", headers=headers)


def _opened(cluster) -> list[Any]:
    return cluster.server.audit.query(action=OPENED)


def _everything_logged(server) -> str:
    return json.dumps([(e.actor, e.action, e.target, e.details) for e in server.audit.query(limit=10_000)])


def _effort_card(cluster, emily, mark) -> dict[str, Any]:
    """Emily's request carries a new reasoning effort, ``ultra``: the company's card, as Mark's list shows it."""
    token = machine(cluster, emily)
    asking(cluster, emily)
    waited(codex(cluster, token))
    [card] = listed(cluster, mark)
    return card


def test_values_open_only_in_a_company_sign_in_session(company, monkeypatch):  # noqa: F811
    """Mark's list never shows the value; opening the card's values from a session `latet dashboard`'s code opened is
    refused (403 company-sign-in, nothing written), and so is one from another site's page; from the company's sign-in
    the card shows the value, the opening kept first, naming the card and no value."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    card = _effort_card(cluster, emily, mark)
    assert "ultra" not in json.dumps(card) and "shown" not in card["parts"][0]
    company_session(cluster, mark, "code")
    refused = _values(cluster.a, card["id"])
    assert refused.status_code == 403 and refused.json()["code"] == "company-sign-in", refused.text
    assert "ultra" not in refused.text and _opened(cluster) == []
    company_session(cluster, mark, "sso")
    for site in ("cross-site", "same-site", "none"):
        elsewhere = _values(cluster.a, card["id"], **{"sec-fetch-site": site})
        assert elsewhere.status_code == 403 and "ultra" not in elsewhere.text, (site, elsewhere.text)
    assert _opened(cluster) == []
    assert "ultra" not in cluster.a.get(NEW_PARTS).text  # the list holds none, whatever the session
    shown = _values(cluster.a, card["id"], **{"sec-fetch-site": "same-origin"})
    assert shown.status_code == 200, shown.text
    opened = shown.json()
    assert opened["id"] == card["id"] and opened["values"] is True
    [part] = opened["parts"]
    assert (part["kind"], part["place"], part["shown"], part["people"]) == ("value", "/reasoning/effort", "ultra", 1)
    assert part["may_approve"]
    [entry] = _opened(cluster)
    assert (entry.actor, entry.target) == (mark.id, None)
    assert entry.details == {"kind": "new-parts", "item": card["id"], "route": "security"}


def test_approval_opened_is_written_before_any_value(company, monkeypatch):  # noqa: F811
    """An opening the administration log cannot keep shows nothing of the card (503 opening-unrecorded, in fixed words,
    no value in the body), as a text's does; once it is kept, the values show."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    card = _effort_card(cluster, emily, mark)

    def unwritten(*args, **kwargs):
        raise ConnectionError("the log's database does not answer")

    company_session(cluster, mark, "sso")
    with monkeypatch.context() as patch:  # never ``undo``: it would take the tests' license key away too
        patch.setattr(cluster.server.audit, "record", unwritten)
        refused = _values(cluster.a, card["id"])
    assert refused.status_code == 503, refused.text
    assert refused.json() == {"error": UNLOGGED, "code": "opening-unrecorded"}
    assert "ultra" not in refused.text and _opened(cluster) == []
    shown = _values(cluster.a, card["id"])
    assert shown.status_code == 200 and shown.json()["parts"][0]["shown"] == "ultra"
    assert len(_opened(cluster)) == 1


def test_opened_once_per_decider_per_card(company, monkeypatch):  # noqa: F811
    """One entry for each decider and card in an hour, however often and through whichever instance they open it;
    another decider writes their own; an hour later the same decider's opening is written again."""
    cluster, emily, mark, daniel, _ = company
    provider(monkeypatch)
    card = _effort_card(cluster, emily, mark)
    company_session(cluster, mark, "sso")
    for client in (cluster.a, cluster.b, cluster.a):
        assert _values(client, card["id"]).status_code == 200
    assert [(e.actor, e.details["item"]) for e in _opened(cluster)] == [(mark.id, card["id"])]
    company_session(cluster, daniel, "sso")
    assert _values(cluster.b, card["id"]).status_code == 200
    assert sorted(e.actor for e in _opened(cluster)) == sorted([mark.id, daniel.id])
    cluster.clock.advance(3601)
    company_session(cluster, mark, "sso")
    assert _values(cluster.a, card["id"]).status_code == 200
    assert sorted(e.actor for e in _opened(cluster)) == sorted([mark.id, mark.id, daniel.id])
    assert _values(cluster.b, card["id"]).status_code == 200
    assert len(_opened(cluster)) == 3


def test_outside_sso_a_new_field_shows_no_name(company, monkeypatch):  # noqa: F811
    """Outside a company sign-in session, a new field is "a new field": no place (a new member's leaf sits below the
    member, so even its parent's place can be a name the client chose, ``/quill_hint``), no value, nowhere in the list;
    opened from the company's sign-in, each field shows its place and value."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    token = machine(cluster, emily)
    asking(cluster, emily)
    assert _fields(cluster, token).status_code == 400
    [card] = listed(cluster, mark)
    listing = json.dumps(card)
    for said in (*NAMES, *VALUES):
        assert said not in listing, said
    parts = card["parts"]
    assert sorted(part["kind"] for part in parts) == ["member", "member"]
    assert all(part["place"] is None and "shown" not in part for part in parts)
    assert {part["leaf"] for part in parts} == {"string"}
    company_session(cluster, mark, "sso")
    assert all(
        said not in cluster.a.get(NEW_PARTS).text for said in (*NAMES, *VALUES)
    )  # the list, whatever the session
    opened = _values(cluster.a, card["id"]).json()
    found = {part["place"]: part["shown"] for part in opened["parts"]}
    assert found == {"/reasoning/zephyr_mode": "lattice", "/quill_hint/marigold": "copper-dawn"}


def test_an_administrator_without_the_role_sees_kinds_only(company, monkeypatch):  # noqa: F811
    """Paula, an administrator who controls an API key, sees its card by kinds and counts, in a session of the company's
    sign-in too, and opens no values of it nor of the company's card: the values are the security role's alone. Alice,
    an auditor, opens none either. Nothing is written for them."""
    cluster, emily, mark, _, alice = company
    provider(monkeypatch)
    paula = add_person(cluster, "Paula Grant", "paula.grant@acme.com", Role.ADMIN)
    _who_decides(cluster, "self")
    key, secret = a_key(cluster)
    cluster.people.add_controller(key.id, paula.id, actor=BY_HAND)
    waited(codex(cluster, secret), security=False, controllers=True)
    company_session(cluster, paula, "sso")
    [mine] = cluster.a.get(NEW_PARTS).json()["cards"]
    assert mine["waiting_for"] == "controllers" and "ultra" not in json.dumps(mine)
    refused = _values(cluster.a, mine["id"])
    assert refused.status_code == 403 and refused.json()["code"] == "not-yours" and "ultra" not in refused.text
    _who_decides(cluster, "security")
    card = _effort_card(cluster, emily, mark)
    for who in (paula, alice, emily):
        company_session(cluster, who, "sso")
        refused = _values(cluster.a, card["id"])
        assert refused.status_code == 403 and refused.json()["code"] == "not-yours", (who.id, refused.text)
        assert "ultra" not in refused.text
    assert _opened(cluster) == []


def test_the_role_is_read_again_in_the_opening_s_transaction(company, monkeypatch):  # noqa: F811
    """Mark's security role taken away in PostgreSQL behind this instance's copies between the list and the opening, as
    on another instance a moment before it is heard here: this instance's copies still take him for the security team
    (his list answers), the opening's own transaction does not. 403 not-yours, no value, nothing written."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    card = _effort_card(cluster, emily, mark)
    company_session(cluster, mark, "sso")
    with cluster.server.db.transaction() as conn:
        conn.execute("DELETE FROM roles WHERE subject = %s", (mark.id,))  # past People's copies: none is told
    assert cluster.a.get(NEW_PARTS).status_code == 200  # still, as this instance's copies have it
    refused = _values(cluster.a, card["id"])
    assert refused.status_code == 403 and refused.json()["code"] == "not-yours", refused.text
    assert "ultra" not in refused.text and _opened(cluster) == []


def test_no_values_once_the_cards_no_longer_go_to_the_security_team(company, monkeypatch):  # noqa: F811
    """Who decides changed by hand (so that no change of the route dropped the card that waits): the card's values are
    refused (403 not-routed), as a decision on it is, with no value and nothing written."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    card = _effort_card(cluster, emily, mark)
    cluster.server.edition.settings_store.set_section("approvals", {"changes": "self"}, actor=BY_HAND)
    for server in cluster.servers:
        server.edition.refresh()
    company_session(cluster, mark, "sso")
    refused = _values(cluster.a, card["id"])
    assert refused.status_code == 403 and refused.json()["code"] == "not-routed", refused.text
    assert "ultra" not in refused.text and _opened(cluster) == []


def test_no_values_once_a_trial_ended(company, monkeypatch):  # noqa: F811
    """A card's values are read to decide on it: once a trial ended they are refused (403 trial-ended), as a decision
    and a text's opening are (R61), with no value and nothing written."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    on_trial(cluster)
    card = _effort_card(cluster, emily, mark)
    end_trial(cluster)
    company_session(cluster, mark, "sso")
    refused = _values(cluster.a, card["id"])
    assert refused.status_code == 403 and refused.json()["code"] == "trial-ended", refused.text
    assert "ultra" not in refused.text and _opened(cluster) == []


def test_each_person_is_told(company, monkeypatch):  # noqa: F811
    """/me tells each person whether what their agents send goes to the security team: while central approvals route
    their cards there, and not once each person decides their own again."""
    cluster, emily, _, _, _ = company
    company_session(cluster, emily, "code")
    assert cluster.a.get(f"{API}/me").json()["edition"]["new_parts_to_security"] is True
    _who_decides(cluster, "self")
    company_session(cluster, emily, "code")
    assert cluster.a.get(f"{API}/me").json()["edition"]["new_parts_to_security"] is False


def test_no_value_in_the_audit(company, monkeypatch, caplog):  # noqa: F811
    """Mark opens a card of new fields and approves it: the administration log (its openings, decisions and every
    other entry) and the log lines name no value and no field's name."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    caplog.set_level(logging.DEBUG)
    token = machine(cluster, emily)
    asking(cluster, emily)
    assert _fields(cluster, token).status_code == 400
    [card] = listed(cluster, mark)
    company_session(cluster, mark, "sso")
    assert _values(cluster.a, card["id"]).status_code == 200
    done = cluster.a.post(f"{NEW_PARTS}/{card['id']}", json={"action": "approve"}, headers=UI)
    assert done.status_code == 200 and done.json()["state"] == "approved", done.text
    assert _fields(cluster, token).status_code == 200
    [entry] = _opened(cluster)
    assert entry.details == {"kind": "new-parts", "item": card["id"], "route": "security"}
    logged = _everything_logged(cluster.server)
    lines = "\n".join(record.getMessage() for record in caplog.records)
    for said in (*NAMES, *VALUES):
        assert said not in logged, said
        assert said not in lines, said
    company_session(cluster, mark, "sso")
    approved = cluster.a.get(f"{NEW_PARTS}/approved").text
    assert all(said not in approved for said in (*NAMES, *VALUES))


# --- what a person and an API key's agent are told on a server -------------------------------------------------------


def test_a_key_s_agent_and_the_status_name_its_controllers(company, monkeypatch):  # noqa: F811
    """Without central approvals, an API key with controllers is told the people who control it review what it sent,
    and refused by them, that they refused it; the status counts its card apart from the administration's."""
    cluster, _, _, _, _ = company
    provider(monkeypatch)
    paula = add_person(cluster, "Paula Grant", "paula.grant@acme.com")
    _who_decides(cluster, "self")
    key, secret = a_key(cluster)
    _lone, lone_secret = a_key(cluster, "Docs CI")  # nobody controls it: the administration's
    cluster.people.add_controller(key.id, paula.id, actor=BY_HAND)
    told = codex(cluster, secret).json()["error"]["message"]
    assert told.endswith("The people who control this API key review it; you can retry once they approve.")
    waited(codex(cluster, lone_secret), security=False, administration=True)
    counts = cluster.a.get(f"{ADMIN}/status", headers=as_admin(cluster)).json()["new_parts"]
    assert counts == {"waiting": 2, "administration": 1, "controllers": 1}
    [card] = listed(cluster, paula)
    assert decide(cluster, paula, card["id"], "refuse").status_code == 200
    refused = codex(cluster, secret).json()["error"]["message"]
    assert refused == forward.refused_part_words(agent_label(PROFILE), security=False, controllers=True)
    assert "The people who control this API key refused it" in refused


def test_a_refusal_of_the_security_team_says_so(company, monkeypatch):  # noqa: F811
    """Mark refuses Emily's card: her agent is told her security team refused it, and her refused parts say whose
    refusal it is."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    card = _effort_card(cluster, emily, mark)
    assert decide(cluster, mark, card["id"], "refuse").status_code == 200
    token = machine(cluster, emily)
    told = codex(cluster, token).json()["error"]["message"]
    assert "Your security team refused it" in told
    company_session(cluster, emily, "code")
    [record] = cluster.a.get(f"{API}/new-parts").json()["refused"]
    assert record["refused_by"] == "security"
