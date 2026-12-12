"""What a person's space keeps of their new parts in PostgreSQL (``server.space_parts.PgParts``, Task 13 of
``notes/unknown-values-plan.md``, the review's I2): each row sealed with its identity's root key and bound to its
scope, its kind, its id and the counter it was written at, which its own counter row names. A row moved to another
identity or another table opens nowhere; a row written back below its counter row is never read; a clear state that is
not the sealed one is not read; and the bound of an identity's approvals is counted inside the write that adds them, so
that two decisions made at once on two instances cannot both pass it.

What no seal shows (the same residual as on a computer, ``storage.db``): whoever writes the database can write back a
row together with its own counter row, both as they were before a revoke; the pair reads again, and the approval with
it, until its end."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from latet.gateway import declared_parts
from latet.gateway.approved_parts import (
    APPROVAL_DAYS,
    IDENTITY_APPROVALS_MOST,
    ApprovalsFull,
    Destination,
    PartsScope,
    approve_parts,
)
from latet.gateway.cards import days_after
from latet.gateway.declared_parts import Declared
from latet.gateway.new_parts import NewPart
from latet.server import space_parts
from latet.server.master import root_key
from latet.server.space_parts import PgParts
from latet.server.spaces import database_now

from .support import listening
from .test_new_parts_instances import _both_asking
from .test_new_parts_space import codex_of, entries, everything_logged, provider, waited

pytestmark = pytest.mark.server

CHATGPT = Destination("chatgpt", "https://chatgpt.com:443")
PROFILE = "chatgpt.codex.responses.1"
DECLARED = "approval.new_part.declared"
# What a later release would declare: Codex's reasoning effort `ultra`, on ChatGPT's backend.
ULTRA_KNOWN = Declared(PROFILE, "chatgpt", "value", "/reasoning/effort", "ultra", "0.16.1")


def _value(word: str) -> NewPart:
    return NewPart("value", "/reasoning/effort", "", "string", word, len(word), "responses.reasoning.effort")


def _store(server, identity_id: str) -> PgParts:
    key = root_key(server.db, server.master, identity_id, clock=server.clock)
    return PgParts(server.db, identity_id, key, kind="identity")


async def _approved(server, store: PgParts, *words: str) -> list[Any]:
    rows = approve_parts(
        [_value(word) for word in words], scope=PartsScope("identity", store.identity), destination=CHATGPT,
        profile=PROFILE, issuer="person", approver=store.identity, requesters=(store.identity,),
        now=database_now(server.db), existing=(),
    )  # fmt: skip
    await store.write_approvals(rows)
    return rows


def _rows(server, sql: str, *params: Any) -> list[tuple[Any, ...]]:
    with server.db.connection() as conn:
        return [tuple(row) for row in conn.execute(sql, params).fetchall()]


def _run(server, sql: str, *params: Any) -> None:
    with server.db.connection() as conn:
        conn.execute(sql, params)


async def test_a_row_moved_to_another_identity_or_another_table_is_not_read(server):
    """Ada's approval row and its counter row copied to Bob grant Bob nothing (another root key, another scope); her
    approval's sealed bytes put in her own tally table, under a tally's id and a counter row for it, are no tally."""
    ada, _ = server.identities.add_person("Ada", "ada@example.com")
    bob, _ = server.identities.add_person("Bob", "bob@example.com")
    hers, his = _store(server, ada.id), _store(server, bob.id)
    [row] = await _approved(server, hers, "ultra")
    _run(server, "INSERT INTO approved_parts (identity, approval, counter, state, ends, data)"
                 " SELECT %s, approval, counter, state, ends, data FROM approved_parts WHERE identity = %s",
         bob.id, ada.id)  # fmt: skip
    _run(server, "INSERT INTO new_part_card_counters (identity, id, counter, ended, data)"
                 " SELECT %s, id, counter, ended, data FROM new_part_card_counters WHERE identity = %s",
         bob.id, ada.id)  # fmt: skip
    assert (await his.load())[0] == []
    # Her approval's bytes as a tally of hers, with a counter row of her approval's bytes too: neither opens.
    tally = "t" + row.id[1:]
    _run(
        server,
        "INSERT INTO new_part_tally (identity, tally, counter, data)"
        " SELECT identity, %s, counter, data FROM approved_parts WHERE identity = %s",
        tally,
        ada.id,
    )
    _run(server, "INSERT INTO new_part_card_counters (identity, id, counter, ended, data)"
                 " SELECT identity, %s, counter, ended, data FROM new_part_card_counters WHERE identity = %s AND id = %s",
         tally, ada.id, row.id)  # fmt: skip
    assert (await hers.load_cards()).tallies == ()
    [still] = (await hers.load())[0]
    assert still.id == row.id and still.state == "active"  # hers reads as it was


async def test_a_row_written_back_below_its_counter_row_is_not_read(server):
    """An approval revoked, then its row written back as it was before the revoke: not read (its counter row names
    the revoke's write), so it grants nothing. Its counter row written back with it, the pair reads again: the residual
    no seal shows, as on a computer (the module's words)."""
    ada, _ = server.identities.add_person("Ada", "ada@example.com")
    store = _store(server, ada.id)
    [row] = await _approved(server, store, "ultra")
    before = _rows(server, "SELECT counter, state, ends, data FROM approved_parts WHERE approval = %s", row.id)[0]
    counted = _rows(server, "SELECT counter, ended, data FROM new_part_card_counters WHERE id = %s", row.id)[0]
    assert await store.set_state(row.id, "revoked", actor=ada.id) is not None
    [revoked] = (await store.load())[0]
    assert revoked.state == "revoked"
    _run(server, "UPDATE approved_parts SET counter = %s, state = %s, ends = %s, data = %s WHERE approval = %s",
         *before, row.id)  # fmt: skip
    assert (await store.load())[0] == []  # the row alone: read nowhere, it grants nothing
    _run(
        server, "UPDATE new_part_card_counters SET counter = %s, ended = %s, data = %s WHERE id = %s", *counted, row.id
    )
    [revived] = (await store.load())[0]  # the pair: as it was before the revoke, the residual
    assert revived.state == "active"


async def test_a_clear_state_that_is_not_the_sealed_one_is_not_read(server):
    """A revoked approval whose clear state is set back to active, or whose clear end is moved, is not read: the sealed
    record decides, and a row that disagrees with it grants nothing."""
    ada, _ = server.identities.add_person("Ada", "ada@example.com")
    store = _store(server, ada.id)
    first, second = await _approved(server, store, "ultra", "mega")
    assert await store.set_state(first.id, "revoked", actor=ada.id) is not None
    _run(server, "UPDATE approved_parts SET state = 'active' WHERE approval = %s", first.id)
    _run(server, "UPDATE approved_parts SET ends = ends + interval '30 days' WHERE approval = %s", second.id)
    assert (await store.load())[0] == []


async def test_a_revoke_or_a_renewal_names_who_made_it(server):
    """On a server a revoke and a renewal name their actor, for the administration log: one that names nobody is
    refused, nothing written."""
    ada, _ = server.identities.add_person("Ada", "ada@example.com")
    store = _store(server, ada.id)
    [row] = await _approved(server, store, "ultra")
    with pytest.raises(ValueError, match="names who made it"):
        await store.set_state(row.id, "revoked")
    with pytest.raises(ValueError, match="names who made it"):
        await store.renew(row.id, database_now(server.db) + timedelta(days=1))
    [kept] = (await store.load())[0]
    assert kept.state == "active" and kept.granted == row.granted


async def test_a_renewal_lasts_90_days_of_seconds_whatever_zone_the_database_s_time_comes_in(server, monkeypatch):
    """A renewal is granted at the database's time in its own write and lasts 90 times 86,400 seconds from it: given
    that time in a zone whose clocks go forward an hour within those 90 days (psycopg gives it in the session's zone,
    which the server does not pin), a renewal asked for a moment past 90 days of seconds from the caller's reading is
    granted, not refused as an hour too long, and ends 90 days of seconds after it was granted."""
    from .support import Forward

    ada, _ = server.identities.add_person("Ada", "ada@example.com")
    store = _store(server, ada.id)
    [row] = await _approved(server, store, "ultra")
    read = database_now(server.db)
    zone = Forward(read + timedelta(days=45))  # the clocks go forward within the renewal's 90 days
    answered = space_parts.one_row

    def zoned(conn: Any, statement: str, params: tuple[Any, ...]) -> tuple[Any, ...]:
        found = answered(conn, statement, params)
        return tuple(value.astimezone(zone) if isinstance(value, datetime) else value for value in found)

    monkeypatch.setattr(space_parts, "one_row", zoned)
    asked = days_after(read, APPROVAL_DAYS) + timedelta(seconds=30)  # within the slack its write cuts
    assert await store.renew(row.id, asked, actor=ada.id) is not None
    [renewed] = (await store.load())[0]
    granted, ends = renewed.granted.astimezone(UTC), renewed.ends.astimezone(UTC)
    assert granted >= read and ends - granted == timedelta(seconds=APPROVAL_DAYS * 86_400), (granted, ends)


async def test_two_decisions_on_two_instances_with_room_for_one(instances, monkeypatch):
    """Ada holds one approval fewer than her bound; two of her cards are decided at once, one on each instance, each
    having read the approvals with room for one before either writes: the bound is counted again inside each write,
    under her counter's lock, so one of them is approved and the other refused (``ApprovalsFull``), nothing of it
    written."""
    a, b = instances
    provider(monkeypatch)
    ada, _ = a.identities.add_person("Ada", "ada@example.com")
    words = [f"word{n:03d}" for n in range(IDENTITY_APPROVALS_MOST - 1)]
    await _approved(a, _store(a, ada.id), *words)
    async with listening(a, b):
        here, there = await a.spaces.runtime(ada), await b.spaces.runtime(ada)
        await _both_asking(here, there)
        async with codex_of(b, there) as on_b:
            from ..unit.test_mediate_new_parts import _effort

            waited(await on_b(_effort("ultra")))
            waited(await on_b(_effort("mega")))
        await here.gateway.exception_fresh()  # A reads the two cards B opened
        mine = {
            card.parts[0].shown: card.id for card in await here.new_parts.cards.cards(viewer=ada.id, history_on=True)
        }
        assert set(mine) == {"ultra", "mega"}
        both = threading.Barrier(2, timeout=30)
        real = PgParts._write_cards

        def at_once(self: PgParts, change: Any, guard: Any) -> int:
            if change.approvals:  # each decision has read the approvals, with room for one, before either writes
                both.wait()
            return real(self, change, guard)

        monkeypatch.setattr(PgParts, "_write_cards", at_once)
        decided = await asyncio.gather(
            here.new_parts.decide_card(mine["ultra"], approve=True, decider=ada.id, issuer="person"),
            there.new_parts.decide_card(mine["mega"], approve=True, decider=ada.id, issuer="person"),
            return_exceptions=True,
        )
    full = [one for one in decided if isinstance(one, ApprovalsFull)]
    done = [one for one in decided if not isinstance(one, BaseException)]
    assert len(full) == 1 and len(done) == 1 and done[0].state == "approved", decided
    rows, _ = await _store(a, ada.id).load()
    assert len(rows) == IDENTITY_APPROVALS_MOST


async def test_a_release_s_declaration_moves_an_exact_approval_once(server, monkeypatch):
    """A release declares `ultra`: two instances' stores of Ada's space move her approval of it at once (each in flight
    before either writes). It is declared once, in one write that moves her counter once, its end the database's time
    and its clear state the sealed one; one entry of the administration log says so by kind and place, its actor Latet
    itself (`server`) and the release that declared it, never the value. Her approval of `mega` stays active, and a
    declaration that names nobody is refused."""
    ada, _ = server.identities.add_person("Ada", "ada@example.com")
    key = root_key(server.db, server.master, ada.id, clock=server.clock)
    logged: list[tuple[str, str, dict[str, Any]]] = []

    def store() -> PgParts:
        def audit(_conn: Any, actor: str, action: str, details: Any) -> None:
            logged.append((actor, action, dict(details)))

        return PgParts(server.db, ada.id, key, kind="identity", audit=audit)

    first, second = store(), store()
    ultra, mega = await _approved(server, first, "ultra", "mega")
    counter = (await first.load())[1]
    logged.clear()
    both = threading.Barrier(2, timeout=30)
    real = PgParts._declare

    def at_once(self: PgParts, declared: Any, actor: str, guard: Any) -> int:
        both.wait()  # each declaration in flight before either writes
        return real(self, declared, actor, guard)

    monkeypatch.setattr(PgParts, "_declare", at_once)
    counters = await asyncio.gather(
        first.declare((ULTRA_KNOWN,), actor="server"), second.declare((ULTRA_KNOWN,), actor="server")
    )
    assert counters == [counter + 1, counter + 1]
    rows = {row.id: row for row in (await first.load())[0]}
    assert rows[ultra.id].state == "declared" and rows[mega.id].state == "active"
    assert ultra.granted <= rows[ultra.id].ends <= database_now(server.db)
    assert _rows(server, "SELECT state FROM approved_parts WHERE approval = %s", ultra.id) == [("declared",)]
    [(actor, action, details)] = logged
    assert (actor, action) == ("server", DECLARED)
    assert details == {
        "approval": ultra.id, "kind": "value", "place": "/reasoning/effort", "destination": "chatgpt",
        "profile": PROFILE, "scope": "identity", "issuer": "person", "decision": "declare", "since": "0.16.1",
    }  # fmt: skip
    assert "ultra" not in json.dumps(logged)
    monkeypatch.setattr(PgParts, "_declare", real)
    with pytest.raises(ValueError, match="names who made it"):
        await first.declare((ULTRA_KNOWN,))
    assert (await first.declare((ULTRA_KNOWN,), actor="server")) == counter + 1  # nothing left to move
    with pytest.raises(ValueError, match="declare"):
        await first.set_state(mega.id, "declared", actor=ada.id)


async def test_a_space_built_on_a_release_that_declares_a_part_ends_its_approval(server, monkeypatch):
    """Ada's approval of `ultra`, kept before a release that declares it: her space, built on that release, moves it to
    `declared` as it first reads her approvals, so it grants nothing (the release knows `ultra` itself); the
    administration log says so, its actor Latet itself and its target Ada, never the value. Her approval of `ultra` for
    another request profile, which ended 40 days ago, is let go first: never declared, nor logged so."""
    server.listening.set()
    ada, _ = server.identities.add_person("Ada", "ada@example.com")
    store = _store(server, ada.id)
    [old] = approve_parts(
        [_value("ultra")], scope=PartsScope("identity", ada.id), destination=CHATGPT, profile="openai.responses.1",
        issuer="person", approver=ada.id, requesters=(ada.id,), now=database_now(server.db) - timedelta(days=130),
        existing=(),
    )  # fmt: skip
    await store.write_approvals([old])
    [ultra] = await _approved(server, store, "ultra")
    monkeypatch.setattr(
        declared_parts, "DECLARED", (ULTRA_KNOWN, dataclasses.replace(ULTRA_KNOWN, profile="openai.responses.1"))
    )
    try:
        runtime = await server.spaces.runtime(ada)
        parts = runtime.new_parts
        await parts.ready()
        [row] = parts.approved.rows
        assert (row.id, row.state) == (ultra.id, "declared")
        found = parts.admission(
            [_value("ultra")], requester=ada.id, destination=CHATGPT, profile=PROFILE, now=parts.now()
        )
        assert found.approvals == () and found.missing == (_value("ultra"),)
        [entry] = entries(server, DECLARED)
        assert (entry.actor, entry.target, entry.details["decision"]) == ("server", ada.id, "declare")
        assert entry.details["approval"] == ultra.id and old.id not in everything_logged(server)
        assert "ultra" not in everything_logged(server)
        assert server.audit.verify().ok
    finally:
        await server.spaces.close()


async def test_an_approval_of_any_text_is_kept_and_read_back(server):
    """Design §4a: a person's space keeps an approval of any text as made, sealed, its part holding no value, and its
    entry of the administration log says it is any text, with no value."""
    ada, _ = server.identities.add_person("Ada", "ada@example.com")
    store = _store(server, ada.id)
    member = NewPart("member", "/x_flag", "", "string", "ab12cd34", 8, "member")
    [row] = approve_parts(
        [member], any_text=True, scope=PartsScope("identity", ada.id), destination=CHATGPT, profile=PROFILE,
        issuer="person", approver=ada.id, requesters=(ada.id,), now=database_now(server.db), existing=(),
    )  # fmt: skip
    await store.write_approvals([row])
    [read], _counter = await store.load()
    assert read == row and read.any_text and read.part.shown is None and read.part.length == 0
    # Its entry of the administration log (the space's own store writes it: ``tests/server/test_new_parts_keys.py``).
    from latet.server.space_parts import logged

    assert logged(read, "approve")["any_text"] is True and "ab12cd34" not in json.dumps(logged(read, "approve"))
