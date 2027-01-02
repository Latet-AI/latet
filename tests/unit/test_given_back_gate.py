"""The step's gate, and who asks (0.19.0's Task 5; design section 4, "When it does nothing at all" and "Who asks says
whether calls put numbers back there"): the last step of masking reads a conversation's texts for the marked codes,
phrases and amounts only where the vault holds a mark and the conversation's project masks as strict data mode does
(strict data mode, a field rule, a file or an address a rule names), or the conversation was shown a strict value; a
session with no project counts as strict where any project is; nothing where Latet is off. Phones and cards are looked
for whatever it says. The gateway says that calls put numbers back, but for a request that asks for streamed
arguments; the plugin's silence says no. A conversation that begins with a response Latet cannot name, or with a tool's
result whose call is not in the request, holds a history Latet has not read; the plugin's scope says so with `unread`.
The step itself is Task 7: here the flags and the gate alone."""

from __future__ import annotations

import json
import re
from typing import Any, get_args

import pytest

from latet.bridge.api import Bridge, numbers_back
from latet.config import Config, FieldRule, IdentityConfig, ProjectEntry
from latet.engine.build import build
from latet.engine.last_step import GATED_KINDS
from latet.engine.marks import MarkKind, Wanted
from latet.engine.pipeline import Engine
from latet.engine.session import Session
from latet.engine.types import EntityClass
from latet.engine.vault import Vault
from latet.gateway.mediate import Mediator
from latet.gateway.routes import Upstream
from latet.projects import Projects
from latet.protocols import anthropic, gemini, openai_chat, openai_responses

from ..conftest import ROOT_KEY
from .test_unmask_checked import CARD, PHONE, _learn

CODE, CODE_FAKE = "AFT-8659-3438", "EES-1878-6009"  # a strict value (`DATA`, ``STRUCT``)
EMAIL, EMAIL_FAKE = "emily.carter@acme.com", "nora.blake@example.org"  # a personal one (``PII``): no strict value
WORK = "/home/emily/billing-api"  # strict data mode, by your settings for it
ROWS = "/home/emily/rows"  # a field rule, strict data mode off (P3)
FILES = "/home/emily/exports"  # a file strict data mode covers, the mode off
OSS = "/home/emily/oss-site"  # the global rules alone
OFF = "/home/emily/off"  # Latet off, strict data mode on
OPENAI = Upstream("openai", "/openai", "http://127.0.0.1:1")
ANTHROPIC = Upstream("anthropic", "/anthropic", "http://127.0.0.1:1")
GEMINI = Upstream("gemini", "/gemini", "http://127.0.0.1:1", refuses_unread=True)
BEARER = {"authorization": "Bearer sk-test"}
GPT, CLAUDE = "gpt-4.1-mini", "claude-sonnet-4-5"
CALL_ID, TOOL_ID = "call_Q7mZ2rT9xK4vB1nWcD8eF3hJ", "toolu_01QmZ2rT9xK4vB1nWcD8eF3h"
RESULT = json.dumps({"invoice": "INV-1042", "total": "4500.00"})

_ENTRIES = [
    ProjectEntry(path=WORK, data="strict"),
    ProjectEntry(path=ROWS, fields=[FieldRule(name="sku")]),
    ProjectEntry(path=FILES, data_files=["exports/**"]),
    ProjectEntry(path=OFF, data="strict", enabled=False),
]


def _config(**settings: Any) -> Config:
    return Config(**{"profile": "balanced", "ner": "off", "identity": IdentityConfig(enabled=False), **settings})


def _engine(config: Config | None = None, *, marks_on: bool = True) -> Engine:
    """An engine whose projects are those of ``config`` (by their folders alone, a server's way), its vault holding a
    strict value, an e-mail address, a phone and a card."""
    config = config or _config(projects=_ENTRIES)
    vault = Vault(ROOT_KEY, marks_on=marks_on)
    built = build(config, vault)
    built.engine.scopes = Projects(config, vault, files=False)
    _learn(built.engine, "DATA", EntityClass.STRUCT, CODE, CODE_FAKE)
    _learn(built.engine, "EMAIL", EntityClass.PII, EMAIL, EMAIL_FAKE)
    _learn(built.engine, "PHONE", EntityClass.PII, PHONE, "+39 348 8641092")
    _learn(built.engine, "CREDIT_CARD", EntityClass.PII, CARD, "4024 0071 5336 0113")
    return built.engine


def _id(engine: Engine, value: str) -> str:
    entity = engine.vault.by_original(value)
    assert entity is not None
    return entity.id


def _marked(engine: Engine, *values: str) -> None:
    """``values`` given back to an agent: marked (in memory: the vault has no store)."""
    ids = [_id(engine, value) for value in values]
    assert engine.vault.mark(ids) == ids


def _in(engine: Engine, folder: str | None, key: str = "cc:s1") -> Session:
    """A conversation, in the project of ``folder`` (None: no project, a sub-agent's or a summary's)."""
    session = engine.session(key)
    if folder is not None:
        engine.attach(session, folder)
        assert session.project_id is not None
    return session


# --- the gate --------------------------------------------------------------------------------------------------------


def test_the_step_is_closed_without_marks():
    engine = _engine()
    session = _in(engine, WORK)
    assert not engine.last_step.step_open(session)  # strict data mode, but no value given back
    _marked(engine, CODE)
    assert engine.last_step.step_open(session)
    # The applications API marks nothing and its step never runs (``Session(kept=False)``), nor where marks are off.
    assert not engine.last_step.step_open(Session("apps", kept=False))
    off = _engine(marks_on=False)
    off.vault.mark([_id(off, CODE)])
    assert not off.last_step.step_open(_in(off, WORK))


def test_closed_in_a_project_that_masks_no_structure_whose_conversation_was_shown_none():
    engine = _engine()
    _marked(engine, CODE)
    session = _in(engine, OSS)
    engine.show(session, [_id(engine, EMAIL)])  # a personal value shown: no strict one
    assert session.strict_shown == 0
    assert not engine.last_step.step_open(session)  # whatever another project masks
    # Nor with field rules that mask nothing: a field kept in clear, a secret's (its values are never marked).
    for rule in (FieldRule(name="sku", mask=False), FieldRule(name="password", secret=True)):
        other = _engine(_config(projects=[ProjectEntry(path=OSS, fields=[rule])]))
        _marked(other, CODE)
        assert not other.last_step.step_open(_in(other, OSS))


def test_open_in_a_strict_project():
    engine = _engine()
    _marked(engine, CODE)
    assert engine.last_step.step_open(_in(engine, WORK))
    # And everywhere strict data mode is on by the global rules (the profile `max` turns it on).
    strict = _engine(_config(profile="max"))
    _marked(strict, CODE)
    assert strict.last_step.step_open(_in(strict, OSS))


def test_open_in_a_project_with_a_field_rule():
    """P3: a field rule's values mask as strict data mode does (class ``STRUCT``), with the mode off; and so do a
    file's that a rule names."""
    engine = _engine()
    _marked(engine, CODE)
    assert engine.last_step.step_open(_in(engine, ROWS, "cc:rows"))
    assert engine.last_step.step_open(_in(engine, FILES, "cc:files"))


def test_open_where_the_conversation_was_shown_a_marked_class_value():
    engine = _engine()
    _marked(engine, CODE)
    session = _in(engine, OSS)
    assert not engine.last_step.step_open(session)
    engine.show(session, [_id(engine, CODE)])
    assert session.strict_shown == 1
    assert engine.last_step.step_open(session)
    engine.show(session, [_id(engine, CODE), _id(engine, EMAIL)])  # shown again, and a personal value: counted once
    assert session.strict_shown == 1


def test_open_for_a_session_with_no_project_where_any_project_is_strict():
    engine = _engine()
    _marked(engine, CODE)
    assert engine.last_step.step_open(_in(engine, None))  # a sub-agent's: strict where any project is
    plain = _engine(_config(projects=[ProjectEntry(path=OFF, data="strict", enabled=False)]))  # off: it masks nothing
    _marked(plain, CODE)
    session = _in(plain, None)
    assert not plain.last_step.step_open(session)
    # New settings that turn strict data mode on in a project open it at once; a project worked out since counts too.
    projects = plain.scopes
    assert isinstance(projects, Projects)
    projects.use(_config(projects=[ProjectEntry(path=ROWS, fields=[FieldRule(name="sku")])]), None)
    assert plain.last_step.step_open(session)
    projects.use(_config(), None)
    assert not plain.last_step.step_open(session)
    projects.use(_config(profile="max"), None)
    assert plain.last_step.step_open(session)


def test_closed_where_latet_is_off():
    engine = _engine()
    _marked(engine, CODE)
    session = _in(engine, OFF)
    engine.show(session, [_id(engine, CODE)])
    assert session.strict_shown == 1
    assert not engine.last_step.step_open(session)


def test_phones_and_cards_are_read_whatever_the_gate():
    """Phones and cards given back as digits are looked for in every project (design section 4): the gate answers for
    the other kinds alone (``GATED_KINDS``), and a phone shown opens it for none of them."""
    assert set(get_args(MarkKind)) - GATED_KINDS == {"digits"}
    engine = _engine()
    _marked(engine, PHONE, CARD)
    session = _in(engine, OSS)
    engine.show(session, [_id(engine, PHONE), _id(engine, CARD)])
    assert session.strict_shown == 0 and not engine.last_step.step_open(session)
    digits = Wanted(frozenset({"digits"}), None)
    found = engine.vault.marks.find("SMS to 393475551234, card 4539148803436467", digits)
    assert {hit.entity_id for hit in found} == {_id(engine, PHONE), _id(engine, CARD)}


# --- who asks ---------------------------------------------------------------------------------------------------------


def _request(protocol: str, **more: Any) -> tuple[Upstream, str, dict[str, str], bytes]:
    """A request of ``protocol``, its user's text and the fields ``more`` adds: its route, path, headers and body."""
    if protocol == "anthropic":
        body: dict[str, Any] = {"model": CLAUDE, "max_tokens": 10, "messages": [{"role": "user", "content": "hi"}]}
        return ANTHROPIC, "/anthropic/v1/messages", {"x-api-key": "sk-ant-api-test"}, json.dumps(body | more).encode()
    if protocol == "chat":
        body = {"model": GPT, "messages": [{"role": "user", "content": "hi"}]}
        return OPENAI, "/openai/v1/chat/completions", BEARER, json.dumps(body | more).encode()
    if protocol == "responses":
        body = {"model": GPT, "input": "hi"}
        return OPENAI, "/openai/v1/responses", BEARER, json.dumps(body | more).encode()
    body = {"contents": [{"role": "user", "parts": [{"text": "hi"}]}]}
    path = "/gemini/v1beta/models/gemini-3-pro:streamGenerateContent"
    return GEMINI, path, {"x-goog-api-key": "AIzaSyFAKE"}, json.dumps(body | more).encode()


def _mediator() -> Mediator:
    built = build(_config(), Vault(ROOT_KEY))
    return Mediator(built.engine, built.verifier)


def _prepare(mediator: Mediator, protocol: str, refused: str | None = None, **more: Any):
    upstream, path, headers, body = _request(protocol, **more)
    prepared = mediator.prepare(upstream, "POST", path, headers, body)
    assert prepared.block_reason == refused and prepared.mode == "rewrite"
    return prepared


@pytest.mark.parametrize("protocol", ["anthropic", "chat", "responses", "gemini"])
def test_numbers_back_is_true_through_the_gateway_but_for_streamed_arguments(protocol):
    mediator = _mediator()
    assert _prepare(mediator, protocol).numbers_back is True
    if protocol != "gemini":
        return
    for config in (
        {"toolConfig": {"functionCallingConfig": {"mode": "AUTO", "streamFunctionCallArguments": True}}},
        {"tool_config": {"function_calling_config": {"stream_function_call_arguments": True}}},
    ):
        assert _prepare(mediator, protocol, **config).numbers_back is False
    unasked = {"toolConfig": {"functionCallingConfig": {"streamFunctionCallArguments": False}}}
    assert _prepare(mediator, protocol, **unasked).numbers_back is True
    # A WebSocket's turn (the Responses API's): calls put numbers back there too.
    session = mediator.engine.session("ws:numbers")
    _, turn = mediator.mask_ws_frame(json.dumps({"type": "response.create", "model": GPT, "input": "hi"}), session)
    assert turn is not None and turn.block_reason is None and turn.numbers_back is True


def test_the_plugins_silence_says_no(monkeypatch):
    """The hook says whether calls put numbers back in each call; not said is no (an open Claude Code session keeps its
    old hooks after an update), as is anything but ``true``. And a scope that does not say ``unread`` reads the history
    as read, as a daemon of 0.18 did."""
    assert numbers_back({}) is False
    assert numbers_back({"numbers_back": True}) is True
    for said in (False, "true", 1, None, [True]):
        assert numbers_back({"numbers_back": said}) is False
    mediator = _mediator()
    bridge = Bridge(mediator, "token")
    calls: list[bool] = []
    masking = mediator.mask_value

    def mask_value(*args: Any, **kwargs: Any) -> Any:
        calls.append(kwargs["call"].numbers_back)
        return masking(*args, **kwargs)

    monkeypatch.setattr(mediator, "mask_value", mask_value)
    item = {"text": "hello", "kind": "user_text"}
    bridge._mask({"session": "s1", "items": [item]})
    bridge._mask({"session": "s1", "items": [item], "numbers_back": True})
    assert calls == [False, True]
    session = mediator.engine.session("cc:s1")
    bridge._scope({"session": "s1", "items": ["hello"]})
    assert session.history_unread is False
    bridge._scope({"session": "s1", "items": ["hello"], "unread": True})
    assert session.history_unread is True


def _orphans() -> dict[str, dict[str, Any]]:
    """A request of each protocol whose tool's result has no call in it: the call is in a history it did not send."""
    return {
        "anthropic": {
            "messages": [
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": TOOL_ID, "content": RESULT}]}
            ]
        },
        "chat": {"messages": [{"role": "tool", "tool_call_id": CALL_ID, "content": RESULT}]},
        "responses": {"input": [{"type": "function_call_output", "call_id": CALL_ID, "output": RESULT}]},
        "gemini": {
            "contents": [
                {"role": "user", "parts": [{"functionResponse": {"name": "invoices", "response": {"output": RESULT}}}]}
            ]
        },
    }


def _paired() -> dict[str, dict[str, Any]]:
    """The same results, each with its call."""
    call = {"id": CALL_ID, "type": "function", "function": {"name": "invoices", "arguments": "{}"}}
    return {
        "anthropic": {
            "messages": [
                {"role": "user", "content": "the invoices?"},
                {
                    "role": "assistant",
                    "content": [{"type": "tool_use", "id": TOOL_ID, "name": "invoices", "input": {}}],
                },
                {"role": "user", "content": [{"type": "tool_result", "tool_use_id": TOOL_ID, "content": RESULT}]},
            ]
        },
        "chat": {
            "messages": [
                {"role": "user", "content": "the invoices?"},
                {"role": "assistant", "content": None, "tool_calls": [call]},
                {"role": "tool", "tool_call_id": CALL_ID, "content": RESULT},
            ]
        },
        "responses": {
            "input": [
                {"role": "user", "content": "the invoices?"},
                {"type": "function_call", "call_id": CALL_ID, "name": "invoices", "arguments": "{}"},
                {"type": "function_call_output", "call_id": CALL_ID, "output": RESULT},
            ]
        },
        "gemini": {
            "contents": [
                {"role": "user", "parts": [{"text": "the invoices?"}]},
                {"role": "model", "parts": [{"functionCall": {"name": "invoices", "args": {}}}]},
                {"role": "user", "parts": [{"functionResponse": {"name": "invoices", "response": {"output": RESULT}}}]},
            ]
        },
    }


_SCANS = {
    "anthropic": anthropic.scan_request,
    "chat": openai_chat.scan_request,
    "responses": openai_responses.scan_request,
    "gemini": gemini.scan_request,
}


@pytest.mark.parametrize("protocol", ["anthropic", "chat", "responses", "gemini"])
def test_an_unknown_previous_response_id_and_an_orphan_result_set_history_unread(protocol):
    assert _SCANS[protocol](_orphans()[protocol]).orphan
    assert not _SCANS[protocol](_paired()[protocol]).orphan
    mediator = _mediator()
    paired = _prepare(mediator, protocol, **_paired()[protocol])
    assert paired.session is not None and paired.session.history_unread is False
    if protocol == "gemini":  # a response names its call by the function alone: it passes, its history unread
        orphan = _prepare(mediator, protocol, **_orphans()[protocol])
        assert orphan.session is not None and orphan.session.history_unread is True
        return
    # One that names its call by an id the request does not hold is refused before (but where it continues a
    # response): never sent, its conversation is not said unread.
    refused = _prepare(mediator, protocol, "request body refused (correlation reference)", **_orphans()[protocol])
    assert refused.session is None or refused.session.history_unread is False
    if protocol != "responses":
        return
    # A response Latet cannot name: its history is on the provider's side, never read here.
    unknown = _prepare(mediator, protocol, previous_response_id="resp_unknown", prompt_cache_key=f"pck_{'1' * 24}")
    assert unknown.session is not None and unknown.session.history_unread is True
    # One it names: its conversation, whose history Latet read, though the call of its result is in that response.
    mediator.engine.conversations.name("resp_known", "pck:known")
    output = _orphans()["responses"]
    known = _prepare(mediator, protocol, previous_response_id="resp_known", **output)
    assert known.session is not None and known.session.key == "pck:known" and known.session.history_unread is False
    # And over a WebSocket, a turn that continues a response Latet cannot name.
    session = mediator.engine.session("ws:unread")
    frame = {"type": "response.create", "model": GPT, "previous_response_id": "resp_gone", "input": "hi"}
    _, turn = mediator.mask_ws_frame(json.dumps(frame), session)
    assert turn is not None and turn.block_reason is None and session.history_unread is True


def test_a_daemons_ping_says_its_start_and_a_servers_space_says_none():
    """Fix round 1 (review Important 2): a computer's daemon holds its conversations in memory, so its ping says the
    start of its process (the same at each ping, another at its next start): the plugin scopes a session's history
    again when it changes. A space on a Latet server keeps them in Valkey, where they outlive its instances: its ping
    says none, and the plugin never asks again."""
    from starlette.testclient import TestClient

    from latet.gateway.app import GatewayConfig, OnServer, create_app

    def pings(on_server: OnServer | None = None, times: int = 2) -> list[dict[str, Any]]:
        app = create_app(GatewayConfig(mediator=_mediator(), bridge_token="bridge-token", on_server=on_server))

        async def handed(scope, receive, send):  # a server's space: the server says whose request it hands on
            if on_server is not None and scope["type"] == "http":
                scope = {**scope, "latet.identity": on_server.identity}
            await app(scope, receive, send)

        base = "http://127.0.0.1:5283" if on_server is None else on_server.url
        with TestClient(handed, base_url=base) as client:
            token = {"x-latet-token": "bridge-token"}
            answers = [client.get("/_latet/engine/v1/ping", headers=token) for _ in range(times)]
        assert all(answer.status_code == 200 for answer in answers)
        return [answer.json() for answer in answers]

    first, again = pings()
    assert re.fullmatch(r"[0-9a-f]{32}", first["started"]) and again["started"] == first["started"]
    assert set(first) == {"ok", "version", "started"}
    (restarted,) = pings(times=1)
    assert restarted["started"] != first["started"]
    for answer in pings(OnServer("https://latet.acme.lan", "u_billingcix", kind="key")):
        assert "started" not in answer and answer["ok"] is True
