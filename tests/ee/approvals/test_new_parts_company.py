"""One approval for every person (``notes/unknown-values-design.md`` §4, Task 14 of ``notes/unknown-values-plan.md``):
on a server with Latet Enterprise and central approvals, the new parts a request carries to a built-in or shared
destination wait on the company's card, which the security team decides; its approval lets every person and API key
through, for that destination (its name and its origin together) and request profile, and never a destination of a
person's own, whose card the security team decides for that person alone. A decider among a part's requesters (they
met it, or control a key that did) approves it only when two others, none of their keys, met it too; a person refuses a
company approval for themselves, and the security role alone revokes it for everyone, in the administration log, which
names no value. Emily asks; Mark and Daniel are security; Alice is an auditor (the ``company`` fixture of
``test_routes.py``)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import threading
from collections.abc import AsyncIterator, Callable
from datetime import timedelta
from typing import Any

import httpx
import pytest
from websockets.asyncio.server import serve

from latet.ee.access import EE, rule_for
from latet.ee.events.admin import ADMINISTERING, PERMISSIONS
from latet.ee.new_parts import NOBODY_MAY, may_approve
from latet.gateway import forward, ws
from latet.gateway.approved_parts import Destination, PartsScope
from latet.gateway.capture import Capture
from latet.gateway.cards import Tally
from latet.gateway.new_parts import NewPart
from latet.gateway.profile_ids import agent_label
from latet.gateway.routes import RouteTable, Upstream
from latet.server import space_parts
from latet.server.tokens import route_key

from ...server.test_new_parts_space import provider
from ...unit.test_mediate_new_parts import CODEX_PATH, _effort
from ...unit.test_request_codex_body import CODEX_HEADERS, codex_body
from ...unit.test_request_outcomes import _Client, _until
from ...unit.test_request_ws_new_parts import _frame
from ..events.servers import company_session
from ..people.server_support import ADMIN_EE, API, BY_HAND, SERVER_TESTS, UI, add_person, as_admin
from .test_routes import company  # noqa: F401 - the fixture: Emily asks, Mark and Daniel are security, Alice audits

pytestmark = SERVER_TESTS
PROFILE = "chatgpt.codex.responses.1"
NEW_PARTS = f"{API}/ee/approvals/new-parts"
ADMIN = "/_latet/server/v1/admin"
APPROVED = "approval.new_part"
REVOKED = "approval.new_part.revoked"
EFFORT = NewPart("value", "/reasoning/effort", "", "string", "ultra", 5, "responses.reasoning.effort")
CHATGPT = Destination("chatgpt", "https://chatgpt.com:443")


# --- the people and keys, their requests ------------------------------------------------------------------------------


def machine(cluster, person) -> str:
    """A computer connected as ``person``: its token, whose route reaches their space."""
    found = cluster.server.identities.enrol(cluster.server.identities.code(person.id), "laptop")
    assert found is not None
    return found[1]


def asking(cluster, person) -> None:
    """The person's settings on `ask`, saved from their dashboard (a tightening: applied at once)."""
    company_session(cluster, person, "code")
    etag = cluster.a.get(f"{API}/config").json()["etag"]
    saved = cluster.a.put(f"{API}/config", json={"unknown_members": "ask", "etag": etag}, headers=UI)
    assert saved.status_code == 200, saved.text
    assert cluster.a.get(f"{API}/config").json()["unknown_members"] == "ask"


def a_key(cluster, name: str = "Billing CI") -> tuple[Any, str]:
    """An API key on `ask`, as the administration sets it: the key, and its secret."""
    key, token = cluster.server.identities.add_key(name)
    path = f"{ADMIN}/identities/{key.id}/settings"
    settings = cluster.a.get(path, headers=as_admin(cluster)).json()["settings"]
    changed = cluster.a.put(path, json={**settings, "unknown_members": "ask"}, headers=as_admin(cluster))
    assert changed.status_code == 200, changed.text
    return key, token


def codex(cluster, token: str, value: str = "ultra", client: Any = None) -> httpx.Response:
    """Codex's request to ChatGPT's backend through the space of ``token``'s identity, its reasoning effort ``value``."""
    sent = client if client is not None else cluster.a
    return sent.post(f"/u/{route_key(token)}{CODEX_PATH}", content=_effort(value), headers=CODEX_HEADERS)


def codex_body_of(**reasoning: str) -> bytes:
    """Codex's body with these reasoning members (``effort``, ``summary``): a new value at each place."""
    body = codex_body()
    body["reasoning"] = {**body.get("reasoning", {}), **reasoning}
    return json.dumps(body).encode()


def waited(
    answer: httpx.Response, *, security: bool = True, administration: bool = False, controllers: bool = False
) -> None:
    """Refused as waiting, its agent told who reviews it (the security team, by default)."""
    assert answer.status_code == 400, answer.text
    whom = {"security": security, "administration": administration, "controllers": controllers}
    words = forward.waiting_words(agent_label(PROFILE), 1, **whom)
    assert answer.json()["error"]["message"] == words


def listed(cluster, who) -> list[dict[str, Any]]:
    """The cards ``who`` may decide, as the decider's list shows them."""
    company_session(cluster, who, "code")
    answer = cluster.a.get(NEW_PARTS)
    assert answer.status_code == 200, answer.text
    return answer.json()["cards"]


def decide(cluster, who, card: str, action: str = "approve", **body: Any) -> httpx.Response:
    company_session(cluster, who, "code")
    return cluster.a.post(f"{NEW_PARTS}/{card}", json={"action": action, **body}, headers=UI)


def approved_by_security(cluster, mark) -> str:
    """The company's card that waits, approved by Mark: the approval's id."""
    [card] = listed(cluster, mark)
    done = decide(cluster, mark, card["id"])
    assert done.status_code == 200 and done.json()["state"] == "approved", done.text
    [approval] = done.json()["approvals"]
    return approval


def everything_logged(server) -> str:
    return json.dumps([(e.actor, e.action, e.target, e.details) for e in server.audit.query(limit=10_000)])


# --- a space's own objects, on the instance's loop ---------------------------------------------------------------------


def on_a(cluster, work, *args: Any) -> Any:
    """``work(*args)`` on the first instance's loop, where its spaces live."""
    return cluster.a.portal.call(work, *args)


async def _parts_of(server, identity_id: str) -> Any:
    runtime = await server.spaces.runtime(server.identities.get(identity_id))
    await runtime.gateway.exception_fresh()  # what the store holds now, as a request reads it first
    return runtime.new_parts


async def _admitted(server, identity_id: str, destination: Destination, own: bool) -> Any:
    parts = await _parts_of(server, identity_id)
    now = parts.now()
    return parts.admission([EFFORT], requester=identity_id, destination=destination, profile=PROFILE, now=now, own=own)


async def _blocked(server, identity_id: str, destination: Destination, own: bool) -> Any:
    parts = await _parts_of(server, identity_id)
    found = await parts.blocked(
        [EFFORT], requester=identity_id, destination=destination, profile=PROFILE, label="Codex", own=own
    )
    return found


# --- the tests -----------------------------------------------------------------------------------------------------


def test_one_security_approval_lets_every_person_and_key_through(company, monkeypatch):  # noqa: F811
    """Emily's, Bob's and an API key's requests carry the same new value to ChatGPT's backend: one company card, met
    by three, which Mark sees by kind, place and counts alone; his approval lets all three through, and the
    administration log names it by kind and place, never its value."""
    cluster, emily, mark, _, _ = company
    sent = provider(monkeypatch)
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    hers, his = machine(cluster, emily), machine(cluster, bob)
    asking(cluster, emily)
    asking(cluster, bob)
    key, secret = a_key(cluster)
    for token in (hers, his, secret):
        waited(codex(cluster, token))
    assert sent == []
    company_session(cluster, emily, "code")
    [mine] = cluster.a.get(f"{API}/new-parts").json()["cards"]
    assert (mine["scope_kind"], mine["waiting_for"]) == ("company", "security")
    company_session(cluster, mark, "code")
    seen = cluster.a.get(NEW_PARTS)
    assert seen.status_code == 200 and "ultra" not in seen.text
    [card] = seen.json()["cards"]
    assert card["id"] == mine["id"] and card["scope_kind"] == "company" and card["destination"] == "chatgpt"
    [part] = card["parts"]
    assert (part["kind"], part["place"], part["people"], part["requests"]) == ("value", "/reasoning/effort", 3, 3)
    assert part["may_approve"] and card["nobody"] is None and "shown" not in part
    approval = approved_by_security(cluster, mark)
    for token in (hers, his, secret):
        assert codex(cluster, token).status_code == 200
    assert len(sent) == 3
    [entry] = cluster.server.audit.query(action=APPROVED)
    assert (entry.actor, entry.target) == (mark.id, None)
    assert entry.details == {
        "approval": approval, "kind": "value", "place": "/reasoning/effort", "destination": "chatgpt",
        "profile": PROFILE, "scope": "company", "issuer": "security", "decision": "approve",
    }  # fmt: skip
    assert "ultra" not in everything_logged(cluster.server) and key.id not in json.dumps(entry.details)
    assert listed(cluster, mark) == []


def test_the_company_s_cards_count_in_the_hour_every_instance_shares(company, monkeypatch):  # noqa: F811
    """M6 under central approvals: Emily's new cards are the company's, opened in its book, and count in the one hour
    every instance shares in Valkey (``rate:new-cards:<keyed hash of her id>``), as her own cards do: twelve opened
    through the other instance in the hour, this one opens no card of hers, though it opened none and none waits."""
    cluster, emily, mark, _, _ = company
    monkeypatch.setattr(space_parts, "HOUR_DEADLINE", 5.0)  # a slow runner's count still answers: never uncounted
    for _ in range(12):  # the other instance's, from her first new card
        assert cluster.servers[1].bus.take(f"new-cards:{emily.id}", 12, 3600)
    assert on_a(cluster, _blocked, cluster.server, emily.id, CHATGPT, False) == ("limit", "hour")
    assert listed(cluster, mark) == []


def test_a_person_s_own_destination_is_approved_for_that_person_alone(company):  # noqa: F811
    """A card of a destination of Emily's own goes to the security team as hers: its approval lets her through there,
    and nobody else, even at the same destination."""
    cluster, emily, mark, _, _ = company
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    own = Destination("relay", "https://relay.example.test:443")
    assert on_a(cluster, _blocked, cluster.server, emily.id, own, True)[0] == "waiting"
    [card] = listed(cluster, mark)
    assert (card["scope_kind"], card["destination"]) == ("identity", "relay")
    done = decide(cluster, mark, card["id"])
    assert done.status_code == 200, done.text
    [approval] = done.json()["approvals"]
    admitted = on_a(cluster, _admitted, cluster.server, emily.id, own, True)
    # Named as the security team's: "a new value your security team approved".
    assert admitted.approvals == () and admitted.company == (approval,) and admitted.missing == ()
    assert on_a(cluster, _admitted, cluster.server, bob.id, own, True).missing == (EFFORT,)
    [entry] = cluster.server.audit.query(action=APPROVED)
    assert (entry.actor, entry.target, entry.details["scope"]) == (mark.id, emily.id, "identity")


def test_the_same_name_at_another_origin_is_not_covered(company, monkeypatch):  # noqa: F811
    """The company's approval names ChatGPT's backend by its name and its origin together: the same name at another
    address is another destination, and a destination of one's own of that very name and origin takes none."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    token = machine(cluster, emily)
    asking(cluster, emily)
    waited(codex(cluster, token))
    approval = approved_by_security(cluster, mark)
    assert on_a(cluster, _admitted, cluster.server, emily.id, CHATGPT, False).company == (approval,)
    elsewhere = Destination("chatgpt", "https://chatgpt.example.test:443")
    assert on_a(cluster, _admitted, cluster.server, emily.id, elsewhere, False).missing == (EFFORT,)
    assert on_a(cluster, _admitted, cluster.server, emily.id, CHATGPT, True).missing == (EFFORT,)


def test_a_security_member_who_alone_met_it_may_not_approve(company, monkeypatch):  # noqa: F811
    cluster, _, mark, daniel, _ = company
    provider(monkeypatch)
    token = machine(cluster, mark)
    asking(cluster, mark)
    waited(codex(cluster, token))
    [card] = listed(cluster, mark)
    assert not card["parts"][0]["may_approve"] and card["nobody"] is None  # Daniel may
    refused = decide(cluster, mark, card["id"])
    assert refused.status_code == 403 and refused.json()["code"] == "requesters", refused.text
    assert cluster.server.audit.query(action=APPROVED) == []
    [seen] = listed(cluster, daniel)
    assert seen["parts"][0]["may_approve"]
    assert decide(cluster, daniel, card["id"]).status_code == 200
    assert codex(cluster, token).status_code == 200


def test_a_decider_among_requesters_may_approve_with_two_others(company, monkeypatch):  # noqa: F811
    """Mark met it with Emily alone: he may not approve it; once Bob meets it too, two others did, and he may."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    tokens = {person.id: machine(cluster, person) for person in (mark, emily, bob)}
    for person in (mark, emily, bob):
        asking(cluster, person)
    waited(codex(cluster, tokens[mark.id]))
    waited(codex(cluster, tokens[emily.id]))
    [card] = listed(cluster, mark)
    assert decide(cluster, mark, card["id"]).json()["code"] == "requesters"
    waited(codex(cluster, tokens[bob.id]))
    [card] = listed(cluster, mark)
    assert card["parts"][0]["may_approve"] and card["parts"][0]["people"] == 3
    assert decide(cluster, mark, card["id"]).status_code == 200


def test_a_key_the_decider_controls_does_not_count(company, monkeypatch):  # noqa: F811
    """Mark controls the Billing CI key: with it and Emily, one other met the part, not two; Bob makes two."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    key, secret = a_key(cluster)
    cluster.people.add_controller(key.id, mark.id, actor=BY_HAND)
    hers, his = machine(cluster, emily), machine(cluster, bob)
    asking(cluster, emily)
    asking(cluster, bob)
    waited(codex(cluster, secret))
    waited(codex(cluster, hers))
    [card] = listed(cluster, mark)
    assert not card["parts"][0]["may_approve"]
    assert decide(cluster, mark, card["id"]).json()["code"] == "requesters"
    waited(codex(cluster, his))
    assert decide(cluster, mark, card["id"]).status_code == 200
    # The rule itself: the decider, a key they control, and the others (the key Quinn's too).
    tally = Tally("t0123456789", PartsScope("company", ""), CHATGPT, PROFILE, EFFORT, ("m", "k", "e"), 3, (), (), 1)
    people = {"m": frozenset({"m"}), "k": frozenset({"q"}), "e": frozenset({"e"})}
    assert not may_approve("m", tally, frozenset({"k"}), people)
    assert may_approve("m", tally, frozenset(), people)
    assert may_approve("x", tally, frozenset({"k"}), people)


def test_nobody_may_says_so_on_the_card(company, monkeypatch):  # noqa: F811
    """Mark and Daniel, the whole security team, each met the part, and nobody else did: none of them may approve it,
    and the card says so."""
    cluster, _, mark, daniel, _ = company
    provider(monkeypatch)
    for person in (mark, daniel):
        token = machine(cluster, person)
        asking(cluster, person)
        waited(codex(cluster, token))
    [card] = listed(cluster, mark)
    assert card["nobody"] == NOBODY_MAY == "nobody-may"  # a code: the dashboard words it (Task 15)
    assert card["parts"][0]["nobody"] and not card["parts"][0]["may_approve"]
    assert decide(cluster, daniel, card["id"]).json()["code"] == "requesters"


def test_a_person_s_own_approval_grants_nothing_while_security_decides(company, monkeypatch):  # noqa: F811
    """Emily approved her own card while each person decided: once the security team decides, it grants her nothing
    (her request waits for the security team), and it counts again once each person decides again."""
    cluster, emily, _, _, _ = company
    sent = provider(monkeypatch)
    token = machine(cluster, emily)
    _who_decides(cluster, "self")
    asking(cluster, emily)
    waited(codex(cluster, token), security=False)
    [card] = cluster.a.get(f"{API}/new-parts").json()["cards"]
    assert card["waiting_for"] == "you"
    mine = cluster.a.post(f"{API}/new-parts/{card['id']}", json={"action": "approve"}, headers=UI)
    assert mine.status_code == 200, mine.text
    assert codex(cluster, token).status_code == 200
    _who_decides(cluster, "security")
    waited(codex(cluster, token))
    company_session(cluster, emily, "code")
    [own] = cluster.a.get(f"{API}/approved-parts").json()["approved"]
    assert (own["issued_by"], own["state"]) == ("you", "suspended")
    _who_decides(cluster, "self")
    assert codex(cluster, token).status_code == 200 and len(sent) == 2


def _who_decides(cluster, changes: str) -> None:
    """Who decides set by the administration (`latet server approvals set --changes`), every instance told."""
    done = cluster.a.put(f"{ADMIN_EE}/approvals/settings", json={"changes": changes}, headers=as_admin(cluster))
    assert done.status_code == 200, done.text
    for server in cluster.servers:
        server.edition.refresh()


def test_central_approvals_off_keeps_company_approvals_and_drops_pending_cards(company, monkeypatch):  # noqa: F811
    """Turned off with the license valid: the company's approvals keep applying, the cards that wait for the security
    team are dropped, and each person's next request opens a card of their own."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    hers, his = machine(cluster, emily), machine(cluster, bob)
    asking(cluster, emily)
    asking(cluster, bob)
    waited(codex(cluster, hers))
    approved_by_security(cluster, mark)
    waited(codex(cluster, his, "mega"))
    assert len(listed(cluster, mark)) == 1
    _who_decides(cluster, "self")
    assert codex(cluster, hers).status_code == 200
    assert listed(cluster, mark) == []
    waited(codex(cluster, his, "mega"), security=False)
    company_session(cluster, bob, "code")
    [card] = cluster.a.get(f"{API}/new-parts").json()["cards"]
    assert (card["scope_kind"], card["waiting_for"]) == ("identity", "you")


def test_a_person_may_refuse_a_company_approval_for_themselves(company, monkeypatch):  # noqa: F811
    """Emily refuses the company's approval for herself: her requests ask again, Bob's still pass; and the security
    team's approval of her new card admits her again (it is not taken as made already)."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    hers, his = machine(cluster, emily), machine(cluster, bob)
    asking(cluster, emily)
    asking(cluster, bob)
    waited(codex(cluster, hers))
    approval = approved_by_security(cluster, mark)
    company_session(cluster, emily, "code")
    [row] = cluster.a.get(f"{API}/approved-parts").json()["approved"]
    assert (row["id"], row["scope_kind"], row["issued_by"], row["state"]) == (approval, "company", "security", "active")
    refused = cluster.a.delete(f"{API}/approved-parts/{approval}", headers=UI)
    assert refused.status_code == 200, refused.text
    [row] = cluster.a.get(f"{API}/approved-parts").json()["approved"]
    assert row["state"] == "refused-for-you"
    waited(codex(cluster, hers))
    assert codex(cluster, his).status_code == 200
    [card] = listed(cluster, mark)
    done = decide(cluster, mark, card["id"])
    assert done.status_code == 200 and done.json()["approvals"] != [approval], done.text
    assert codex(cluster, hers).status_code == 200


def test_only_the_security_role_revokes_for_everyone(company, monkeypatch):  # noqa: F811
    """Alice, an auditor, and Emily revoke nothing for everyone; Emily's own delete refuses it for her alone; Mark's
    revoke stops it for everyone, in the administration log, by kind and place."""
    cluster, emily, mark, _, alice = company
    provider(monkeypatch)
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    hers, his = machine(cluster, emily), machine(cluster, bob)
    asking(cluster, emily)
    asking(cluster, bob)
    waited(codex(cluster, hers))
    approval = approved_by_security(cluster, mark)
    for who in (alice, emily):
        company_session(cluster, who, "code")
        refused = cluster.a.delete(f"{NEW_PARTS}/approved/{approval}", headers=UI)
        assert refused.status_code == 403, refused.text
    company_session(cluster, emily, "code")
    assert cluster.a.delete(f"{API}/approved-parts/{approval}", headers=UI).status_code == 200
    assert codex(cluster, his).status_code == 200  # refused for her alone
    assert cluster.server.audit.query(action=REVOKED) == []
    company_session(cluster, mark, "code")
    [listing] = cluster.a.get(f"{NEW_PARTS}/approved").json()["approved"]
    assert (listing["id"], listing["state"], listing["refused_by"]) == (approval, "active", 1)
    assert "ultra" not in cluster.a.get(f"{NEW_PARTS}/approved").text
    revoked = cluster.a.delete(f"{NEW_PARTS}/approved/{approval}", headers=UI)
    assert revoked.status_code == 200, revoked.text
    waited(codex(cluster, his))
    [entry] = cluster.server.audit.query(action=REVOKED)
    assert entry.actor == mark.id and entry.details["scope"] == "company" and entry.details["decision"] == "revoke"
    assert "ultra" not in everything_logged(cluster.server)


def test_every_new_route_is_under_its_rule_and_mapped_in_the_log():
    for path in ("/approvals/new-parts", "/approvals/new-parts/c0123456789", "/approvals/new-parts/approved",
                 "/approvals/new-parts/approved/a0123456789", "/approvals/new-parts/c0123456789/values",
                 "/approvals/new-parts/approved/a0123456789/renew"):  # fmt: skip
        rule = rule_for(f"{EE}{path}")
        assert rule is not None and rule.path == "/ee/approvals" and rule.feature == "approvals"
    for action in (APPROVED, REVOKED):  # the security role's acts on everyone's behalf, named
        assert PERMISSIONS[action] == "approvals.decide" and action in ADMINISTERING


# --- a revoke reaches the next frame of every space ---------------------------------------------------------------


@contextlib.asynccontextmanager
async def _sockets(mediators: list[Any], relays: list[dict[str, Any]]) -> AsyncIterator[list[Any]]:
    """One loopback provider (ChatGPT's backend, at one origin) and a relay of each space's connection to it, as the
    gateway relays a WebSocket: what each client is sent, and what reached the provider."""
    sent: list[str | bytes] = []

    async def answer(connection):
        turns = 0
        with contextlib.suppress(Exception):
            async for data in connection:
                sent.append(data)
                turns += 1
                event = {"type": "response.created", "response": {"id": f"resp_{turns}", "status": "in_progress"}}
                await connection.send(json.dumps(event))

    async with serve(answer, "127.0.0.1", 0, open_timeout=2, close_timeout=1) as server:
        port = server.sockets[0].getsockname()[1]
        route = Upstream(
            "chatgpt", "/backend-api/codex", f"http://127.0.0.1:{port}", keep_prefix=True, own=False,
            envelope_expected=frozenset({("model", "m")}),
        )  # fmt: skip
        routes = RouteTable([route], (), ())
        cases = []
        for mediator, relay in zip(mediators, relays, strict=True):
            client = _Client()
            client.socket.scope["extensions"] = {"websocket.http.response": {}}
            client.socket.scope["path"], client.socket.scope["raw_path"] = CODEX_PATH, CODEX_PATH.encode()
            task = asyncio.create_task(ws.relay(client.socket, routes, Capture(None), mediator, **relay))
            await _until(lambda client=client, task=task: bool(client.sent) or task.done(), seconds=4)
            cases.append((client, task))
        try:
            yield [_Case(client, task, sent) for client, task in cases]
        finally:
            for client, task in cases:
                client.incoming.put_nowait({"type": "websocket.disconnect", "code": 1000})
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(task, 4)


class _Case:
    def __init__(self, client: Any, task: Any, sent: list[Any]) -> None:
        self.client, self.task, self.sent = client, task, sent

    async def frame(self, value: str) -> dict[str, Any]:
        before = len(self.client.sent)
        self.client.incoming.put_nowait({"type": "websocket.receive", "text": value})
        await _until(lambda: len(self.client.sent) > before or self.task.done(), seconds=5)
        message = self.client.sent[before:][0]
        return json.loads(message["text"]) if message["type"] == "websocket.send" else message


async def _frames_until_revoked(cluster, server, people: list[Any], mark) -> list[Any]:
    """Each person's connection to ChatGPT's backend through their space: the first's frame opens the company's card,
    Mark approves it (through the security team's route), each connection's next frame uses the approval, Mark revokes
    it, and each connection's next frame is what follows."""
    runtimes = [await server.spaces.runtime(server.identities.get(person.id)) for person in people]
    relays = [
        {"new_parts": rt.new_parts, "parts_fresh": rt.gateway.exception_fresh, "requester": person.id}
        for rt, person in zip(runtimes, people, strict=True)
    ]
    async with _sockets([rt.mediator for rt in runtimes], relays) as cases:
        for case in cases:
            first = await case.frame(_frame())
            assert first["type"] == "error" and first["error"]["type"] == "latet_blocked", first
        epochs = [rt.mediator._content_epoch.token for rt in runtimes]
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, _approve_one, cluster, mark)  # through the server's route, on this loop too
        for case in cases:
            assert (await case.frame(_frame()))["type"] == "response.created"
        await loop.run_in_executor(None, _revoke_one, cluster, mark)
        after = [await case.frame(_frame()) for case in cases]
        moved = [rt.mediator._content_epoch.token is not epoch for rt, epoch in zip(runtimes, epochs, strict=True)]
        return [after, moved, len(cases[0].sent)]


def _approve_one(cluster, mark) -> None:
    approved_by_security(cluster, mark)


def _revoke_one(cluster, mark) -> None:
    company_session(cluster, mark, "code")
    [approval] = cluster.a.get(f"{NEW_PARTS}/approved").json()["approved"]
    assert cluster.a.delete(f"{NEW_PARTS}/approved/{approval['id']}", headers=UI).status_code == 200


def test_a_company_revoke_reaches_the_next_frame_of_every_space(company, monkeypatch):  # noqa: F811
    """Emily's and Bob's spaces each relay a connection whose frames the company's approval let through: once Mark
    revokes it, each space's content epoch has moved and each connection that used it ends at its next frame; the
    other instance reads it at its next judging."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    for person in (emily, bob):
        asking(cluster, person)
    after, moved, reached = cluster.a.portal.call(_frames_until_revoked, cluster, cluster.server, [emily, bob], mark)
    assert all(frame["type"] == "websocket.close" and frame["code"] == 1008 for frame in after), after
    assert moved == [True, True]
    assert reached == 2  # each connection's one frame the approval let through, and nothing after the revoke

    async def on_b() -> bool:
        parts = await _parts_of(cluster.servers[1], bob.id)
        [row] = [row for row in parts.held_rows(bob.id) if row.scope.kind == "company"]
        return row.state == "revoked" and not parts.vetted((row.id,), requester=bob.id, now=parts.now())

    assert cluster.b.portal.call(on_b)


def test_a_company_revoke_on_one_instance_reaches_the_next_frame_on_another(company, monkeypatch):  # noqa: F811
    """Bob's space on the second instance relays a connection whose frame opened the company's card: Mark approves it
    and revokes it through the first instance, and the connection ends at its next frame there, which reads the
    company's version with the database's clock (R39 h)."""
    cluster, _, mark, _, _ = company
    provider(monkeypatch)
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    asking(cluster, bob)
    there = cluster.servers[1]
    after, moved, reached = cluster.b.portal.call(_frames_until_revoked, cluster, there, [bob], mark)
    assert after[0]["type"] == "websocket.close" and after[0]["code"] == 1008, after
    assert moved == [True] and reached == 1


# --- no routing nor license read on the event loop ------------------------------------------------------------------


def _watched(found: list[str], name: str, work: Callable[..., Any]) -> Callable[..., Any]:
    """``work``, noting in ``found`` each call made on an event loop's thread (where nothing may wait on PostgreSQL)."""

    def call(*args: Any, **kwargs: Any) -> Any:
        try:
            asyncio.get_running_loop()
        except RuntimeError:  # a worker thread: as it should be
            pass
        else:
            found.append(f"{name} on {threading.current_thread().name}")
        return work(*args, **kwargs)

    return call


def test_no_routing_nor_license_is_read_on_the_event_loop(company, monkeypatch):  # noqa: F811
    """Whom a card goes to (``parts_go_to``: an API key's controllers are read from PostgreSQL) and whether the
    company's approvals apply (``company_parts_apply``: the license's row, which a look may write) are weighed in the
    space's worker thread with each freshness read, never on the event loop: not at a request's admission, its send
    guard, a frame, nor once per listed approval (Important 1 of the review)."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    on_loop: list[str] = []
    for server in cluster.servers:
        for name in ("parts_go_to", "company_parts_apply"):
            monkeypatch.setattr(server.edition, name, _watched(on_loop, name, getattr(server.edition, name)))
    hers = machine(cluster, emily)
    asking(cluster, emily)
    key, secret = a_key(cluster)
    cluster.people.add_controller(key.id, emily.id, actor=BY_HAND)
    waited(codex(cluster, hers))
    waited(codex(cluster, secret))
    approved_by_security(cluster, mark)
    assert codex(cluster, hers).status_code == 200 and codex(cluster, secret).status_code == 200
    company_session(cluster, emily, "code")
    assert len(cluster.a.get(f"{API}/approved-parts").json()["approved"]) == 1
    _who_decides(cluster, "self")  # the key's cards now go to its controller
    waited(codex(cluster, secret, "mega"), security=False, controllers=True)
    assert [card["waiting_for"] for card in listed(cluster, emily)] == ["controllers"]
    assert on_loop == []


# --- an API key's controllers ------------------------------------------------------------------------------------


def _key_card(cluster, who, key) -> dict[str, Any]:
    [card] = [card for card in listed(cluster, who) if card["owner"] == key.id]
    return card


def test_a_key_with_controllers_sends_its_card_to_them_for_that_key_alone(company, monkeypatch):  # noqa: F811
    """Without central approvals, an API key with controllers sends its card to them: the administration's list leaves
    it out, its controller sees it by kinds and counts and decides it, for that key alone, issuer `controllers`; a person
    who does not control it, the security team included, decides nothing of it; and once central approvals are on
    again its card is the security team's, refused to its controller."""
    cluster, emily, _, daniel, alice = company
    sent = provider(monkeypatch)
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    _who_decides(cluster, "self")
    key, secret = a_key(cluster)
    other, other_secret = a_key(cluster, "Payroll CI")
    lone, lone_secret = a_key(cluster, "Docs CI")  # nobody controls it: the administration's
    cluster.people.add_controller(key.id, emily.id, actor=BY_HAND)
    cluster.people.add_controller(other.id, daniel.id, actor=BY_HAND)
    for token in (secret, other_secret):
        waited(codex(cluster, token), security=False, controllers=True)  # the people who control it review it
    waited(codex(cluster, lone_secret), security=False, administration=True)
    administration = cluster.a.get(f"{ADMIN}/new-parts", headers=as_admin(cluster)).json()["cards"]
    assert [card["key"] for card in administration] == [lone.id]
    card = _key_card(cluster, emily, key)
    assert (card["scope_kind"], card["waiting_for"], card["destination"]) == ("key", "controllers", "chatgpt")
    assert card["parts"][0]["may_approve"] and "ultra" not in json.dumps(card)
    assert [one["owner"] for one in listed(cluster, daniel)] == [other.id]  # his key's, never Emily's
    for who in (bob, alice):
        company_session(cluster, who, "code")
        assert cluster.a.get(NEW_PARTS).status_code == 403
        refused = decide(cluster, who, card["id"])
        assert refused.status_code == 403 and refused.json()["code"] == "not-yours", refused.text
    assert decide(cluster, daniel, card["id"]).status_code == 404  # not a key of his
    by_hand = cluster.a.post(f"{ADMIN}/new-parts/{card['id']}", json={"action": "approve"}, headers=as_admin(cluster))
    assert by_hand.status_code == 403 and by_hand.json()["code"] == "not-yours"  # it waits for its controllers
    done = decide(cluster, emily, card["id"])
    assert done.status_code == 200 and done.json()["state"] == "approved", done.text
    assert codex(cluster, secret).status_code == 200 and len(sent) == 1
    waited(codex(cluster, other_secret), security=False, controllers=True)  # for that key alone
    [entry] = cluster.server.audit.query(action=APPROVED)
    assert (entry.actor, entry.target, entry.details["issuer"], entry.details["scope"]) == (
        emily.id, key.id, "controllers", "key",
    )  # fmt: skip
    waited(codex(cluster, secret, "mega"), security=False, controllers=True)
    mega = _key_card(cluster, emily, key)
    _who_decides(cluster, "security")
    refused = decide(cluster, emily, mega["id"])
    assert refused.status_code == 403 and refused.json()["code"] == "not-yours", refused.text
    waited(codex(cluster, secret, "mega"))  # now the company's card


async def _key_book(server, key_id: str) -> Any:
    """The card book of the API key's space on this instance."""
    return (await server.spaces.runtime(server.identities.get(key_id))).new_parts.cards


def test_a_key_s_card_its_controllers_list_ends_30_days_after_it_opened(company, monkeypatch):  # noqa: F811
    """A card past its 30 days, for a key's controllers, whose list reads the key's cards from PostgreSQL past its space
    (``NewPartsApi._keys_cards``): a card the key's book opened 31 days ago is not listed though its row is still there,
    and its controller's decision on it answers 409 ``stale``, approving nothing; a card opened now is listed."""
    cluster, emily, _, _, _ = company
    provider(monkeypatch)
    _who_decides(cluster, "self")
    key, secret = a_key(cluster)
    cluster.people.add_controller(key.id, emily.id, actor=BY_HAND)
    waited(codex(cluster, secret), security=False, controllers=True)  # opened now
    book = on_a(cluster, _key_book, cluster.server, key.id)
    clock = book._clock
    monkeypatch.setattr(book, "_clock", lambda: clock() - timedelta(days=31))
    waited(codex(cluster, secret, "mega"), security=False, controllers=True)  # opened 31 days ago
    monkeypatch.setattr(book, "_clock", clock)
    with cluster.server.db.connection() as conn:
        rows = conn.execute("SELECT card FROM new_part_cards WHERE identity = %s", (key.id,)).fetchall()
    [card] = [card for card in listed(cluster, emily) if card["owner"] == key.id]
    [old] = [str(row[0]) for row in rows if str(row[0]) != card["id"]]
    stale = decide(cluster, emily, old)
    assert stale.status_code == 409 and stale.json()["code"] == "stale", stale.text
    assert cluster.server.audit.query(action=APPROVED) == []


def test_a_controller_decides_nothing_once_a_trial_ended(company, monkeypatch):  # noqa: F811
    from ..people.server_support import end_trial, on_trial

    cluster, emily, _, _, _ = company
    provider(monkeypatch)
    on_trial(cluster)
    _who_decides(cluster, "self")
    key, secret = a_key(cluster)
    cluster.people.add_controller(key.id, emily.id, actor=BY_HAND)
    waited(codex(cluster, secret), security=False, controllers=True)
    card = _key_card(cluster, emily, key)
    end_trial(cluster)
    refused = decide(cluster, emily, card["id"])
    assert refused.status_code == 403 and refused.json()["code"] == "trial-ended", refused.text
    waited(codex(cluster, secret), security=False, controllers=True)


def test_nobody_but_the_security_team_decides_a_company_card(company, monkeypatch):  # noqa: F811
    """Emily, whose request opened it, Alice, an auditor, and Bob, an API key's controller, decide nothing of the
    company's card through the deciders' route; nor does Emily through her own dashboard, which hands it to the
    company's, the security team's alone."""
    cluster, emily, mark, _, alice = company
    provider(monkeypatch)
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    key, _secret = a_key(cluster)
    cluster.people.add_controller(key.id, bob.id, actor=BY_HAND)
    hers = machine(cluster, emily)
    asking(cluster, emily)
    waited(codex(cluster, hers))
    [card] = listed(cluster, mark)
    for who in (emily, alice, bob):
        refused = decide(cluster, who, card["id"])
        assert refused.status_code == 403 and refused.json()["code"] == "not-yours", (who.id, refused.text)
    company_session(cluster, emily, "code")
    own = cluster.a.post(f"{API}/new-parts/{card['id']}", json={"action": "approve"}, headers=UI)
    assert own.status_code == 403 and own.json()["code"] == "not-yours", own.text
    assert cluster.server.audit.query(action=APPROVED) == []
    waited(codex(cluster, hers))
    assert [one["id"] for one in listed(cluster, mark)] == [card["id"]]


# --- the review's minors (R39) ---------------------------------------------------------------------------------------


def test_approve_all_approves_only_the_parts_listed_to_the_decider(company, monkeypatch):  # noqa: F811
    """R39 (a): a decision with its parts left out approves the parts the deciders' list shows (here a detector now
    stops one of the two), and no other."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    company_parts = cluster.server.edition.new_parts
    original = company_parts._recheck

    async def stopping(card, parts):  # "dense" is now a detector's finding
        return [part for part in await original(card, parts) if part.shown != "dense"]

    monkeypatch.setattr(company_parts, "_recheck", stopping)
    hers = machine(cluster, emily)
    asking(cluster, emily)
    both = codex_body_of(effort="ultra", summary="dense")
    sent = cluster.a.post(f"/u/{route_key(hers)}{CODEX_PATH}", content=both, headers=CODEX_HEADERS)
    assert sent.status_code == 400, sent.text
    [card] = listed(cluster, mark)
    assert [part["place"] for part in card["parts"]] == ["/reasoning/effort"] and card["others"] == 1
    done = decide(cluster, mark, card["id"])
    assert done.status_code == 200 and done.json()["state"] == "partly", done.text
    [approval] = done.json()["approvals"]
    row = cluster.server.edition.new_parts.approved.get(approval)
    assert (row.part.place, row.part.shown) == ("/reasoning/effort", "ultra")


def test_the_requesters_rule_counts_independent_people(company, monkeypatch):  # noqa: F811
    """R39 (b): a requesting key counts as the people who control it (where nobody does, together with every other
    such key as one): Emily and a key she controls are one requester beside Mark, and so are two keys of hers; Bob
    makes the second."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    key, secret = a_key(cluster)
    cluster.people.add_controller(key.id, emily.id, actor=BY_HAND)
    mine, hers, his = machine(cluster, mark), machine(cluster, emily), machine(cluster, bob)
    for person in (mark, emily, bob):
        asking(cluster, person)
    for token in (mine, hers, secret):
        waited(codex(cluster, token))
    [card] = listed(cluster, mark)
    assert card["parts"][0]["people"] == 3 and not card["parts"][0]["may_approve"]
    assert decide(cluster, mark, card["id"]).json()["code"] == "requesters"
    waited(codex(cluster, his))
    assert decide(cluster, mark, card["id"]).status_code == 200
    # The rule itself: two keys of one person, a key nobody controls.
    tally = Tally("t0123456789", PartsScope("company", ""), CHATGPT, PROFILE, EFFORT, ("m", "k1", "k2"), 3, (), (), 1)
    people = {"m": frozenset({"m"}), "k1": frozenset({"e"}), "k2": frozenset({"e"})}
    assert not may_approve("m", tally, frozenset(), people)
    assert may_approve("m", tally, frozenset(), {**people, "k2": frozenset()})  # k2, nobody's: an other beside Emily
    assert not may_approve("m", tally, frozenset(), {**people, "k2": frozenset({"m", "e"})})  # a key he controls too


def test_a_company_card_is_not_decided_once_central_approvals_are_off(company, monkeypatch):  # noqa: F811
    """R39 (d): with the cards no longer going to the security team (who decides changed, here by hand, so that no
    change of the route dropped them), a decision on a company card is refused (403 `not-routed`), and the card that
    still waits is dropped at the next read of the deciders' list."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    hers = machine(cluster, emily)
    asking(cluster, emily)
    waited(codex(cluster, hers))
    [card] = listed(cluster, mark)
    cluster.server.edition.settings_store.set_section("approvals", {"changes": "self"}, actor=BY_HAND)
    for server in cluster.servers:
        server.edition.refresh()
    refused = decide(cluster, mark, card["id"])
    assert refused.status_code == 403 and refused.json()["code"] == "not-routed", refused.text
    assert listed(cluster, mark) == []
    with cluster.server.db.connection() as conn:
        assert conn.execute("SELECT count(*) FROM ee_new_part_cards").fetchone()[0] == 0
    waited(codex(cluster, hers), security=False)  # her own card now


def test_a_company_approval_is_revoked_for_everyone_once_central_approvals_are_off(company, monkeypatch):  # noqa: F811
    """Ruling R49 (1): with central approvals turned off and the license valid, the company's approvals keep applying
    until revoked or ended (design §4), so the security team still revokes one for everyone: the routing weighs a
    decision, never a revoke. Emily's request passes on Mark's approval after the change, his revoke answers 200, in
    the administration log, and her next request waits again, on her own card now."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    hers = machine(cluster, emily)
    asking(cluster, emily)
    waited(codex(cluster, hers))
    approval = approved_by_security(cluster, mark)
    cluster.server.edition.settings_store.set_section("approvals", {"changes": "self"}, actor=BY_HAND)
    for server in cluster.servers:
        server.edition.refresh()
    assert codex(cluster, hers).status_code == 200  # the company's approval still applies
    company_session(cluster, mark, "code")
    revoked = cluster.a.delete(f"{NEW_PARTS}/approved/{approval}", headers=UI)
    assert revoked.status_code == 200, revoked.text
    [entry] = cluster.server.audit.query(action=REVOKED)
    assert entry.actor == mark.id and entry.details["decision"] == "revoke"
    waited(codex(cluster, hers), security=False)


# --- whom the cards go to, as of when (L303) ---------------------------------------------------------------------------


def _moved_while_rechecked(cluster, monkeypatch, key, move: Callable[[], object]) -> None:
    """The key's space on the first instance, its parts read again for a decision and then ``move`` made, in a thread
    and before the decision's write: whom its cards go to changes between the decision's two weighings and its write,
    and no instance is told (no ``edition.refresh()``), so that the space's routing still says what it read."""
    parts = on_a(cluster, cluster.server.spaces.runtime, key).new_parts
    original = parts._recheck

    async def moving(record, chosen):
        found = await original(record, chosen)
        await asyncio.to_thread(move)
        return found

    monkeypatch.setattr(parts, "_recheck", moving)


def test_a_controller_s_decision_is_refused_when_central_approvals_turn_on_during_its_re_check(company, monkeypatch):  # noqa: F811
    """L303(2): Emily, who controls the key, approves its card; while its parts are read again, central approvals are
    turned on. Her decision's transaction weighs the key's route as it finds it: 403 `not-yours`, nothing approved nor
    logged, and the key's next request waits for the security team, on the company's card."""
    cluster, emily, _, _, _ = company
    provider(monkeypatch)
    _who_decides(cluster, "self")
    key, secret = a_key(cluster)
    cluster.people.add_controller(key.id, emily.id, actor=BY_HAND)
    waited(codex(cluster, secret), security=False, controllers=True)
    card = _key_card(cluster, emily, key)
    store = cluster.server.edition.settings_store
    _moved_while_rechecked(
        cluster, monkeypatch, key, lambda: store.set_section("approvals", {"changes": "security"}, actor=BY_HAND)
    )
    refused = decide(cluster, emily, card["id"])
    assert refused.status_code == 403 and refused.json()["code"] == "not-yours", refused.text
    assert cluster.server.audit.query(action=APPROVED) == []
    for server in cluster.servers:
        server.edition.refresh()
    waited(codex(cluster, secret))  # the company's card now


def test_the_administration_decides_no_key_card_whose_route_moved_during_its_re_check(company, monkeypatch):  # noqa: F811
    """L303(2): the administration approves the card of a key nobody controls; while its parts are read again, Emily is
    granted control of the key. The decision's transaction weighs the key's route as it finds it: 403 `not-yours`,
    nothing approved nor logged, and the card waits for its controller, listed to Emily."""
    cluster, emily, _, _, _ = company
    provider(monkeypatch)
    _who_decides(cluster, "self")
    key, secret = a_key(cluster)
    waited(codex(cluster, secret), security=False, administration=True)
    [card] = cluster.a.get(f"{ADMIN}/new-parts", headers=as_admin(cluster)).json()["cards"]
    _moved_while_rechecked(
        cluster, monkeypatch, key, lambda: cluster.people.add_controller(key.id, emily.id, actor=BY_HAND)
    )
    decided = cluster.a.post(f"{ADMIN}/new-parts/{card['id']}", json={"action": "approve"}, headers=as_admin(cluster))
    assert decided.status_code == 403 and decided.json()["code"] == "not-yours", decided.text
    assert cluster.server.audit.query(action=APPROVED) == []
    mine = _key_card(cluster, emily, key)
    assert (mine["id"], mine["waiting_for"]) == (card["id"], "controllers")
    waited(codex(cluster, secret), security=False, controllers=True)


def _controllers_unread(cluster, monkeypatch) -> Callable[[], None]:
    """Who controls an API key cannot be read in a transaction on the first instance (the database fails there), as
    central approvals read it: what puts it back."""
    directory = cluster.server.edition.approvals.directory
    real = directory.controllers

    def failing(key_id: str, *, conn: Any = None) -> Any:
        if conn is not None:
            raise OSError("the database did not answer")
        return real(key_id)

    monkeypatch.setattr(directory, "controllers", failing)
    return lambda: monkeypatch.setattr(directory, "controllers", real)


def _approvals_kept(cluster, key) -> int:
    with cluster.server.db.connection() as conn:
        return conn.execute("SELECT count(*) FROM approved_parts WHERE identity = %s", (key.id,)).fetchone()[0]


def test_the_administration_decides_nothing_when_who_controls_the_key_cannot_be_read(company, monkeypatch):  # noqa: F811
    """L303(2), a read error refuses: the administration approves the card of a key nobody controls, and who controls
    the key cannot be read in the decision's transaction. The write is refused, never routed to the administration for
    want of an answer: no approval kept nor logged, and the card still waits for the administration."""
    cluster, _, _, _, _ = company
    provider(monkeypatch)
    _who_decides(cluster, "self")
    key, secret = a_key(cluster)
    waited(codex(cluster, secret), security=False, administration=True)
    [card] = cluster.a.get(f"{ADMIN}/new-parts", headers=as_admin(cluster)).json()["cards"]
    restore = _controllers_unread(cluster, monkeypatch)
    decided = cluster.a.post(f"{ADMIN}/new-parts/{card['id']}", json={"action": "approve"}, headers=as_admin(cluster))
    restore()
    assert decided.status_code == 500, decided.text
    assert cluster.server.audit.query(action=APPROVED) == [] and _approvals_kept(cluster, key) == 0
    [still] = cluster.a.get(f"{ADMIN}/new-parts", headers=as_admin(cluster)).json()["cards"]
    assert still["id"] == card["id"]
    waited(codex(cluster, secret), security=False, administration=True)


def test_a_controller_decides_nothing_when_who_controls_the_key_cannot_be_read(company, monkeypatch):  # noqa: F811
    """L303(2), a read error refuses: Emily, who controls the key, approves its card, and who controls the key cannot be
    read where the decision's transaction weighs its route. The write is refused: no approval kept nor logged, and the
    card still waits for its controllers."""
    cluster, emily, _, _, _ = company
    provider(monkeypatch)
    _who_decides(cluster, "self")
    key, secret = a_key(cluster)
    cluster.people.add_controller(key.id, emily.id, actor=BY_HAND)
    waited(codex(cluster, secret), security=False, controllers=True)
    card = _key_card(cluster, emily, key)
    restore = _controllers_unread(cluster, monkeypatch)
    refused = decide(cluster, emily, card["id"])
    restore()
    assert refused.status_code == 500, refused.text
    assert cluster.server.audit.query(action=APPROVED) == [] and _approvals_kept(cluster, key) == 0
    assert _key_card(cluster, emily, key)["id"] == card["id"]
    waited(codex(cluster, secret), security=False, controllers=True)


def _nested_connections(server, monkeypatch) -> list[str]:
    """Every time a thread of the new parts' writes (``latet-parts``) asks the pool of ``server`` for a connection while
    it holds one already, by the thread's name: a second connection while a write's transaction holds one."""
    pool, held, nested = server.db.pool, threading.local(), []
    real = pool.connection

    @contextlib.contextmanager
    def tracked(*args: Any, **kwargs: Any):
        depth = getattr(held, "depth", 0)
        if depth and threading.current_thread().name.startswith("latet-parts"):
            nested.append(threading.current_thread().name)
        held.depth = depth + 1
        try:
            with real(*args, **kwargs) as conn:
                yield conn
        finally:
            held.depth = depth

    monkeypatch.setattr(pool, "connection", tracked)
    return nested


def test_no_decision_reads_the_license_while_its_transaction_holds_a_connection(company, monkeypatch):  # noqa: F811
    """Task 1's fix round: whom a key's card goes to is weighed in the decision's transaction, the license read before
    it (this instance's copy, which reads its row once it is dropped or old). With the copy dropped while each card's
    parts are read again, neither the administration's decision nor a controller's asks for a second connection in a
    thread whose transaction holds one, and both are made."""
    cluster, emily, _, _, _ = company
    provider(monkeypatch)
    _who_decides(cluster, "self")
    lone, lone_secret = a_key(cluster, "Docs CI")  # nobody controls it: the administration's
    key, secret = a_key(cluster)
    cluster.people.add_controller(key.id, emily.id, actor=BY_HAND)
    waited(codex(cluster, lone_secret), security=False, administration=True)
    waited(codex(cluster, secret), security=False, controllers=True)
    [theirs] = cluster.a.get(f"{ADMIN}/new-parts", headers=as_admin(cluster)).json()["cards"]
    hers = _key_card(cluster, emily, key)
    licenses = cluster.server.edition.licensing.store
    _moved_while_rechecked(cluster, monkeypatch, lone, licenses.drop)
    _moved_while_rechecked(cluster, monkeypatch, key, licenses.drop)
    nested = _nested_connections(cluster.server, monkeypatch)
    by_hand = cluster.a.post(f"{ADMIN}/new-parts/{theirs['id']}", json={"action": "approve"}, headers=as_admin(cluster))
    assert by_hand.status_code == 200, by_hand.text
    done = decide(cluster, emily, hers["id"])
    assert done.status_code == 200, done.text
    assert nested == []


def test_a_stale_copy_of_the_settings_drops_no_company_card(company, monkeypatch):  # noqa: F811
    """L303(3): central approvals are on, and Emily's request opened the company's card; the instance that serves
    Mark's list holds a copy of the settings older than the database's (central approvals off). Its list drops nothing:
    the drop is decided in its own transaction, after the company's lock, from the settings as stored."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    hers = machine(cluster, emily)
    asking(cluster, emily)
    waited(codex(cluster, hers))
    central = cluster.server.edition.approvals
    stale = central.settings().model_copy(update={"changes": "self"})
    monkeypatch.setattr(central, "settings", lambda: stale)
    [card] = listed(cluster, mark)
    assert card["waiting_for"] == "security"
    with cluster.server.db.connection() as conn:
        assert conn.execute("SELECT count(*) FROM ee_new_part_cards").fetchone()[0] == 1


async def _epochs(server, people: list[Any]) -> list[Any]:
    return [(await server.spaces.runtime(server.identities.get(p.id))).mediator._content_epoch.token for p in people]


def test_a_narrowing_moves_the_epoch_of_the_spaces_it_reaches(company, monkeypatch):  # noqa: F811
    """R39 (e): a refusal for oneself moves the content epoch of that person's space alone, a revoke of an approval the
    security team made for one person that person's alone, and a revoke of the company's every space's."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    hers, his = machine(cluster, emily), machine(cluster, bob)
    asking(cluster, emily)
    asking(cluster, bob)
    waited(codex(cluster, hers))
    approval = approved_by_security(cluster, mark)
    assert codex(cluster, hers).status_code == 200 and codex(cluster, his).status_code == 200
    people = [emily, bob]
    before = on_a(cluster, _epochs, cluster.server, people)
    company_session(cluster, emily, "code")
    assert cluster.a.delete(f"{API}/approved-parts/{approval}", headers=UI).status_code == 200
    after = on_a(cluster, _epochs, cluster.server, people)
    assert [a is not b for a, b in zip(after, before, strict=True)] == [True, False]
    own = Destination("relay", "https://relay.example.test:443")
    assert on_a(cluster, _blocked, cluster.server, emily.id, own, True)[0] == "waiting"
    [card] = listed(cluster, mark)
    [hers_alone] = decide(cluster, mark, card["id"]).json()["approvals"]
    before = on_a(cluster, _epochs, cluster.server, people)
    company_session(cluster, mark, "code")
    assert cluster.a.delete(f"{NEW_PARTS}/approved/{hers_alone}", headers=UI).status_code == 200
    after = on_a(cluster, _epochs, cluster.server, people)
    assert [a is not b for a, b in zip(after, before, strict=True)] == [True, False]
    before = after
    assert cluster.a.delete(f"{NEW_PARTS}/approved/{approval}", headers=UI).status_code == 200
    after = on_a(cluster, _epochs, cluster.server, people)
    assert [a is not b for a, b in zip(after, before, strict=True)] == [True, True]


def test_the_re_check_builds_a_space_under_no_decider_s_guard(company, monkeypatch):  # noqa: F811
    """R39 (f): a part read again in its opener's space, during a decision whose writes are weighed by its decider's
    check, builds and uses that space with no such check: what it writes is never refused, or let through, by it."""
    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    hers = machine(cluster, emily)
    asking(cluster, emily)
    waited(codex(cluster, hers))
    [card] = listed(cluster, mark)
    spaces = cluster.server.spaces
    seen: list[Any] = []
    built = spaces.runtime

    async def runtime(identity, *args: Any, **kwargs: Any) -> Any:
        seen.append(space_parts._GUARD.get())
        return await built(identity, *args, **kwargs)

    monkeypatch.setattr(spaces, "runtime", runtime)
    assert decide(cluster, mark, card["id"]).status_code == 200
    assert seen and all(guard is None for guard in seen), seen


async def _started(servers: list[Any]) -> list[Any]:
    """Each instance's first read of the company's approvals at a start of Latet, both at once: a new ``NewParts`` over
    each instance's company store, read (``ready``) together."""
    from latet.ee.new_parts import make_company_parts

    parts = [make_company_parts(server.edition, server) for server in servers]
    await asyncio.gather(*(one.ready() for one in parts))
    return [[(row.id, row.state) for row in one.approved.rows] for one in parts]


def test_a_release_s_declaration_ends_a_company_approval_once(company, monkeypatch):  # noqa: F811
    """The company's approval of `ultra`, made before a release that declares it: both instances start that release at
    once, each in flight before either writes, and it is declared once, in the administration log once, its actor
    Latet itself and no target, by kind and place, never the value. It grants Emily nothing from then on (the release
    knows `ultra` itself), and the security team's list says it is now known to Latet."""
    from latet.gateway import declared_parts
    from latet.gateway.declared_parts import Declared
    from latet.server.space_parts import SealedParts

    cluster, emily, mark, _, _ = company
    provider(monkeypatch)
    hers = machine(cluster, emily)
    asking(cluster, emily)
    waited(codex(cluster, hers))
    approval = approved_by_security(cluster, mark)
    assert codex(cluster, hers).status_code == 200
    monkeypatch.setattr(
        declared_parts, "DECLARED", (Declared(PROFILE, "chatgpt", "value", "/reasoning/effort", "ultra", "0.16.1"),)
    )
    both = threading.Barrier(2, timeout=30)
    real = SealedParts._declare

    def at_once(self: Any, declared: Any, actor: str, guard: Any) -> int:
        both.wait()  # each instance's declaration in flight before either writes
        return real(self, declared, actor, guard)

    monkeypatch.setattr(SealedParts, "_declare", at_once)
    assert on_a(cluster, _started, cluster.servers) == [[(approval, "declared")], [(approval, "declared")]]
    [entry] = cluster.server.audit.query(action="approval.new_part.declared")
    assert (entry.actor, entry.target) == ("server", None)
    assert entry.details == {
        "approval": approval, "kind": "value", "place": "/reasoning/effort", "destination": "chatgpt",
        "profile": PROFILE, "scope": "company", "issuer": "security", "decision": "declare", "since": "0.16.1",
    }  # fmt: skip
    assert "ultra" not in everything_logged(cluster.server)
    admitted = on_a(cluster, _admitted, cluster.server, emily.id, CHATGPT, False)
    assert admitted.company == () and admitted.missing == (EFFORT,)
    company_session(cluster, mark, "code")
    [listing] = cluster.a.get(f"{NEW_PARTS}/approved").json()["approved"]
    assert (listing["id"], listing["state"]) == (approval, "declared")


def flagged(cluster, token: str, value: str) -> httpx.Response:
    """Codex's request through the space of ``token``'s identity, carrying a new field whose value is ``value``."""
    body = json.dumps({**codex_body(), "x_flag": value}).encode()
    return cluster.a.post(f"/u/{route_key(token)}{CODEX_PATH}", content=body, headers=CODEX_HEADERS)


def test_any_text_follows_the_requesters_rule_and_the_licence(company, monkeypatch):  # noqa: F811
    """Design §4a: approving any text at a new field of a company card follows the rules every approval of it follows.
    Mark alone met it: he may not approve it as any text either; Daniel may, for everyone, and Emily's and Mark's next
    requests pass with other values there. The security team's list says *any text* with no place, and the log's entry
    says it with no value. Once the trial ends, the company's approval of any text stops applying."""
    from ..people.server_support import end_trial, on_trial

    cluster, emily, mark, daniel, _ = company
    sent = provider(monkeypatch)
    on_trial(cluster)
    hers, his = machine(cluster, emily), machine(cluster, mark)
    asking(cluster, emily)
    asking(cluster, mark)
    waited(flagged(cluster, his, "ab12cd34"))
    [card] = listed(cluster, mark)
    [part] = card["parts"]
    assert (part["kind"], part["leaf"], part["place"], part["may_approve"]) == ("member", "string", None, False)
    refused = decide(cluster, mark, card["id"], parts=[0], any_text=[0])
    assert refused.status_code == 403 and refused.json()["code"] == "requesters", refused.text
    wrong = decide(cluster, daniel, card["id"], any_text=[1])
    assert wrong.status_code == 400 and wrong.json()["code"] == "any-text", wrong.text
    assert cluster.server.audit.query(action=APPROVED) == []
    done = decide(cluster, daniel, card["id"], any_text=[0])
    assert done.status_code == 200 and done.json()["state"] == "approved", done.text
    [approval] = done.json()["approvals"]
    for token, value in ((hers, "9f00e1a2"), (his, "turn-13")):
        assert flagged(cluster, token, value).status_code == 200, value
    assert len(sent) == 2
    company_session(cluster, mark, "code")
    [listing] = cluster.a.get(f"{NEW_PARTS}/approved").json()["approved"]
    assert (listing["id"], listing["any_text"], listing["place"], listing["kind"]) == (approval, True, None, "member")
    [entry] = cluster.server.audit.query(action=APPROVED)
    assert (entry.actor, entry.details["any_text"], entry.details["kind"]) == (daniel.id, True, "member")
    logged = everything_logged(cluster.server)
    for text in ("ab12cd34", "9f00e1a2", "turn-13", "x_flag"):
        assert text not in logged
    end_trial(cluster)
    waited(flagged(cluster, hers, "turn-14"))
    assert len(sent) == 2


def test_any_text_weighs_every_value_the_field_was_met_with(company, monkeypatch):  # noqa: F811
    """Review I1 (Ruling R50): Mark sent the new field with one value, Emily with another. Her card's part is not his
    by its value, but approving it as any text reaches his value too: the list says he may not, and deciding it so
    answers 403 ``requesters``. Once Bob sends the field too, two other people met it: the list says he may, and his
    approval lets every value of theirs through, the other cards at that field ending with it."""
    cluster, emily, mark, _, _ = company
    sent = provider(monkeypatch)
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    tokens = {person.id: machine(cluster, person) for person in (mark, emily, bob)}
    for person in (mark, emily, bob):
        asking(cluster, person)
    waited(flagged(cluster, tokens[mark.id], "m1"))
    waited(flagged(cluster, tokens[emily.id], "e1"))
    [hers] = [card for card in listed(cluster, mark) if card["parts"][0]["may_approve"]]  # Mark's own he may not
    assert hers["parts"][0]["may_any_text"] is False
    refused = decide(cluster, mark, hers["id"], any_text=[0])
    assert refused.status_code == 403 and refused.json()["code"] == "requesters", refused.text
    waited(flagged(cluster, tokens[bob.id], "b1"))
    [again] = [card for card in listed(cluster, mark) if card["id"] == hers["id"]]
    assert again["parts"][0]["may_any_text"] is True
    done = decide(cluster, mark, hers["id"], any_text=[0])
    assert done.status_code == 200 and done.json()["state"] == "approved", done.text
    for person, value in ((mark, "m2"), (emily, "e2"), (bob, "b2")):
        assert flagged(cluster, tokens[person.id], value).status_code == 200, value
    assert len(sent) == 3 and listed(cluster, mark) == []


@pytest.mark.parametrize("path", ["refused", "approved"])
def test_any_text_counts_the_field_s_refused_records_and_approvals(company, monkeypatch, path):  # noqa: F811
    """Review I1, round 2 (Ruling R51): Mark sent the field with one value, Emily with another. Mark's own card is gone
    before he decides Emily's as any text: he refused it himself (path A), or Daniel approved its value (path B). Its
    record, or the approval, still counts him: the list says he may not approve Emily's as any text, and deciding it so
    answers 403 ``requesters``; once Bob sends the field too, two other people met it, and he may."""
    cluster, emily, mark, daniel, _ = company
    provider(monkeypatch)
    bob = add_person(cluster, "Bob Stone", "bob.stone@acme.com")
    tokens = {person.id: machine(cluster, person) for person in (mark, emily, bob)}
    for person in (mark, emily, bob):
        asking(cluster, person)
    waited(flagged(cluster, tokens[mark.id], "m1"))
    waited(flagged(cluster, tokens[emily.id], "e1"))
    cards = listed(cluster, mark)
    [marks] = [card["id"] for card in cards if not card["parts"][0]["may_approve"]]
    [hers] = [card["id"] for card in cards if card["parts"][0]["may_approve"]]
    # Path A: Mark refuses his own card (a refusal weighs no requesters' rule); path B: Daniel approves its value.
    gone = decide(cluster, mark, marks, "refuse") if path == "refused" else decide(cluster, daniel, marks)
    assert gone.status_code == 200, gone.text
    [card] = listed(cluster, mark)
    assert card["id"] == hers and card["parts"][0]["may_any_text"] is False
    refused = decide(cluster, mark, hers, any_text=[0])
    assert refused.status_code == 403 and refused.json()["code"] == "requesters", refused.text
    waited(flagged(cluster, tokens[bob.id], "b1"))
    [again] = [card for card in listed(cluster, mark) if card["id"] == hers]
    assert again["parts"][0]["may_any_text"] is True
    done = decide(cluster, mark, hers, any_text=[0])
    assert done.status_code == 200 and done.json()["state"] == "approved", done.text
    assert flagged(cluster, tokens[emily.id], "e2").status_code == 200
