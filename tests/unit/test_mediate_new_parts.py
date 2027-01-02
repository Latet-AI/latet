"""What a request carries that Latet does not know yet, through the gateway (``notes/unknown-values-design.md`` §1, §2
and §7). Each new part is read with every detector first, on the verify path and the rewrite path alike, the envelope's
new model in its path too: a finding refuses the request in every mode, and nothing of it waits. A clean request whose
parts wait for a person's approval (under ``unknown_members: ask`` any part, under ``check`` a new model) is blocked at
its decision (``outcome.finalize``) as ``body-new-parts-waiting``, 400, its agent told in Latet's words how many things
wait and where they are reviewed: never a value, a name or a command. The history keeps the code, never the value, and a
new model is recorded by its category alone. A request whose parts cannot be read in time is refused as before."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import logging
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest

from latet.config import Config, IdentityConfig
from latet.engine.build import build
from latet.engine.detectors.ner import NerDetector
from latet.engine.types import EntityClass
from latet.engine.vault import Vault
from latet.gateway import forward, mediate, model_ids, new_parts, outcome, request_profiles
from latet.gateway.app import GatewayConfig, create_app
from latet.gateway.coverage import EnvelopeProof, EnvelopeRefused, envelope_of, inventory
from latet.gateway.mediate import Mediator
from latet.gateway.new_parts import NewPart
from latet.gateway.prepared import Prepared
from latet.gateway.profile_ids import PROFILE_IDS, WS_SUFFIX, YOUR_AGENT, agent_label
from latet.gateway.recorder import Recorder
from latet.gateway.request_audit import RequestAudit
from latet.gateway.routes import DEFAULT_UPSTREAMS, Upstream
from latet.launch_carriers import CARRIERS
from latet.storage.exchanges import ExchangeStore, safe_summary

from ..conftest import ROOT_KEY
from .test_ner import PERSON, Spans
from .test_request_codex_body import CODEX_HEADERS, codex_body

WAITING = "body-new-parts-waiting"
CHATGPT = next(route for route in DEFAULT_UPSTREAMS if route.name == "chatgpt")
CODEX_PATH = "/backend-api/codex/responses"
ANTHROPIC = Upstream("anthropic", "/anthropic", "http://127.0.0.1:1")
GEMINI = Upstream("gemini", "/gemini", "http://127.0.0.1:1", refuses_unread=True)
GEMINI_HEADERS = {"x-goog-api-key": "AIzaSyFAKE", "content-type": "application/json"}
CLAUDE_CODE = {
    "authorization": "Bearer sk-ant-oat01-rc",
    "anthropic-version": "2023-06-01",
    "content-type": "application/json",
    "user-agent": "claude-cli/2.1.325 (external, cli)",
    "x-claude-code-session-id": "4f6c1a52-0d1e-4b8e-9a37-2c5e8d0b7a11",
    "x-app": "cli",
}
# Outside the vocabulary, in families Latet reads (R14): gpt-6.3-sol is in it now (model_ids' Codex 0.172.0 words).
NEW_MODEL = "gpt-6.3-nova"
NEW_GEMINI = "gemini-4-ultra"
NAME = "Zorbak Quillon"  # a person no detector finds alone: only the vault, once it learnt it, or the name model
_TIMEOUT = 5


def _mediator(mode: str = "check", *, names: tuple[str, ...] = (), ner: Any = None) -> Mediator:
    """A computer's mediator, its name model a stand-in that finds ``names`` (or ``ner``, a model; none: off), what
    Latet does not know yet read as ``mode`` says (the settings in use)."""
    model = ner if ner is not None else Spans(*((name, PERSON) for name in names)) if names else None
    extra = [NerDetector(model)] if model is not None else []
    built = build(Config(ner="off", identity=IdentityConfig(enabled=False)), Vault(ROOT_KEY), extra=extra)
    mediator = Mediator(built.engine, built.verifier)
    mediator.unknown_members = mode  # type: ignore[assignment]
    return mediator


def _effort(value: str = "ultra") -> bytes:
    body = codex_body()
    body["reasoning"]["effort"] = value
    return json.dumps(body).encode()


def _codex(**members: Any) -> bytes:
    return json.dumps(codex_body() | members).encode()


def _gemini_body() -> bytes:
    return json.dumps({"contents": [{"role": "user", "parts": [{"text": "hello"}]}]}).encode()


def _claude_code(**members: Any) -> bytes:
    block = {"type": "text", "text": "write the release notes"}
    body = {"model": "claude-sonnet-4-5", "max_tokens": 64, "messages": [{"role": "user", "content": [block]}]}
    return json.dumps(body | members).encode()


@dataclasses.dataclass
class _Decided:
    decision: outcome.SendDecision
    prepared: Prepared
    envelope: Any
    admission: request_profiles.Admission


def _decided(
    mediator: Mediator, upstream: Upstream, path: str, headers: dict[str, str], body: bytes, method: str = "POST"
) -> _Decided:
    """``body`` to ``upstream`` admitted, prepared and decided as the forwarder decides it: its admission under the
    settings' way, its envelope's new parts handed to its preparation, its decision under its own way."""
    scope = {
        "type": "http", "method": method, "path": path, "raw_path": path.encode(), "query_string": b"",
        "headers": [(k.encode("latin-1"), v.encode("latin-1")) for k, v in headers.items()],
    }  # fmt: skip
    envelope = envelope_of(scope, "http", upstream.name, body)
    admission = request_profiles.admit(inventory(envelope), upstream, unknown_members=mediator.unknown_members)
    prepared = mediator.prepare_http(
        upstream, method, path, {k.lower(): v for k, v in headers.items()}, body, admission.checked,
        len(admission.inventory.entries), envelope_parts=admission.new_parts,
    )  # fmt: skip
    proof = EnvelopeProof(
        envelope, len(admission.inventory.entries), admission.profile.id, admission.treatments, admission.headers,
        upstream.target(path, ""), admission.checked, admission.removed, admission.inventory.limits.header_occurrences,
        admission.inventory.limits.header_bytes, (), admission.rules,
    )  # fmt: skip
    decision = outcome.finalize(
        prepared, envelope, outcome.policy_for(prepared), outcome.response_plan(prepared), envelope_proof=proof
    )
    return _Decided(decision, prepared, envelope, admission)


def _codex_decided(mediator: Mediator, body: bytes) -> _Decided:
    return _decided(mediator, CHATGPT, CODEX_PATH, CODEX_HEADERS, body)


def _waits(found: _Decided, count: int) -> None:
    """Its decision blocks it as waiting, ``count`` things counted, its agent named by no profile (Ruling R23)."""
    assert isinstance(found.decision, outcome.Block), found.decision
    assert (found.decision.code, found.decision.status) == (WAITING, 400), found.decision
    assert found.decision.reason == forward.waiting_words(YOUR_AGENT, count, security=False)
    assert found.prepared.block_reason is None  # clean: what refuses it is its decision alone
    with pytest.raises(outcome.NotSendable) as refused:
        outcome.sendable(found.decision, found.prepared, found.envelope)
    assert refused.value.code == "block"


def _passes(found: _Decided) -> None:
    assert isinstance(found.decision, outcome.Forward | outcome.Pass), found.decision


# --- a clean request waits --------------------------------------------------------------------------------------------


def test_a_clean_new_value_waits():
    """Under ``ask``, Codex's new reasoning effort: read, found clean, and the request blocked at its decision as
    waiting (400), its agent told so in Latet's words, named by no profile; under ``check`` the same request leaves."""
    mediator = _mediator("ask")
    try:
        found = _codex_decided(mediator, _effort())
        _waits(found, 1)
        assert found.prepared.new_parts == (
            NewPart("value", "/reasoning/effort", "", "string", "ultra", 5, "responses.reasoning.effort"),
        )
        mediator.unknown_members = "check"
        _passes(_codex_decided(mediator, _effort()))
    finally:
        mediator.close()


def test_a_clean_new_value_is_never_sent_and_its_agent_is_told_the_waiting_words():
    from .test_request_coverage import counts, gateway

    with gateway(upstream=CHATGPT) as (client, transport, made, mediator):
        mediator.unknown_members = "ask"
        response = client.post(CODEX_PATH, content=_effort(), headers=CODEX_HEADERS)
        assert response.status_code == 400 and transport.sent == [] and counts(made)[1] == 0
        # Unlaunched, on ChatGPT's Codex backend, which more than one agent calls: it names no agent.
        said = response.json()["error"]["message"]
        assert said == forward.waiting_words(YOUR_AGENT, 1, security=False)
        assert said.startswith("Latet stopped this request: your agent sent 1 thing this version of Latet")
        mediator.unknown_members = "check"
        response = client.post(CODEX_PATH, content=_effort(), headers=CODEX_HEADERS)
        assert response.status_code == 200 and len(transport.sent) == 1


def test_each_part_that_waits_is_counted():
    """Under ``ask`` every part waits: a new value, a new member's leaves and a new model, each once."""
    mediator = _mediator("ask")
    try:
        body: dict[str, Any] = {**codex_body(), "model": NEW_MODEL, "hint": {"a": "x", "b": 2}}
        body["reasoning"]["effort"] = "ultra"
        found = _codex_decided(mediator, json.dumps(body).encode())
        _waits(found, 4)
        assert sorted(part.kind for part in found.prepared.new_parts) == ["member", "member", "model", "value"]
    finally:
        mediator.close()


# --- a finding refuses, and nothing waits -----------------------------------------------------------------------------


@pytest.mark.parametrize("agent", ["codex", "claude-code"])
def test_a_new_value_with_a_finding_is_refused_not_waiting(agent):
    """A new member holding a value the vault learnt is refused by that finding under ``ask``, on a request Latet
    rewrites (Codex) as on one it only checks (Claude Code): the parts' texts are read with every detector before any
    of them waits, and no part of it waits."""
    mediator = _mediator("ask")
    mediator.engine.vault.intern("PERSON", EntityClass.PII, NAME)
    try:
        member = {"x_note": {"ask": f"ask {NAME} before merging"}}
        if agent == "codex":
            found = _codex_decided(mediator, _codex(**member))
        else:
            found = _decided(mediator, ANTHROPIC, "/anthropic/v1/messages", CLAUDE_CODE, _claude_code(**member))
        assert isinstance(found.decision, outcome.Block)
        assert found.decision.code == "refused" and found.decision.code != WAITING
        assert found.decision.reason.startswith("sensitive values would leave in clear: PERSON[")
        assert NAME not in found.decision.reason
    finally:
        mediator.close()


def test_a_new_model_in_the_path_is_read_with_every_detector():
    """The envelope's new model is read as the walk's parts are, with the full detection (the vault included), never
    only by the launch-key screen: a value the vault learnt in it refuses the request as the envelope's finding."""
    mediator = _mediator("check")
    mediator.engine.vault.intern("PROJECT", EntityClass.PII, NEW_GEMINI)
    try:
        path = f"/gemini/v1beta/models/{NEW_GEMINI}:generateContent"
        found = _decided(mediator, GEMINI, path, GEMINI_HEADERS, _gemini_body())
        assert isinstance(found.decision, outcome.Block) and found.decision.code == "envelope-sensitive"
        bodyless = _decided(mediator, GEMINI, f"/gemini/v1beta/models/{NEW_GEMINI}", GEMINI_HEADERS, b"", "GET")
        assert isinstance(bodyless.decision, outcome.Block) and bodyless.decision.code == "envelope-sensitive"
    finally:
        mediator.close()


# --- a new model waits under check too --------------------------------------------------------------------------------


def test_a_new_model_waits_under_check():
    """§2: a new model asks under ``check`` too, in the body as in the path (a call with a body or without one), while a
    new value alone passes there, read by the new rule; with both, only the model waits."""
    mediator = _mediator("check")
    try:
        _waits(_codex_decided(mediator, _codex(model=NEW_MODEL)), 1)
        path = f"/gemini/v1beta/models/{NEW_GEMINI}"
        _waits(_decided(mediator, GEMINI, path + ":generateContent", GEMINI_HEADERS, _gemini_body()), 1)
        bodyless = _decided(mediator, GEMINI, path, GEMINI_HEADERS, b"", "GET")
        _waits(bodyless, 1)
        assert [part.place for part in bodyless.prepared.new_parts] == ["path"]
        _passes(_codex_decided(mediator, _effort()))
        body: dict[str, Any] = {**codex_body(), "model": NEW_MODEL}
        body["reasoning"]["effort"] = "ultra"
        _waits(_codex_decided(mediator, json.dumps(body).encode()), 1)
        _passes(_decided(mediator, GEMINI, "/gemini/v1beta/models/gemini-2.5-flash", GEMINI_HEADERS, b"", "GET"))
    finally:
        mediator.close()


def test_an_envelope_s_new_model_waits_on_a_path_that_never_carries_its_body_s_parts(monkeypatch):
    """Ruling R49 (3), fail closed: a request's parts hold its envelope's from its preparation on, not from ``carry``
    alone, so a path that skipped ``carry`` (none does today) still keeps a new model in its path waiting for a card,
    never sent with no approval."""
    part = NewPart("model", "path", "", "string", NEW_GEMINI, 14, "path.google")
    held = Prepared(mediate.VERIFY, None, b"", unknown_members="check", envelope_parts=(part,))
    assert held.new_parts == (part,) and held.waiting() == (part,)
    held.carry(())
    assert held.new_parts == (part,)  # carrying the body's after it keeps the envelope's first, once
    monkeypatch.setattr(Prepared, "carry", lambda self, parts, examples=None: None)  # a path that skips it
    mediator = _mediator("check")
    try:
        path = f"/gemini/v1beta/models/{NEW_GEMINI}:generateContent"
        _waits(_decided(mediator, GEMINI, path, GEMINI_HEADERS, _gemini_body()), 1)
    finally:
        mediator.close()


def test_an_envelope_s_new_model_is_recorded_by_its_category_alone_from_its_preparation_on():
    """Design §1, as ``carry`` does: a request whose envelope carries a new model holds no model name from its
    preparation on, so that a path that never carries its body's parts (none does today) records the new model by its
    category alone, never by the name the client chose. Envelope parts with no new model leave the name as it was."""
    part = NewPart("model", "path", "", "string", NEW_GEMINI, 14, "path.google")
    held = Prepared(mediate.VERIFY, None, b"", model=NEW_GEMINI, unknown_members="check", envelope_parts=(part,))
    assert held.new_parts == (part,) and held.model is None
    value = NewPart("value", "/reasoning/effort", "", "string", "ultra", 5, "responses.reasoning.effort")
    kept = Prepared(mediate.VERIFY, None, b"", model="gpt-5.4", unknown_members="ask", envelope_parts=(value,))
    assert kept.new_parts == (value,) and kept.model == "gpt-5.4"
    kept.carry((part,))
    assert kept.model is None  # carrying a new model after it: by its category alone, as before


def test_a_bodyless_call_reads_its_project_s_way():
    """A call with no body is decided under its project's way too, once its launch names the project: a project's
    ``refuse`` refuses its envelope's new model as ``envelope-new-model``, never as waiting."""
    from latet.engine.pipeline import RequestScope, request_scope
    from latet.engine.session import Scope

    mediator = _mediator("check")
    try:
        stricter = Scope("shop", "shop", mediator.engine.masker, unknown_members="refuse")

        def launched(self: Any, launch: Any, session: Any, claimed: Any, **_: Any) -> tuple[None, bool]:
            selected = request_scope.get()
            assert selected is not None
            selected.scope, selected.project, selected.binding = stricter, "shop", "trusted"
            return None, False

        launch = cast(Any, SimpleNamespace(presented="a launch key"))  # a launch its key presented
        token = request_scope.set(RequestScope())
        try:
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(Mediator, "_launch_scope", launched)
                prepared = mediator.prepare_http(
                    GEMINI, "GET", f"/gemini/v1beta/models/{NEW_GEMINI}", {}, b"", (), launch=launch,
                    envelope_parts=(NewPart("model", "path", "", "string", NEW_GEMINI, 14, "path.google"),),
                )  # fmt: skip
        finally:
            request_scope.reset(token)
        assert (prepared.unknown_members, prepared.envelope_refusal) == ("refuse", "envelope-new-model")
        assert prepared.block_reason == "request envelope refused (envelope-new-model)"
    finally:
        mediator.close()


def test_a_bodyless_call_s_new_model_is_read_by_its_project_s_rules():
    """A call with no body has no conversation to give its project's rules: once its launch named the project, the new
    model in its path is read by that project's rules as well as the global ones (design §1), so that a term of the
    project's own that finds the name refuses it as the envelope's finding, never leaving it to wait for a card. The
    same call with no launch is read by the global rules, which do not find it, and waits."""
    from latet.config import TermConfig
    from latet.engine.pipeline import RequestScope, request_scope
    from latet.engine.session import Scope

    mediator = _mediator("check")
    try:
        rules = build(
            Config(ner="off", identity=IdentityConfig(enabled=False), terms=[TermConfig(value=NEW_GEMINI)]),
            mediator.engine.vault,
        )
        shop = Scope("shop", "shop", rules.engine.masker)
        part = NewPart("model", "path", "", "string", NEW_GEMINI, 14, "path.google")
        path = f"/gemini/v1beta/models/{NEW_GEMINI}"

        def launched(self: Any, launch: Any, session: Any, claimed: Any, **_: Any) -> tuple[None, bool]:
            selected = request_scope.get()
            assert selected is not None
            selected.scope, selected.project, selected.binding, selected.session = shop, "shop", "trusted", None
            return None, False

        found = {}
        for named in (True, False):
            token = request_scope.set(RequestScope())
            try:
                with pytest.MonkeyPatch.context() as patch:
                    patch.setattr(Mediator, "_launch_scope", launched)
                    launch = cast(Any, SimpleNamespace(presented="a launch key")) if named else None
                    prepared = mediator.prepare_http(
                        GEMINI, "GET", path, {}, b"", (), launch=launch, envelope_parts=(part,)
                    )
            finally:
                request_scope.reset(token)
            found[named] = (prepared.block_reason, prepared.envelope_refusal)
        assert found == {
            True: ("request envelope refused (envelope-sensitive)", "envelope-sensitive"),
            False: (None, None),
        }
    finally:
        mediator.close()


def test_a_project_s_refuse_after_a_final_check_run_again_refuses_the_envelope_s_new_model():
    """A project moved to ``refuse`` while its request waited for a reviewer: its final check, run again under the
    stricter way, leaves the new model its envelope's admission read under ``check``; its decision refuses it as its
    admission refuses one under ``refuse``, never sending it."""
    from latet.engine.session import Scope

    mediator = _mediator("check")
    try:
        path = f"/gemini/v1beta/models/{NEW_GEMINI}:generateContent"
        found = _decided(mediator, GEMINI, path, GEMINI_HEADERS, _gemini_body())
        _waits(found, 1)
        again = mediator.prepare_http(
            GEMINI, "POST", path, dict(GEMINI_HEADERS), found.envelope.body, found.admission.checked,
            len(found.admission.inventory.entries), envelope_parts=found.admission.new_parts,
        )  # fmt: skip
        assert again.block_reason is None and again.unknown_members == "check"
        stricter = Scope("shop", "shop", mediator.engine.masker, unknown_members="refuse")
        with pytest.MonkeyPatch.context() as patch:  # its project moved to refuse while a reviewer read it
            patch.setattr(mediator.engine, "scope", lambda session: stricter)
            mediator._check(again)  # as a reviewer's change runs it again, in its worker
        again.freeze_inputs()
        assert again.unknown_members == "refuse" and again.block_reason is None
        assert again.new_parts == found.admission.new_parts
        proof = EnvelopeProof(
            found.envelope, len(found.admission.inventory.entries), found.admission.profile.id,
            found.admission.treatments, found.admission.headers, GEMINI.target(path, ""), found.admission.checked,
            found.admission.removed,
        )  # fmt: skip
        decision = outcome.finalize(
            again, found.envelope, outcome.policy_for(again), outcome.response_plan(again), envelope_proof=proof
        )
        assert isinstance(decision, outcome.Block)
        assert (decision.code, decision.reason) == (
            "envelope-new-model",
            "request envelope refused (envelope-new-model)",
        )
    finally:
        mediator.close()


# --- D6's strings under ask -------------------------------------------------------------------------------------------


def _local_model() -> Any:
    """The local name model, only where ``LATET_NER_MODEL_DIR`` names it (never looked for elsewhere)."""
    from latet.engine.detectors.ner import OnnxTokenModel, runtime_available

    configured = os.environ.get("LATET_NER_MODEL_DIR")
    directory = Path(configured) if configured else None
    if directory is None or not (directory / "onnx" / "model_quantized.onnx").is_file() or not runtime_available():
        pytest.skip("local NER model not given (LATET_NER_MODEL_DIR)")
    model = OnnxTokenModel(directory)
    assert model.wait_ready(), model.error
    return model


@pytest.mark.parametrize("model", ["stand-in", "local"])
def test_d6_strings_under_ask_get_the_full_detection(model):
    """D6's string case on a request Latet only checks (Claude Code's): under ``ask`` a part, its text read with the
    name model as the new rule reads it, so a person's name stops it; under ``check`` it passes "checked only", as in
    0.15, where the name model never stops a checked-only text."""
    ner = Spans(("Mario Rossi", PERSON)) if model == "stand-in" else _local_model()
    body = _claude_code(context_hint="Mario Rossi works on it")
    for mode in ("ask", "check"):
        mediator = _mediator(mode, ner=ner)
        try:
            prepared = mediator.prepare(ANTHROPIC, "POST", "/anthropic/v1/messages", CLAUDE_CODE, body)
            if mode == "ask":
                assert prepared.block_reason is not None and "PERSON[11]" in prepared.block_reason
                assert [part.place for part in prepared.new_parts] == ["/context_hint"]
            else:
                assert prepared.block_reason is None and "checked only" in prepared.body_rules
                assert prepared.new_parts == ()
        finally:
            mediator.close()


def test_a_waiting_request_is_never_recorded_as_sent_in_its_conversation():
    """A request Latet only checks that waits is not sent: its texts are not kept as sent in its conversation, so that
    a value the vault learns before it is sent again stops it, never passing as sent before."""
    mediator = _mediator("ask")
    try:
        body = _claude_code(x_note={"ask": f"ask {NAME} before merging"})
        first = _decided(mediator, ANTHROPIC, "/anthropic/v1/messages", CLAUDE_CODE, body)
        _waits(first, 1)
        mediator.engine.vault.intern("PERSON", EntityClass.PII, NAME)
        again = _decided(mediator, ANTHROPIC, "/anthropic/v1/messages", CLAUDE_CODE, body)
        assert isinstance(again.decision, outcome.Block) and again.decision.code == "refused"
        assert "sent before in this conversation" not in again.prepared.body_rules
    finally:
        mediator.close()


# --- the words --------------------------------------------------------------------------------------------------------


def test_the_waiting_words_name_no_value_and_no_command():
    one = forward.waiting_words("Codex", 1, security=False)
    assert one == (
        "Latet stopped this request: Codex sent 1 thing this version of Latet does not know yet, and nothing was "
        "sent. You can review it in Latet's dashboard, under Approvals."
    )
    two = forward.waiting_words("Claude Code", 2, security=True)
    assert two == (
        "Latet stopped this request: Claude Code sent 2 things this version of Latet does not know yet, and nothing "
        "was sent. Your security team reviews them; you can retry once they approve."
    )
    three = forward.waiting_words(YOUR_AGENT, 3, security=False)
    assert three == (
        "Latet stopped this request: your agent sent 3 things this version of Latet does not know yet, and nothing "
        "was sent. You can review them in Latet's dashboard, under Approvals."
    )
    for words in (one, two, three):
        assert "ultra" not in words and "`" not in words and "latet " not in words
        assert "Nothing was sent" not in words  # no ``stopped`` suffix: it says it itself
    from .test_request_coverage import gateway

    with gateway(upstream=CHATGPT) as (client, _transport, _made, mediator):
        mediator.unknown_members = "ask"
        response = client.post(CODEX_PATH, content=_effort(), headers=CODEX_HEADERS)
        assert response.status_code == 400
        assert "ultra" not in response.text and "`" not in response.text and "latet " not in response.text


def test_the_agent_is_named_by_its_launch_never_by_its_profile():
    """Ruling R23: the words name the agent only where Latet knows it from the request itself, the `latet <agent>`
    launch it came through; a profile's family never names one, since several agents call each (Anthropic's API,
    Bedrock, Vertex, ChatGPT's Codex backend, the Gemini API, OpenAI's, Azure's, Foundry's). A launch records its
    folder alone today, so the decision passes no launch's agent and every request is told "Your agent"."""
    assert agent_label("chatgpt.codex.responses.1") == YOUR_AGENT  # unlaunched, on the Codex backend
    assert agent_label("chatgpt.codex.responses.1", launched="codex") == "Codex"  # a launched Codex request
    assert agent_label("openai.responses.1" + WS_SUFFIX, launched="codex") == "Codex"  # its own provider, a socket
    for profile in sorted(PROFILE_IDS):
        assert agent_label(profile) == YOUR_AGENT and agent_label(profile + WS_SUFFIX) == YOUR_AGENT
    assert {carrier.agent: agent_label("openai.chat.1", launched=carrier.agent) for carrier in CARRIERS} == {
        "claude-code": "Claude Code", "codex": "Codex", "opencode": "OpenCode", "gemini-cli": "Gemini CLI",
        "copilot": "Copilot CLI",
    }  # fmt: skip
    assert agent_label("anthropic.messages.1", launched="hermes") == YOUR_AGENT  # no launcher of its own
    for profile in ("", "chatgpt.codex.responses.2", "x" * 200, "anthropic.messages.1 "):
        assert agent_label(profile, launched="codex") == YOUR_AGENT  # no built-in profile admitted it


async def test_the_error_frame_carries_the_same_words():
    """Over a WebSocket, a ``response.create`` with a new value under ``ask`` is answered an error frame with the very
    words a request over HTTP gets, nothing of it sent upstream."""
    from .test_request_outcomes import _mediator as relay_mediator
    from .test_request_ws_coverage import socket_case

    mediator = relay_mediator()
    mediator.unknown_members = "ask"
    try:
        async with socket_case(mediator=mediator) as case:
            frame = {"type": "response.create", "model": "m", "input": "hello", "reasoning": {"effort": "ultra"}}
            event = await case.frame(json.dumps(frame))
            words = forward.waiting_words(YOUR_AGENT, 1, security=False)
            assert event == {"type": "error", "error": {"type": "latet_blocked", "message": words}}
            assert case.sent == []
            del frame["reasoning"]
            assert (await case.frame(json.dumps(frame)))["type"] == "response.created"  # the socket stays open
    finally:
        mediator.close()


# --- the history, the audit and the logs ------------------------------------------------------------------------------


@contextlib.contextmanager
def _sinks(tmp_path: Path, mode: str) -> Iterator[tuple[Mediator, Recorder, ExchangeStore]]:
    mediator = _mediator(mode)
    store = ExchangeStore(tmp_path / "exchanges.db", ROOT_KEY)
    recorder = Recorder(store, engine=mediator.engine, history="full")
    with contextlib.ExitStack() as cleanup:
        cleanup.callback(mediator.bridge_executor.shutdown, wait=True)
        cleanup.callback(mediator.executor.shutdown, wait=True)
        cleanup.callback(mediator.close)
        cleanup.callback(store.close)
        cleanup.callback(recorder.close)
        yield mediator, recorder, store


async def _through(tmp_path: Path, body: bytes, mode: str) -> tuple[httpx.Response, list[Any], dict, dict, list[str]]:
    """Codex's request through the real local gateway, recorder, store and request audit: the answer, what reached the
    provider, the history's row and detail of it, and the audit's entries."""
    sent: list[httpx.Request] = []

    def provider(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, headers={"content-type": "application/json"}, content=b"{}")

    audit = RequestAudit()
    with _sinks(tmp_path, mode) as (mediator, recorder, store):
        app = create_app(
            GatewayConfig(
                mediator=mediator,
                recorder=recorder,
                bridge_token="new-parts-bridge-token",
                fixed_routes=[CHATGPT],
                client=lambda: httpx.AsyncClient(transport=httpx.MockTransport(provider), trust_env=False),
                request_audit=audit,
            )
        )
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:5283") as client,
        ):
            response = await asyncio.wait_for(client.post(CODEX_PATH, headers=CODEX_HEADERS, content=body), _TIMEOUT)
        assert recorder.drain(_TIMEOUT)
        [row] = store.list()[0]
        detail = store.detail(row["id"])
    audited = [str(entry.payload) for entry in audit._events.values()]
    audit.close()
    assert detail is not None
    return response, sent, row, detail, audited


async def test_the_history_keeps_the_code_never_the_value(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    response, sent, row, detail, audited = await _through(tmp_path, _effort(), "ask")
    assert response.status_code == 400 and sent == []
    assert row["block_reason"] == WAITING and "blocked" in row["flags"] and row["unknown_members"] == "ask"
    assert row["profile"] == "chatgpt.codex.responses.1" and audited
    kept = json.dumps([row, detail]) + caplog.text + "".join(audited)
    assert "ultra" not in kept


async def test_a_new_model_is_recorded_by_its_category(tmp_path, caplog):
    """A new model, which waits under ``check``: the history keeps the waiting code and no model, its name nowhere in
    the row, its detail, the audit or the log; ``model_ids`` and the history's model grammar read it as before."""
    caplog.set_level(logging.DEBUG)
    response, sent, row, detail, audited = await _through(tmp_path, _codex(model=NEW_MODEL), "check")
    assert response.status_code == 400 and sent == []
    assert row["block_reason"] == WAITING and row["model"] is None
    assert NEW_MODEL not in json.dumps([row, detail]) + caplog.text + "".join(audited)
    assert safe_summary({"model": NEW_MODEL})["model"] is None and safe_summary({"model": "gpt-6.3-sol"})["model"]
    assert not model_ids.body_model("responses", "chatgpt", NEW_MODEL) and model_ids.OPENAI.fullmatch("gpt-6.3-sol")


def test_the_waiting_code_is_in_every_table():
    from latet.gateway import body_coverage, coverage, request_audit

    assert WAITING in body_coverage._SAFE_CODES and coverage.ENVELOPE_STATUSES[WAITING] == 400
    assert WAITING in outcome.BLOCK_CODES
    number = request_audit._REASON_CODES[WAITING]
    assert number == 25 and list(request_audit._REASON_CODES.values()).count(number) == 1


# --- read in time, or refused as before -------------------------------------------------------------------------------


def test_unread_in_time_is_refused_as_today(monkeypatch):
    """The name model reads a request's new parts in the time masking gives a document: past it, the request is refused
    as before the rule (it fails closed), under ``ask`` as under ``check``, never waiting; the envelope's new model as
    an envelope's resource was."""
    monkeypatch.setattr(mediate, "DOCUMENT_READ_SECONDS", -1.0)
    for mode in ("check", "ask"):
        mediator = _mediator(mode, names=(NAME,))
        try:
            found = _codex_decided(mediator, _codex(x_note={"mode": "compact"}))
            assert isinstance(found.decision, outcome.Block) and found.decision.code != WAITING
            assert found.prepared.envelope_refusal == "body-unknown-member"
            assert found.prepared.block_reason == "request body refused (unknown member in top-level)"
            path = f"/gemini/v1beta/models/{NEW_GEMINI}:generateContent"
            refused = _decided(mediator, GEMINI, path, GEMINI_HEADERS, _gemini_body())
            assert isinstance(refused.decision, outcome.Block) and refused.decision.code == "envelope-resource"
        finally:
            mediator.close()


# --- judged again at the send -----------------------------------------------------------------------------------------


def test_a_new_part_the_request_was_not_prepared_with_is_refused():
    """``Forwarder._judged`` reads its envelope again at its send: a part that reading carries and its preparation did
    not (a request_resources row removed meanwhile) was neither read nor decided, and is refused as a new model in the
    path is under ``refuse``; the parts it was prepared with pass on to its decision."""
    part = NewPart("model", "path", "", "string", NEW_GEMINI, 14, "path.google")
    prepared = Prepared(mediate.VERIFY, None, b"")
    assert forward._newly_new(SimpleNamespace(new_parts=()), prepared) is None
    refused = forward._newly_new(SimpleNamespace(new_parts=(part,)), prepared)
    assert isinstance(refused, EnvelopeRefused) and refused.code == "envelope-new-model"
    prepared.envelope_parts = (part,)
    assert forward._newly_new(SimpleNamespace(new_parts=(part,)), prepared) is None
    other = dataclasses.replace(part, shown="gemini-5-ultra", length=14)
    assert forward._newly_new(SimpleNamespace(new_parts=(other,)), prepared) is not None


def test_a_row_removed_before_the_decision_refuses_the_model_it_admitted(monkeypatch):
    """Through the gateway: a Gemini call whose model a request_resources row admitted, sent under a header exception;
    the row removed on another instance before its decision, the reading made then names the model a new part its
    preparation never read, and the request is refused as ``envelope-new-model``, nothing sent."""
    from datetime import timedelta

    from latet.config import RequestException

    from .test_request_transport import _gateway

    holder: dict[str, Any] = {}
    reads: list[int] = []
    path = f"/gemini/v1beta/models/{NEW_GEMINI}:generateContent"

    async def fresh() -> tuple[datetime, bool]:
        reads.append(1)
        if len(reads) == 2:  # the reading at the decision: the row is gone
            routes = holder["gateway"].config.routes
            current = routes.match(path)
            routes.use([dataclasses.replace(current, envelope_expected=frozenset())])
            return datetime.now(UTC), True
        return datetime.now(UTC), False

    exception = RequestException.model_validate(
        {
            "destination": "gemini",
            "profile": "gemini.v1beta.generateContent.1",
            "components": [{"kind": "header", "name": "x-team-key", "role": "credential"}],
            "reason": "destination-credential",
            "id": "x0123456789",
            "granted": datetime.now(UTC) - timedelta(days=1),
            "revision": request_profiles.REVISION,
        }
    )
    route = Upstream("gemini", "/gemini", "http://127.0.0.1:1", envelope_expected=frozenset({("model", NEW_GEMINI)}))
    gateway = holder["gateway"] = _gateway(
        _mediator("check"), upstreams=[route], request_exceptions=(exception,), exception_fresh=fresh
    )
    with gateway.client as http:
        answered = http.post(path, content=_gemini_body(), headers={**GEMINI_HEADERS, "x-team-key": "team-0001"})
    assert len(reads) == 2, answered.text
    assert answered.status_code == 400 and "(envelope-new-model)" in answered.text, answered.text
    assert gateway.transport.sent == [] and NEW_GEMINI not in answered.text


def test_the_parts_carry_no_client_text_in_their_carriers_reprs():
    mediator = _mediator("ask")
    try:
        found = _codex_decided(mediator, _effort())
        assert "ultra" not in repr(found.decision) and "ultra" not in repr(found.prepared.new_parts)
        fields = {field.name: field for field in dataclasses.fields(Prepared)}
        assert not fields["new_parts"].repr and not fields["envelope_parts"].repr
    finally:
        mediator.close()


def test_waiting_reads_the_mode():
    model = NewPart("model", "/model", "", "string", NEW_MODEL, 12, "model.openai")
    value = NewPart("value", "/reasoning/effort", "", "string", "ultra", 5, "responses.reasoning.effort")
    assert new_parts.waiting("ask", (value, model)) == (value, model)
    assert new_parts.waiting("check", (value, model)) == (model,)
    assert new_parts.waiting("check", (value,)) == ()
    assert new_parts.waiting("refuse", (value, model)) == ()


def test_a_waiting_request_is_read_by_no_reviewer(monkeypatch):
    """A request that will wait is shown to no reviewer, neither the local reviewer nor you: nothing of it leaves."""
    mediator = _mediator("ask")
    try:
        found = _codex_decided(mediator, _effort())
        assert found.prepared.waiting()
        asked: list[Any] = []
        monkeypatch.setattr(mediator, "review_config", lambda session: asked.append(session) or object())
        monkeypatch.setattr(mediator, "live_config", lambda session: asked.append(session) or object())
        again = mediator.prepare_http(
            CHATGPT, "POST", CODEX_PATH, {k.lower(): v for k, v in CODEX_HEADERS.items()}, _effort(),
            found.admission.checked, len(found.admission.inventory.entries),
        )  # fmt: skip
        assert asyncio.run(mediator.review_prepared(again)) is again
        assert asyncio.run(mediator.live_prepared(again, "codex")) is again
        assert asked == []
    finally:
        mediator.close()
