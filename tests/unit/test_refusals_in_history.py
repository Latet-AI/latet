"""Every request Latet refuses after reading it is in the history, over HTTP and on a WebSocket, whichever step refuses
it: why, by its refusal's code and Latet's words, its route's template and its size. Never a header of it, nor any of
its texts, masked or not."""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest

from latet.config import RequestException
from latet.engine.stored import VaultUnread
from latet.gateway import forward, request_audit, request_profiles, request_transport, ws
from latet.gateway.capture import Capture
from latet.gateway.mediate import Mediator
from latet.gateway.recorder import Recorder
from latet.gateway.request_transport import SendRefusal
from latet.gateway.routes import RouteTable, Upstream
from latet.server.egress import EgressRefused
from latet.server.logs import TextFormatter
from latet.storage.exchanges import ExchangeStore

from ..conftest import ROOT_KEY
from ..waiting import until_async
from .test_request_outcomes import CHAT, EMAIL, HEADERS, _chat, _Client, _mediator
from .test_request_transport import _BEDROCK_TEAM, _Aws, _bedrock, _gateway, _invoke, _Recorder, _route
from .test_request_ws_coverage import create, socket_case
from .test_request_ws_guard import _Busy, _Quick
from .test_request_ws_new_parts import _frame, _Site, _socket, site_of  # noqa: F401 (a fixture)

TEXT = f"write to {EMAIL}"
NOW = datetime(2026, 11, 4, 12, 0, tzinfo=UTC)
TEAM = {"content-type": "application/json", "x-team": "data-science"}


def _only(recorder: _Recorder, code: str, status: int, size: int) -> Any:
    """The one row of a refusal: its code, its status and its size, and nothing the request carried."""
    [row] = recorder.finished
    assert (row.block_code, row.status, row.history_code, row.body_bytes) == (code, status, 28, size)
    assert row.headers == {} and row.request_headers == [] and row.payload is None and row.error is None
    assert row.prepared.body == b"" and row.prepared.masked == [] and row.prepared.session is None
    assert row.prepared.block_reason and EMAIL not in row.prepared.block_reason
    return row


class _Unread(RuntimeError):
    """An error of Latet's own over a store's."""


class _Mistaken(RuntimeError):
    """An error of Latet's own over another."""


# What keeps a conversation from being read, and whether the log says where: a store that does not answer is its type
# alone, at each request while it is down, also where an error of Latet's own says so; anything else is a fault of
# Latet's own, found by its frames.
FAULTS = [
    (KeyError, True),
    (RuntimeError, True),
    (_Mistaken, True),
    (ConnectionError, False),
    (sqlite3.OperationalError, False),
    (_Unread, False),
]
CAUSES: dict[type[Exception], type[Exception]] = {
    _Unread: sqlite3.OperationalError,
    VaultUnread: sqlite3.OperationalError,
    _Mistaken: KeyError,
}


def _fault(kind: type[Exception]) -> Any:
    def where_it_failed(*args: Any, **kwargs: Any) -> Any:
        cause = CAUSES.get(kind)
        raise kind(f"could not read {TEXT}") from (cause(TEXT) if cause is not None else None)

    return where_it_failed


def _logged(caplog: pytest.LogCaptureFixture, kind: type[Exception], where: bool) -> None:
    """The one line of a fault, as the log writes it: its type, its frames when ``where``, never its words."""
    [line] = [TextFormatter().format(r) for r in caplog.records if r.levelno >= logging.WARNING]
    assert kind.__name__ in line and ("in where_it_failed" in line) == where
    assert EMAIL not in line  # a frame shows its code, never what it held


def _team() -> RequestException:
    granted = {"id": "x0123456789", "granted": NOW - timedelta(days=1), "revision": request_profiles.REVISION}
    return RequestException.model_validate({**_BEDROCK_TEAM, **granted})


# --- over HTTP --------------------------------------------------------------------------------------------------------


def test_a_destination_the_server_may_not_reach():
    async def refused(url: str) -> Any:
        raise AssertionError("an address in clear is refused before it is looked up")

    recorder = _Recorder()
    gateway = _gateway(_mediator(), pin=refused, personal_names={"openai"}, recorder=cast(Any, recorder))
    body = _chat(TEXT)
    with gateway.client as client:
        assert client.post(CHAT, content=body, headers=HEADERS).status_code == 400
    row = _only(recorder, "egress-refused", 400, len(body))
    assert (row.upstream, row.transport) == ("openai", "http") and "127.0.0.1" not in row.prepared.block_reason
    assert gateway.transport.sent == []


@pytest.mark.parametrize("gone", ["unread", "route"])
@pytest.mark.parametrize("read", [1, 2], ids=["at its envelope", "at its decision"])
def test_settings_read_again_that_cannot_be_read_or_removed_its_route(read, gone):
    reads: list[int] = []
    recorder, held = _Recorder(), {}

    async def fresh() -> tuple[datetime, bool]:
        reads.append(1)
        if len(reads) != read:
            return NOW, False
        if gone == "unread":
            raise OSError("the settings could not be read")
        held["gateway"].config.routes.use([])
        return NOW, True

    gateway = held["gateway"] = _bedrock(
        _mediator(), _Aws(), request_exceptions=(_team(),), exception_fresh=fresh, recorder=cast(Any, recorder)
    )
    body = _invoke("hello")
    with gateway.client as client:
        answered = client.post(_route(), content=body, headers=TEAM)
    code, status = ("envelope-state-unavailable", 503) if gone == "unread" else ("no-route", 404)
    assert answered.status_code == status and len(reads) == read
    row = _only(recorder, code, status, len(body))
    assert "profile/work" not in row.path and "data-science" not in repr(row)


@pytest.mark.parametrize("read", ["its record", "its project", "the engine's thread gone"])
def test_a_conversation_that_could_not_be_read(monkeypatch, read):
    mediator, recorder = _mediator(), _Recorder()

    def unreadable(*args: Any, **kwargs: Any) -> Any:
        raise OSError(f"the store did not answer for {TEXT}")

    if read == "its record":
        monkeypatch.setattr(mediator.engine, "session", unreadable)
    elif read == "its project":
        monkeypatch.setattr(mediator.engine, "scope", unreadable)
    else:
        mediator.executor.shutdown()
    gateway = _gateway(mediator, recorder=cast(Any, recorder))
    with gateway.client as client:
        answer = client.post(CHAT, content=_chat(TEXT), headers=HEADERS)
    assert answer.status_code == 503 and EMAIL not in answer.text and gateway.transport.sent == []
    _only(recorder, "conversation-unread", 503, len(_chat(TEXT)))


@pytest.mark.parametrize(("kind", "where"), FAULTS)
def test_the_log_says_where_a_request_failed_to_be_read(monkeypatch, caplog, kind, where):
    mediator = _mediator()
    monkeypatch.setattr(mediator.engine, "scope", _fault(kind))
    gateway = _gateway(mediator)
    with gateway.client as client:
        assert client.post(CHAT, content=_chat(TEXT), headers=HEADERS).status_code == 503
    assert gateway.transport.sent == []
    _logged(caplog, kind, where)


def test_a_call_latet_does_not_read(monkeypatch):
    monkeypatch.setattr(Upstream, "resolve", lambda *args: None)  # as a cloud's answers for a call it does not know
    recorder = _Recorder()
    gateway = _gateway(_mediator(), recorder=cast(Any, recorder))
    body = _chat(TEXT)
    with gateway.client as client:
        assert client.post(CHAT, content=body, headers=HEADERS).status_code == 404
    _only(recorder, "unread", 404, len(body))


def test_a_signing_route_this_latet_did_not_make():
    recorder = _Recorder()
    gateway = _bedrock(_mediator(), _Aws(), recorder=cast(Any, recorder))
    body = _invoke("hello")
    with gateway.client as client:
        refused = client.post(_route("0" * 32), content=body, headers={"content-type": "application/json"})
    assert refused.status_code == 404
    assert "0" * 32 not in _only(recorder, "no-signing-route", 404, len(body)).path


def test_a_launch_that_could_not_be_checked(monkeypatch):
    real = Mediator.prepare_http

    def unavailable(self: Mediator, *args: Any, **kwargs: Any) -> Any:
        found = real(self, *args, **kwargs)
        found.protected_unavailable = True
        return found

    monkeypatch.setattr(Mediator, "prepare_http", unavailable)
    recorder = _Recorder()
    gateway = _gateway(_mediator(), recorder=cast(Any, recorder))
    body = _chat(TEXT)
    with gateway.client as client:
        assert client.post(CHAT, content=body, headers=HEADERS).status_code == 503
    _only(recorder, "proof-incomplete", 503, len(body))


def test_an_exception_whose_use_could_not_be_kept_visible(monkeypatch):
    monkeypatch.setattr(forward, "_visible", lambda *args: False)
    recorder = _Recorder()
    gateway = _gateway(_mediator(), recorder=cast(Any, recorder))
    body = _chat(TEXT)
    with gateway.client as client:
        assert client.post(CHAT, content=body, headers=HEADERS).status_code == 503
    _only(recorder, "envelope-state-unavailable", 503, len(body))


def test_a_second_attempt_refused_adds_no_row_to_its_first_ones():
    """Its first attempt reached the provider: the row of that attempt is the request's."""
    aws, recorder = _Aws(), _Recorder()

    async def fresh() -> tuple[datetime, bool]:
        if aws.reads == 2:
            raise OSError("the settings could not be read")
        return NOW, False

    gateway = _bedrock(
        _mediator(), aws, request_exceptions=(_team(),), exception_fresh=fresh, recorder=cast(Any, recorder)
    )
    with gateway.client as client:
        assert client.post(_route(), content=_invoke("hello"), headers=TEAM).status_code == 503
    [row] = recorder.finished
    assert row.block_code is None and row.forwarded is not None and len(gateway.transport.sent) == 1


def test_the_history_shows_a_request_its_destination_s_address_stopped(tmp_path):
    """Through the real recorder: the row the dashboard lists, and all that is kept of it."""
    store = ExchangeStore(tmp_path / "exchanges.db", ROOT_KEY)
    mediator = _mediator()
    recorder = Recorder(store, engine=mediator.engine, history="full")

    async def refused(url: str) -> Any:
        raise AssertionError("an address in clear is refused before it is looked up")

    try:
        gateway = _gateway(mediator, pin=refused, personal_names={"openai"}, recorder=recorder)
        with gateway.client as client:
            client.post(CHAT, content=_chat(TEXT), headers=HEADERS)
            assert recorder.drain(5)
        [row] = store.list()[0]
        assert row["block_reason"] == "egress-refused" and row["status"] == 400 and "blocked" in row["flags"]
        kept = json.dumps([row, store.detail(row["id"])], default=str)
        assert EMAIL not in kept and "write to" not in kept and "127.0.0.1" not in kept
    finally:
        recorder.close()
        store.close()


# --- on a WebSocket ---------------------------------------------------------------------------------------------------


async def _opening(recorder: _Recorder, mediator: Mediator, **options: Any) -> None:
    client = _Client()
    client.socket.scope["path"], client.socket.scope["raw_path"] = "/relay/v1/responses", b"/relay/v1/responses"
    route = Upstream("relay", "/relay", "http://127.0.0.1:1", own=True, envelope_expected=frozenset())
    relaying = ws.relay(client.socket, RouteTable([route]), Capture(None), mediator, cast(Any, recorder), **options)
    await asyncio.wait_for(relaying, 10)
    assert any(message["type"] == "websocket.close" for message in client.sent)


async def test_a_socket_to_a_destination_the_server_may_not_reach():
    async def refused(url: str) -> Any:
        raise EgressRefused("gw.acme.lan is inside")

    recorder = _Recorder()
    await _opening(recorder, _mediator(), pin=refused)
    row = _only(recorder, "egress-refused", 400, 0)
    assert row.transport == "ws" and "gw.acme.lan" not in row.prepared.block_reason


@pytest.mark.parametrize("read", ["its record", "its project"])
async def test_a_socket_whose_conversation_could_not_be_read(monkeypatch, read):
    mediator, recorder = _mediator(), _Recorder()

    def unreadable(*args: Any) -> Any:
        raise OSError("the store did not answer")

    if read == "its record":
        monkeypatch.setattr(mediator.engine, "session", unreadable)
    else:
        monkeypatch.setattr(mediator, "prepare_handshake", unreadable)
    await _opening(recorder, mediator)
    _only(recorder, "conversation-unread", 503, 0)


# A person's vault on its store, unread while the store is down, is met here alone: over HTTP it is a masking that failed.
@pytest.mark.parametrize(("kind", "where"), [*FAULTS, (VaultUnread, False)])
async def test_the_log_says_where_a_socket_failed_to_be_read(monkeypatch, caplog, kind, where):
    mediator = _mediator()
    monkeypatch.setattr(mediator, "prepare_handshake", _fault(kind))
    await _opening(_Recorder(), mediator)
    _logged(caplog, kind, where)


async def test_a_socket_the_transport_would_not_open(monkeypatch):
    recorder = _Recorder()
    monkeypatch.setattr(request_transport, "validate_connect", lambda *args: SendRefusal("evidence"))
    await _opening(recorder, _mediator())
    _only(recorder, "evidence", 500, 0)


@pytest.mark.parametrize("read", [1, 2, 3], ids=["before its reviews", "at its decision", "right before its send"])
async def test_a_frame_whose_approvals_could_not_be_read(site_of, read):  # noqa: F811
    site, recorder, reads = site_of("ask"), _Recorder(), []
    async with _socket(site, relay={"recorder": recorder}) as case:
        await case.frame(_frame())
        await site.approve()
        recorder.finished.clear()

        async def unread(decided: bool) -> None:
            reads.append(1)
            if len(reads) == read:
                raise OSError("the store did not answer")

        site.hooks.append(unread)
        assert (await case.frame(_frame()))["error"]["type"] == "latet_error"
        _only(recorder, "envelope-state-unavailable", 503, len(_frame()))
        assert case.sent == []


async def test_a_frame_after_one_that_used_an_approval(site_of):  # noqa: F811
    """The approvals its connection's frames used, judged as it comes: unread, and then ended."""
    site, recorder = site_of("ask"), _Recorder()
    plain = _frame(None)
    async with _socket(site, relay={"recorder": recorder}) as case:
        await case.frame(_frame())
        [approval] = (await site.approve()).approvals
        assert (await case.frame(_frame()))["type"] == "response.created"
        recorder.finished.clear()

        async def unread(decided: bool) -> None:
            raise OSError("the store did not answer")

        site.hooks.append(unread)
        assert (await case.frame(plain))["error"]["type"] == "latet_error"
        _only(recorder, "envelope-state-unavailable", 503, len(plain))
        site.hooks.clear()
        recorder.finished.clear()
        await site.parts.revoke(approval, "")
        assert (await case.frame(plain))["code"] == 1008
    ended = [row for row in recorder.finished if row.block_code]
    recorder.finished = ended
    _only(recorder, "settings-changed", 400, len(plain))


async def test_a_frame_whose_approval_could_not_be_kept_visible(site_of, monkeypatch):  # noqa: F811
    site, recorder, audit = site_of("ask"), _Recorder(), request_audit.RequestAudit()
    try:
        async with _socket(site, relay={"recorder": recorder, "request_audit": audit}) as case:
            await case.frame(_frame())
            await site.approve()
            recorder.finished.clear()
            monkeypatch.setattr(request_audit.RequestAudit, "reserve_exception", lambda self, reference: None)
            assert (await case.frame(_frame()))["error"]["type"] == "latet_error"
            _only(recorder, "envelope-state-unavailable", 503, len(_frame()))
    finally:
        audit.close()


async def test_a_frame_whose_connection_s_approval_ends_right_before_its_send(site_of):  # noqa: F811
    site, recorder, reads = site_of("ask"), _Recorder(), []
    plain = _frame(None)
    async with _socket(site, relay={"recorder": recorder}) as case:
        await case.frame(_frame())
        [approval] = (await site.approve()).approvals
        assert (await case.frame(_frame()))["type"] == "response.created"
        recorder.finished.clear()
        sent = len(case.sent)

        async def revoked(decided: bool) -> None:
            reads.append(1)
            if len(reads) == 2:  # the first as the frame comes
                await site.parts.revoke(approval, "")

        site.hooks.append(revoked)
        assert (await case.frame(plain))["code"] == 1008
        assert len(case.sent) == sent and len(reads) == 2
    recorder.finished = [row for row in recorder.finished if row.block_code]  # the turn before it ended with its own
    _only(recorder, "settings-changed", 400, len(plain))


@pytest.mark.parametrize("moved", ["before it came", "once it was decided"])
async def test_a_frame_whose_rules_moved(monkeypatch, moved):
    mediator, recorder = _mediator(), _Recorder()
    real = ws.settle_parts

    async def settled(*args: Any, **kwargs: Any) -> Any:
        found = await real(*args, **kwargs)
        mediator.engine.rules_changed()
        return found

    async with socket_case(mediator=mediator, relay={"recorder": recorder}) as case:
        if moved == "before it came":
            mediator.engine.rules_changed()
        else:
            monkeypatch.setattr(ws, "settle_parts", settled)
        assert (await case.frame(create(TEXT)))["type"] == "websocket.close"
        assert case.sent == []
    _only(recorder, "settings-changed", 400, len(create(TEXT)))


async def test_a_frame_whose_rules_moved_while_it_was_masked(monkeypatch):
    """Its connection ends there, and its client sends it again on a new one."""
    mediator, recorder = _mediator(), _Recorder()
    real = Mediator.mask_ws_frame

    def moved(self: Mediator, *args: Any, **kwargs: Any) -> Any:
        found = real(self, *args, **kwargs)
        self.engine.rules_changed()
        return found

    monkeypatch.setattr(Mediator, "mask_ws_frame", moved)
    async with socket_case(mediator=mediator, relay={"recorder": recorder}) as case:
        assert (await case.frame(create(TEXT)))["type"] == "websocket.close"
        assert case.sent == []
    _only(recorder, "settings-changed", 400, len(create(TEXT)))


@pytest.mark.parametrize(("kind", "where"), FAULTS)
async def test_a_frame_that_could_not_be_read(monkeypatch, caplog, kind, where):
    """Its connection ends there, nothing of it sent, as a request over HTTP is refused."""
    mediator, recorder = _mediator(), _Recorder()
    monkeypatch.setattr(mediator, "mask_ws_frame", _fault(kind))
    async with socket_case(mediator=mediator, relay={"recorder": recorder}) as case:
        said = await case.frame(create(TEXT))
        assert (said["type"], said["code"]) == ("websocket.close", 1011) and case.sent == []
    _only(recorder, "conversation-unread", 503, len(create(TEXT)))
    _logged(caplog, kind, where)


async def test_a_frame_the_transport_would_not_send(monkeypatch):
    recorder = _Recorder()
    monkeypatch.setattr(request_transport, "validate_frame", lambda *args, **kwargs: SendRefusal("spent"))
    async with socket_case(relay={"recorder": recorder}) as case:
        assert "as it was decided" in (await case.frame(create(TEXT)))["error"]["message"]
        assert case.sent == []
    _only(recorder, "refused", 500, len(create(TEXT)))


@pytest.mark.parametrize("moved", [False, True], ids=["as it is", "its rules moved meanwhile"])
async def test_a_frame_the_transport_refused_as_it_was_sent(monkeypatch, moved):
    """One row, its refusal's, and none of the turn it would have opened."""
    mediator, recorder = _mediator(), _Recorder()

    async def refused(up: Any, frame: Any) -> SendRefusal:
        if moved:
            mediator.engine.rules_changed()
        return SendRefusal("stale")

    monkeypatch.setattr(request_transport, "send_frame", refused)
    async with socket_case(mediator=mediator, relay={"recorder": recorder}) as case:
        said = await case.frame(create(TEXT))
        assert said["type"] == ("websocket.close" if moved else "error") and case.sent == []
    _only(recorder, *(("settings-changed", 400) if moved else ("refused", 500)), len(create(TEXT)))


async def test_a_turn_past_what_an_identity_may_have_in_flight_adds_none():
    """Refused before it is read, as a request over HTTP is by the server's gate."""

    recorder, upstream, client = _Recorder(), _Quick(), _Client()
    client.socket.scope["latet.turns"] = _Busy()
    routes = RouteTable(
        [Upstream("relay", "/relay", f"http://127.0.0.1:{upstream.port}", envelope_expected=frozenset())]
    )
    try:
        relaying = asyncio.create_task(ws.relay(client.socket, routes, Capture(None), _mediator(), cast(Any, recorder)))
        client.incoming.put_nowait({"type": "websocket.receive", "text": create()})
        await until_async(lambda: len(client.texts()) == 1)
        client.incoming.put_nowait({"type": "websocket.disconnect", "code": 1000})
        await asyncio.wait_for(relaying, 10)
    finally:
        upstream.close()
    assert "latet_busy" in client.texts()[0] and recorder.finished == []
