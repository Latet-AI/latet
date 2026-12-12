"""An API key's new parts on a server without Latet Enterprise (``notes/unknown-values-design.md`` §4, §6 and §7, Task
13 of ``notes/unknown-values-plan.md``): a key's card waits for the administration, which lists it by kinds, places and
counts alone (``GET /new-parts``, `latet server new-parts list`) and decides it with an administration token, for that
key alone (``POST /new-parts/{card}``, `latet server new-parts approve` and `refuse`, which refuse to run inside an
agent); the server's status counts the cards that wait; and the administration log holds no value."""

from __future__ import annotations

import contextlib
import json
import re
from collections.abc import Iterator
from datetime import UTC, timedelta
from typing import Any, cast

import pytest
from starlette.testclient import TestClient
from typer.testing import CliRunner

from latet.server.app import create_server_app
from latet.server.tokens import route_key

from ..latet_cli import latet_app as _cli
from ..latet_cli import no_agent as _no_agent
from ..unit.test_mediate_new_parts import CODEX_PATH, _codex, _effort
from ..unit.test_request_codex_body import CODEX_HEADERS
from .support import URL
from .test_new_parts_space import MEMBER, codex_of, everything_logged, provider, waited

pytestmark = pytest.mark.server

ADMIN = "/_latet/server/v1/admin"
CARD = re.compile(r"\bc[0-9a-f]{10}\b")


@contextlib.contextmanager
def administered(server, monkeypatch, tmp_path) -> Iterator[tuple[TestClient, dict[str, str]]]:
    """The server's app, the administration's token, and `latet server`'s calls answered by it."""
    from latet.cli import server as server_cli
    from latet.server.client import _refusal

    admin = {"x-latet-admin": server.admin.issue("first administrator")}
    with TestClient(create_server_app(server), base_url=URL) as client:

        def call(method, where, body=None, **given):
            answer = client.request(method, f"{ADMIN}/{where}", json=body, params=given.get("query"), headers=admin)
            if answer.status_code >= 400:
                # The test client's answer has what ``_refusal`` reads of the server's (its status and content).
                raise _refusal(cast(Any, answer))
            return answer.json()

        monkeypatch.setattr(server_cli, "admin_call", call)
        monkeypatch.setenv("LATET_SERVER_URL", URL)
        monkeypatch.setenv("LATET_SERVER_ADMIN_TOKEN", admin["x-latet-admin"])
        monkeypatch.setenv("LATET_DATA_DIR", str(tmp_path / "data"))
        monkeypatch.setenv("LATET_CONFIG", str(tmp_path / "config" / "config.yaml"))
        for name in ("LATET_CONNECTION", "LATET_SERVER_FINGERPRINT"):
            monkeypatch.delenv(name, raising=False)
        _no_agent(monkeypatch)
        yield client, admin


def _asking_key(client: TestClient, admin: dict[str, str], key_id: str) -> None:
    """The key's settings on `ask`, as the administration sets them."""
    path = f"{ADMIN}/identities/{key_id}/settings"
    settings = client.get(path, headers=admin).json()["settings"]
    changed = client.put(path, json={**settings, "unknown_members": "ask"}, headers=admin)
    assert changed.status_code == 200, changed.text


def _key_codex(client: TestClient, token: str, body: bytes | None = None) -> Any:
    return client.post(
        f"/u/{route_key(token)}{CODEX_PATH}", content=body if body is not None else _effort(), headers=CODEX_HEADERS
    )


def test_a_key_s_card_goes_to_the_administration(server, monkeypatch, tmp_path):
    """A key's request whose new value waits: its card is the key's, waiting for the administration, and its agent is
    told so; `latet server new-parts list` shows it, `approve` decides it with the administration's token (issuer
    `administration`, its actor the token), and the key's next request passes. The log holds no value."""
    sent = provider(monkeypatch)
    key, token = server.identities.add_key("Billing CI")
    with administered(server, monkeypatch, tmp_path) as (client, admin):
        _asking_key(client, admin, key.id)
        waited(_key_codex(client, token), administration=True)
        assert sent == []
        listed = CliRunner().invoke(_cli(), ["server", "new-parts", "list"])
        assert listed.exit_code == 0, listed.output
        [card] = CARD.findall(listed.output)
        assert "Billing CI" in listed.output and "/reasoning/effort" in listed.output and "ultra" not in listed.output
        assert "--any-text" not in listed.output  # no part of it is a new field holding a text
        alone = CliRunner().invoke(_cli(), ["server", "new-parts", "list", "--key", "Billing CI"])
        assert alone.exit_code == 0 and card in alone.output, alone.output
        done = CliRunner().invoke(_cli(), ["server", "new-parts", "approve", card])
        assert done.exit_code == 0, done.output
        assert _key_codex(client, token).status_code == 200 and len(sent) == 1
        again = CliRunner().invoke(_cli(), ["server", "new-parts", "list"])
        assert again.exit_code == 0 and card not in again.output, again.output
        runtime = server.spaces._spaces[key.id].runtime
    [row] = runtime.new_parts.approved.rows
    assert (row.scope.kind, row.scope.owner, row.issuer) == ("key", key.id, "administration")
    [entry] = server.audit.query(action="approval.new_part")
    assert entry.actor.startswith("admin:a_") and entry.target == key.id
    assert row.approver == entry.actor
    assert entry.details == {
        "approval": row.id, "kind": "value", "place": "/reasoning/effort", "destination": "chatgpt",
        "profile": "chatgpt.codex.responses.1", "scope": "key", "issuer": "administration", "decision": "approve",
    }  # fmt: skip
    [call] = [one for one in server.audit.query(action="new-parts.decide") if one.details.get("status") == 200]
    assert call.details["state"] == "approved" and call.target == key.id
    assert "ultra" not in everything_logged(server)
    assert server.audit.verify().ok


def test_the_deciding_command_refuses_inside_an_agent(server, monkeypatch, tmp_path):
    """`latet server new-parts approve`, `refuse` and `revoke` refuse to run inside an agent (exit 2), before anything
    is asked of the server."""
    from latet.cli import server as server_cli

    asked: list[Any] = []
    monkeypatch.setattr(server_cli, "admin_call", lambda *args, **kwargs: asked.append(args) or {})
    monkeypatch.setenv("LATET_SERVER_URL", URL)
    monkeypatch.setenv("LATET_DATA_DIR", str(tmp_path / "data"))
    _no_agent(monkeypatch)
    monkeypatch.setenv("CLAUDECODE", "1")
    for args in (
        ["approve", "c0123456789", "--part", "0"],
        ["refuse", "c0123456789", "--part", "0"],
        ["revoke", "a0123456789"],
    ):
        done = CliRunner().invoke(_cli(), ["server", "new-parts", *args])
        assert done.exit_code == 2, done.output
        assert "run it yourself" in done.output
    assert asked == []


def test_the_administration_sees_no_value(server, monkeypatch, tmp_path):
    """The administration's list of a key's cards says each part's kind, place, holder and counts: never a value, a
    shape, a length, nor a new member's place (its name is the client's)."""
    provider(monkeypatch)
    key, token = server.identities.add_key("Billing CI")
    with administered(server, monkeypatch, tmp_path) as (client, admin):
        _asking_key(client, admin, key.id)
        body = json.loads(_effort())
        body[MEMBER] = True
        waited(_key_codex(client, token, json.dumps(body).encode()), 2, administration=True)
        answer = client.get(f"{ADMIN}/new-parts", headers=admin)
        assert answer.status_code == 200, answer.text
        [card] = answer.json()["cards"]
        assert (card["key"], card["destination"], card["waiting_for"]) == (key.id, "chatgpt", "administration")
        parts = {part["kind"]: part for part in card["parts"]}
        assert parts["value"]["place"] == "/reasoning/effort" and parts["member"]["place"] is None
        assert all(set(part) == {"index", "kind", "place", "holder", "leaf", "people", "requests", "alone"}
                   for part in card["parts"])  # fmt: skip
        assert (parts["value"]["people"], parts["value"]["requests"], parts["value"]["alone"]) == (1, 1, True)
        for text in ("ultra", "zorbak", MEMBER):
            assert text not in answer.text
        listed = CliRunner().invoke(_cli(), ["server", "new-parts", "list"])
        assert listed.exit_code == 0, listed.output
        for text in ("ultra", "zorbak", MEMBER):
            assert text not in listed.output
        assert client.get(f"{ADMIN}/new-parts", params={"key": key.id}, headers=admin).json()["cards"] == [card]
        assert client.get(f"{ADMIN}/new-parts", params={"key": "u_nosuchkeyz"}, headers=admin).json()["cards"] == []
        # A refusal by its part: the card ends, its record refuses that part, nothing approved.
        refused = client.post(f"{ADMIN}/new-parts/{card['id']}", json={"action": "refuse", "parts": [0]}, headers=admin)
        assert refused.status_code == 200 and refused.json()["state"] == "refused", refused.text
        assert client.get(f"{ADMIN}/new-parts", headers=admin).json()["cards"] == []
        stale = client.post(f"{ADMIN}/new-parts/{card['id']}", json={"action": "approve"}, headers=admin)
        assert stale.status_code == 404, stale.text
    assert server.audit.query(action="approval.new_part") == []
    logged = everything_logged(server)
    assert "ultra" not in logged and "zorbak" not in logged


def test_status_counts_waiting_cards(server, monkeypatch, tmp_path):
    """`GET status` counts the cards that wait on the server, and of them those that wait for the administration (the
    API keys' on the Community Edition) and for a key's controllers (none here); `latet server status` says them. Counts
    alone."""
    provider(monkeypatch)
    key, token = server.identities.add_key("Billing CI")
    person, _ = server.identities.add_person("Ada", "ada@example.com")
    with administered(server, monkeypatch, tmp_path) as (client, admin):
        none = {"waiting": 0, "administration": 0, "controllers": 0}
        assert client.get(f"{ADMIN}/status", headers=admin).json()["new_parts"] == none
        _asking_key(client, admin, key.id)
        waited(_key_codex(client, token), administration=True)

        async def hers() -> None:
            from .test_new_parts_space import asking

            runtime = await server.spaces.runtime(person)
            await asking(runtime)
            async with codex_of(server, runtime) as codex:
                waited(await codex())
                waited(await codex(_codex(x_zorbak_other=True)))

        client.portal.call(hers)  # type: ignore[union-attr]
        status = client.get(f"{ADMIN}/status", headers=admin).json()
        assert status["new_parts"] == {"waiting": 3, "administration": 1, "controllers": 0}

        def unreachable(*args: Any, **kwargs: Any) -> Any:
            raise OSError("no certificate is read in a test")

        monkeypatch.setattr("latet.engine.reviewer.certificate.fetch", unreachable)
        said = CliRunner().invoke(_cli(), ["server", "status"])
        assert said.exit_code == 0, said.output
        assert "new parts: 3 cards wait, 1 of them for the administration" in said.output


def test_a_key_s_card_nobody_decides_ends_30_days_after_it_opened(server, monkeypatch, tmp_path):
    """An API key's card past its 30 days, which the administration reads from PostgreSQL, past the key's space: one
    opened 31 days ago by the database's clock is in neither the administration's list nor the server's status, though
    its row is still there (the key's space drops it at its next write), and the administration's decision on it answers
    409 ``stale``, approving nothing. A card opened now is listed, counted and decided as before, and the decision's
    write takes the older one's row with it."""
    provider(monkeypatch)
    key, token = server.identities.add_key("Billing CI")
    with administered(server, monkeypatch, tmp_path) as (client, admin):
        _asking_key(client, admin, key.id)
        waited(_key_codex(client, token), administration=True)  # opened now
        book = server.spaces._spaces[key.id].runtime.new_parts.cards
        clock = book._clock
        monkeypatch.setattr(book, "_clock", lambda: clock() - timedelta(days=31))
        waited(_key_codex(client, token, _effort("xhigh-dense")), administration=True)  # opened 31 days ago
        monkeypatch.setattr(book, "_clock", clock)
        assert len(_kept(server, key.id)) == 2
        [card] = client.get(f"{ADMIN}/new-parts", headers=admin).json()["cards"]
        status = client.get(f"{ADMIN}/status", headers=admin).json()
        assert status["new_parts"] == {"waiting": 1, "administration": 1, "controllers": 0}
        [old] = [one for one in _kept(server, key.id) if one != card["id"]]
        stale = client.post(f"{ADMIN}/new-parts/{old}", json={"action": "approve"}, headers=admin)
        assert stale.status_code == 409 and stale.json()["code"] == "stale", stale.text
        assert server.audit.query(action="approval.new_part") == []
        done = client.post(f"{ADMIN}/new-parts/{card['id']}", json={"action": "approve"}, headers=admin)
        assert done.status_code == 200 and done.json()["state"] == "approved", done.text
        assert _kept(server, key.id) == []


def test_the_status_counts_a_key_s_card_by_the_seconds_since_it_opened(server, monkeypatch, tmp_path):
    """The server's status counts a card while fewer than 30 times 86,400 seconds passed since it opened, whatever
    zone the database's sessions read (the server pins none): in one whose clocks went forward an hour within those 30
    days, a card 10 seconds short of them is counted and one 10 seconds past them is not. Counted in the zone's days,
    the first was not."""
    from latet.server.space_parts import waiting_counts

    from .support import Zoned, zone_changed_lately

    provider(monkeypatch)
    key, token = server.identities.add_key("Billing CI")
    with administered(server, monkeypatch, tmp_path) as (client, admin):
        _asking_key(client, admin, key.id)
        waited(_key_codex(client, token), administration=True)
        waited(_key_codex(client, token, _effort("xhigh-dense")), administration=True)
    short, past = _kept(server, key.id)
    with server.db.connection() as conn:
        for card, seconds in ((short, 30 * 86_400 - 10), (past, 30 * 86_400 + 10)):
            opened = "UPDATE new_part_cards SET opened = clock_timestamp() - make_interval(secs => %s) WHERE card = %s"
            conn.execute(opened, (float(seconds), card))
        zone = zone_changed_lately(conn)
    zoned: Any = Zoned(server.db, zone)  # a Database's connection() alone, which is all the count asks of it
    assert waiting_counts(zoned) == {"waiting": 1, "administration": 1, "controllers": 0}


def test_a_refusal_s_end_kept_in_clear_is_30_days_of_seconds_after_it(server, monkeypatch, tmp_path):
    """A refused part's end, kept in clear beside its sealed record, is 30 times 86,400 seconds after the refusal,
    whatever zone the database's time comes to the key's book in (psycopg gives it in the session's zone, which the
    server does not pin): in one whose clocks go forward an hour within those 30 days, it is not an hour early."""
    from .support import Forward

    provider(monkeypatch)
    key, token = server.identities.add_key("Billing CI")
    with administered(server, monkeypatch, tmp_path) as (client, admin):
        _asking_key(client, admin, key.id)
        waited(_key_codex(client, token), administration=True)
        [card] = client.get(f"{ADMIN}/new-parts", headers=admin).json()["cards"]
        book = server.spaces._spaces[key.id].runtime.new_parts.cards
        refused = book._clock()
        zone = Forward(refused + timedelta(days=15))  # the clocks go forward within the refusal's 30 days
        monkeypatch.setattr(book, "_clock", lambda: refused.astimezone(zone))
        done = client.post(f"{ADMIN}/new-parts/{card['id']}", json={"action": "refuse"}, headers=admin)
        assert done.status_code == 200 and done.json()["state"] == "refused", done.text
    with server.db.connection() as conn:
        [(ends,)] = conn.execute("SELECT ends FROM refused_parts WHERE identity = %s", (key.id,)).fetchall()
    assert ends == refused.astimezone(UTC) + timedelta(days=30), (ends, refused)


def _kept(server, key_id: str) -> list[str]:
    """The ids of the cards PostgreSQL keeps for ``key_id``, whatever their age."""
    with server.db.connection() as conn:
        rows = conn.execute("SELECT card FROM new_part_cards WHERE identity = %s", (key_id,)).fetchall()
    return [str(row[0]) for row in rows]


APPROVAL = re.compile(r"\ba[0-9a-f]{10}\b")


def test_the_administration_revokes_a_key_s_approval_and_the_next_request_on_another_instance_waits(
    instances, monkeypatch, tmp_path
):
    """Ruling R37: the administration lists the API keys' approvals by kinds, places, states and ends alone (`latet
    server new-parts approved`), and revokes one (`latet server new-parts revoke`), through the key's space with its
    token as the actor: the key's next request on another instance waits again, and the log's entry names the token,
    no value. A person's approval is neither listed nor the administration's to revoke (404)."""
    a, b = instances
    sent = provider(monkeypatch)
    key, token = a.identities.add_key("Billing CI")
    person, _ = a.identities.add_person("Ada", "ada@example.com")
    with (
        administered(a, monkeypatch, tmp_path) as (on_a, admin),
        TestClient(create_server_app(b), base_url=URL) as on_b,
    ):
        _asking_key(on_a, admin, key.id)
        waited(_key_codex(on_b, token), administration=True)
        listed = CliRunner().invoke(_cli(), ["server", "new-parts", "list"])
        [card] = CARD.findall(listed.output)
        assert CliRunner().invoke(_cli(), ["server", "new-parts", "approve", card]).exit_code == 0
        assert _key_codex(on_b, token).status_code == 200 and len(sent) == 1

        async def hers() -> str:
            from .test_new_parts_space import approve, asking

            runtime = await a.spaces.runtime(person)
            await asking(runtime)
            async with codex_of(a, runtime) as codex:
                waited(await codex())
            [approval] = (await approve(runtime, person.id)).approvals
            return approval

        theirs = on_a.portal.call(hers)  # type: ignore[union-attr]
        answer = on_a.get(f"{ADMIN}/approved-parts", headers=admin)
        assert answer.status_code == 200, answer.text
        [row] = answer.json()["approved"]  # the key's alone: hers is hers, in her dashboard
        assert (row["key"], row["kind"], row["place"], row["state"], row["issued_by"]) == (
            key.id, "value", "/reasoning/effort", "active", "administration",
        )  # fmt: skip
        assert set(row) == {"id", "key", "kind", "place", "holder", "leaf", "destination", "profile_label",
                            "issued_by", "granted", "ends", "state", "requesters", "any_text"}  # fmt: skip
        assert "ultra" not in answer.text and theirs not in answer.text
        approved = CliRunner().invoke(_cli(), ["server", "new-parts", "approved", "--key", "Billing CI"])
        assert approved.exit_code == 0, approved.output
        assert APPROVAL.findall(approved.output) == [row["id"]] and "in use" in approved.output
        assert "ultra" not in approved.output and "/reasoning/effort" in approved.output
        # Hers is not the administration's to revoke: answered as no approval of a key.
        assert on_a.delete(f"{ADMIN}/approved-parts/{theirs}", headers=admin).status_code == 404
        revoked = CliRunner().invoke(_cli(), ["server", "new-parts", "revoke", row["id"]])
        assert revoked.exit_code == 0, revoked.output
        waited(_key_codex(on_b, token), administration=True)  # revoked on A: B's next request waits again
        assert len(sent) == 1
        again = on_a.get(f"{ADMIN}/approved-parts", headers=admin).json()["approved"]
        assert [one["state"] for one in again] == ["revoked"]
        assert on_a.delete(f"{ADMIN}/approved-parts/{row['id']}", headers=admin).json() == {"ok": True}  # once more
    [entry] = a.audit.query(action="approval.new_part.revoked")
    [made] = [one for one in a.audit.query(action="approval.new_part") if one.target == key.id]
    assert entry.actor.startswith("admin:a_") and entry.actor == made.actor and entry.target == key.id
    assert entry.details == {
        "approval": row["id"], "kind": "value", "place": "/reasoning/effort", "destination": "chatgpt",
        "profile": "chatgpt.codex.responses.1", "scope": "key", "issuer": "administration", "decision": "revoke",
    }  # fmt: skip
    assert "ultra" not in everything_logged(a)
    assert a.audit.verify().ok


def test_the_administration_revokes_a_disabled_key_s_approval_and_it_stays_revoked_once_enabled(
    server, monkeypatch, tmp_path
):
    """L288: the administration disables an API key whose approval lets `ultra` through, and revokes that approval
    without enabling the key (before: 409, enable it first, and from then on the approval let the key's requests
    through until it was revoked). Disabling it changed nothing of its approvals (still listed in use); the revoke is
    made in the key's own store, its space never built, the administration's token held in the write's transaction (a
    token that ends before it commits revokes nothing: 401; approvals that cannot be read, nothing either: 503) and the
    entry written as for any revoke; once more, it answers ok. A person's approval is never the administration's to
    revoke, the person disabled too, and the key's store finds none of theirs. Enabled again, the key's approval stays
    revoked: its next request waits."""
    import asyncio

    from latet.server import space_parts
    from latet.server.master import root_key

    from .test_new_parts_space import approve, asking

    sent = provider(monkeypatch)
    key, token = server.identities.add_key("Billing CI")
    person, _ = server.identities.add_person("Ada", "ada@example.com")
    with administered(server, monkeypatch, tmp_path) as (client, admin):
        _asking_key(client, admin, key.id)
        waited(_key_codex(client, token), administration=True)
        [card] = CARD.findall(CliRunner().invoke(_cli(), ["server", "new-parts", "list"]).output)
        assert CliRunner().invoke(_cli(), ["server", "new-parts", "approve", card]).exit_code == 0
        assert _key_codex(client, token).status_code == 200 and len(sent) == 1

        async def hers() -> str:
            runtime = await server.spaces.runtime(person)
            await asking(runtime)
            async with codex_of(server, runtime) as codex:
                waited(await codex())
            [approval] = (await approve(runtime, person.id)).approvals
            return approval

        theirs = client.portal.call(hers)  # type: ignore[union-attr]
        for identity in (key.id, person.id):
            disabled = client.patch(f"{ADMIN}/identities/{identity}", json={"disabled": True}, headers=admin)
            assert disabled.status_code == 200, disabled.text
        [row] = client.get(f"{ADMIN}/approved-parts", headers=admin).json()["approved"]
        assert (row["key"], row["state"]) == (key.id, "active")  # disabling the key does nothing to its approvals
        built: list[str] = []
        runtime = server.spaces.runtime

        async def building(identity: Any, *args: Any, **kwargs: Any) -> Any:
            built.append(identity.id)
            return await runtime(identity, *args, **kwargs)

        monkeypatch.setattr(server.spaces, "runtime", building)
        with monkeypatch.context() as patch:  # the key's approvals unread, for this call alone

            def unread(self: Any) -> Any:
                raise OSError("the database did not answer")

            patch.setattr(space_parts.PgParts, "kept_approvals", unread)
            refused = client.delete(f"{ADMIN}/approved-parts/{row['id']}", headers=admin)
        assert refused.status_code == 503, refused.text
        assert refused.json() == {"error": "the key's approvals cannot be read now: try again"}
        held = server.admin.held
        monkeypatch.setattr(server.admin, "held", lambda *args, **kwargs: None)  # the token ended before the write
        ended = client.delete(f"{ADMIN}/approved-parts/{row['id']}", headers=admin)
        assert ended.status_code == 401, ended.text
        monkeypatch.setattr(server.admin, "held", held)
        assert [one["state"] for one in client.get(f"{ADMIN}/approved-parts", headers=admin).json()["approved"]] == [
            "active"
        ]
        assert server.audit.query(action="approval.new_part.revoked") == []
        assert client.delete(f"{ADMIN}/approved-parts/{theirs}", headers=admin).status_code == 404  # hers is hers
        revoked = client.delete(f"{ADMIN}/approved-parts/{row['id']}", headers=admin)
        assert revoked.status_code == 200 and revoked.json() == {"ok": True}, revoked.text
        assert client.delete(f"{ADMIN}/approved-parts/{row['id']}", headers=admin).json() == {"ok": True}  # once more
        assert built == [] and key.id not in server.spaces._spaces
        monkeypatch.setattr(server.spaces, "runtime", runtime)
        enabled = client.patch(f"{ADMIN}/identities/{key.id}", json={"disabled": False}, headers=admin)
        assert enabled.status_code == 200, enabled.text
        again = client.get(f"{ADMIN}/approved-parts", headers=admin).json()["approved"]
        assert [(one["id"], one["state"]) for one in again] == [(row["id"], "revoked")]
        waited(_key_codex(client, token), administration=True)  # the approval revoked: it waits again
        assert len(sent) == 1
    # Bound to the key's scope: its store finds no approval of the person's, which stays as it was.
    store = space_parts.key_parts(server, key.id)
    assert asyncio.run(store.set_state(theirs, "revoked", actor="admin:a_tests")) is None
    own = space_parts.PgParts(server.db, person.id, root_key(server.db, server.master, person.id, clock=server.clock),
                              kind="identity")  # fmt: skip
    assert [(one.id, one.state) for one in own.kept_approvals()[0]] == [(theirs, "active")]
    [entry] = server.audit.query(action="approval.new_part.revoked")
    [made] = [one for one in server.audit.query(action="approval.new_part") if one.target == key.id]
    assert entry.actor.startswith("admin:a_") and entry.actor == made.actor and entry.target == key.id
    assert entry.details == {
        "approval": row["id"], "kind": "value", "place": "/reasoning/effort", "destination": "chatgpt",
        "profile": "chatgpt.codex.responses.1", "scope": "key", "issuer": "administration", "decision": "revoke",
    }  # fmt: skip
    calls = server.audit.query(action="approved-parts.revoke")
    assert sorted((one.details["status"], one.details.get("revoked", "")) for one in calls) == [
        (200, ""), (200, "already"), (401, ""), (404, ""), (503, ""),
    ]  # fmt: skip
    assert "ultra" not in everything_logged(server)
    assert server.audit.verify().ok


def _approved_key(client: TestClient, admin: dict[str, str], token: str, key_id: str, sent: list[Any]) -> str:
    """The key's request waits, and the administration approves its card: the approval's id, the next request sent."""
    _asking_key(client, admin, key_id)
    waited(_key_codex(client, token), administration=True)
    [card] = client.get(f"{ADMIN}/new-parts", headers=admin).json()["cards"]
    done = client.post(f"{ADMIN}/new-parts/{card['id']}", json={"action": "approve"}, headers=admin)
    assert done.status_code == 200, done.text
    [approval] = done.json()["approvals"]
    assert _key_codex(client, token).status_code == 200 and len(sent) == 1
    return approval


def _revoked_once(server, key_id: str, approval: str) -> None:
    """One ``approval.new_part.revoked`` entry, of ``approval``, its actor the administration's token, the key its
    target; the log whole."""
    [entry] = server.audit.query(action="approval.new_part.revoked")
    assert entry.actor.startswith("admin:a_") and entry.target == key_id and entry.details["approval"] == approval
    assert server.audit.verify().ok


def test_a_disabled_key_s_space_still_held_here_has_its_epoch_moved_by_the_revoke(server, monkeypatch, tmp_path):
    """L288, a space the store's revoke does not build: the key is disabled on another instance and this one has not
    heard of it yet (its row changed, nothing told, the beat's check not run), so its space here still holds the
    approval. The revoke, made in the key's store, moves that space's content epoch at once, so that no body it
    verified before is reused, and the space's next freshness read finds the approval revoked."""
    sent = provider(monkeypatch)
    key, token = server.identities.add_key("Billing CI")
    with administered(server, monkeypatch, tmp_path) as (client, admin):
        approval = _approved_key(client, admin, token, key.id, sent)

        async def unchecked() -> list[Any]:
            return []  # the beat's check would close it: not run here

        monkeypatch.setattr(server.spaces, "check", unchecked)
        with server.db.transaction() as conn:  # disabled where this instance does not hear it
            conn.execute("UPDATE identities SET disabled = true WHERE id = %s", (key.id,))
        space = server.spaces._spaces[key.id]
        epoch = space.runtime.mediator._content_epoch
        before = epoch.token
        revoked = client.delete(f"{ADMIN}/approved-parts/{approval}", headers=admin)
        assert revoked.status_code == 200 and revoked.json() == {"ok": True}, revoked.text
        assert server.spaces._spaces.get(key.id) is space  # neither built nor closed by the revoke
        assert epoch.token is not before

        async def read_again() -> str:
            await space.runtime.gateway.exception_fresh()
            return space.runtime.new_parts.approved.get(approval).state

        assert client.portal.call(read_again) == "revoked"  # type: ignore[union-attr]
    _revoked_once(server, key.id, approval)


def test_a_key_disabled_while_its_approval_is_revoked_has_it_revoked_in_its_store(server, monkeypatch, tmp_path):
    """L288, the race: the revoke reads the key enabled, and it is disabled before its space is built, which is refused
    then. The key read again, its approval is revoked in its store as a disabled key's is (before: 404, no such
    identity), the administration's token held and the entry written, no space of it built; enabled again, its next
    request waits."""
    import dataclasses

    sent = provider(monkeypatch)
    key, token = server.identities.add_key("Billing CI")
    with administered(server, monkeypatch, tmp_path) as (client, admin):
        approval = _approved_key(client, admin, token, key.id, sent)
        disabled = client.patch(f"{ADMIN}/identities/{key.id}", json={"disabled": True}, headers=admin)
        assert disabled.status_code == 200, disabled.text
        current, runtime = server.identities.current, server.spaces.runtime
        stale = [dataclasses.replace(current(key.id), disabled=False)]  # as the revoke reads it, before the change
        asked: list[str] = []

        def read(identity_id: str) -> Any:
            return stale.pop() if identity_id == key.id and stale else current(identity_id)

        async def building(identity: Any, *args: Any, **kwargs: Any) -> Any:
            asked.append(identity.id)
            return await runtime(identity, *args, **kwargs)

        monkeypatch.setattr(server.identities, "current", read)
        monkeypatch.setattr(server.spaces, "runtime", building)
        revoked = client.delete(f"{ADMIN}/approved-parts/{approval}", headers=admin)
        assert revoked.status_code == 200 and revoked.json() == {"ok": True}, revoked.text
        assert stale == [] and asked == [key.id] and key.id not in server.spaces._spaces  # asked for, refused
        monkeypatch.setattr(server.identities, "current", current)
        monkeypatch.setattr(server.spaces, "runtime", runtime)
        enabled = client.patch(f"{ADMIN}/identities/{key.id}", json={"disabled": False}, headers=admin)
        assert enabled.status_code == 200, enabled.text
        waited(_key_codex(client, token), administration=True)
        assert len(sent) == 1
    _revoked_once(server, key.id, approval)


def test_the_administration_lists_a_declared_approval_before_the_key_s_space_reads_it(server, monkeypatch, tmp_path):
    """A key's approval of `ultra`, kept before a release that declares it, its space not built since: the
    administration's list (`GET approved-parts`, `latet server new-parts approved`) says it is now known to Latet, as
    the space's first read will make it, while what is kept is not written by a list; its approval of `mega` stays in
    use."""
    import asyncio

    from latet.gateway import declared_parts
    from latet.gateway.approved_parts import Destination, PartsScope, approve_parts
    from latet.gateway.declared_parts import Declared
    from latet.gateway.new_parts import NewPart
    from latet.server.master import root_key
    from latet.server.space_parts import PgParts
    from latet.server.spaces import database_now

    profile = "chatgpt.codex.responses.1"
    key, _ = server.identities.add_key("Billing CI")
    store = PgParts(server.db, key.id, root_key(server.db, server.master, key.id, clock=server.clock), kind="key")
    words = [NewPart("value", "/reasoning/effort", "", "string", word, len(word), "responses.reasoning.effort")
             for word in ("ultra", "mega")]  # fmt: skip
    ultra, mega = approve_parts(
        words, scope=PartsScope("key", key.id), destination=Destination("chatgpt", "https://chatgpt.com:443"),
        profile=profile, issuer="administration", approver="admin:a_tests", requesters=(key.id,),
        now=database_now(server.db), existing=(),
    )  # fmt: skip
    counter = asyncio.run(store.write_approvals([ultra, mega]))
    entry = Declared(profile, "chatgpt", "value", "/reasoning/effort", "ultra", "0.16.1")
    monkeypatch.setattr(declared_parts, "DECLARED", (entry,))
    with administered(server, monkeypatch, tmp_path) as (client, admin):
        answer = client.get(f"{ADMIN}/approved-parts", headers=admin)
        assert answer.status_code == 200, answer.text
        states = {row["id"]: row["state"] for row in answer.json()["approved"]}
        assert states == {ultra.id: "declared", mega.id: "active"}
        listed = CliRunner().invoke(_cli(), ["server", "new-parts", "approved"])
        assert listed.exit_code == 0, listed.output
        assert "now known to Latet" in listed.output and "in use" in listed.output and "ultra" not in listed.output
    rows, after = asyncio.run(store.load())
    assert after == counter and {row.state for row in rows} == {"active"}


def test_the_cli_approves_any_text_for_a_key(server, monkeypatch, tmp_path):
    """Design §4a on a key's card: the administration's list says which parts may be approved as any text (a new
    field whose value is a text), `latet server new-parts approve <card> --any-text N` approves one so, for that key
    alone, and the key's next requests pass with other values there. The approved list says *any text*, by kind
    alone, and the log's entry says it with no value; a value's part is refused as any text (400 ``any-text``)."""
    sent = provider(monkeypatch)
    key, token = server.identities.add_key("Billing CI")
    with administered(server, monkeypatch, tmp_path) as (client, admin):
        _asking_key(client, admin, key.id)
        body = json.loads(_effort())
        body[MEMBER] = "ab12cd34"
        waited(_key_codex(client, token, json.dumps(body).encode()), 2, administration=True)
        [card] = client.get(f"{ADMIN}/new-parts", headers=admin).json()["cards"]
        index = {part["kind"]: part["index"] for part in card["parts"]}
        refused = client.post(f"{ADMIN}/new-parts/{card['id']}", json={"action": "approve", "any_text": [index["value"]]},
                              headers=admin)  # fmt: skip
        assert refused.status_code == 400 and refused.json()["code"] == "any-text", refused.text
        listed = CliRunner().invoke(_cli(), ["server", "new-parts", "list"])
        assert listed.exit_code == 0 and "--any-text" in listed.output, listed.output
        assert f"#{index['member']} a new field, a text" in listed.output
        done = CliRunner().invoke(
            _cli(), ["server", "new-parts", "approve", card["id"], "--any-text", str(index["member"])]
        )
        assert done.exit_code == 0 and "any text" in done.output, done.output
        for value in ("9f00e1a2", "turn-13"):
            body[MEMBER] = value
            assert _key_codex(client, token, json.dumps(body).encode()).status_code == 200, value
        assert len(sent) == 2
        rows = client.get(f"{ADMIN}/approved-parts", headers=admin).json()["approved"]
        flags = sorted((row["kind"], row["any_text"]) for row in rows)
        assert flags == [("member", True), ("value", False)]
        approved = CliRunner().invoke(_cli(), ["server", "new-parts", "approved"])
        assert approved.exit_code == 0 and "a new field, any text" in approved.output, approved.output
        for text in ("ab12cd34", "9f00e1a2", MEMBER):
            assert text not in approved.output and text not in listed.output
    entries = {entry.details["kind"]: entry for entry in server.audit.query(action="approval.new_part")}
    assert entries["member"].details["any_text"] is True and "any_text" not in entries["value"].details
    logged = everything_logged(server)
    for text in ("ab12cd34", "9f00e1a2", "turn-13", MEMBER):
        assert text not in logged
