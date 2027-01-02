"""Approved new parts in ``response.create`` frames (``notes/unknown-values-design.md`` §4 and §5, Task 10 of
``notes/unknown-values-plan.md``): a frame whose new parts wait opens or joins a card of the destination its connection
was opened to and sends nothing; once the card is approved the same frame passes, its evidence naming the approvals,
looked up by the connection's HTTP profile and origin, so that an approval made over HTTP admits the same place in a
frame. Each approval is judged again after every wait and right before the frame is sent; a connection keeps the
approvals its frames used, and one of them no longer in force closes it at its next frame (1008), that frame not sent,
while every other connection goes on. A frame still takes no request exception (F-2), and one with no destination never
uses approvals. Through the real relay (``ws.relay``) over a loopback provider, a computer's ``NewParts`` over the
vault's database."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Awaitable, Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from latet.config import ExceptionComponent, RequestException
from latet.gateway import forward, request_audit, request_policy, request_profiles, ws
from latet.gateway.app import GatewayConfig, create_app
from latet.gateway.approved_parts import Destination, approved_rule
from latet.gateway.coverage import envelope_of, inventory
from latet.gateway.mediate import Mediator
from latet.gateway.outcome import PARTS_WAITING, Block, Pass
from latet.gateway.parts_service import NewParts, detectors_recheck
from latet.gateway.profile_ids import YOUR_AGENT
from latet.gateway.routes import DEFAULT_UPSTREAMS, Upstream
from latet.state.local import LocalParts
from latet.storage.db import Store

from ..conftest import ROOT_KEY
from .test_mediate_new_parts import CODEX_PATH, _effort, _mediator
from .test_request_codex_body import CODEX_HEADERS
from .test_request_ws_coverage import socket_case

T0 = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
WORDS = forward.waiting_words(YOUR_AGENT, 1, security=False)
MODEL = "gpt-5.2-codex"
# The routes a socket is opened on, to the loopback provider: ChatGPT's Codex backend and OpenAI's API, two destinations
# (review, m-13), and the tests' own ``relay`` (OpenAI's profiles, as ``openai``'s).
ROUTES: dict[str, dict[str, Any]] = {
    "chatgpt": {"name": "chatgpt", "prefix": "/backend-api/codex", "keep_prefix": True, "path": CODEX_PATH},
    "openai": {"name": "openai", "prefix": "/openai", "path": "/openai/v1/responses"},
    "relay": {},
}


def _frame(effort: str | None = "ultra", *, nested: bool = False, **members: Any) -> str:
    body: dict[str, Any] = {"model": MODEL, "input": "hello", **members}
    if effort is not None:
        body["reasoning"] = {"effort": effort}
    return json.dumps({"type": "response.create", **({"response": body} if nested else body)})


@dataclasses.dataclass
class _Site:
    """A computer's mediator and approved new parts, their clock in the test's hands (``clock``); ``hooks``: what runs
    as the relay reads the time its approvals are judged by (``fresh``), each given whether the frame was decided."""

    mediator: Mediator
    parts: NewParts
    clock: dict[str, datetime]
    reads: int = 0
    decided: bool = False
    hooks: list[Callable[[bool], Awaitable[None]]] = dataclasses.field(default_factory=list)

    async def fresh(self) -> tuple[datetime, bool]:
        self.reads += 1
        for hook in list(self.hooks):
            await hook(self.decided)
        return self.clock["now"], False

    def relay(self, **more: Any) -> dict[str, Any]:
        return {"new_parts": self.parts, "parts_fresh": self.fresh, **more}

    async def cards(self) -> list[Any]:
        return await self.parts.cards.cards(viewer="", history_on=True)

    async def approve(self, index: int = 0) -> Any:
        card = (await self.cards())[index]
        return await self.parts.decide_card(card.id, approve=True, decider="", issuer="owner")

    async def elsewhere_revoked(self, approval: str) -> None:
        """What another instance's revoke looks like here (a server's, Task 13): the store's row revoked and the
        approvals read again, the content epoch not moved."""
        await self.parts._backend.set_state(approval, "revoked")
        await self.parts.refresh()


@pytest.fixture
def site_of(tmp_path) -> Iterator[Callable[..., _Site]]:
    opened: list[tuple[Store, Mediator]] = []

    def made(mode: str = "ask") -> _Site:
        mediator = _mediator(mode)
        store = Store(tmp_path / f"latet-{len(opened)}.db", ROOT_KEY)
        clock = {"now": T0}
        parts = NewParts(
            LocalParts(store, clock=lambda: clock["now"]),
            clock=lambda: clock["now"],
            changed=mediator.live_changed,
            recheck=detectors_recheck(mediator),
        )
        opened.append((store, mediator))
        return _Site(mediator, parts, clock)

    yield made
    for store, mediator in opened:
        mediator.close()
        store.close()


@pytest.fixture
def decisions(monkeypatch) -> list[Any]:
    """Each frame's decision as the relay settles it (its audit's), the card's refusal in place of the waiting one."""
    seen: list[Any] = []
    real = ws.emit_decision

    def kept(owner: Any, decision: Any, **kwargs: Any) -> None:
        if kwargs.get("source") == 3:
            seen.append(decision)
        real(owner, decision, **kwargs)

    monkeypatch.setattr(ws, "emit_decision", kept)
    return seen


def _decided_first(site: _Site, monkeypatch) -> None:
    """``site.decided`` set once a frame's decision is made: a read after it is the one made right before its send."""
    real = ws.decide

    def deciding(*args: Any, **kwargs: Any) -> Any:
        found = real(*args, **kwargs)
        site.decided = True
        return found

    monkeypatch.setattr(ws, "decide", deciding)


def _socket(site: _Site, route: str = "chatgpt", **options: Any) -> Any:
    relay = site.relay(**options.pop("relay", {}))
    return socket_case(mediator=site.mediator, **ROUTES[route], relay=relay, **options)


# --- a frame that waits opens a card ---------------------------------------------------------------------------------


async def test_a_frame_with_a_new_value_waits_and_sends_nothing(site_of, decisions):
    site = site_of("ask")
    async with _socket(site) as case:
        event = await case.frame(_frame())
        assert event == {"type": "error", "error": {"type": "latet_blocked", "message": WORDS}}
        assert case.sent == []
        assert type(decisions[-1]) is Block and decisions[-1].code == PARTS_WAITING
        [card] = await site.cards()
        assert (card.destination, card.scope_kind, card.waiting_for, card.label) == (
            "chatgpt",
            "identity",
            "you",
            YOUR_AGENT,
        )
        [part] = card.parts
        assert (part.kind, part.place, part.shown, part.people, part.requests) == (
            "value",
            "/reasoning/effort",
            "ultra",
            1,
            1,
        )
        # The same frame again joins its card, the socket open: one card, its counts rising.
        assert (await case.frame(_frame()))["error"]["message"] == WORDS
        [again] = await site.cards()
        assert again.id == card.id and again.parts[0].requests == 2 and case.sent == []
        assert (await case.frame(_frame(None)))["type"] == "response.created"  # a frame with nothing new is sent


async def test_an_approved_frame_part_is_sent(site_of, decisions):
    site = site_of("ask")
    async with _socket(site) as case:
        await case.frame(_frame())
        decided = await site.approve()
        assert decided.state == "approved"
        [approval] = decided.approvals
        [row] = site.parts.approved.rows
        # Looked up by the connection's HTTP profile and the origin of the URL it was opened to, never its wss form.
        assert row.profile == "chatgpt.codex.responses.1"
        assert row.destination == Destination("chatgpt", f"http://127.0.0.1:{case.port}")
        event = await case.frame(_frame())
        assert event["type"] == "response.created" and len(case.sent) == 1
        assert json.loads(case.sent[0])["reasoning"]["effort"] == "ultra"
        decision = decisions[-1]
        assert type(decision) is Pass and decision.evidence.approvals == (approval,)
        assert approved_rule(approval, company=False) in decision.evidence.rules
        assert "approved" in forward.decision_passes(decision) and decision.evidence.exceptions == ()
        assert decision.policy is request_policy.ASK_POLICY
        assert (await case.frame(_frame(nested=True)))["type"] == "response.created"  # /response folded: one place
        assert len(case.sent) == 2 and await site.cards() == []


async def test_frames_use_their_connection_s_destination(site_of):
    """A frame's approvals are looked up by the destination its connection was opened to (its name and its HTTP origin),
    never by a default: an approval on ``chatgpt`` admits nothing on ``openai``, which opens a card of its own."""
    site = site_of("ask")
    async with _socket(site, "chatgpt") as chatgpt:
        await chatgpt.frame(_frame())
        await site.approve()
        assert (await chatgpt.frame(_frame()))["type"] == "response.created"
    async with _socket(site, "openai") as openai:
        assert (await openai.frame(_frame()))["error"]["message"] == WORDS and openai.sent == []
        [card] = await site.cards()
        assert card.destination == "openai"
        await site.approve()
        assert (await openai.frame(_frame()))["type"] == "response.created"
    assert sorted(row.destination.name for row in site.parts.approved.rows) == ["chatgpt", "openai"]
    # Built in: the origin of the URL each route's frames go to, over HTTP, as an HTTP request's (never wss://).
    for name, origin in (("chatgpt", "https://chatgpt.com:443"), ("openai", "https://api.openai.com:443")):
        route = next(one for one in DEFAULT_UPSTREAMS if one.name == name)
        wire = CODEX_PATH if name == "chatgpt" else "/openai/v1/responses"
        assert ws.frame_destination(route, wire) == Destination(name, origin)
    # Two destinations at one address, read by the same profiles, are two destinations still.
    same = "http://127.0.0.1:1"
    one, other = Upstream("openai", "/openai", same), Upstream("relay", "/relay", same)
    assert ws.frame_destination(one, "/openai/v1/responses") != ws.frame_destination(other, "/relay/v1/responses")


async def test_a_revoke_ends_only_the_connections_that_used_it(site_of, decisions):
    """A connection keeps the approvals its frames used: one revoked closes it at its next frame (1008), that frame not
    sent, whatever it carries; a connection that never used it goes on. Approving and revoking never touch the rules
    version, the routes or a connection's authority (design §5)."""
    site = site_of("ask")
    engine = site.mediator.engine
    version = engine.rules_version
    async with _socket(site, "chatgpt") as used, _socket(site, "chatgpt") as other:
        await used.frame(_frame())
        [approval] = (await site.approve()).approvals
        assert (await used.frame(_frame()))["type"] == "response.created" and len(used.sent) == 1
        assert (await other.frame(_frame(None)))["type"] == "response.created" and len(other.sent) == 1
        assert await site.parts.revoke(approval, "")
        assert engine.rules_version == version and not engine.applying
        event = await other.frame(_frame(None))  # it never used it: sent
        assert event["type"] == "response.created" and len(other.sent) == 2
        # Its next frame, whatever it carries (a new value of its own here, which would wait), ends it: neither read nor
        # carded, nor sent.
        closed = await used.frame(_frame("mega"))
        assert closed["type"] == "websocket.close" and closed["code"] == 1008, closed
        assert "approval" in closed.get("reason", "") and "ultra" not in closed.get("reason", "")
        assert len(used.sent) == 1 and await site.cards() == []
        assert (await other.frame(_frame(None)))["type"] == "response.created" and len(other.sent) == 3


async def test_a_frame_still_takes_no_request_exception(site_of, decisions):
    """F-2 stands for request exceptions: a body exception that admits ``/x_flag`` over HTTP, for the very profile the
    frame's approvals are looked up by, admits nothing in a frame, which waits for a card; once approved, the frame
    passes under the approval alone, naming no exception."""
    from latet.gateway.body_selectors import exception_rule, revision
    from latet.gateway.request_profiles import REVISION

    site = site_of("ask")
    row = RequestException(
        id="x0123456789", destination="relay", profile="openai.responses.1",
        components=[ExceptionComponent(kind="body", name="/x_flag", type="boolean")], reason="other",
        granted=T0, revision=REVISION, body_revision=revision("responses"), issuer="owner",
    )  # fmt: skip
    async with _socket(site, "relay", exceptions=(row,)) as case:
        route = case.routes.match("/relay/v1/responses")
        assert route is not None and "openai.responses.1" in dict(route.envelope_body_grants)
        # Over HTTP the exception admits it: nothing of it waits there.
        body = json.dumps({"model": MODEL, "input": "hello", "x_flag": True}).encode()
        http = _prepared_http(site.mediator, route, "/relay/v1/responses", body)
        assert http.block_reason is None and not http.waiting(), http.block_reason
        assert exception_rule("x0123456789") in http.body_rules, http.body_rules
        event = await case.frame(_frame(None, x_flag=True))
        assert event == {"type": "error", "error": {"type": "latet_blocked", "message": WORDS}} and case.sent == []
        [card] = await site.cards()
        assert [(part.kind, part.place) for part in card.parts] == [("member", "/x_flag")]
        [approval] = (await site.approve()).approvals
        assert (await case.frame(_frame(None, x_flag=True)))["type"] == "response.created"
        decision = decisions[-1]
        assert type(decision) is Pass and decision.evidence.exceptions == ()
        assert decision.evidence.approvals == (approval,) and "exception" not in forward.decision_passes(decision)


def _prepared_http(mediator: Mediator, upstream: Upstream, path: str, body: bytes) -> Any:
    """``body`` prepared as the forwarder prepares a request over HTTP to ``upstream``, its profile's body exceptions
    given (``request_policy.body_grants``)."""
    headers = {"authorization": "Bearer sk-test", "content-type": "application/json"}
    scope = {
        "type": "http", "method": "POST", "path": path, "raw_path": path.encode(), "query_string": b"",
        "headers": [(k.encode(), v.encode()) for k, v in headers.items()],
    }  # fmt: skip
    admission = request_profiles.admit(inventory(envelope_of(scope, "http", upstream.name, body)), upstream)
    return mediator.prepare_http(
        upstream, "POST", path, headers, body, admission.checked, len(admission.inventory.entries),
        body_grants=dict(upstream.envelope_body_grants).get(admission.profile.id),
    )  # fmt: skip


async def test_an_http_approval_admits_the_same_place_in_a_frame(site_of):
    """Codex's request over HTTP to ChatGPT's backend waits on ``/reasoning/effort``; its card approved, a frame on a
    connection to the same destination carrying the same value at ``/response/reasoning/effort`` passes: one place,
    one destination (the origin of the HTTP URL), one profile."""
    site = site_of("ask")
    async with _socket(site, "chatgpt") as case:
        route = case.routes.match(CODEX_PATH)
        assert route is not None
        reached: list[httpx.Request] = []

        def provider(request: httpx.Request) -> httpx.Response:
            reached.append(request)
            return httpx.Response(200, headers={"content-type": "application/json"}, content=b"{}")

        app = create_app(
            GatewayConfig(
                mediator=site.mediator,
                fixed_routes=[route],
                client=lambda: httpx.AsyncClient(transport=httpx.MockTransport(provider), trust_env=False),
                new_parts=site.parts,
                exception_clock=lambda: site.clock["now"],
            )
        )
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:5283") as client,
        ):
            waited = await client.post(CODEX_PATH, headers=CODEX_HEADERS, content=_effort())
            assert waited.status_code == 400 and reached == [], waited.text
            [card] = await site.cards()
            assert [(part.place, part.shown) for part in card.parts] == [("/reasoning/effort", "ultra")]
            await site.approve()
        event = await case.frame(_frame(nested=True))
        assert event["type"] == "response.created" and len(case.sent) == 1, event
        assert json.loads(case.sent[0])["response"]["reasoning"]["effort"] == "ultra"


@pytest.mark.parametrize("reviewer", ["local", "live"])
@pytest.mark.parametrize("change", ["revoked", "ended"])
async def test_a_frame_judged_after_the_review_wait(site_of, decisions, monkeypatch, reviewer, change):
    """Review Focus 3: a frame its approvals let through is read by its reviewers as any other; an approval revoked or
    ended while it waits for them (the local reviewer, the Live Reviewer) sends nothing of it. A revoke moves the content
    epoch, so the body verified before it is never sent; an end is judged by the time read after the wait, and what it
    admitted waits again on a card."""
    site = site_of("ask")
    mediator = site.mediator
    asked: list[str] = []
    async with _socket(site) as case:
        await case.frame(_frame())
        [approval] = (await site.approve()).approvals

        async def meanwhile() -> None:
            asked.append(reviewer)
            if change == "revoked":
                await site.parts.revoke(approval, "")
            else:
                site.clock["now"] = T0 + timedelta(days=91)

        if reviewer == "local":
            monkeypatch.setattr(mediator, "_review_items", lambda *args: [object()])

            async def reviewed(prepared: Any) -> Any:
                await meanwhile()
                return prepared

            monkeypatch.setattr(mediator, "review_prepared", reviewed)
        else:
            real = mediator.live_prepared

            async def answered(prepared: Any, *args: Any, **kwargs: Any) -> Any:
                await meanwhile()
                return await real(prepared, *args, **kwargs)

            monkeypatch.setattr(mediator, "live_prepared", answered)
        event = await case.frame(_frame())
        assert asked == [reviewer]  # approved, it was shown to its reviewer
        assert event["type"] == "error" and case.sent == [], event
        decision = decisions[-1]
        assert type(decision) is Block
        if change == "ended":
            assert decision.code == PARTS_WAITING and event["error"]["message"] == WORDS
            assert len(await site.cards()) == 1  # it waits again, on a card of its own
        else:
            assert decision.code == "proof-incomplete"


@pytest.mark.parametrize("used", [False, True], ids=["first use", "used before"])
async def test_a_revoke_seen_just_before_the_send_sends_nothing(site_of, decisions, monkeypatch, used):
    """A frame is vetted right before it is sent, by the time read then: an approval revoked on another instance after
    its decision (the content epoch not moved here) sends nothing. A frame that uses it first waits again on a card,
    the connection open; on a connection whose frames used it before, it closes (1008)."""
    site = site_of("ask")
    async with _socket(site) as case:
        await case.frame(_frame())
        [approval] = (await site.approve()).approvals
        if used:
            assert (await case.frame(_frame()))["type"] == "response.created"
        _decided_first(site, monkeypatch)
        revoked: list[bool] = []

        async def revoked_then(decided: bool) -> None:
            if decided and not revoked:  # the read right before its send: its decision made, before the vet
                revoked.append(True)
                await site.elsewhere_revoked(approval)

        site.hooks.append(revoked_then)
        event = await case.frame(_frame())
        assert len(case.sent) == (1 if used else 0), case.sent
        if used:
            assert event["type"] == "websocket.close" and event["code"] == 1008, event
        else:
            assert event == {"type": "error", "error": {"type": "latet_blocked", "message": WORDS}}
            assert decisions[-1].code == PARTS_WAITING and len(await site.cards()) == 1
            site.hooks.clear()
            assert (await case.frame(_frame()))["error"]["message"] == WORDS  # it waits, the connection open


async def test_an_approval_s_use_in_a_frame_is_kept_visible_or_the_frame_is_not_sent(site_of, decisions, monkeypatch):
    """M1: an approval's use in a frame is kept visible as an exception's is, under the scope ``new-part``; where its
    status cannot be reserved, the frame is not sent (503, ``envelope-state-unavailable``)."""
    audit = request_audit.RequestAudit()
    site = site_of("ask")
    scopes: list[tuple[str, int]] = []
    real = request_audit.RequestAudit.reference_for

    def referenced(self: Any, row_id: str, scope: int) -> Any:
        scopes.append((row_id, scope))
        return real(self, row_id, scope)

    monkeypatch.setattr(request_audit.RequestAudit, "reference_for", referenced)
    try:
        async with _socket(site, relay={"request_audit": audit}) as case:
            await case.frame(_frame())
            [approval] = (await site.approve()).approvals
            assert (await case.frame(_frame()))["type"] == "response.created"
            assert scopes == [(approval, request_policy.EXCEPTION_SCOPES["new-part"])]
            monkeypatch.setattr(request_audit.RequestAudit, "reserve_exception", lambda self, reference: None)
            event = await case.frame(_frame())
            assert event["type"] == "error" and event["error"]["type"] == "latet_error" and len(case.sent) == 1
            assert decisions[-1].code == "envelope-state-unavailable" and decisions[-1].status == 503
    finally:
        audit.close()


async def test_a_frame_without_a_destination_never_uses_approvals(site_of, decisions, monkeypatch):
    """A frame read with no destination (``mask_ws_frame`` given no upstream) is refused where its new parts would wait,
    and nothing of it is looked up: no approval, no card, whatever an approval of its destination says. Under ``check``
    a new value passes by the new rule there as before."""
    site = site_of("ask")
    mediator = site.mediator
    session = mediator.engine.session("ws:no-destination")
    _, refused = mediator.mask_ws_frame(_frame(), session)
    assert refused is not None and refused.block_reason and "destination" in refused.block_reason
    assert "ultra" not in refused.block_reason and refused.new_parts
    route = Upstream("openai", "/openai", "http://127.0.0.1:1", envelope_expected=frozenset({("model", "m")}))
    _, waits = mediator.mask_ws_frame(_frame(), mediator.engine.session("ws:openai"), route, "/openai/v1/responses")
    assert waits is not None and waits.block_reason is None and waits.waiting()
    mediator.unknown_members = "check"
    _, checked = mediator.mask_ws_frame(_frame(), mediator.engine.session("ws:checked"))
    assert checked is not None and checked.block_reason is None and not checked.waiting()
    mediator.unknown_members = "ask"
    async with _socket(site) as case:
        await case.frame(_frame())
        await site.approve()  # an approval of the connection's own destination
        looked: list[str] = []
        for name in ("admission", "blocked"):
            real_call = getattr(site.parts, name)

            def spied(*args: Any, _real: Any = real_call, _name: str = name, **kwargs: Any) -> Any:
                looked.append(_name)
                return _real(*args, **kwargs)

            monkeypatch.setattr(site.parts, name, spied)
        reading = mediator.mask_ws_frame
        monkeypatch.setattr(mediator, "mask_ws_frame", lambda text, session, *args: reading(text, session))
        event = await case.frame(_frame())
        assert event["type"] == "error" and "destination" in event["error"]["message"] and case.sent == []
        assert looked == [] and type(decisions[-1]) is Block and decisions[-1].code == "refused"


async def test_the_history_and_the_log_keep_codes_never_the_value(site_of, tmp_path, caplog):
    """R-79: a frame that waits, the same frame once approved and the one a revoke ended its connection at are recorded
    by their codes and their pass's category (``approved``), the log by Latet's words; the new value is in neither, nor
    in the close of that connection."""
    import logging

    from latet.gateway.recorder import Recorder
    from latet.storage.exchanges import ExchangeStore

    caplog.set_level(logging.DEBUG)
    site = site_of("ask")
    store = ExchangeStore(tmp_path / "exchanges.db", ROOT_KEY)
    recorder = Recorder(store, engine=site.mediator.engine, history="full")
    try:
        async with _socket(site, relay={"recorder": recorder}) as case:
            assert (await case.frame(_frame()))["error"]["message"] == WORDS
            [approval] = (await site.approve()).approvals
            assert (await case.frame(_frame()))["type"] == "response.created"
            await site.parts.revoke(approval, "")
            closed = await case.frame(_frame())
            assert closed["type"] == "websocket.close" and closed["code"] == 1008
        assert recorder.drain(5)
        rows = store.list()[0]
        assert sorted(row["block_reason"] or "" for row in rows) == ["", PARTS_WAITING, "settings-changed"]
        passed = next(row for row in rows if not row["block_reason"])
        assert "approved" in passed["passes"]
        kept = json.dumps([*rows, *(store.detail(row["id"]) for row in rows)], default=str)
        # Latet's own log (the websockets library's debug lines are the loopback provider's and the transport's, which
        # a computer's and a server's logs keep at warnings: ``server.logs.LIBRARIES``).
        logged = "\n".join(record.getMessage() for record in caplog.records if record.name.startswith("latet"))
        assert "blocked a WebSocket turn" in logged and "ended a WebSocket" in logged
        assert "ultra" not in kept + logged + json.dumps(closed)
    finally:
        recorder.close()
        store.close()
