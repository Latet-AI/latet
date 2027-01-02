"""Approved new parts judged at the send, over HTTP (``notes/unknown-values-design.md`` §3 to §5, Task 9 of
``notes/unknown-values-plan.md``): a request whose new parts wait opens or joins a card and sends nothing; once the
card is approved the same request passes, its evidence naming the approvals; every approval is vetted again after
each wait and at the send, so that a revoke or an end stops what it admitted; its use is kept visible as an
exception's is, or the request is not sent; and approving never touches the settings, the routes or a WebSocket.
Through the real gateway (``create_app``), a computer's ``NewParts`` over the vault's database."""

from __future__ import annotations

import asyncio
import copy
import dataclasses
import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any, cast

import httpx
import pytest
from starlette.testclient import TestClient

from latet.engine.types import EntityClass
from latet.gateway import body_coverage, coverage, forward, outcome, request_audit, request_policy
from latet.gateway.app import GatewayConfig, create_app
from latet.gateway.approved_parts import Destination, PartsScope, approve_parts, approved_rule
from latet.gateway.cards import CardLimits, CardNotYours
from latet.gateway.cloud import BedrockUpstream
from latet.gateway.forward import PART_REFUSED, PARTS_LIMIT
from latet.gateway.mediate import Mediator
from latet.gateway.new_parts import NewPart
from latet.gateway.outcome import PARTS_WAITING, Block, Pass
from latet.gateway.parts_service import NewParts, detectors_recheck
from latet.gateway.profile_ids import YOUR_AGENT
from latet.gateway.request_policy import LocalAuthority
from latet.gateway.routes import Upstream
from latet.state.local import LocalParts
from latet.storage.db import Store

from ..conftest import ROOT_KEY
from ..request_recorder import RecordingClient, RecordingTransport
from .test_mediate_new_parts import CHATGPT, CLAUDE_CODE, CODEX_PATH, NEW_MODEL, _effort, _mediator
from .test_request_claude_code_body import claude_code_body
from .test_request_codex_body import CODEX_HEADERS, codex_body
from .test_request_transport import MODEL, TOKEN, _Answer, _Aws, _Provider, _Recorder, _route

ANTHROPIC = Upstream("anthropic", "/anthropic", "http://127.0.0.1:1")
MESSAGES = "/anthropic/v1/messages"
CHATGPT_AT = Destination("chatgpt", "https://chatgpt.com:443")
T0 = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)


class _Answers:
    """The provider: a Messages API answer to Anthropic's calls, a Responses one to the others."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/v1/messages"):
            body: dict[str, Any] = {
                "id": "msg_rc", "type": "message", "role": "assistant", "model": "m", "stop_reason": "end_turn",
                "content": [{"type": "text", "text": "done"}], "usage": {"input_tokens": 1, "output_tokens": 1},
            }  # fmt: skip
        else:
            body = {"id": "resp_rc", "object": "response", "output": []}
        return httpx.Response(
            200, headers={"content-type": "application/json"}, stream=_Answer(json.dumps(body).encode())
        )


@dataclasses.dataclass
class _Site:
    """A computer's gateway with its approved new parts, its clock in the test's hands (``clock``)."""

    client: TestClient
    transport: RecordingTransport
    made: list[RecordingClient]
    config: GatewayConfig
    parts: NewParts
    mediator: Mediator
    clock: dict[str, datetime]

    def run(self, call: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """``call`` on the gateway's event loop (what the dashboard's API would do), its answer returned."""
        return self.client.portal.call(partial(call, *args, **kwargs))  # type: ignore[union-attr]

    def codex(self, body: bytes | None = None) -> httpx.Response:
        return self.client.post(CODEX_PATH, content=body if body is not None else _effort(), headers=CODEX_HEADERS)

    def claude(self, body: dict[str, Any]) -> httpx.Response:
        return self.client.post(MESSAGES, content=json.dumps(body).encode(), headers=CLAUDE_CODE)

    def cards(self) -> list[Any]:
        return self.run(self.parts.cards.cards, viewer="", history_on=True)

    def approve(self, index: int = 0, parts: list[int] | None = None) -> Any:
        card = self.cards()[index]
        return self.run(self.parts.decide_card, card.id, approve=True, parts=parts, decider="", issuer="owner")

    def refuse(self, index: int = 0) -> Any:
        card = self.cards()[index]
        return self.run(self.parts.decide_card, card.id, approve=False, decider="", issuer="owner")

    def sent(self) -> int:
        return sum(client.sends for client in self.made)


@pytest.fixture
def turns(monkeypatch) -> list[Any]:
    made: list[Any] = []
    real = forward._Turn

    def kept() -> Any:
        made.append(real())
        return made[-1]

    monkeypatch.setattr(forward, "_Turn", kept)
    return made


@pytest.fixture
def site_of(tmp_path) -> Iterator[Callable[..., _Site]]:
    """``site_of(mode, **options)``: the gateway, its mediator reading what Latet does not know yet as ``mode`` says,
    its ``NewParts`` over a vault database in ``tmp_path``; ``limits``, ``routing`` as ``NewParts`` takes them."""
    opened: list[tuple[Store, Mediator, TestClient]] = []

    def made(mode: str = "ask", *, limits: CardLimits | None = None, provider: Any = None, **config: Any) -> _Site:
        mediator = _mediator(mode)
        store = Store(tmp_path / f"latet-{len(opened)}.db", ROOT_KEY)
        clock = {"now": T0}
        parts = NewParts(
            LocalParts(store, clock=lambda: clock["now"]),
            clock=lambda: clock["now"],
            changed=mediator.live_changed,
            recheck=detectors_recheck(mediator),
            **({"limits": limits} if limits is not None else {}),
            **({"routing": config.pop("routing")} if "routing" in config else {}),
        )
        transport = RecordingTransport(provider if provider is not None else _Answers())
        clients: list[RecordingClient] = []

        def client() -> RecordingClient:
            clients.append(RecordingClient(transport))
            return clients[-1]

        settings = GatewayConfig(
            port=5283,
            upstreams=config.pop("upstreams", [CHATGPT, ANTHROPIC]),
            mediator=mediator,
            client=client,
            new_parts=parts,
            exception_clock=lambda: clock["now"],
            **config,
        )
        inbound = TestClient(create_app(settings), base_url="http://127.0.0.1:5283")
        inbound.__enter__()
        opened.append((store, mediator, inbound))
        return _Site(inbound, transport, clients, settings, parts, mediator, clock)

    yield made
    for store, mediator, inbound in opened:
        inbound.__exit__(None, None, None)
        mediator.close()
        store.close()


def _waited(response: httpx.Response, count: int = 1) -> None:
    assert response.status_code == 400, response.text
    assert response.json()["error"]["message"] == forward.waiting_words(YOUR_AGENT, count, security=False)


# --- a request that waits opens a card -------------------------------------------------------------------------------


def test_a_waiting_request_opens_a_card_and_sends_nothing(site_of, turns):
    site = site_of("ask")
    _waited(site.codex())
    assert site.sent() == 0 and site.transport.sent == []
    assert type(turns[-1].decision) is Block and turns[-1].decision.code == PARTS_WAITING
    [card] = site.cards()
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
    # The same request again joins its card: one card, its counts rising.
    _waited(site.codex())
    [again] = site.cards()
    assert again.id == card.id and again.parts[0].requests == 2 and site.sent() == 0


def test_after_approval_the_same_request_passes_with_its_evidence(site_of, turns):
    site = site_of("ask")
    _waited(site.codex())
    decided = site.approve()
    assert decided.state == "approved" and len(decided.approvals) == 1
    [approval] = decided.approvals
    [row] = site.parts.approved.rows
    assert row.destination == CHATGPT_AT and row.scope == PartsScope("identity", "") and row.issuer == "owner"
    assert site.cards() == []  # decided: its sealed data gone
    response = site.codex()
    assert response.status_code == 200, response.text
    assert site.sent() == 1
    decision = turns[-1].decision
    assert type(decision) is Pass and decision.evidence.approvals == (approval,)
    assert approved_rule(approval, company=False) in decision.evidence.rules
    assert "approved" in forward.decision_passes(decision)
    assert decision.policy is request_policy.ASK_POLICY


def test_a_revoke_reaches_the_next_request(site_of, turns):
    site = site_of("ask")
    _waited(site.codex())
    [approval] = site.approve().approvals
    assert site.codex().status_code == 200 and site.sent() == 1
    assert site.run(site.parts.revoke, approval, "") is True
    _waited(site.codex())
    assert site.sent() == 1  # nothing more
    assert len(site.cards()) == 1  # it waits again, on a card of its own
    [row] = site.parts.approved.rows
    assert row.state == "revoked"


@pytest.mark.parametrize("reviewer", ["local", "live"])
def test_an_approval_revoked_during_the_review_wait_is_not_sent(site_of, turns, monkeypatch, reviewer):
    """Review Focus 3: a request its approvals let through is read by its reviewers as any other; an approval revoked
    while it waits for them (the local reviewer, the Live Reviewer) sends nothing of it: the revoke moves the content
    epoch, so the body verified before it is never sent."""
    site = site_of("ask")
    _waited(site.codex())
    [approval] = site.approve().approvals
    asked: list[str] = []
    mediator = site.mediator
    if reviewer == "local":
        monkeypatch.setattr(mediator, "_review_items", lambda *args: [object()])

        async def reviewed(prepared: Any) -> Any:
            asked.append("local")
            await site.parts.revoke(approval, "")
            return prepared

        monkeypatch.setattr(mediator, "review_prepared", reviewed)
    else:
        real = mediator.live_prepared

        async def answered(prepared: Any, *args: Any, **kwargs: Any) -> Any:
            asked.append("live")
            await site.parts.revoke(approval, "")
            return await real(prepared, *args, **kwargs)

        monkeypatch.setattr(mediator, "live_prepared", answered)
    response = site.codex()
    assert asked == [reviewer]  # approved, it was shown to its reviewer
    assert response.status_code == 400 and site.sent() == 0, response.text
    assert type(turns[-1].decision) is Block and turns[-1].decision.code == "proof-incomplete"


@pytest.mark.parametrize("when", ["review", "egress-pin"])
def test_an_approval_that_ends_during_a_wait_is_not_sent(site_of, turns, monkeypatch, when):
    """An approval that ends while its request waits (for its reviewer; for its address, looked up and pinned) is
    judged again by the time after the wait: what it admitted waits again, a card opened, and nothing is sent."""
    site = site_of("ask")
    _waited(site.codex())
    site.approve()

    def later() -> None:
        site.clock["now"] = T0 + timedelta(days=91)

    if when == "review":
        real = site.mediator.live_prepared

        async def waited(prepared: Any, *args: Any, **kwargs: Any) -> Any:
            later()
            return await real(prepared, *args, **kwargs)

        monkeypatch.setattr(site.mediator, "live_prepared", waited)
    else:
        routed = forward.Forwarder._route

        async def pinned(self: Any, *args: Any, **kwargs: Any) -> Any:
            found = await routed(self, *args, **kwargs)
            later()
            return found

        monkeypatch.setattr(forward.Forwarder, "_route", pinned)
    _waited(site.codex())
    assert site.sent() == 0 and turns[-1].decision.code == PARTS_WAITING
    assert len(site.cards()) == 1


def _elsewhere(site: _Site) -> Callable[..., Any]:
    """What another instance's write looks like here (a server's, Task 13): the approvals changed in the store and
    read again, the content epoch not moved."""

    async def write(change: Callable[[], Any]) -> None:
        await change()
        await site.parts.refresh()

    return write


def test_a_part_approved_while_its_request_waited_is_not_sent_unreviewed(site_of, turns, monkeypatch):
    """A request whose part waited when its reviewers would have been asked was shown to none: the part approved
    meanwhile (on another instance, its epoch not moved here), it still waits, never sent unreviewed."""
    site = site_of("ask")
    _waited(site.codex())
    [card] = site.cards()
    real = site.mediator.live_prepared
    elsewhere = _elsewhere(site)

    async def approved_meanwhile(prepared: Any, *args: Any, **kwargs: Any) -> Any:
        assert prepared.waiting()  # waiting as it would be reviewed: shown to no reviewer
        part = card.parts[0]
        made = approve_parts(
            [NewPart(part.kind, part.place, part.holder, "string", part.shown, 5, "responses.reasoning.effort")],
            scope=PartsScope("identity", ""), destination=CHATGPT_AT, profile="chatgpt.codex.responses.1",
            issuer="owner", approver="", requesters=("",), now=T0, existing=(),
        )  # fmt: skip
        await elsewhere(partial(site.parts._backend.write_approvals, made))
        return await real(prepared, *args, **kwargs)

    monkeypatch.setattr(site.mediator, "live_prepared", approved_meanwhile)
    _waited(site.codex())
    assert site.sent() == 0 and turns[-1].decision.code == PARTS_WAITING
    monkeypatch.setattr(site.mediator, "live_prepared", real)
    assert site.codex().status_code == 200 and site.sent() == 1  # its next request is reviewed, and passes


def test_a_revoke_seen_just_before_the_send_sends_nothing(site_of, turns, monkeypatch):
    """The send guard vets its approvals once more as they are held (``outcome.sendable``): one revoked on another
    instance after the last reading stops the send."""
    site = site_of("ask")
    _waited(site.codex())
    [approval] = site.approve().approvals
    real = forward.Forwarder._sent
    elsewhere = _elsewhere(site)

    async def revoked_first(self: Any, *args: Any, **kwargs: Any) -> Any:
        await elsewhere(partial(site.parts._backend.set_state, approval, "revoked"))
        return await real(self, *args, **kwargs)

    monkeypatch.setattr(forward.Forwarder, "_sent", revoked_first)
    response = site.codex()
    assert response.status_code == 500 and site.sent() == 0, response.text
    assert "(stale)" in response.text


def test_a_renewal_after_the_decision_never_stops_its_send(site_of, turns, monkeypatch):
    """Ruling R29 (a): an approval renewed after its request's decision (on another instance, say: granted anew then)
    still counts at the reading made after the wait, whose time the send guard vets by from then on: it is sent."""
    site = site_of("ask")
    _waited(site.codex())
    [approval] = site.approve().approvals
    routed = forward.Forwarder._route

    async def renewed_meanwhile(self: Any, *args: Any, **kwargs: Any) -> Any:
        found = await routed(self, *args, **kwargs)
        site.clock["now"] = T0 + timedelta(hours=1)
        assert await site.parts.renew(approval, "")
        return found

    monkeypatch.setattr(forward.Forwarder, "_route", renewed_meanwhile)
    response = site.codex()
    assert response.status_code == 200 and site.sent() == 1, response.text
    [row] = site.parts.approved.rows
    assert row.granted == T0 + timedelta(hours=1)


def test_an_approval_that_ends_before_aws_s_second_attempt_is_told_without_a_command(site_of, turns):
    """Ruling R29 (b): Bedrock's first attempt answered ExpiredToken, the approval its decision used ended before the
    second: no second attempt, and its agent told in the waiting words that no further attempt was sent and the first
    may have arrived, naming no command (design §7, Security 8)."""
    from urllib.parse import unquote

    def ended(read: int) -> None:
        if read == 2:  # the credentials read again before the second attempt
            site.clock["now"] = T0 + timedelta(days=91)

    aws = _Aws(on_read=ended)
    upstreams = [BedrockUpstream(envelope_expected=frozenset({("model", unquote(MODEL))}))]
    site = site_of("ask", provider=_Provider(), upstreams=upstreams, aws=aws, bridge_token=TOKEN)
    body = {
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": 5,
        "messages": [{"role": "user", "content": "hello there, from the AWS route"}],
        "x_codename": "orion",
    }

    def send() -> httpx.Response:
        return site.client.post(
            _route(), content=json.dumps(body).encode(), headers={"content-type": "application/json"}
        )

    _waited(send())
    [card] = site.cards()
    assert card.destination == "bedrock"
    site.approve()
    response = send()
    said = response.json()["message"]
    assert response.status_code == 400 and site.sent() == 1, said
    assert said == forward.waiting_words(YOUR_AGENT, 1, security=False).replace(
        ", and nothing was sent.", ", and no further attempt was sent; prior delivery or processing may have occurred."
    )
    assert "`" not in said and "latet " not in said and "othing was sent" not in said
    assert aws.reads == 2 and type(turns[-1].decision) is Pass  # its first attempt left under it, as it went


def test_unkept_visibility_is_503(site_of, turns, monkeypatch):
    """M1: an approval's use is kept visible as an exception's is, under the scope ``new-part``; where its status
    cannot be reserved, the request is not sent (503, ``envelope-state-unavailable``)."""
    audit = request_audit.RequestAudit()
    site = site_of("ask", request_audit=audit)
    _waited(site.codex())
    [approval] = site.approve().approvals
    scopes: list[tuple[str, int]] = []
    real = request_audit.RequestAudit.reference_for

    def referenced(self: Any, row_id: str, scope: int) -> Any:
        scopes.append((row_id, scope))
        return real(self, row_id, scope)

    monkeypatch.setattr(request_audit.RequestAudit, "reference_for", referenced)
    monkeypatch.setattr(request_audit.RequestAudit, "reserve_exception", lambda self, reference: None)
    response = site.codex()
    assert response.status_code == 503 and site.sent() == 0, response.text
    assert turns[-1].decision.code == "envelope-state-unavailable"
    assert scopes == [(approval, request_policy.EXCEPTION_SCOPES["new-part"])] and scopes[0][1] == 5
    audit.close()


@pytest.mark.parametrize("agent", ["codex", "claude-code"])
def test_a_value_a_detector_stops_later_is_refused_though_approved(site_of, turns, agent):
    """Review Focus 5: ``acmefusion`` approved and sent, then the vault holds it: the next request is refused by the
    finding, its approval notwithstanding, on the path Latet rewrites (Codex) and on the one it only checks (Claude
    Code's D6 string): an approved value is never kept as sent before."""
    site = site_of("ask")

    def send() -> httpx.Response:
        if agent == "codex":
            return site.codex(_effort("acmefusion"))
        return site.claude(claude_code_body() | {"x_codename": "acmefusion"})

    _waited(send())
    assert site.approve().state == "approved"
    assert send().status_code == 200 and site.sent() == 1
    site.mediator.engine.vault.intern("PROJECT", EntityClass.CUSTOM, "acmefusion")
    response = send()
    assert response.status_code == 400 and site.sent() == 1, response.text
    assert turns[-1].decision.code == "refused" and "acmefusion" not in response.text


def test_a_part_a_detector_now_stops_is_taken_off_when_approved(site_of):
    """Its card is approved after the vault learnt its value: the re-check takes it off, and nothing is approved."""
    site = site_of("ask")
    _waited(site.codex(_effort("acmefusion")))
    site.mediator.engine.vault.intern("PROJECT", EntityClass.CUSTOM, "acmefusion")
    decided = site.approve()
    assert decided.state == "refused" and decided.approvals == () and site.parts.approved.rows == ()


@pytest.mark.parametrize("agent", ["codex", "claude-code"])
def test_sent_before_never_lifts_a_revoked_stop(site_of, turns, agent):
    """m-10: a request that left under an approval, sent again once the approval is revoked, waits again: what it
    carried having been sent before in its conversation lifts nothing of what waits."""
    site = site_of("ask")
    body = _effort() if agent == "codex" else None

    def send() -> httpx.Response:
        if agent == "codex":
            return site.codex(body)
        return site.claude(claude_code_body() | {"x_codename": "orion"})

    _waited(send())
    [approval] = site.approve().approvals
    assert send().status_code == 200 and site.sent() == 1
    site.run(site.parts.revoke, approval, "")
    _waited(send())
    assert site.sent() == 1 and turns[-1].decision.code == PARTS_WAITING


def test_an_approved_checked_request_keeps_its_texts_as_sent_and_never_its_new_members(site_of, turns):
    """A request Latet only checks (Claude Code's) that its approvals let through has its texts kept as sent in its
    conversation once it leaves, as any request that leaves: a value the vault learns since, in a text that left in
    clear, passes as sent before. Its new members' texts are never kept so: read by every detector each time."""
    site = site_of("ask")
    body = claude_code_body() | {"x_codename": "orion"}
    body["messages"][0]["content"][0]["text"] = "ask Zorbak Quillon before merging"
    _waited(site.claude(body))
    site.approve()
    assert site.claude(body).status_code == 200 and site.sent() == 1
    site.mediator.engine.vault.intern("PERSON", EntityClass.CUSTOM, "Zorbak Quillon")
    response = site.claude(body)  # the conversation's next request carries the text that left
    assert response.status_code == 200 and site.sent() == 2, response.text
    assert "sent before in this conversation" in turns[-1].decision.evidence.rules
    site.mediator.engine.vault.intern("PROJECT", EntityClass.CUSTOM, "orion")
    refused = site.claude(body)
    assert refused.status_code == 400 and turns[-1].decision.code == "refused" and site.sent() == 2


def test_a_cloud_call_s_destination_is_the_origin_it_is_sent_to(tmp_path):
    """Bedrock's and Vertex's built-in routes name no address (their base URL is empty): a request's destination is
    the origin of the URL it is sent to; a destination of the identity's own is marked so (no company approval)."""
    from latet.gateway.capture import Capture
    from latet.gateway.cloud import BedrockUpstream
    from latet.gateway.mediate import VERIFY
    from latet.gateway.prepared import Prepared
    from latet.gateway.routes import RouteTable

    store = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        parts = NewParts(LocalParts(store), clock=lambda: T0, changed=lambda: None, recheck=_kept)
        found = forward.Forwarder(
            RouteTable([]), Capture(None), cast(Any, None), new_parts=parts, personal=lambda: {"llm-acme"}
        )
        prepared = Prepared(VERIFY, "anthropic", b"", unknown_members="ask")
        prepared.carry([NewPart("member", "/x_codename", "", "string", "orion", 5, "member")])
        bedrock = BedrockUpstream()
        assert bedrock.base_url == ""
        url = "https://bedrock-runtime.us-east-1.amazonaws.com/model/claude/invoke"
        judged = found._parts_of(prepared, bedrock, url, "bedrock.invoke.1")
        assert judged is not None and not judged.own
        assert judged.destination == Destination("bedrock", "https://bedrock-runtime.us-east-1.amazonaws.com:443")
        own = found._parts_of(prepared, Upstream("llm-acme", "/llm-acme", "https://llm.acme.example"), url, "p")
        assert own is not None and own.own
        assert found._parts_of(prepared, bedrock, "", "bedrock.invoke.1") is None  # no origin: waits, no card
        prepared.unknown_members = "check"  # a member's leaf waits for nothing there
        assert found._parts_of(prepared, bedrock, url, "bedrock.invoke.1") is None
    finally:
        store.close()


def test_approving_ends_no_websocket_and_changes_no_route(site_of):
    """Approvals stay outside the settings and the routes (design §5): approving moves nothing (Ruling R28: it narrows
    nothing that may leave), revoking moves the content epoch alone; the rules version, each route and an authority
    taken before (what keeps a WebSocket open) stay as they were."""
    site = site_of("ask")
    engine = site.mediator.engine
    routes = site.config.routes
    assert routes is not None
    route = routes.match(CODEX_PATH)
    authority = LocalAuthority.capture(engine, route, routes, CODEX_PATH)
    version, token = engine.rules_version, site.mediator._content_epoch.token
    _waited(site.codex())
    [approval] = site.approve().approvals
    after_approval = site.mediator._content_epoch.token
    site.run(site.parts.revoke, approval, "")
    assert engine.rules_version == version and not engine.applying
    assert routes.match(CODEX_PATH) is route and authority.valid()
    assert after_approval is token and site.mediator._content_epoch.token is not after_approval


def test_an_approval_leaves_a_request_in_flight_valid_and_a_revoke_does_not(site_of, turns, monkeypatch):
    """Ruling R28: a card approved while another request waits for its reviewer (one you have just answered, say)
    leaves that request's verified body valid, and it is sent; a revoke at the same moment moves the content epoch,
    and the request it catches in flight sends nothing."""
    site = site_of("ask")
    _waited(site.codex())
    [ultra] = site.approve().approvals
    _waited(site.codex(_effort("mega")))
    [mega] = site.cards()
    real = site.mediator.live_prepared
    during: list[Callable[[], Any]] = []

    async def meanwhile(prepared: Any, *args: Any, **kwargs: Any) -> Any:
        await during[-1]()
        return await real(prepared, *args, **kwargs)

    monkeypatch.setattr(site.mediator, "live_prepared", meanwhile)
    approving = partial(site.parts.decide_card, mega.id, approve=True, decider="", issuer="owner")
    during.append(approving)
    response = site.codex()  # its "ultra" approved: in flight while the other card is approved
    assert response.status_code == 200 and site.sent() == 1, response.text
    during.append(partial(site.parts.revoke, ultra, ""))
    response = site.codex()
    assert response.status_code == 400 and site.sent() == 1, response.text
    assert turns[-1].decision.code == "proof-incomplete"


def test_check_passes_new_values_without_a_card_but_a_new_model_waits(site_of, turns):
    site = site_of("check")
    response = site.codex()  # a new reasoning effort: passes by the new rule, as in 0.15
    assert response.status_code == 200 and site.sent() == 1 and site.cards() == []
    assert request_policy.NEW_MEMBER_RULE in turns[-1].decision.evidence.rules
    model = json.dumps(codex_body() | {"model": NEW_MODEL}).encode()
    _waited(site.codex(model))
    [card] = site.cards()
    assert [(part.kind, part.shown) for part in card.parts] == [("model", NEW_MODEL)]
    site.approve()
    assert site.codex(model).status_code == 200 and site.sent() == 2
    assert turns[-1].decision.policy is request_policy.CHECK_POLICY


def test_a_refused_part_and_the_limit_answer_their_codes(site_of, turns):
    site = site_of("ask")
    _waited(site.codex())
    assert site.refuse().state == "refused"
    response = site.codex()
    assert response.status_code == 400 and turns[-1].decision.code == PART_REFUSED, response.text
    assert response.json()["error"]["message"] == forward.refused_part_words(YOUR_AGENT, security=False)
    assert site.cards() == [] and site.sent() == 0
    # One new card an hour at most: the second set opens none.
    limited = site_of("ask", limits=CardLimits(per_hour=1))
    _waited(limited.codex())
    response = limited.codex(_effort("mega"))
    assert response.status_code == 400 and turns[-1].decision.code == PARTS_LIMIT, response.text
    said = response.json()["error"]["message"]
    assert said == forward.parts_limit_words(YOUR_AGENT, 1, cause="hour", security=False)
    assert "retry in an hour" in said and "decide" not in said  # deciding what waits lifts no hourly limit
    assert len(limited.cards()) == 1 and limited.sent() == 0
    for said in (
        forward.refused_part_words(YOUR_AGENT, security=True),
        *(forward.parts_limit_words("Codex", 2, cause=cause, security=True) for cause in ("hour", "full", "request")),
    ):
        assert "`" not in said and "latet " not in said and "ultra" not in said


def test_the_limit_s_words_say_what_helps_for_each_cause():
    """Ruling R49 (2): ``body-new-parts-limit`` has three causes, each told with what helps: a request carrying more new
    things than a card takes is split; past the new cards a requester opens in an hour, a retry waits for the hour;
    with the scope full of other requesters' cards, a retry waits until some are decided (on a computer, by you). Never
    "decide some" where deciding lifts nothing; Latet's words and a count alone, the code the same for all three."""
    words = partial(forward.parts_limit_words, "Codex", 70)
    request = words(cause="request", security=True)
    assert "at most 64 new things" in request and "split the work into smaller requests" in request
    assert "decide" not in request and "hour" not in request
    for by in ({"security": True}, {"security": False, "administration": True}, {"security": False}):
        hour = words(cause="hour", **by)
        assert "in the last hour" in hour and "retry in an hour" in hour and "decide" not in hour
        assert words(cause="request", **by) == request  # who decides changes nothing of a request too large
        assert hour == words(cause="hour", security=True)
    assert words(cause="full", security=True).endswith("for your security team; you can retry once they decide some.")
    assert words(cause="full", security=False).endswith(
        ": decide some in Latet's dashboard, under Approvals, then retry."
    )
    for cause in ("hour", "full", "request"):
        said = words(cause=cause, security=False)
        assert said.startswith("Latet stopped this request: Codex sent 70 things") and ", and nothing was sent." in said
        assert forward._parts_after_an_attempt(said) != said  # no further attempt said where one reached the provider


def test_a_request_with_more_new_things_than_a_card_takes_is_told_to_split(site_of, turns):
    """More than 64 new members in one request open no card (``PARTS_MOST``): the limit's code, told to split the work,
    never to decide some, and nothing sent."""
    site = site_of("ask")
    body = codex_body() | {f"x_new_{n}": "v" for n in range(65)}
    response = site.codex(json.dumps(body).encode())
    assert response.status_code == 400 and turns[-1].decision.code == PARTS_LIMIT, response.text
    said = response.json()["error"]["message"]
    assert said == forward.parts_limit_words(YOUR_AGENT, 65, cause="request", security=False)
    assert site.cards() == [] and site.sent() == 0


def test_the_same_value_at_two_places_needs_two_approvals(site_of, turns):
    """Review Focus 2: Claude Code's ``effort`` in ``output_config`` and in a system message's: two parts; one approved
    leaves the request waiting for the other, on a card of its own."""
    site = site_of("ask")
    body = claude_code_body(effort="ultra")
    _waited(site.claude(copy.deepcopy(body)), 2)
    [card] = site.cards()
    assert sorted(part.place for part in card.parts) == ["/messages/*/output_config/effort", "/output_config/effort"]
    assert site.approve(parts=[0]).state == "partly"
    _waited(site.claude(copy.deepcopy(body)), 1)
    [left] = site.cards()
    assert len(left.parts) == 1 and site.sent() == 0
    site.approve()
    assert site.claude(copy.deepcopy(body)).status_code == 200 and site.sent() == 1
    assert len(turns[-1].decision.evidence.approvals) == 2


def test_a_retried_request_makes_one_card_and_writes_at_most_once_a_minute(site_of):
    """Review Focus 1: twenty retries of one blocked request on one clock: one card, its counts rising."""
    site = site_of("ask")
    writes: list[int] = []
    backend = site.parts.cards._backend
    real = backend.write_cards

    async def counted(change: Any) -> int:
        writes.append(1)
        return await real(change)

    backend.write_cards = counted  # type: ignore[method-assign]
    for _ in range(20):
        _waited(site.codex())
    [card] = site.cards()
    assert card.parts[0].requests == 20 and len(writes) == 1 and site.sent() == 0


# --- whose approvals count, and where ---------------------------------------------------------------------------------


def test_cards_routed_to_the_security_team_say_so_and_own_approvals_count_not(site_of):
    """Where a requester's cards go to the security team (central approvals), the waiting words say so, and an
    approval that person issued grants nothing (design §4)."""
    site = site_of("ask", routing=lambda _: "security")
    response = site.codex()
    assert response.status_code == 400
    assert response.json()["error"]["message"] == forward.waiting_words(YOUR_AGENT, 1, security=True)
    [card] = site.cards()
    assert card.waiting_for == "security"
    part = NewPart("value", "/reasoning/effort", "", "string", "ultra", 5, "responses.reasoning.effort")
    [row] = approve_parts(
        [part], scope=PartsScope("identity", ""), destination=CHATGPT_AT, profile="chatgpt.codex.responses.1",
        issuer="owner", approver="", requesters=("",), now=T0, existing=(),
    )  # fmt: skip
    site.run(site.parts._backend.write_approvals, [row])
    site.run(site.parts.refresh)
    assert site.parts.approved.get(row.id) is not None
    assert site.codex().status_code == 400 and site.sent() == 0


def _own_row(issuer: str) -> Any:
    part = NewPart("value", "/reasoning/effort", "", "string", "ultra", 5, "responses.reasoning.effort")
    [row] = approve_parts(
        [part], scope=PartsScope("identity", ""), destination=CHATGPT_AT, profile="chatgpt.codex.responses.1",
        issuer=issuer, approver="", requesters=("",), now=T0, existing=(),  # type: ignore[arg-type]
    )  # fmt: skip
    return row


@pytest.mark.parametrize(("issuer", "routing"), [("security", "self"), ("owner", "security")])
def test_a_person_renews_only_what_they_issued_while_their_approvals_count(tmp_path, issuer, routing):
    """A renewal widens: a person renews an approval of their own scope only where they issued it and their own
    approvals count. One the security team issued for them (central approvals, R24), and one of theirs while their cards
    go to the security team, are not theirs to renew (the review of Task 9); a revoke, which only narrows, stays theirs."""
    store = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        changed: list[int] = []
        parts = NewParts(
            LocalParts(store, clock=lambda: T0), clock=lambda: T0, changed=lambda: changed.append(1),
            routing=lambda _: routing, recheck=_kept,
        )  # fmt: skip
        row = _own_row(issuer)

        async def run() -> None:
            await parts._backend.write_approvals([row])
            await parts.refresh()
            with pytest.raises(CardNotYours):
                await parts.renew(row.id, "")
            [kept] = parts.approved.rows
            assert kept.ends == row.ends and changed == []
            assert await parts.revoke(row.id, "") and changed == [1]

        asyncio.run(run())
    finally:
        store.close()


def test_a_request_whose_approvals_cannot_be_read_is_refused_and_has_its_row(site_of, monkeypatch):
    recorder = _Recorder()
    site = site_of("ask", recorder=recorder)

    async def unread() -> None:
        raise OSError("the store did not answer")

    monkeypatch.setattr(site.parts, "ready", unread)
    assert site.codex().status_code == 503 and site.sent() == 0
    [row] = recorder.finished
    assert (row.block_code, row.status, row.body_bytes) == ("envelope-state-unavailable", 503, len(_effort()))


def test_a_renewal_of_one_s_own_reads_the_approvals_again_and_moves_no_epoch(tmp_path):
    clock = {"now": T0}
    store = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        changed: list[int] = []
        parts = NewParts(
            LocalParts(store, clock=lambda: clock["now"]), clock=lambda: clock["now"],
            changed=lambda: changed.append(1), recheck=_kept,
        )  # fmt: skip
        row = _own_row("owner")

        async def run() -> None:
            await parts._backend.write_approvals([row])
            await parts.refresh()
            clock["now"] = T0 + timedelta(days=10)
            assert await parts.renew(row.id, "")
            [kept] = parts.approved.rows
            assert kept.granted == T0 + timedelta(days=10) and kept.ends == T0 + timedelta(days=100)
            assert changed == []  # Ruling R28: it widens

        asyncio.run(run())
    finally:
        store.close()


def test_a_company_approval_never_applies_to_a_destination_of_one_s_own(tmp_path):
    part = NewPart("value", "/reasoning/effort", "", "string", "ultra", 5, "responses.reasoning.effort")
    store = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        parts = NewParts(
            LocalParts(store, clock=lambda: T0), clock=lambda: T0, changed=lambda: None,
            company_counts=lambda: True, recheck=_kept,
        )  # fmt: skip
        [row] = approve_parts(
            [part], scope=PartsScope("company", ""), destination=CHATGPT_AT, profile="chatgpt.codex.responses.1",
            issuer="security", approver="s", requesters=("p",), now=T0, existing=(),
        )  # fmt: skip

        async def run() -> tuple[Any, Any]:
            await parts._backend.write_approvals([row])
            await parts.refresh()
            where = {"requester": "p", "destination": CHATGPT_AT, "profile": "chatgpt.codex.responses.1", "now": T0}
            return parts.admission([part], **where), parts.admission([part], **where, own=True)

        shared, own = asyncio.run(run())
        assert shared.company == (row.id,) and shared.missing == ()
        assert own.company == () and own.missing == (part,)
    finally:
        store.close()


async def _kept(card: Any, parts: tuple[NewPart, ...]) -> tuple[NewPart, ...]:
    return parts


def test_approvals_ended_or_revoked_more_than_30_days_ago_are_let_go(tmp_path):
    """``refresh`` lets go an approval that ended or was revoked more than 30 days ago, through the backend's own
    write; until then it is listed, revoked. A revoke ends it when it is made."""
    part = NewPart("value", "/reasoning/effort", "", "string", "ultra", 5, "responses.reasoning.effort")
    clock = {"now": T0}
    store = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        backend = LocalParts(store, clock=lambda: clock["now"])
        changed: list[int] = []
        parts = NewParts(backend, clock=lambda: clock["now"], changed=lambda: changed.append(1), recheck=_kept)
        [row] = approve_parts(
            [part], scope=PartsScope("identity", ""), destination=CHATGPT_AT, profile="chatgpt.codex.responses.1",
            issuer="owner", approver="", requesters=("",), now=T0, existing=(),
        )  # fmt: skip

        async def run() -> None:
            await backend.write_approvals([row])
            await parts.refresh()
            clock["now"] = T0 + timedelta(days=2)
            assert await parts.revoke(row.id, "") and changed == [1]
            [revoked] = parts.approved.rows
            assert revoked.state == "revoked" and revoked.ends == T0 + timedelta(days=2)
            clock["now"] = T0 + timedelta(days=31)
            await parts.refresh()
            assert len(parts.approved.rows) == 1  # 29 days since it was revoked: still listed
            clock["now"] = T0 + timedelta(days=33)
            assert await parts.refresh()
            assert parts.approved.rows == () and (await backend.load())[0] == []

        asyncio.run(run())
    finally:
        store.close()


def test_another_process_s_narrowing_moves_the_epoch_and_letting_go_an_ended_one_does_not(tmp_path):
    """Ruling R37: ``refresh`` reads what another process wrote (a server's other instance): a revoke there narrows what
    the index held, so ``changed`` is told once; an approval that had ended, let go there (pruned), granted nothing
    already, so its going tells nothing; a new approval read so widens, and tells nothing either."""
    clock = {"now": T0}
    store = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        backend = LocalParts(store, clock=lambda: clock["now"])
        changed: list[int] = []
        parts = NewParts(backend, clock=lambda: clock["now"], changed=lambda: changed.append(1), recheck=_kept)

        def made(word: str, now: Any) -> Any:
            part = NewPart("value", "/reasoning/effort", "", "string", word, len(word), "responses.reasoning.effort")
            [row] = approve_parts(
                [part], scope=PartsScope("identity", ""), destination=CHATGPT_AT, profile="chatgpt.codex.responses.1",
                issuer="owner", approver="", requesters=("",), now=now, existing=(),
            )  # fmt: skip
            return row

        old, live = made("ultra", T0 - timedelta(days=89, hours=23)), made("mega", T0)

        async def run() -> None:
            await backend.write_approvals([old, live])
            await parts.refresh()
            clock["now"] = T0 + timedelta(hours=2)  # the old one ended an hour ago, still held
            await backend.prune(T0 + timedelta(hours=2))  # let go elsewhere
            assert await parts.refresh() and changed == []
            await backend.write_approvals([made("dense", T0 + timedelta(hours=2))])  # approved elsewhere: widens
            assert await parts.refresh() and changed == []
            await backend.set_state(live.id, "revoked")  # revoked elsewhere: narrows
            assert await parts.refresh() and changed == [1]

        asyncio.run(run())
    finally:
        store.close()


def test_a_request_with_more_parts_than_a_card_takes_opens_none(tmp_path):
    store = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        parts = NewParts(LocalParts(store), clock=lambda: T0, changed=lambda: None, recheck=_kept)
        many = [NewPart("member", f"/x{n}", "", "string", f"v{n}", 2, "member") for n in range(65)]
        where = {"requester": "", "destination": CHATGPT_AT, "profile": "chatgpt.codex.responses.1", "label": "Codex"}
        assert asyncio.run(parts.blocked(many, **where)) == ("limit", "request")
        assert asyncio.run(parts.blocked(many[:64], **where))[0] == "waiting"
    finally:
        store.close()


# --- a call with no body ----------------------------------------------------------------------------------------------


def test_a_bodyless_call_claiming_a_refusing_project_is_refused_though_approved(site_of, turns, monkeypatch):
    """A call with no body that names its project only by ``x-latet-project`` (no launch key) is read by that
    project's way: its ``refuse`` refuses the new model in its path, which an approval made for the same call without
    the header never admits."""
    from latet.engine.pipeline import request_scope
    from latet.engine.session import Scope

    site = site_of("ask", upstreams=[Upstream("gemini", "/gemini", "http://127.0.0.1:1", refuses_unread=True)])
    path = "/gemini/v1beta/models/gemini-4-ultra"
    headers = {"x-goog-api-key": "AIzaSyFAKE"}
    _waited(site.client.get(path, headers=headers))
    site.approve()
    assert site.client.get(path, headers=headers).status_code == 200
    stricter = Scope("shop", "shop", site.mediator.engine.masker, unknown_members="refuse")
    claimed: list[Any] = []

    def launched(self: Any, launch: Any, session: Any, folder: Any, **_: Any) -> tuple[None, bool]:
        claimed.append(folder)
        selected = request_scope.get()
        assert selected is not None
        selected.scope, selected.project, selected.binding, selected.session = stricter, "shop", "claimed", None
        return None, False

    monkeypatch.setattr(Mediator, "_launch_scope", launched)
    response = site.client.get(path, headers={**headers, "x-latet-project": "C:/work/shop"})
    assert response.status_code == 400 and claimed == ["C:/work/shop"], response.text
    assert turns[-1].decision.code == "envelope-new-model" and site.sent() == 1


# --- the tables -------------------------------------------------------------------------------------------------------


def test_what_holds_a_request_s_parts_prints_none_of_them():
    """R-79 (Ruling R29 (c)): the forwarder's record of a request's parts prints neither a value nor a member's name:
    the keys of the parts approved before its reviewers were asked hold them."""
    part = NewPart("member", "/x_codename", "", "string", "orion", 5, "member")
    held = forward.RequestParts(
        cast(Any, None), "", CHATGPT_AT, "chatgpt.codex.responses.1", False, reviewed=frozenset({part.key()})
    )
    assert "orion" not in repr(held) and "x_codename" not in repr(held)


def test_the_new_codes_are_in_every_table():
    codes = (PART_REFUSED, PARTS_LIMIT)
    assert set(codes) <= body_coverage._SAFE_CODES and set(codes) <= outcome.BLOCK_CODES
    assert all(coverage.ENVELOPE_STATUSES[code] == 400 for code in codes)
    numbers = request_audit._REASON_CODES
    assert (numbers[PART_REFUSED], numbers[PARTS_LIMIT]) == (26, 27)
    assert list(numbers.values()).count(26) == list(numbers.values()).count(27) == 1


def test_the_approved_rules_are_ask_s_and_check_s_never_refuse_s():
    approved = {request_policy.APPROVED_RULE, request_policy.COMPANY_APPROVED_RULE}
    assert approved <= request_policy.BUILT_IN
    assert approved <= set(request_policy.ASK_POLICY.rules) and approved <= set(request_policy.CHECK_POLICY.rules)
    assert not approved & set(request_policy.REFUSE_POLICY.rules)
    assert request_policy.PASS_CATEGORIES[request_policy.APPROVED_RULE] == "approved"
    assert request_policy.PASS_CATEGORIES[request_policy.COMPANY_APPROVED_RULE] == "approved-company"
    assert {"approved", "approved-company"} <= request_policy.PASSES
    with pytest.raises(ValueError, match="admits no approval"):
        request_policy.PolicySnapshot(tuple(sorted(approved)), unknown_members="refuse")
    evidence = outcome.PolicyEvidence((approved_rule("a0123456789", company=False),), "p", approvals=("a0123456789",))
    assert outcome._admitted(evidence, request_policy.ASK_POLICY)
    assert outcome._admitted(evidence, request_policy.CHECK_POLICY)
    assert not outcome._admitted(evidence, request_policy.REFUSE_POLICY)
    unnamed = outcome.PolicyEvidence((approved_rule("a0123456789", company=False),), "p")
    assert not outcome._admitted(unnamed, request_policy.ASK_POLICY)  # a rule of an approval it does not name
    company = outcome.PolicyEvidence(
        (approved_rule("a0123456789", company=False),), "p", company_approvals=("a0123456789",)
    )
    assert not outcome._admitted(company, request_policy.ASK_POLICY)  # named as the company's, ruled as one's own


def test_a_pass_under_approvals_is_audited_by_its_rule_s_code():
    from latet.gateway.outcome import PolicyEvidence, ResponsePlan

    audit = request_audit.RequestAudit()
    rules = (approved_rule("a0123456789", company=False), approved_rule("a9876543210", company=True))
    evidence = PolicyEvidence(rules, "responses.body.1", approvals=("a0123456789",), company_approvals=("a9876543210",))
    decision = Pass(None, b"", (), evidence, None, ResponsePlan("responses"))  # type: ignore[arg-type]
    before = audit.sequence
    request_audit.emit_decision(audit, decision, source=1, method=2, attempts=1, answered=1, status=200)
    assert audit.sequence == before + 1 and not audit.partial  # recorded, its rules' codes known (never lost)
    assert audit.reference_for("a0123456789", 5) is not None  # an approval's id, as an exception's
    audit.close()
