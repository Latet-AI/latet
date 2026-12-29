"""The existing Bridge hold response under the existing space cancellation consumer.

These unit witnesses do not establish Valkey credential lifetime/signing or cross-instance revocation.
Those named service witnesses remain in the evidence manifest, pending the runtime seat and Task 6.
"""

import asyncio
import contextlib
from types import SimpleNamespace

import pytest
from starlette.applications import Starlette
from starlette.requests import Request

from latet.bridge import api as bridge_api
from latet.gateway.app import OnServer
from latet.server import spaces


class _Credentials:
    def __init__(self):
        self.sessions = {"owned-session"}
        self.dropped = []

    def has_session(self, session):
        return session in self.sessions

    def drop_session(self, session):
        self.dropped.append(session)
        self.sessions.discard(session)


@pytest.mark.parametrize("ending", ["space", "client", "expired"])
async def test_real_bridge_hold_distinguishes_space_end_client_loss_and_credential_end(monkeypatch, ending):
    aws = _Credentials()
    # A space's bridge on a server: the server's address names the provider of its records (``server_upstream``).
    on_server = OnServer("https://latet.example", "one")
    bridge = bridge_api.Bridge(SimpleNamespace(engine=None), "", aws=aws, on_server=on_server)
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "method": "GET",
        "path": "/_latet/engine/v1/aws-sessions/owned-session/hold",
        "headers": [],
        "latet.identity": "one",
        "path_params": {"id": "owned-session"},
    }
    sent, continue_send = asyncio.Event(), asyncio.Event()

    async def receive():
        await continue_send.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.body" and message.get("body"):
            sent.set()
            await continue_send.wait()

    async def endpoint(inner, receiving, sending):
        response = await bridge.hold_aws_session(Request(inner, receiving))
        assert response.status_code == 200
        await response(inner, receiving, sending)

    monkeypatch.setattr(bridge_api, "SESSION_BEAT", 0)
    space = spaces.Space(SimpleNamespace(id="one"), None, endpoint, None, contextlib.AsyncExitStack(), 0)
    task = asyncio.create_task(spaces._held(space, scope, receive, send))
    try:
        await asyncio.wait_for(sent.wait(), 2)
        if ending == "space":
            space.end_long()
        elif ending == "client":
            task.cancel()
        else:
            aws.sessions.clear()
            continue_send.set()
        if ending == "client":
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 2)
        else:
            await asyncio.wait_for(task, 2)
        assert not space.long and not space.ended
        assert aws.has_session("owned-session") is (ending == "space")
        assert aws.dropped == ([] if ending == "space" else ["owned-session"])
    finally:
        continue_send.set()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def _hold(monkeypatch, spec="2.3", app=None, *, server=True):
    """The real bridge's hold of a session, on a server as above (``server``; else a computer's daemon, its bridge token
    in the request), and its request's scope (``spec``: the ASGI HTTP version the server says it speaks; ``app``: the
    application it runs under, none in a test of its own)."""
    aws = _Credentials()
    if server:
        bridge = bridge_api.Bridge(
            SimpleNamespace(engine=None), "", aws=aws, on_server=OnServer("https://latet.example", "one")
        )
    else:
        mediator = SimpleNamespace(engine=None, verifier=SimpleNamespace(wrote=lambda *args, **kwargs: None))
        bridge = bridge_api.Bridge(mediator, "the-bridge-token", aws=aws)
    monkeypatch.setattr(bridge_api, "SESSION_BEAT", 0.01)
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": spec},
        "method": "GET",
        "path": "/_latet/engine/v1/aws-sessions/owned-session/hold",
        "headers": [] if server else [(b"x-latet-token", b"the-bridge-token")],
        "latet.identity": "one",
        "path_params": {"id": "owned-session"},
        **({"app": app} if app is not None else {}),
    }
    return bridge, aws, scope


@pytest.mark.parametrize("spec", ["2.3", "2.4"])
async def test_a_hold_whose_client_left_drops_its_session_whatever_spec_the_server_says(monkeypatch, spec):
    # uvicorn says 2.3 for HTTP today, and Starlette listens for the client's leaving only below 2.4: the hold watches
    # its connection itself, so a server that says 2.4 (and takes a send after the client left without a word, as
    # uvicorn does) drops the session as soon as the client leaves, not never.
    bridge, aws, scope = _hold(monkeypatch, spec)

    async def receive():  # the client is gone
        return {"type": "http.disconnect"}

    async def send(message):
        pass

    response = await bridge.hold_aws_session(Request(scope, receive))
    task = asyncio.create_task(response(scope, receive, send))
    try:
        for _ in range(100):  # never cancel it first: a cancellation releases the session anyway
            if aws.dropped or task.done():
                break
            await asyncio.sleep(0.01)
        assert aws.dropped == ["owned-session"]
        await asyncio.wait_for(task, 1)  # and its answer ended
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("where", ["computer", "server"])
async def test_a_hold_ends_its_answer_when_the_app_stops_and_only_a_computer_drops_its_session(monkeypatch, where):
    # Neither a daemon nor a server's instance that stops waits for its holds: the stop is told to the app
    # (``stopping``, set once its server has begun to stop and no longer listens), and the hold's answer ends at once.
    # A daemon's session lived in its memory and goes with it. A server's lives in Valkey, for every instance: the one
    # the agent's requests reach next signs with it, so an instance that stops (a rolling restart) keeps it, as a space
    # that ends does. Dropped, each of the agent's requests to Bedrock was refused until `latet claude` started again.
    app = Starlette()
    app.state.stopping = asyncio.Event()
    bridge, aws, scope = _hold(monkeypatch, app=app, server=where == "server")
    client_left, sent = asyncio.Event(), []

    async def receive():  # the client stays
        await client_left.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    response = await bridge.hold_aws_session(Request(scope, receive))
    task = asyncio.create_task(response(scope, receive, send))
    try:
        for _ in range(100):
            if len(sent) > 2:
                break
            await asyncio.sleep(0.01)
        assert sent[0]["type"] == "http.response.start" and sent[0]["status"] == 200
        assert {m.get("body") for m in sent[1:]} == {b"\n"} and aws.dropped == []  # held, beat after beat
        app.state.stopping.set()
        await asyncio.wait_for(task, 1)
        assert sent[-1] == {"type": "http.response.body", "body": b"", "more_body": False}
        assert aws.dropped == ([] if where == "server" else ["owned-session"])
        assert aws.has_session("owned-session") is (where == "server")
    finally:
        client_left.set()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("failing", ["head", "beat"])
async def test_a_hold_whose_send_fails_takes_it_for_its_client_leaving(monkeypatch, failing):
    # Under ASGI 2.4 a send to a client gone fails with an OSError: the client left, and that is no failure of the hold.
    bridge, aws, scope = _hold(monkeypatch, "2.4")
    client_left = asyncio.Event()

    async def receive():  # the client says nothing
        await client_left.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == ("http.response.start" if failing == "head" else "http.response.body"):
            raise OSError("the client is gone")

    response = await bridge.hold_aws_session(Request(scope, receive))
    try:
        await asyncio.wait_for(response(scope, receive, send), 1)  # ended quietly
        assert aws.dropped == ["owned-session"]
    finally:
        client_left.set()


async def test_a_hold_whose_store_fails_lets_the_failure_out_rather_than_take_it_for_its_client_leaving(monkeypatch):
    # On a server the hold asks a store whether its session lasts, and the store can fail with an OSError of Python's
    # own (a ConnectionError, a TimeoutError): that is no client leaving, and it reaches the server's log, as any other
    # failure of the hold. The session is dropped all the same.
    bridge, aws, scope = _hold(monkeypatch, "2.4")
    client_left = asyncio.Event()

    async def receive():  # the client stays
        await client_left.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        pass

    response = await bridge.hold_aws_session(Request(scope, receive))

    def unreachable(session):
        raise ConnectionError("the store did not answer")

    monkeypatch.setattr(aws, "has_session", unreachable)
    try:
        with pytest.raises(ConnectionError):
            await asyncio.wait_for(response(scope, receive, send), 1)
        assert aws.dropped == ["owned-session"]
    finally:
        client_left.set()
