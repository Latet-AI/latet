"""New parts on two instances of one server (``notes/unknown-values-design.md`` §5, Task 13 of
``notes/unknown-values-plan.md``, the pattern of ``test_request_policy_instances.py``): the approvals and cards of a
person's space are PostgreSQL's, and their counter (``<id>:parts``) is read with the database's clock before a request
or a frame is judged, so that an approval or a revoke made on one instance decides the next request and the next frame
on the other at once, with no message between them; a revoke read so moves that instance's content epoch."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator

import httpx
import pytest

from latet.api.rest import API
from latet.gateway.app import create_app

from ..unit.test_request_ws_coverage import socket_case
from ..unit.test_request_ws_new_parts import ROUTES, _frame
from .support import listening, until
from .test_new_parts_space import approve, asking, codex_of, provider, waited, waiting_words

pytestmark = pytest.mark.server

UI = {"x-latet-ui": "1"}


async def _both_asking(here, there) -> None:
    await asking(here)
    await until(lambda: there.config.unknown_members == "ask")  # the other instance hears her settings


async def test_a_revoke_on_one_instance_reaches_the_next_request_on_another(instances, monkeypatch):
    a, b = instances
    sent = provider(monkeypatch)
    person, _ = a.identities.add_person("Ada", "ada@example.com")
    async with listening(a, b):
        here, there = await a.spaces.runtime(person), await b.spaces.runtime(person)
        await _both_asking(here, there)
        async with codex_of(b, there) as on_b:
            waited(await on_b())  # its card opened on B, read on A from PostgreSQL
            decided = await approve(here, person.id)
            [approval] = decided.approvals
            assert (await on_b()).status_code == 200 and len(sent) == 1  # approved on A: B admits it at once
            epoch = there.mediator._content_epoch.token
            assert await here.new_parts.revoke(approval, person.id)
            waited(await on_b())  # revoked on A: B refuses it at once
            assert len(sent) == 1
            assert there.mediator._content_epoch.token is not epoch  # what B verified before it is not reused
            assert there.new_parts.approved.get(approval).state == "revoked"


@contextlib.asynccontextmanager
async def _dashboard_of(server, runtime, identity_id: str) -> AsyncIterator[httpx.AsyncClient]:
    """The identity's dashboard API through its space here, as the server's gate hands on a signed-in person's request
    (``latet.identity``: whom the server signed in)."""
    app = create_app(runtime.gateway)

    async def signed_in(scope, receive, send):
        await app({**scope, "latet.identity": identity_id} if scope["type"] == "http" else scope, receive, send)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=signed_in), base_url=server.settings.url) as client,
    ):
        yield client


async def test_a_card_opened_on_one_instance_is_listed_and_decided_on_another(instances, monkeypatch):
    """Her dashboard on A reads her new parts again where B wrote them since (their counter, with the database's
    clock): a card B's request opened is listed on A, decided there, and B's next request passes; the approval is
    listed, in use, and nothing waits for her any more."""
    a, b = instances
    sent = provider(monkeypatch)
    person, _ = a.identities.add_person("Ada", "ada@example.com")
    async with listening(a, b):
        here, there = await a.spaces.runtime(person), await b.spaces.runtime(person)
        await _both_asking(here, there)
        async with _dashboard_of(a, here, person.id) as dashboard, codex_of(b, there) as on_b:
            assert (await dashboard.get(f"{API}/new-parts")).json() == {"cards": [], "refused": []}  # read on A
            waited(await on_b())
            assert (await dashboard.get(f"{API}/new-parts/count")).json() == {"waiting": 1}
            [card] = (await dashboard.get(f"{API}/new-parts")).json()["cards"]
            assert (card["waiting_for"], card["parts"][0]["shown"]) == ("you", "ultra")
            decided = await dashboard.post(f"{API}/new-parts/{card['id']}", json={"action": "approve"}, headers=UI)
            assert decided.status_code == 200 and decided.json() == {"ok": True, "state": "approved"}, decided.text
            assert (await on_b()).status_code == 200 and len(sent) == 1
            [approved] = (await dashboard.get(f"{API}/approved-parts")).json()["approved"]
            assert (approved["state"], approved["issued_by"], approved["shown"]) == ("active", "you", "ultra")
            assert (await dashboard.get(f"{API}/new-parts/count")).json() == {"waiting": 0}


async def test_a_revoke_on_one_instance_reaches_the_next_frame_on_another(instances, monkeypatch):
    a, b = instances
    person, _ = a.identities.add_person("Ada", "ada@example.com")
    async with listening(a, b):
        here, there = await a.spaces.runtime(person), await b.spaces.runtime(person)
        await _both_asking(here, there)
        relay = {"new_parts": there.new_parts, "parts_fresh": there.gateway.exception_fresh, "requester": person.id}
        blocked = {"type": "error", "error": {"type": "latet_blocked", "message": waiting_words()}}
        async with socket_case(mediator=there.mediator, **ROUTES["chatgpt"], relay=relay) as case:
            assert await case.frame(_frame()) == blocked and case.sent == []
            [approval] = (await approve(here, person.id)).approvals  # the card B's frame opened, approved on A
            await there.gateway.exception_fresh()  # B reads it in force, as its next request would
            assert there.new_parts.approved.get(approval).state == "active"
            assert await here.new_parts.revoke(approval, person.id)
            # A frame its connection masked before B read the revoke, which no frame of it used: it waits again, its
            # card opened anew, never sent.
            assert await case.frame(_frame()) == blocked and case.sent == []
            await here.gateway.exception_fresh()  # A reads the card B opened, as her dashboard does first
            [again] = (await approve(here, person.id)).approvals
            assert (await case.frame(_frame()))["type"] == "response.created" and len(case.sent) == 1
            assert await here.new_parts.revoke(again, person.id)
            closed = await case.frame(_frame("mega"))  # revoked on A: B ends the connection that used it
            assert closed["type"] == "websocket.close" and closed["code"] == 1008, closed
            assert len(case.sent) == 1
