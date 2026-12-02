"""A server moves to `unknown_members: ask` on the upgrade to 0.16.0 with no approval (notes/unknown-values-design.md,
section 8): each identity's own part moves with its approved snapshot, `check` and the untouched default to `ask`,
`refuse` kept, as its space is built, and the shared settings' kept `check` moves too; the first start of this version
records the new default in the administration log, once for the server, whatever restarts or instances follow, so that
an administrator who relied on `check` can find when it changed; `latet server status` says which value is in force; on
a server, an approval that moves it to `check` is written to the administration log (design §3)."""

import pytest
from starlette.testclient import TestClient

from latet import __version__
from latet.config import Config
from latet.protection import loosened, stricter
from latet.server.app import create_server_app
from latet.server.master import root_key
from latet.server.space_settings import APPROVED_OWN, PgSettings

from ..floors import FloorEdition
from .support import URL, close_test_server, listening, open_test_server

pytestmark = pytest.mark.server

ADMIN = "/_latet/server/v1/admin"
NOTED = "setting.defaulted"
LOOSENED = "setting.loosened"


def _started(server):
    """One start of ``server``'s app: its lifespan run through, as `latet server run` runs it."""
    with TestClient(create_server_app(server), base_url=URL):
        pass


def test_the_first_start_records_the_new_default_once_and_no_restart_again(schema, prefix):
    first = open_test_server(schema, prefix)
    try:
        assert first.audit.query(action=NOTED) == []  # migrated, never started
        _started(first)
        [entry] = first.audit.query(action=NOTED)
        assert (entry.actor, entry.target) == ("server", "unknown_members")
        assert entry.details == {"value": "ask", "version": __version__}
        _started(first)  # the same instance, started again
    finally:
        close_test_server(first)
    second = open_test_server(schema, prefix)  # another instance of the server, or the process restarted
    try:
        _started(second)
        assert len(second.audit.query(action=NOTED)) == 1
        assert len(second.audit.query(action="server.started")) == 3
        assert second.audit.verify().ok
    finally:
        close_test_server(second)


def _of_0_15(**settings) -> dict:
    """Settings as a release before 0.16.0 dumped them into a person's snapshot: every field it had, `settings_revision`
    none of them."""
    dumped = Config.model_validate(settings).model_dump(mode="json")
    del dumped["settings_revision"]
    return dumped


def _kept_as_0_15(server, identity, own: dict | None, snapshot: dict | None) -> PgSettings:
    """``identity``'s own part and approved snapshot written as a release before 0.16.0 kept them (none when None),
    sealed with its root key: the store that wrote them."""
    store = PgSettings(
        server.db, server.shared, identity.id, root_key(server.db, server.master, identity.id), kind=identity.kind
    )
    if own is not None:
        store._version = 0
        store._keep_own(own)
    if snapshot is not None:
        sealed = store._sealer.seal_json(snapshot, f"{identity.id}:reviewed")
        store._db(lambda conn: store._write_reviewed(conn, sealed), transaction=True)
    return store


def _rows(store: PgSettings) -> tuple[dict | None, dict | None]:
    """The own part and the snapshot as the database keeps them now, opened."""
    own = store._db(lambda conn: conn.execute(_ROW, (store.identity, "own")).fetchone())
    snapshot = store._snapshot()
    return (store._opened("own", own[0]) if own is not None else None), snapshot


_ROW = "SELECT data FROM settings WHERE owner = %s AND kind = %s"


async def test_a_server_moves_every_record_and_notes_it_once(server):
    """Two identities on `check` (one with no value of its own, as 0.15's default left it; one that wrote `check`) and
    an API key on `refuse`: built on 0.16.0, their spaces run `ask`, `ask` and `refuse`; each own part on `check` moved
    with its snapshot, at revision 1, in the database, and the key's, whose value does not move, are left as they were
    (its next save writes them at revision 1); the shared settings' `check` moved too; and the administration log has
    one `setting.defaulted` entry for the whole server, whatever restarts follow."""
    from latet.server.app import move_shared_to_ask

    untouched, _ = server.identities.add_person("Ada Lovelace", "ada@example.com")
    chose, _ = server.identities.add_person("Grace Hopper", "grace@example.com")
    key, _ = server.identities.add_key("Billing CI")
    stores = {
        untouched.id: _kept_as_0_15(
            server, untouched, {"profile": "max"},
            {**_of_0_15(profile="max", unknown_members="check"), APPROVED_OWN: {"profile": "max"}},
        ),
        chose.id: _kept_as_0_15(
            server, chose, {"unknown_members": "check"},
            {**_of_0_15(unknown_members="check"), APPROVED_OWN: {"unknown_members": "check"}},
        ),
        key.id: _kept_as_0_15(server, key, {"unknown_members": "refuse"}, {"unknown_members": "refuse"}),
    }  # fmt: skip
    server.shared.set(Config.model_validate(_of_0_15(unknown_members="check")), actor="test")
    assert server.shared.kept() == {"unknown_members": "check"}  # a rule an earlier version kept, in force nowhere
    _started(server)
    _started(server)  # started again: noted once
    [entry] = server.audit.query(action=NOTED)
    assert entry.details == {"value": "ask", "version": __version__}
    assert server.shared.stored().unknown_members == "ask" and server.shared.kept() == {}
    [moved] = server.audit.query(action="shared.changed")  # the shared move, recorded once with what it changed
    assert (moved.actor, moved.details) == ("server", {"keys": ["unknown_members"]})
    assert move_shared_to_ask(server) is False  # nothing left to move
    async with listening(server):
        modes = [(await server.spaces.runtime(who)).config.unknown_members for who in (untouched, chose, key)]
    assert modes == ["ask", "ask", "refuse"]
    for who in (untouched, chose):
        own, snapshot = _rows(stores[who.id])
        assert own is not None and snapshot is not None
        assert (own["unknown_members"], own["settings_revision"]) == ("ask", 1), who.name
        assert (snapshot["unknown_members"], snapshot["settings_revision"]) == ("ask", 1), who.name
        assert snapshot[APPROVED_OWN] == own, who.name
    assert _rows(stores[key.id]) == ({"unknown_members": "refuse"}, {"unknown_members": "refuse"})
    own, snapshot = _rows(stores[untouched.id])
    assert own == {"profile": "max", "unknown_members": "ask", "settings_revision": 1}
    assert snapshot is not None and snapshot["profile"] == "max"  # nothing else moved
    assert len(server.audit.query(action=NOTED)) == 1 and server.audit.verify().ok


async def test_a_check_chosen_on_a_server_after_the_move_stays(server):
    """Moved once: her `check` approved afterwards is kept when her space is built again, on any instance."""
    person, _ = server.identities.add_person("Hedy Lamarr", "hedy@example.com")
    _kept_as_0_15(server, person, {}, {**_of_0_15(unknown_members="check"), APPROVED_OWN: {}})
    async with listening(server):
        runtime = await server.spaces.runtime(person)
        assert runtime.config.unknown_members == "ask"
        wanted = runtime.config.model_copy(update={"unknown_members": "check"})
        change = await runtime.mediator.run(runtime.propose, wanted, "command")
        assert change is not None and await runtime.mediator.run(runtime.decide_change, change.id, True) == "approved"
    async with listening(server):
        runtime = await server.spaces.runtime(person)
        assert runtime.config.unknown_members == "check" and runtime.reviewed().unknown_members == "check"
        assert not runtime.mediator.approvals.changes


class _Refusing:
    """A company's floor that forces `unknown_members: refuse`: what it finds below it said in the words a loosening
    to that value is said in (``protection.loosened``)."""

    locks_terms = carves_terms = decides_exceptions = False
    mode = "refuse"

    def below(self, config):
        return loosened(self.raise_to(config), config)

    def raise_to(self, config):
        return config.model_copy(update={"unknown_members": stricter(config.unknown_members, self.mode)})


class _Asking(_Refusing):
    """A company's floor that forces `unknown_members: ask` at least."""

    mode = "ask"


@pytest.mark.parametrize(("floor", "value"), [(None, "ask"), (_Asking(), "ask"), (_Refusing(), "refuse")])
def test_the_status_says_the_value_in_force_for_the_server(server, floor, value):
    if floor is not None:
        server.edition.close()
        server.edition = FloorEdition(floor)
    admin = {"x-latet-admin": server.admin.issue("first administrator")}
    with TestClient(create_server_app(server), base_url=URL) as client:
        status = client.get(f"{ADMIN}/status", headers=admin).json()
    assert status["unknown_members"] == value


async def test_her_approval_of_check_on_a_server_is_written_to_the_administration_log(server):
    """Design §3: on a server, an approval that moves `unknown_members` from `refuse` to `check` writes an entry of the
    administration log, the identity its actor (no decider of the company's) and its target; a move to `refuse`
    applies at once and writes none."""
    server.listening.set()
    person, _ = server.identities.add_person("Hedy Lamarr", "hedy@example.com")
    try:
        runtime = await server.spaces.runtime(person)
        strict = runtime.config.model_copy(update={"unknown_members": "refuse"})
        await runtime.mediator.run(runtime.update_config, lambda current: strict)
        assert runtime.config.unknown_members == "refuse" and server.audit.query(action=LOOSENED) == []
        wanted = runtime.config.model_copy(update={"unknown_members": "check"})
        change = await runtime.mediator.run(runtime.propose, wanted, "command")
        assert change is not None and await runtime.mediator.run(runtime.decide_change, change.id, True) == "approved"
        [entry] = server.audit.query(action=LOOSENED)
        assert (entry.actor, entry.target) == (person.id, person.id)
        assert entry.details == {"setting": "unknown_members", "value": "check", "scope": "identity"}
        assert server.audit.verify().ok
    finally:
        await server.spaces.close()


def test_the_administrations_save_of_an_api_keys_check_is_logged_as_settings_changed_alone(server, monkeypatch):
    """The ruling's carve-out: the administration's save of an API key's settings writes `settings.changed` alone (its
    token the actor, the setting among its keys), never a `setting.loosened` credited to the key. Its answers never
    name `settings_revision`, which names no setting (what is read there may be sent to a server of an earlier
    release, which refuses a key that is no setting, Ruling R43): the key's settings keep the revision in use, and its
    `check` stays."""
    from latet.server import egress

    monkeypatch.setattr(egress, "_NAT64", egress._Nat64(()))  # no lookup of ipv4only.arpa from a test
    admin = {"x-latet-admin": server.admin.issue("first administrator")}
    with TestClient(create_server_app(server), base_url=URL) as client:
        key = client.post(f"{ADMIN}/identities", json={"kind": "key", "name": "Billing CI"}, headers=admin).json()
        key_id = key["identity"]["id"]
        path = f"{ADMIN}/identities/{key_id}/settings"
        for value in ("refuse", "ask", "check"):  # `ask` kept as `ask`, never stored as another value
            settings = client.get(path, headers=admin).json()["settings"]
            assert "settings_revision" not in settings
            changed = client.put(path, json={**settings, "unknown_members": value}, headers=admin)
            assert changed.status_code == 200, changed.text
            assert changed.json()["settings"]["unknown_members"] == value
            assert "settings_revision" not in changed.json()["settings"]
    assert server.audit.query(action=LOOSENED) == []
    entries = [entry for entry in server.audit.query(action="settings.changed") if entry.target == key_id]
    assert len(entries) == 3 and all("unknown_members" in entry.details["keys"] for entry in entries)
    assert all(entry.actor.startswith("admin:") for entry in entries)
    found = server.identities.current(key_id)
    assert found is not None
    own, snapshot = _rows(_kept_as_0_15(server, found, None, None))  # the key's own part, as kept: 0.16.0's
    assert own is not None and (own["unknown_members"], own["settings_revision"]) == ("check", 1)
    assert snapshot == own
