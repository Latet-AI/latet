"""What a request with an old launch key gets from a server, over a real port: refused once its launch ended, and refused
still once the server has forgotten that launch. The server keeps its launches in its database, so a key it does not
know is the key of none that is alive there."""

import asyncio
import base64
import secrets
from dataclasses import replace

import httpx
import pytest

from latet.config import Config, ProjectEntry, TermConfig
from latet.launch_session import LaunchControlUnavailable, LaunchSession
from latet.launch_transport import LaunchWire
from latet.server import launch_lifecycle
from latet.server import launches as server_launches
from latet.server.app import create_server_app
from latet.server.master import root_key
from latet.server.space_settings import PgSettings
from latet.server.tokens import route_key

from ..waiting import until
from . import test_launch_doubt as doubt
from . import test_launch_retirement as retirement
from .test_two_instances import _on_uvicorn

served = retirement.served

pytestmark = pytest.mark.server
_ROOT = "/client/work"
_NAMES = ["Falconet", "Marlowe", "Castellan", "Dunmore", "Everhart", "Fontaine", "Galloway", "Hawthorne", "Ironside"]


@pytest.mark.parametrize("enabled", [True, False], ids=["on", "off"])
def test_an_old_key_is_refused_before_and_after_its_launch_is_forgotten(served, default_upstream, enabled):
    """Latet on and off in the launch's project, its folder named by the request and not: a request that names none
    would leave without the project's own terms, or from a project where Latet is off. A request that carries no key goes
    as it did."""
    server, sock = served
    server.shared.set(Config(ocr="off", ner="off"), actor="server")
    identity, token = server.identities.add_key("a launcher's identity")
    settings = PgSettings(
        server.db, server.shared, identity.id, root_key(server.db, server.master, identity.id, clock=server.clock),
        kind="key",
    )  # fmt: skip
    entry = ProjectEntry(path=_ROOT, enabled=enabled, terms=[TermConfig(value=f"Zephyrine {name}") for name in _NAMES])
    config = settings.prepare(settings.load().model_copy(update={"projects": [entry]}))
    settings.save(config)
    settings.save_reviewed(config)
    authority, names = server.launch_authority, iter(_NAMES)

    def past(owner, microseconds):
        """``owner``'s launch, its deadline moved to ``microseconds`` ago, and the sweep's next beats."""
        locator = authority.locator(owner.key.encode("ascii"))

        def move(conn, _registry, _retry):
            _counter, row = authority._locked(conn, locator, identity.id)
            authority._save(conn, replace(row, deadline_us=server_launches._now(conn) - microseconds))

        authority._transaction(move)
        asyncio.run(doubt._beats(authority, count=2))
        return authority._snapshot(locator)[0]

    with _on_uvicorn(create_server_app(server), sock) as port:
        base = f"http://127.0.0.1:{port}/u/{route_key(token)}"

        def asked(key, folder):
            """What came of a request with a term of the project's that none before it held."""
            term = f"Zephyrine {next(names)}"
            headers = {"authorization": "Bearer sk-test"}
            headers |= {"x-latet-launch-key": key} if key else {}
            headers |= {"x-latet-project": folder} if folder else {}
            body = {"model": "gpt-4o", "messages": [{"role": "user", "content": f"tell me of {term} please"}]}
            before = len(default_upstream.received)
            answer = httpx.post(f"{base}/openai/v1/chat/completions", json=body, headers=headers, trust_env=False)
            sent = b"".join(default_upstream.received[before:]).decode()
            if answer.status_code == 400:
                assert not sent and (key is None or key not in answer.text)
                return "told" if "start it again" in answer.text else "refused"
            assert answer.status_code == 200 and sent
            return "in clear" if term in sent else "masked"

        ping = f"{base}/_latet/engine/v1/ping"
        until(lambda: httpx.get(ping, headers={"x-latet-token": token}, trust_env=False).status_code == 200, seconds=20)
        wire = LaunchWire(base, token, None, lambda: None)
        owner = LaunchSession.open(wire.call, wire.hold, {"folder": _ROOT, "root": _ROOT, "flavor": "posix"},
                                   wire.interrupt)  # fmt: skip
        assert owner is not None
        owner.bind_child(retirement._Child())
        alive = "masked" if enabled else "refused"
        assert (asked(owner.key, None), asked(owner.key, _ROOT)) == (alive, alive)
        assert past(owner, retirement._SECOND) is not None
        assert (asked(owner.key, None), asked(owner.key, _ROOT)) == ("told", "told")
        assert past(owner, retirement._DAY) is None
        assert (asked(owner.key, None), asked(owner.key, _ROOT)) == ("told", "told")
        drawn = "latet_lk_" + base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
        assert (asked(drawn, None), asked(drawn, _ROOT)) == ("told", "told")
        assert asked(None, None) == "in clear"  # no launch and no project named: its identity's own rules
        owner.mark_terminal()
        owner.close_hold()


def test_a_launch_its_server_forgot_is_neither_renewed_nor_recovered(served, monkeypatch):
    """Its row lost (a database restored from before it, a failover to one that had not received it): the server has
    nothing left to keep it alive with, so the key it then refuses is the key of no launch alive there."""
    server, sock = served
    monkeypatch.setattr(launch_lifecycle, "_REFRESH_SECONDS", 0.2)  # 20 s otherwise, before it is renewed at all
    _identity, token = server.identities.add_key("a launcher's identity")
    with _on_uvicorn(create_server_app(server), sock) as port:
        base = f"http://127.0.0.1:{port}/u/{route_key(token)}"
        ping = f"{base}/_latet/engine/v1/ping"
        until(lambda: httpx.get(ping, headers={"x-latet-token": token}, trust_env=False).status_code == 200, seconds=20)
        wire = LaunchWire(base, token, None, lambda: None)
        owner = LaunchSession.open(wire.call, wire.hold, {"folder": _ROOT, "root": _ROOT, "flavor": "posix"},
                                   wire.interrupt)  # fmt: skip
        assert owner is not None
        owner.bind_child(retirement._Child())
        with server.db.transaction() as conn:
            conn.execute("DELETE FROM launch_entry")
            conn.execute("DELETE FROM launch_identity")
        until(lambda: server.launch_holds.count == 0, seconds=30)  # its next renewal found nothing
        with pytest.raises(LaunchControlUnavailable):
            owner.reconnect()
        owner.mark_terminal()
        owner.close_hold()
