"""New parts in each person's space on a server (``notes/unknown-values-design.md`` §3 to §7, Task 13 of
``notes/unknown-values-plan.md``): a person's cards and approvals are their own, kept in PostgreSQL sealed with their
root key (``server.space_parts.PgParts``); one person's approval lets their own requests through and nobody else's;
every approval and every revoke is in the administration log, by kinds, places and counts alone (a new member's place
left out, since its name is the client's); the time an approval is judged and renewed at is the database's, whatever an
instance's clock says; and a move of ``unknown_members`` towards ``check`` is a loosening the log records."""

from __future__ import annotations

import contextlib
import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import timedelta
from typing import Any

import httpx
import pytest

from latet.gateway import forward
from latet.gateway.app import create_app
from latet.gateway.profile_ids import agent_label
from latet.server import spaces as spaces_module
from latet.server.spaces import database_now

from ..unit.test_mediate_new_parts import CODEX_PATH, _codex, _effort
from ..unit.test_request_codex_body import CODEX_HEADERS
from .conftest import dump
from .support import close_test_server, open_test_server

pytestmark = pytest.mark.server

PROFILE = "chatgpt.codex.responses.1"
APPROVED = "approval.new_part"
REVOKED = "approval.new_part.revoked"
# A new member's name the client chose: never in the administration log, nor anywhere in clear.
MEMBER = "x_zorbak_flag"


def provider(monkeypatch) -> list[httpx.Request]:
    """The providers every space reaches, answered here: a Responses API answer to each request."""
    sent: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        body = b'{"id":"resp_rc","object":"response","output":[]}'
        return httpx.Response(200, headers={"content-type": "application/json"}, stream=httpx.ByteStream(body))

    monkeypatch.setattr(
        "latet.gateway.app.make_client",
        lambda **_: httpx.AsyncClient(transport=httpx.MockTransport(answer), trust_env=False),
    )
    return sent


def waiting_words(count: int = 1, **whom: bool) -> str:
    return forward.waiting_words(agent_label(PROFILE), count, security=False, **whom)


async def asking(runtime) -> None:
    """The identity's settings on `ask`: a tightening, applied at once."""
    await runtime.mediator.run(
        runtime.update_config, lambda current: current.model_copy(update={"unknown_members": "ask"})
    )


@contextlib.asynccontextmanager
async def codex_of(server, runtime) -> AsyncIterator[Callable[..., Awaitable[httpx.Response]]]:
    """Codex's request to ChatGPT's backend through the identity's space here, its body ``_effort()`` unless given."""
    app = create_app(runtime.gateway)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=server.settings.url) as client,
    ):

        async def codex(body: bytes | None = None) -> httpx.Response:
            return await client.post(CODEX_PATH, content=body if body is not None else _effort(), headers=CODEX_HEADERS)

        yield codex


def waited(answer: httpx.Response, count: int = 1, **whom: bool) -> None:
    assert answer.status_code == 400, answer.text
    assert answer.json()["error"]["message"] == waiting_words(count, **whom)


async def the_card(runtime, viewer: str) -> Any:
    [card] = await runtime.new_parts.cards.cards(viewer=viewer, history_on=True)
    return card


async def approve(runtime, viewer: str, *, parts: list[int] | None = None) -> Any:
    card = await the_card(runtime, viewer)
    return await runtime.new_parts.decide_card(card.id, approve=True, parts=parts, decider=viewer, issuer="person")


def entries(server, action: str) -> list[Any]:
    return [entry for entry in server.audit.query(action=action, limit=500)]


def everything_logged(server) -> str:
    """Every entry of the administration log, as text: what an administrator reads of it."""
    return json.dumps(
        [(entry.actor, entry.action, entry.target, entry.details) for entry in server.audit.query(limit=10_000)]
    )


async def test_a_person_approves_in_their_space_and_another_still_waits(server, monkeypatch):
    """Ada's card is Ada's: once she approves it, her next request passes; Bob, whose request carried the same value,
    still waits on a card of his own, and her approval is not among his."""
    sent = provider(monkeypatch)
    server.listening.set()
    ada, _ = server.identities.add_person("Ada", "ada@example.com")
    bob, _ = server.identities.add_person("Bob", "bob@example.com")
    try:
        hers, his = await server.spaces.runtime(ada), await server.spaces.runtime(bob)
        await asking(hers)
        await asking(his)
        async with codex_of(server, hers) as as_ada, codex_of(server, his) as as_bob:
            waited(await as_ada())
            waited(await as_bob())
            assert sent == []
            card = await the_card(hers, ada.id)
            assert (card.scope_kind, card.waiting_for, card.destination) == ("identity", "you", "chatgpt")
            # Bob's card is his: Ada sees nothing of it, nor may she decide it.
            assert await hers.new_parts.cards.cards(viewer=bob.id, history_on=True) == []
            decided = await approve(hers, ada.id)
            assert decided.state == "approved"
            [approval] = decided.approvals
            assert (await as_ada()).status_code == 200 and len(sent) == 1
            waited(await as_bob())
            assert len(sent) == 1
            assert his.new_parts.approved.get(approval) is None
            [still] = await his.new_parts.cards.cards(viewer=bob.id, history_on=True)
            assert still.waiting_for == "you" and still.parts[0].requests == 2
        [row] = hers.new_parts.approved.rows
        assert (row.scope.kind, row.scope.owner, row.issuer, row.approver) == ("identity", ada.id, "person", ada.id)
        [entry] = entries(server, APPROVED)
        assert (entry.actor, entry.target) == (ada.id, ada.id)
        assert entry.details == {
            "approval": approval, "kind": "value", "place": "/reasoning/effort", "destination": "chatgpt",
            "profile": PROFILE, "scope": "identity", "issuer": "person", "decision": "approve",
        }  # fmt: skip
        assert "ultra" not in everything_logged(server)
        assert server.audit.verify().ok
    finally:
        await server.spaces.close()


async def test_rows_are_sealed(server, monkeypatch):
    """A card, its tallies, a refused part's record and an approval are kept sealed with the person's root key: what
    someone reading the database sees holds none of the values the requests carried."""
    provider(monkeypatch)
    server.listening.set()
    ada, _ = server.identities.add_person("Ada", "ada@example.com")
    try:
        runtime = await server.spaces.runtime(ada)
        await asking(runtime)
        async with codex_of(server, runtime) as codex:
            waited(await codex())  # ultra: a card, approved below
            await approve(runtime, ada.id)
            waited(await codex(_effort("xhigh-dense")))  # refused below: a refused part's record
            card = await the_card(runtime, ada.id)
            await runtime.new_parts.decide_card(card.id, approve=False, decider=ada.id, issuer="person")
            waited(await codex(_effort("mega")))  # a card that waits, and its tally
        with server.db.connection() as conn:
            counts = {
                table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                for table in ("new_part_cards", "new_part_tally", "refused_parts", "approved_parts")
            }
            sealed = [
                bytes(row[0])
                for table in ("new_part_cards", "new_part_tally", "refused_parts", "approved_parts")
                for row in conn.execute(f"SELECT data FROM {table}")
            ]
        assert all(counts.values()), counts
        everything = dump(server.db)
        for value in (b"ultra", b"xhigh-dense", b"mega"):
            assert all(value not in data for data in sealed)
            assert value not in everything
    finally:
        await server.spaces.close()


async def test_expiry_is_judged_by_the_database_clock(schema, prefix, monkeypatch):
    """An instance whose clock is a day ahead stamps and judges approvals by the database's clock: a card approved there
    is granted at the database's time (another instance's next request passes at once), a renewal is granted at it too,
    and an approval that ends in an hour by the database's clock still lets the request through, until the database's
    clock passes its end."""
    provider(monkeypatch)
    ahead = open_test_server(schema, prefix, clock=lambda: time.time() + 86_400)
    try:
        ahead.listening.set()
        ada, _ = ahead.identities.add_person("Ada", "ada@example.com")
        runtime = await ahead.spaces.runtime(ada)
        await asking(runtime)
        parts = runtime.new_parts
        async with codex_of(ahead, runtime) as codex:
            waited(await codex())
            [approval] = (await approve(runtime, ada.id)).approvals
            now = database_now(ahead.db)
            row = parts.approved.get(approval)
            assert abs((row.granted - now).total_seconds()) < 60, (row.granted, now)
            assert (await codex()).status_code == 200
            assert await parts.renew(approval, ada.id)
            renewed = parts.approved.get(approval)
            assert abs((renewed.granted - database_now(ahead.db)).total_seconds()) < 60
            # Its end an hour away by the database's clock: in force, whatever this instance's clock says.
            await parts.backend.renew(approval, database_now(ahead.db) + timedelta(hours=1), actor=ada.id)
            await parts.refresh()
            assert (await codex()).status_code == 200
            # The database's clock two hours on, as the freshness read gives it: ended, and the request waits again.
            read = spaces_module._counts_and_now

            def later(db, *owners):
                now, *counts = read(db, *owners)
                return (now + timedelta(hours=2), *counts)

            monkeypatch.setattr(spaces_module, "_counts_and_now", later)
            waited(await codex())
    finally:
        await ahead.spaces.close()
        close_test_server(ahead)


async def test_the_audit_never_holds_a_member_s_name(server, monkeypatch):
    """A card that holds a new member: its approval and its revoke are written to the administration log with its kind,
    destination, profile, scope and issuer, and no place (a member's place is its name, the client's); nothing in the
    log names it, nor any value."""
    provider(monkeypatch)
    server.listening.set()
    ada, _ = server.identities.add_person("Ada", "ada@example.com")
    try:
        runtime = await server.spaces.runtime(ada)
        await asking(runtime)
        async with codex_of(server, runtime) as codex:
            waited(await codex(_codex(**{MEMBER: True})))
            card = await the_card(runtime, ada.id)
            assert [(part.kind, part.place) for part in card.parts] == [("member", f"/{MEMBER}")]
            [approval] = (await approve(runtime, ada.id)).approvals
            assert (await codex(_codex(**{MEMBER: True}))).status_code == 200
            assert await runtime.new_parts.revoke(approval, ada.id)
            waited(await codex(_codex(**{MEMBER: True})))
        [approved] = entries(server, APPROVED)
        [revoked] = entries(server, REVOKED)
        common = {
            "approval": approval, "kind": "member", "destination": "chatgpt", "profile": PROFILE, "scope": "identity",
            "issuer": "person",
        }  # fmt: skip
        assert approved.details == {**common, "decision": "approve"}
        assert revoked.details == {**common, "decision": "revoke"}
        assert (revoked.actor, revoked.target) == (ada.id, ada.id)
        logged = everything_logged(server)
        assert "zorbak" not in logged and MEMBER not in logged
        assert b"zorbak" not in dump(server.db)
        assert server.audit.verify().ok
    finally:
        await server.spaces.close()


async def test_a_move_towards_check_writes_setting_loosened(server):
    """Design §2: a person on `ask` who approves `check` loosens how new parts are read: the change waits for their
    approval, its reasons say what `check` lets through (new values and ID forms included), and once approved the
    administration log has its `setting.loosened` entry."""
    server.listening.set()
    ada, _ = server.identities.add_person("Ada", "ada@example.com")
    try:
        runtime = await server.spaces.runtime(ada)
        await asking(runtime)
        assert runtime.config.unknown_members == "ask" and entries(server, "setting.loosened") == []
        wanted = runtime.config.model_copy(update={"unknown_members": "check"})
        change = await runtime.mediator.run(runtime.propose, wanted, "command")
        assert change is not None and runtime.config.unknown_members == "ask"
        [reason] = change.loosened
        assert "values" in reason and "ID forms" in reason, reason
        assert await runtime.mediator.run(runtime.decide_change, change.id, True) == "approved"
        [entry] = entries(server, "setting.loosened")
        assert (entry.actor, entry.target) == (ada.id, ada.id)
        assert entry.details == {"setting": "unknown_members", "value": "check", "scope": "identity"}
    finally:
        await server.spaces.close()


async def test_a_space_s_health_says_no_count_of_cards(server, monkeypatch):
    """The health a space answers names no count of cards on a server (each identity's are theirs to see)."""
    provider(monkeypatch)
    server.listening.set()
    ada, _ = server.identities.add_person("Ada", "ada@example.com")
    try:
        runtime = await server.spaces.runtime(ada)
        await asking(runtime)
        async with codex_of(server, runtime) as codex:
            waited(await codex())
        app = create_app(runtime.gateway)
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=server.settings.url) as client,
        ):
            health = (await client.get("/_latet/health")).json()
        assert health["new_parts"] is None
        assert await runtime.new_parts.cards.count() == 1
    finally:
        await server.spaces.close()
