"""What a conversation already sent names its provider (0.19.0's Task 6; design section 4, "Already sent", N8): a text
of a person or a tool that the conversation sent to a provider leaves again as it left, to that provider, so that the
model sees the same bytes and the provider's cache holds; a value the vault learnt since is masked in it for another
provider, which never had it. The gateway names a provider by its route's name and the host of its address
(``provider_name``), the plugin on a computer by the host of the base URL its route check read (``plugin:<host>``), and
on a Latet server by the server's own host, whatever instance answers. A record of 0.18, which named none, is read as no
record: the first request after the update masks the text anew, once. The probe was ``probe_r3_provider.py``."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

import pytest
from starlette.testclient import TestClient

from latet.config import Config, IdentityConfig, Profile
from latet.engine.build import build
from latet.engine.types import EntityClass
from latet.engine.vault import Vault
from latet.gateway.app import GatewayConfig, OnServer, create_app
from latet.gateway.mediate import REWRITE, VERIFY, Mediator
from latet.gateway.prepared import Prepared
from latet.gateway.routes import Upstream

from ..conftest import ROOT_KEY

TERM = "Zanzotto Forniture"
TEXT = f"Ticket about {TERM}, please."
OPENAI = Upstream("openai", "/openai", "http://127.0.0.1:1")
ANTHROPIC = Upstream("anthropic", "/anthropic", "http://127.0.0.1:1")
SESSION = "one"
# Strict data mode off: every value the vault knows that is no secret, of each class it masks wherever it shows (a
# term of yours, a name the local model or the reviewer found, a personal value, an identity detail). A secret is
# masked anew whatever the provider (issue 21); a strict value is the step's (Task 7).
LEARNT = {
    "term": ("TERM", EntityClass.CUSTOM),
    "name model": ("PERSON", EntityClass.NER),
    "reviewer": ("PERSON", EntityClass.LLM),
    "personal": ("PERSON", EntityClass.PII),
    "identity": ("USERNAME", EntityClass.IDENTITY),
}


def _mediator() -> Mediator:
    config = Config(profile=Profile.BALANCED, ner="off", identity=IdentityConfig(enabled=False))
    built = build(config, Vault(ROOT_KEY))
    return Mediator(built.engine, built.verifier)


def _ask(mediator: Mediator, upstream: Upstream, session: str = SESSION) -> Prepared:
    """A request of the conversation ``session`` that sends ``TEXT`` to ``upstream``, the gateway rewriting it: Chat
    Completions but to Anthropic's route."""
    if upstream is not ANTHROPIC:
        path, auth = f"{upstream.prefix}/v1/chat/completions", {"authorization": "Bearer sk-test"}
        body: dict[str, Any] = {"model": "gpt-4.1-mini"}
    else:
        path, auth, body = "/anthropic/v1/messages", {"x-api-key": "sk-ant-api-test"}, {"model": "claude-opus-4-5"}
    body |= {"max_tokens": 9, "messages": [{"role": "user", "content": TEXT}]}
    prepared = mediator.prepare(upstream, "POST", path, {**auth, "session-id": session}, json.dumps(body).encode())
    assert prepared.mode == REWRITE and prepared.block_reason is None, prepared.block_reason
    return prepared


def _content(prepared: Prepared) -> str:
    return json.loads(prepared.body)["messages"][0]["content"]


@pytest.mark.parametrize(("etype", "eclass"), list(LEARNT.values()), ids=list(LEARNT))
def test_a_session_that_moves_to_another_provider_masks_a_value_learnt_since(etype, eclass):
    """The defect the probe showed: a session that moves from one provider (a local model, say) to another sent the
    other, in clear, a value the vault learnt since, in the texts the first one had."""
    mediator = _mediator()
    first = _ask(mediator, OPENAI)
    assert _content(first) == TEXT  # nobody knows the value yet
    mediator.record_left(first)  # its provider answered
    mediator.engine.vault.intern(etype, eclass, TERM)  # learnt since
    other = _ask(mediator, ANTHROPIC)  # the same conversation, another provider
    assert TERM not in _content(other) and TERM not in other.body.decode()
    assert not other.leaks
    fresh = _ask(mediator, ANTHROPIC, "two")  # a conversation of its own: masked as ever
    assert TERM not in _content(fresh)


def test_the_same_provider_keeps_its_bytes_and_its_cache():
    """What left to a provider leaves to it again byte for byte, a value learnt since in clear in it as it left: the
    model reads the same text, and the provider's cache holds it. The final check says it, never stops it. Masked anew
    for another provider, it leaves as masked anew from then on."""
    mediator = _mediator()
    first = _ask(mediator, OPENAI)
    mediator.record_left(first)
    mediator.engine.vault.intern("TERM", EntityClass.CUSTOM, TERM)
    again = _ask(mediator, OPENAI)
    assert again.body == first.body and _content(again) == TEXT
    assert again.leaks and not any(leak.new for leak in again.leaks)
    mediator.record_left(again)
    other = _ask(mediator, ANTHROPIC)
    assert TERM not in _content(other)
    mediator.record_left(other)
    assert _ask(mediator, ANTHROPIC).body == other.body


def test_a_record_of_0_18_is_read_as_no_record():
    """0.18 recorded what left under the conversation and the text alone. After the update its record is not read: the
    first request of the conversation masks anew a text that shows a value learnt since, once, and the text then leaves
    as it left that time. No error, no value in clear."""
    mediator = _mediator()
    first = _ask(mediator, OPENAI)
    old = hmac.new(mediator.engine.vault.cache_key, b"V\x00" + TEXT.encode(), hashlib.sha256).digest()
    mediator.verifier.given.keep_checked(f"session-id:{SESSION}", [old])  # 0.18's record of what left
    mediator.engine.vault.intern("TERM", EntityClass.CUSTOM, TERM)
    after = _ask(mediator, OPENAI)  # the first request after the update
    assert TERM not in _content(after) and not after.leaks
    mediator.record_left(after)
    again = _ask(mediator, OPENAI)
    assert again.body == after.body  # masked anew once: from then on it leaves as it left
    assert first.body != after.body


LOCAL_LLM = Upstream("llm", "/llm", "http://localhost:8080")  # a destination of yours: a model on this computer
CLOUD_LLM = Upstream("llm", "/llm", "https://llm.acme.example")  # the same destination, a cloud's address now


def test_a_destination_whose_address_changes_is_another_provider():
    """Review M1: a destination is named by its route and the host of its address. You change the address of `llm` from
    a model on this computer to a cloud's in the middle of a conversation: the cloud is another provider, which never
    had the texts the model had, and a value the vault learnt since is masked in them. The destination unchanged keeps
    its bytes."""
    mediator = _mediator()
    first = _ask(mediator, LOCAL_LLM)
    assert _content(first) == TEXT
    mediator.record_left(first)
    mediator.engine.vault.intern("TERM", EntityClass.CUSTOM, TERM)  # learnt since
    assert _ask(mediator, LOCAL_LLM).body == first.body  # the same address: as it left
    moved = _ask(mediator, CLOUD_LLM)
    assert TERM not in _content(moved) and TERM not in moved.body.decode() and not moved.leaks


CLAUDE_CODE = {"x-api-key": "sk-ant-api-test", "x-claude-code-session-id": "cc-one"}
CORP = Upstream("corp", "/corp", "https://llm.acme.example")  # a company gateway that speaks Anthropic's API


def _claude_code(mediator: Mediator, upstream: Upstream) -> Prepared:
    """Claude Code's request, which the gateway only checks (signed by its client): ``TEXT`` to ``upstream``."""
    body = {"model": "claude-opus-4-5", "max_tokens": 9, "messages": [{"role": "user", "content": TEXT}]}
    raw = json.dumps(body).encode()
    prepared = mediator.prepare(upstream, "POST", f"{upstream.prefix}/v1/messages", CLAUDE_CODE, raw)
    assert prepared.mode == VERIFY
    return prepared


def test_the_gateway_checks_claude_codes_requests_by_its_own_provider_name():
    """The backstop under the plugin's name for a provider, which names only a host (a server's every route, or Latet's
    own address on a computer: ``/anthropic`` and another route alike): Claude Code's requests through the gateway are
    checked by the gateway itself, which records what left by the route's own provider. A text that left to one route,
    sent to another with a value learnt since in clear, is stopped there; to the same route, said and let out."""
    mediator = _mediator()
    first = _claude_code(mediator, ANTHROPIC)
    assert first.block_reason is None  # nobody knows the value yet: recorded as sent, to Anthropic's route
    mediator.engine.vault.intern("TERM", EntityClass.CUSTOM, TERM)
    again = _claude_code(mediator, ANTHROPIC)
    assert again.block_reason is None and again.leaks and not any(leak.new for leak in again.leaks)
    other = _claude_code(mediator, CORP)
    assert other.block_reason is not None and any(leak.new for leak in other.leaks)


# --- the plugin --------------------------------------------------------------------------------------------------------

LOCAL_MODEL = "http://localhost:8080"  # a model on this computer, which Latet leaves alone
THROUGH_LATET = "http://127.0.0.1:5283/anthropic"  # Latet's own address
TOKEN = {"x-latet-token": "bridge-token"}


class _Plugin:
    """The plugin's calls to its bridge, as its hooks make them, for one session."""

    def __init__(self, client: TestClient, session: str = "s1", bridge: str = "http://127.0.0.1:5283") -> None:
        self.client, self.session, self.bridge = client, session, bridge

    def call(self, operation: str, body: dict[str, Any]) -> dict[str, Any]:
        answer = self.client.post(
            f"/_latet/engine/v1/{operation}", json={"session": self.session, **body}, headers=TOKEN
        )
        assert answer.status_code == 200, answer.status_code
        return answer.json()

    def route(self, env: dict[str, str]) -> bool:
        """A session's start (or its resume): the route check, with Claude Code's variables. Whether it lets it go on."""
        return self.call("route-check", {"bridge": self.bridge, "env": env, "sources": {}})["ok"] is True

    def start(self, base_url: str) -> None:
        """A session's start (or its resume) with the base URL Claude Code sends to, which the route check lets go on."""
        assert self.route({"ANTHROPIC_BASE_URL": base_url})

    def mask(self, text: str) -> str:
        return self.call("mask", {"items": [{"text": text, "kind": "user_text"}]})["items"][0]["text"]

    def sent(self, text: str) -> None:
        """The final check lets a request that carries ``text`` out: it is recorded as sent."""
        assert self.call("verify", {"slots": [{"text": text, "kind": "user_text"}]})["blocking"] == []


def test_the_plugin_after_resume_with_another_base_url_is_another_provider():
    """P11: the plugin's provider is the host of the base URL its route check read. A session that ran on a model of
    this computer, resumed with Latet's address (a cloud provider behind it), is another provider: a text the first one
    had is masked anew with what the vault learnt since. The same host again is the same provider, whatever the path or
    the query of its base URL, which the provider's name never holds."""
    mediator = _mediator()
    app = create_app(GatewayConfig(mediator=mediator, bridge_token="bridge-token"))
    with TestClient(app, base_url="http://127.0.0.1:5283") as client:
        plugin = _Plugin(client)
        plugin.start(LOCAL_MODEL)
        assert plugin.mask(TEXT) == TEXT  # nobody knows the value yet
        plugin.sent(TEXT)
        mediator.engine.vault.intern("TERM", EntityClass.CUSTOM, TERM)  # learnt since
        plugin.start(f"{LOCAL_MODEL}/v1?api-version=2")  # resumed with the same host: the same provider
        assert plugin.mask(TEXT) == TEXT  # as it left
        plugin.start(THROUGH_LATET)  # resumed with another
        masked = plugin.mask(TEXT)
        assert TERM not in masked
        plugin.sent(masked)
        assert plugin.mask(TEXT) == masked


# --- the plugin on a Latet server -------------------------------------------------------------------------------------

SERVER = "https://latet.acme.lan"
SPACE = f"{SERVER}/u/{'k' * 24}"  # the identity's space: the plugin's bridge and the base of its routes
IDENTITY = "u_emilycarte"


def _instance(mediator: Mediator) -> TestClient:
    """One instance of a Latet server's space for ``IDENTITY``, on the record every instance shares (``mediator``'s):
    the server hands it the requests it checked the identity of, with the space they came by."""
    app = create_app(
        GatewayConfig(mediator=mediator, bridge_token="bridge-token", on_server=OnServer(SERVER, IDENTITY))
    )

    async def handed(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "latet.identity": IDENTITY, "latet.space": SPACE}
        await app(scope, receive, send)

    return TestClient(handed, base_url=SERVER)


def test_on_a_server_every_instance_names_a_plugin_session_the_same_provider():
    """Review I1: a server's instances share the record, and any of them may answer a call. The route check read by one,
    the turn's final check answered by another: at the resume's first check, which sends the history again, either
    instance reads the history as sent to its provider (said, never stopped), and sends it again as it left."""
    mediator = _mediator()
    with _instance(mediator) as one, _instance(mediator) as other:
        first, second = _Plugin(one, bridge=SPACE), _Plugin(other, bridge=SPACE)
        first.start(f"{SPACE}/anthropic")  # the session's start, on one instance
        assert second.mask(TEXT) == TEXT  # nobody knows the value yet
        second.sent(TEXT)  # the turn's final check, on another
        mediator.engine.vault.intern("TERM", EntityClass.CUSTOM, TERM)  # learnt since
        for plugin in (first, second):  # the resume's first check, with the history, on either instance
            plugin.sent(TEXT)
            assert plugin.mask(TEXT) == TEXT


def test_a_servers_route_check_admits_only_its_own_address():
    """Why one name for every plugin session of a server's space is safe: its route check lets a session go on only
    with a base URL in the identity's space on the server's own address, whose gateway checks Claude Code's requests by
    each route's provider (``test_the_gateway_checks_claude_codes_requests_by_its_own_provider_name``). A model on the
    person's computer, a provider's or a company's address, another space, or a cloud reached directly is refused."""
    mediator = _mediator()
    with _instance(mediator) as client:
        plugin = _Plugin(client, bridge=SPACE)
        assert plugin.route({"ANTHROPIC_BASE_URL": f"{SPACE}/anthropic"})
        for url in (
            "http://localhost:8080",
            "https://api.anthropic.com",
            "https://llm.acme.example/anthropic",
            f"{SERVER}/u/{'x' * 24}/anthropic",
            f"https://other.acme.lan/u/{'k' * 24}/anthropic",
        ):
            assert not plugin.route({"ANTHROPIC_BASE_URL": url}), url
        assert not plugin.route({"CLAUDE_CODE_USE_BEDROCK": "1"})
