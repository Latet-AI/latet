"""What ends with an identity on the instance that acts (its space, its dashboard sessions, its AWS sessions), for each
call that ends it: an administrator's, and a computer that forgets its token."""

import logging

import httpx
import pytest
import redis

from latet.gateway.sigv4 import AwsCredentials
from latet.logline import PacedBy
from latet.server import machines
from latet.server.app import create_server_app
from latet.server.live import ValkeyAwsSessions

from ..waiting import until_async
from .support import URL

pytestmark = pytest.mark.server
SERVER = "/_latet/server/v1"


@pytest.mark.parametrize("asked", ["administrator", "computer"])
async def test_each_call_that_ends_an_identitys_sessions_keeps_its_answer_its_wait_and_its_log(
    server, monkeypatch, caplog, asked
):
    """Valkey fails one step: the other is taken, the call answers as if all had ended, and the beat ends the rest. An
    administrator's call waits for the space here to close, and says what failed by its type; a computer's does not
    wait, and its threads say it."""
    monkeypatch.setattr(machines, "UNANSWERED", PacedBy())  # said at once, whatever another test said before
    person, code = server.identities.add_person("Emily Carter")
    _, token, _ = server.identities.enrol(code, "laptop")
    sid = server.sign_ins.open(person.id)
    aws = ValkeyAwsSessions(server.bus, server.master, person.id)
    session = aws.add_session(AwsCredentials("AKIAEXAMPLE", "secret-of-emily", None))
    dropped, drop = [], server.spaces.drop

    async def dropping(identity_id, *, wait=True):
        dropped.append((identity_id, wait))
        await drop(identity_id, wait=wait)

    monkeypatch.setattr(server.spaces, "drop", dropping)

    def away(**_named):
        raise redis.TimeoutError("Timeout reading from 10.0.0.9:6379")

    if asked == "administrator":
        path = f"{SERVER}/admin/identities/{person.id}/tokens"
        headers = {"x-latet-admin": server.admin.issue("first administrator")}
        said = f"what {person.id} kept in Valkey could not all be ended at once (TimeoutError): the beat tries again"
    else:
        path, headers = f"{SERVER}/token", {"x-latet-token": token}
        said = (
            "server work did not finish (TimeoutError): what the identity kept in Valkey could not all be ended at "
            "once, the beat tries again"
        )
    transport = httpx.ASGITransport(app=create_server_app(server))
    async with httpx.AsyncClient(transport=transport, base_url=URL, trust_env=False) as client:
        with monkeypatch.context() as fault, caplog.at_level(logging.WARNING, logger="latet.server"):
            fault.setattr(server.sign_ins, "end", away)
            answer = await client.delete(path, headers=headers)
            await until_async(lambda: server._cleaning is not None and server._cleaning.done(), seconds=5.0)
    assert answer.status_code == 200
    assert dropped == [(person.id, asked == "administrator")]
    assert not aws.has_session(session) and server.sign_ins.subject_of(sid) == person.id
    lines = [r.getMessage() for r in caplog.records if r.name in ("latet.server.admin", "latet.server.machines")]
    assert lines == [said] and "10.0.0.9" not in caplog.text

    await server.check()  # the beat's
    await until_async(lambda: server.sign_ins.subject_of(sid) is None, seconds=5.0)


async def test_a_removed_person_leaves_nothing_in_valkey_even_when_no_instance_hears_of_it(server):
    """The message of the removal is lost (this instance does not listen): the one that removed them takes every key
    Valkey keeps for them, not their sessions only, without waiting for the beat's check."""
    person, _code = server.identities.add_person("Emily Carter")
    kept = f"conv:{person.id}:kept"
    server.bus.set(kept, b"1", 60)
    path = f"{SERVER}/admin/identities/{person.id}"
    headers = {"x-latet-admin": server.admin.issue("first administrator")}
    transport = httpx.ASGITransport(app=create_server_app(server))
    async with httpx.AsyncClient(transport=transport, base_url=URL, trust_env=False) as client:
        assert (await client.delete(path, headers=headers)).status_code == 200
        await until_async(lambda: server._cleaning is not None and server._cleaning.done(), seconds=5.0)
    assert not server.listening.is_set()
    assert server.bus.get(kept) is None
