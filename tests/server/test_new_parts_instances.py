"""New parts on two instances of one server (``notes/unknown-values-design.md`` §5, Task 13 of
``notes/unknown-values-plan.md``, the pattern of ``test_request_policy_instances.py``): the approvals and cards of a
person's space are PostgreSQL's, and their counter (``<id>:parts``) is read with the database's clock before a request
or a frame is judged, so that an approval or a revoke made on one instance decides the next request and the next frame
on the other at once, with no message between them; a revoke read so moves that instance's content epoch."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
from collections.abc import AsyncIterator
from datetime import datetime, timedelta

import httpx
import pytest
import redis

from latet.api.rest import API
from latet.gateway.app import create_app
from latet.gateway.approved_parts import Destination
from latet.gateway.new_parts import NewPart
from latet.logline import Paced
from latet.server import space_parts
from latet.server import spaces as spaces_module

from ..unit.test_request_ws_coverage import socket_case
from ..unit.test_request_ws_new_parts import ROUTES, _frame
from ..waiting import until_async
from .support import listening
from .test_new_parts_space import approve, asking, codex_of, provider, waited, waiting_words

pytestmark = pytest.mark.server

UI = {"x-latet-ui": "1"}


async def _both_asking(here, there) -> None:
    await asking(here)
    await until_async(
        lambda: there.config.unknown_members == "ask", seconds=5.0
    )  # the other instance hears her settings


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


async def test_an_older_freshness_reading_never_replaces_a_newer_one(server, monkeypatch):
    """L303(1): two freshness reads of Emily's space at once (two requests of hers), the one begun first ending last.
    Whom her cards go to and whether the company's approvals apply stay as the one that read them last weighed them,
    and the space's database clock does not step back to the older reading's time; the older reading still reads her
    approvals and cards again where their counter moved (a reading skipped there would miss a revoke). A third reading,
    begun after both while the database's clock was set back a day (a failover), is taken all the same: the order is
    the one their routings were read in on this instance, never the database's time; and the clock follows the
    database's a day back, older than the time it held by more than two readings that cross ever are
    (``space_parts.CLOCK_CROSSING``)."""
    server.listening.set()
    emily, _ = server.identities.add_person("Emily", "emily@example.com")
    runtime = await server.spaces.runtime(emily)
    space = server.spaces._spaces[emily.id]
    real = spaces_module._fresh_reading
    entered, release = threading.Event(), threading.Event()
    begun: list[datetime] = []

    def reading(*args):
        now, settings, shared, parts, theirs, number, _routed = real(*args)
        begun.append(now)
        if len(begun) == 1:  # begun first, it reads before the second and ends after it
            entered.set()
            assert release.wait(10)
            return now - timedelta(seconds=1), settings, shared, parts + 1, theirs, number, ("self", True)
        if len(begun) == 2:
            return now, settings, shared, parts, theirs, number, ("security", False)
        return now - timedelta(days=1), settings, shared, parts, theirs, number, ("self", False)  # the clock set back

    monkeypatch.setattr(spaces_module, "_fresh_reading", reading)
    refresh, older = runtime.new_parts.refresh, []

    async def counted(*args, **kwargs):
        if release.is_set() and not older:  # the older reading's, past its clock and its routing: what they hold then
            older.append((space.parts_clock(), space.parts_routed.route, space.parts_routed.applies))
        return await refresh(*args, **kwargs)

    monkeypatch.setattr(runtime.new_parts, "refresh", counted)
    first = asyncio.create_task(server.spaces.exceptions_fresh(space))
    try:
        assert await asyncio.to_thread(entered.wait, 10)
        await server.spaces.exceptions_fresh(space)
        assert (space.parts_routed.route, space.parts_routed.applies) == ("security", False)
    finally:
        release.set()  # whatever failed, the first reading's thread is let go and its task ends
        await asyncio.wait([first])
    first.result()
    later = begun[1]
    # Its counter moved: her approvals and cards read again all the same, the clock and the routing left as they were.
    [(clock, route, applies)] = older
    assert clock >= later and (route, applies) == ("security", False)
    assert (space.parts_routed.route, space.parts_routed.applies) == ("security", False)
    await server.spaces.exceptions_fresh(space)  # begun last, the database's clock a day back
    assert (space.parts_routed.route, space.parts_routed.applies) == ("self", False)
    assert space.parts_clock() < later - timedelta(hours=23)  # set back: followed, never a day ahead of it


async def test_the_routing_read_last_is_held_whichever_freshness_read_began_first(server, monkeypatch):
    """The branch security review's Low 1: two freshness reads of Emily's space at once, in two of the spaces' threads.
    The one begun first is slow in its first statement, so the one begun second reads whom her cards go to first
    (``self``: central approvals still off), then the slow one reads it (``security``: turned on meanwhile) and lands
    first, the other landing last. The routing held is the one read last, ``security``: readings are numbered as their
    routing is read, in their thread, never as they begin on the event loop, so that the older routing, landing last,
    never puts back what the newer one moved."""
    server.listening.set()
    emily, _ = server.identities.add_person("Emily", "emily@example.com")
    await server.spaces.runtime(emily)
    space = server.spaces._spaces[emily.id]
    counts = spaces_module._counts_and_now
    slow, read_first, landed = threading.Event(), threading.Event(), threading.Event()
    statements: list[int] = []

    def counting(*args):
        statements.append(len(statements))
        if len(statements) == 1:  # the reading begun first: its first statement waits for the other's routing
            slow.set()
            assert read_first.wait(10)
        return counts(*args)

    def routing(*_args):
        if not read_first.is_set():  # the reading begun second reads its routing first, central approvals still off
            read_first.set()
            assert landed.wait(10)  # and lands last
            return "self", True
        return "security", False  # turned on meanwhile

    monkeypatch.setattr(spaces_module, "_counts_and_now", counting)
    monkeypatch.setattr(spaces_module, "_routed", routing)
    first = asyncio.create_task(server.spaces.exceptions_fresh(space))
    tasks = [first]
    try:
        assert await asyncio.to_thread(slow.wait, 10)
        second = asyncio.create_task(server.spaces.exceptions_fresh(space))
        tasks.append(second)
        await first  # its routing read after the other's, landed first
        assert (space.parts_routed.route, space.parts_routed.applies) == ("security", False)
        landed.set()
        await second  # the routing read first, landed last: not taken
        assert (space.parts_routed.route, space.parts_routed.applies) == ("security", False)
    finally:
        read_first.set()  # whatever failed, no thread is left waiting and no task pending
        landed.set()
        await asyncio.wait(tasks)


# --- the new cards of an hour, counted for every instance -------------------------------------------------------

CHATGPT = Destination("chatgpt", "https://chatgpt.com:443")
CODEX = "chatgpt.codex.responses.1"
DOWN = "Error 10061 connecting to 10.0.3.8:6379"  # what redis-py says of a Valkey that does not answer


async def _opened(runtime, requester: str, value: str) -> tuple[str, str | None]:
    """A request of ``requester``'s through the space ``runtime`` carrying a new reasoning effort, ``value``, held back
    as it is judged (the space read fresh first): its card opened, or the cause of its limit."""
    await runtime.gateway.exception_fresh()
    part = NewPart("value", "/reasoning/effort", "", "string", value, len(value), "responses.reasoning.effort")
    return await runtime.new_parts.blocked(
        [part], requester=requester, destination=CHATGPT, profile=CODEX, label="Codex"
    )


async def _refused_all(runtime, person_id: str) -> None:
    """Every card that waits for the person refused in their dashboard, served by this instance: none waits now."""
    await runtime.gateway.exception_fresh()
    for card in await runtime.new_parts.cards.cards(viewer=person_id, history_on=True):
        await runtime.new_parts.decide_card(card.id, approve=False, decider=person_id, issuer="person")
    assert await runtime.new_parts.cards.cards(viewer=person_id, history_on=True) == []


def _hour_keys(server) -> list[bytes]:
    return sorted(set(server.bus.client.scan_iter(match=server.bus.key("rate:new-cards:*"))))


async def test_one_person_opens_twelve_new_cards_an_hour_on_every_instance_together(instances, monkeypatch):
    """M6: Dan's agent sends a new value with each request, and he refuses each card in his dashboard. Six of his
    requests reach A, six more B, each instance holding none of the other's cards then (refused, they wait no more):
    neither opens a thirteenth within the hour, which counts on both together in Valkey from his first new card, under a
    keyed hash that names nobody."""
    monkeypatch.setattr(space_parts, "HOUR_DEADLINE", 5.0)  # a slow runner's count still answers: never uncounted
    a, b = instances
    dan, _ = a.identities.add_person("Dan", "dan@example.com")
    async with listening(a, b):
        here, there = await a.spaces.runtime(dan), await b.spaces.runtime(dan)
        for index in range(6):
            assert (await _opened(here, dan.id, f"a{index}"))[0] == "waiting"
        await _refused_all(here, dan.id)
        for index in range(6):
            assert (await _opened(there, dan.id, f"b{index}"))[0] == "waiting"
        await _refused_all(there, dan.id)
        assert await _opened(there, dan.id, "b6") == ("limit", "hour")
        assert await _opened(here, dan.id, "a6") == ("limit", "hour")
        assert await here.new_parts.cards.cards(viewer=dan.id, history_on=True) == []
    [name] = _hour_keys(a)
    assert dan.id.encode() not in name and b"Dan" not in name
    assert 3_500_000 < a.bus.client.pttl(name) <= 3_600_000  # an hour from his first new card


async def test_valkey_down_each_instance_counts_its_own_hour(instances, monkeypatch, caplog):
    """Valkey does not answer: each instance counts the new cards it opened in the hour on its own, as the sign-in
    limits' memory does, and says so once a minute by the error's type alone, never Valkey's address. Dan opens 12
    through A, refuses them, and A opens no thirteenth; B, which never saw them waiting, opens its own 12."""

    def down(*args, **kwargs):
        raise redis.ConnectionError(DOWN)

    a, b = instances
    for server in (a, b):
        monkeypatch.setattr(server.bus, "slot", down)
        monkeypatch.setattr(server.bus, "give_back", down)
    monkeypatch.setattr("latet.server.space_parts.HOUR_UNANSWERED", Paced())  # whatever an earlier test made happen
    dan, _ = a.identities.add_person("Dan", "dan@example.com")
    with caplog.at_level(logging.WARNING, logger="latet.server.space_parts"):
        async with listening(a, b):
            here, there = await a.spaces.runtime(dan), await b.spaces.runtime(dan)
            for index in range(12):
                assert (await _opened(here, dan.id, f"a{index}"))[0] == "waiting"
            await _refused_all(here, dan.id)
            assert await _opened(here, dan.id, "a12") == ("limit", "hour")
            for index in range(12):
                assert (await _opened(there, dan.id, f"b{index}"))[0] == "waiting"
            assert await _opened(there, dan.id, "b12") == ("limit", "hour")
    said = [record.getMessage() for record in caplog.records if record.name == "latet.server.space_parts"]
    assert len(said) == 1 and "ConnectionError" in said[0] and dan.id not in said[0], said
    assert "10.0.3.8" not in caplog.text
    assert _hour_keys(a) == []
