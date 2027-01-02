"""A ``key=value`` pair alone on its line whose key a field rule of yours names: masked in what reaches the provider,
whatever the protocol, the place in the request and the layer the rule comes from, masked by the Claude Code plugin's
bridge, and stopped by the final check where it is left in clear.

Pairs are read in runs of two or more, so that a sentence holding an ``=`` is not taken for data. Up to 0.18.1 a pair
alone was never read: under a secret rule for ``pin``, a tool's output of the one line ``pin=<value>`` reached the
provider as it was written, and the final check, which reads with the same detectors, let it out. A pair alone that no
rule names stays unread."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

from latet.bridge.api import Bridge
from latet.config import Config, FieldRule, IdentityConfig, ProjectSettings
from latet.engine.build import Built, build
from latet.engine.types import EntityClass, SlotKind
from latet.engine.vault import Vault
from latet.gateway.app import GatewayConfig, create_app
from latet.gateway.mediate import REWRITE, Mediator
from latet.gateway.prepared import Prepared
from latet.gateway.routes import Upstream
from latet.projects import effective_config

from ..conftest import ROOT_KEY
from ..request_recorder import RecordingClient, RecordingTransport
from .test_checked_path import _checked, _claude_code
from .test_request_transport import _Answer
from .test_what_leaves import CALL_ID, CLAUDE, GPT, STOPPED, TOOL_ID

PIN = "580274"
SECRET_PIN = FieldRule(name="pin", secret=True)
SESSION = "0d6e2b7a-5c41-4f38-9a2e-7b1c3d5e9f60"
OPENAI = Upstream("openai", "/openai", "https://api.openai.com")
ANTHROPIC = Upstream("anthropic", "/anthropic", "https://api.anthropic.com")
GEMINI = Upstream("gemini", "/gemini", "https://generativelanguage.googleapis.com", refuses_unread=True)
JSON = {"content-type": "application/json"}
KEYS = {
    "openai": {"authorization": "Bearer sk-test", "content-type": "application/json"},
    "anthropic": {"x-api-key": "test", "content-type": "application/json"},
    "gemini": {"x-goog-api-key": "AIzaSyFAKE", "content-type": "application/json"},
}


def _settings(*rules: FieldRule, **more: Any) -> Config:
    return Config(identity=IdentityConfig(enabled=False), fields=list(rules), **more)


def _mediator(config: Config) -> Mediator:
    built = build(config, Vault(ROOT_KEY))
    return Mediator(built.engine, built.verifier)


@dataclass(frozen=True)
class Texts:
    """What a request carries in each place a test writes a pair in: the person's message, the model's call to the
    shell (its command) and the shell's answer."""

    user: str = "Check the badge printer."
    call: str = "lpstat -p"
    result: str = "printer idle"


def _chat(texts: Texts) -> dict[str, Any]:
    arguments = json.dumps({"command": texts.call})
    call = {"id": CALL_ID, "type": "function", "function": {"name": "shell", "arguments": arguments}}
    messages = [
        {"role": "user", "content": texts.user},
        {"role": "assistant", "content": None, "tool_calls": [call]},
        {"role": "tool", "tool_call_id": CALL_ID, "content": texts.result},
    ]
    return {"model": GPT, "messages": messages}


def _responses(texts: Texts) -> dict[str, Any]:
    arguments = json.dumps({"command": texts.call})
    items = [
        {"role": "user", "content": texts.user},
        {"type": "function_call", "call_id": CALL_ID, "name": "shell", "arguments": arguments},
        {"type": "function_call_output", "call_id": CALL_ID, "output": texts.result},
    ]
    return {"model": GPT, "input": items}


def _anthropic(texts: Texts) -> dict[str, Any]:
    call = {"type": "tool_use", "id": TOOL_ID, "name": "shell", "input": {"command": texts.call}}
    answer = {"type": "tool_result", "tool_use_id": TOOL_ID, "content": texts.result}
    messages = [
        {"role": "user", "content": texts.user},
        {"role": "assistant", "content": [call]},
        {"role": "user", "content": [answer]},
    ]
    return {"model": CLAUDE, "max_tokens": 64, "messages": messages}


def _gemini(texts: Texts) -> dict[str, Any]:
    call = {"functionCall": {"name": "shell", "args": {"command": texts.call}}}
    answer = {"functionResponse": {"name": "shell", "response": {"output": texts.result}}}
    contents = [
        {"role": "user", "parts": [{"text": texts.user}]},
        {"role": "model", "parts": [call]},
        {"role": "user", "parts": [answer]},
    ]
    return {"contents": contents}


def _request(protocol: str, texts: Texts, *, streamed: bool = False) -> tuple[Upstream, str, bytes]:
    """The upstream, the path and the body of a request of ``protocol`` carrying ``texts``, asking for its answer
    streamed or whole (Gemini by its method, the others by ``stream``)."""
    if protocol == "gemini":
        method = "streamGenerateContent" if streamed else "generateContent"
        return GEMINI, f"/gemini/v1beta/models/gemini-2.5-flash:{method}", json.dumps(_gemini(texts)).encode()
    upstream, path, make = {
        "chat": (OPENAI, "/openai/v1/chat/completions", _chat),
        "responses": (OPENAI, "/openai/v1/responses", _responses),
        "anthropic": (ANTHROPIC, "/anthropic/v1/messages", _anthropic),
    }[protocol]
    body = make(texts)
    if streamed:
        body["stream"] = True
    return upstream, path, json.dumps(body).encode()


def _prepared(mediator: Mediator, protocol: str, texts: Texts, *, streamed: bool = False) -> Prepared:
    upstream, path, raw = _request(protocol, texts, streamed=streamed)
    return mediator.prepare(upstream, "POST", path, KEYS[upstream.name], raw)


def _fake(mediator: Mediator, value: str) -> str:
    entry = mediator.engine.vault.by_original(value)
    assert entry is not None, "the value was never masked"
    return entry.surrogate


@contextmanager
def _gateway(config: Config) -> Iterator[tuple[TestClient, RecordingTransport, Built]]:
    """Latet's gateway app, run with ``config``, before a provider that answers every request with an empty reply. What
    the provider was sent is in the transport's ``sent``, as httpx sent it."""
    built = build(config, Vault(ROOT_KEY))
    mediator = Mediator(built.engine, built.verifier)
    provider = RecordingTransport(lambda request: httpx.Response(200, headers=JSON, stream=_Answer(b'{"output": []}')))
    app = create_app(
        GatewayConfig(port=5283, upstreams=[OPENAI], mediator=mediator, client=lambda: RecordingClient(provider))
    )
    try:
        with TestClient(app, base_url="http://127.0.0.1:5283") as client:
            yield client, provider, built
    finally:
        mediator.close()


# --- through the gateway ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("line", [f"pin={PIN}", f"pin={PIN} shift=night"], ids=["alone", "beside-another-pair"])
def test_a_secret_pin_never_reaches_the_provider_alone_on_its_line_or_beside_another_pair(line):
    """The shell answers one line holding the pin, under a secret rule for `pin`. Beside another pair it was masked in
    0.18.1, alone it left as written; now the provider gets its fake either way."""
    with _gateway(_settings(SECRET_PIN)) as (client, provider, built):
        reply = client.post("/openai/v1/responses", json=_responses(Texts(result=line)))
        assert reply.status_code == 200, reply.text
        [request] = provider.sent
        assert PIN.encode() not in request.content
        entry = built.engine.vault.by_original(PIN)
        assert entry is not None and (entry.etype, entry.eclass) == ("FIELD", EntityClass.SECRET)
        assert entry.surrogate.encode() in request.content


@pytest.mark.parametrize(
    "line",
    [f'pin="{PIN}"', f"PIN={PIN}", f"  pin={PIN}  ", f"exit 0\npin={PIN}\n", f"Set pin={PIN} now."],
    ids=["quoted", "capitals", "blanks", "a-line-of-several", "in-a-sentence"],
)
def test_a_lone_pair_a_secret_rule_names_is_masked_in_each_form_a_pair_is_read_in(line):
    """Quoted, in capitals (a rule matches without case), among blanks, on one line of several, inside a sentence."""
    with _gateway(_settings(SECRET_PIN)) as (client, provider, built):
        reply = client.post("/openai/v1/responses", json=_responses(Texts(result=line)))
        assert reply.status_code == 200, reply.text
        [request] = provider.sent
        assert PIN.encode() not in request.content
        entry = built.engine.vault.by_original(PIN)
        assert entry is not None and entry.surrogate.encode() in request.content


@pytest.mark.parametrize(
    "line",
    ["code=ROSSI-88123", "Set x=5 for the loop.", "count=48213"],
    ids=["a-pair-no-rule-names", "a-sentence", "a-number"],
)
@pytest.mark.parametrize("rules", [(), (SECRET_PIN,)], ids=["no-rules", "a-rule-for-another-field"])
def test_a_lone_pair_no_rule_names_leaves_as_it_was_written(line, rules):
    with _gateway(_settings(*rules)) as (client, provider, _):
        reply = client.post("/openai/v1/responses", json=_responses(Texts(result=line)))
        assert reply.status_code == 200, reply.text
        [request] = provider.sent
        assert json.loads(request.content)["input"][2]["output"] == line


def test_a_rule_that_keeps_its_field_in_clear_leaves_its_lone_pair_as_written():
    with _gateway(_settings(FieldRule(name="code", mask=False))) as (client, provider, _):
        reply = client.post("/openai/v1/responses", json=_responses(Texts(result="code=ROSSI-88123")))
        assert reply.status_code == 200, reply.text
        [request] = provider.sent
        assert json.loads(request.content)["input"][2]["output"] == "code=ROSSI-88123"


# --- every protocol, streamed and whole, in each place --------------------------------------------------------------


@pytest.mark.parametrize("streamed", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize("place", ["result", "user", "call"], ids=["tool-result", "user-message", "model-call"])
@pytest.mark.parametrize("protocol", ["chat", "responses", "anthropic", "gemini"])
def test_a_lone_secret_pair_is_masked_on_every_protocol_streamed_and_whole_in_each_place(protocol, place, streamed):
    """A tool's result, a person's message and the arguments of the model's call, on chat completions, Responses,
    Anthropic's messages and Gemini, a request asking for its answer streamed or whole: the fake leaves, never the
    value, and the request is not stopped."""
    mediator = _mediator(_settings(SECRET_PIN))
    try:
        prepared = _prepared(mediator, protocol, Texts(**{place: f"pin={PIN}"}), streamed=streamed)
        assert prepared.block_reason is None and prepared.mode == REWRITE
        assert PIN.encode() not in prepared.body
        assert _fake(mediator, PIN).encode() in prepared.body
    finally:
        mediator.close()


@pytest.mark.parametrize(
    ("rule", "line", "value", "etype"),
    [
        (
            FieldRule(name="note_*", type="note"),
            "note_interne=cliente_VIP_da_trattare",
            "cliente_VIP_da_trattare",
            "NOTE",
        ),
        (
            FieldRule(name="note_*", type="note"),
            'NOTE_INTERNE="cliente VIP da trattare"',
            "cliente VIP da trattare",
            "NOTE",
        ),
        (FieldRule(name="iban"), "iban=CONTO-88123-ROSSI", "CONTO-88123-ROSSI", "FIELD"),
        (FieldRule(name="account.code"), "account.code=ROSSI-88123", "ROSSI-88123", "FIELD"),
    ],
    ids=["glob", "glob-quoted-capitals", "a-name", "a-path"],
)
def test_a_lone_pair_a_rule_that_only_masks_names_is_masked_as_its_type(rule, line, value, etype):
    """A rule without `secret`: by its own matching (a glob, any case, a path), as the type it gives."""
    mediator = _mediator(_settings(rule))
    try:
        prepared = _prepared(mediator, "responses", Texts(result=line))
        assert prepared.block_reason is None and value.encode() not in prepared.body
        entry = mediator.engine.vault.by_original(value)
        assert entry is not None and (entry.etype, entry.eclass) == (etype, EntityClass.STRUCT)
    finally:
        mediator.close()


# --- your rules and a project's latet.yaml ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("yours", "repository", "masked"),
    [
        (FieldRule(name="pin", mask=False), FieldRule(name="pin", secret=True), True),
        (FieldRule(name="pin", mask=False), FieldRule(name="p*", secret=True), True),
        (SECRET_PIN, FieldRule(name="pin", mask=False), True),
        (FieldRule(name="pin", mask=False), None, False),
    ],
    ids=["the-files-secret-over-yours-in-clear", "the-files-glob", "the-file-cannot-loosen-yours", "yours-alone"],
)
def test_a_lone_pair_follows_the_stricter_of_your_rule_and_the_projects(yours, repository, masked):
    """Your settings and a project's `latet.yaml` each name the field: the stricter rule applies to the pair alone, as
    to a run. Kept in clear only where your rule alone keeps it so (a file's rule that would keep it in clear is left
    out: a file can only add protection)."""
    project = ProjectSettings(fields=[repository]) if repository is not None else None
    config, _ = effective_config(_settings(yours), project, None)
    # The rules come in two layers where the file's rule masks: the stricter of the two is weighed.
    assert any(rule._layer for rule in config.fields) is (repository is not None and repository.mask)
    mediator = _mediator(config)
    try:
        prepared = _prepared(mediator, "responses", Texts(result=f"pin={PIN}"))
        assert prepared.block_reason is None
        assert (PIN.encode() not in prepared.body) is masked
        stopped = mediator.verifier.verify([(f"pin={PIN}", SlotKind.TOOL_RESULT, False)], "gw|layers").blocking
        assert [leak.preview for leak in stopped] == (["FIELD[6]"] if masked else [])
    finally:
        mediator.close()


# --- strict data mode -------------------------------------------------------------------------------------------------


def test_in_strict_mode_a_documents_line_holding_a_lone_pin_leaves_masked_whole():
    """Strict data mode masks a tool's JSON value of one line whole when it holds no structure; a lone pair a rule
    names in it is masked by its rule, and the rest of the line stays masked as before."""
    mediator = _mediator(_settings(SECRET_PIN, data="strict"))
    try:
        document = json.dumps({"memo": f"batch Amber-Quarry-2290 pin={PIN}", "rows": 2})
        prepared = _prepared(mediator, "anthropic", Texts(result=document))
        assert prepared.block_reason is None
        sent = json.loads(prepared.body)["messages"][2]["content"][0]["content"]
        memo = json.loads(sent)["memo"]
        for word in ("batch", "Amber", "Quarry", "2290", PIN):
            assert word not in memo
        assert _fake(mediator, PIN) in memo
        [leak] = mediator.verifier.verify([(document, SlotKind.TOOL_RESULT, False)], "gw|strict").blocking
        assert leak.preview == "FIELD[6]"
    finally:
        mediator.close()


# --- the final check ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text", [f"pin={PIN}", f'pin="{PIN}"', f"Pin={PIN}\n"])
def test_the_final_check_stops_a_lone_pair_a_secret_rule_names_left_in_clear(text):
    """Named by its type and length, never its value; a lone pair no rule names stops nothing."""
    built = build(_settings(SECRET_PIN), Vault(ROOT_KEY))
    result = built.verifier.verify([(text, SlotKind.TOOL_RESULT, False)], "cc:s")
    [leak] = result.blocking
    assert (leak.etype, leak.eclass, leak.rule, leak.preview) == ("FIELD", EntityClass.SECRET, "field:pin", "FIELD[6]")
    assert PIN not in repr(result)
    assert built.verifier.verify([("code=ROSSI-88123", SlotKind.TOOL_RESULT, False)], "cc:s").blocking == []


def test_a_claude_code_request_with_a_lone_secret_pair_in_clear_is_stopped():
    """A request the gateway only checks (Claude Code's, masked by its plugin): the pair left in clear in a tool's
    output stops it."""
    mediator = _mediator(_settings(SECRET_PIN))
    try:
        stopped = _checked(mediator, _claude_code(output=f"pin={PIN}"))
        assert stopped.block_reason == f"{STOPPED}FIELD[6]"  # its type and length, never the value
        assert _checked(mediator, _claude_code(output="code=ROSSI-88123")).block_reason is None
    finally:
        mediator.close()


# --- the Claude Code plugin's bridge --------------------------------------------------------------------------------


class _Plugin:
    """Claude Code's plugin, calling the routes of the bridge of a daemon with ``rules`` (a secret rule for ``pin``)."""

    def __init__(self, *rules: FieldRule) -> None:
        built = build(_settings(*(rules or (SECRET_PIN,)), ner="off"), Vault(ROOT_KEY))
        self.built = built
        self.mediator = Mediator(built.engine, built.verifier)
        self.bridge = Bridge(self.mediator, "token")
        self.client = TestClient(Starlette(routes=self.bridge.routes()), base_url="http://127.0.0.1:5283")

    def post(self, route: str, body: dict[str, Any]) -> Any:
        return self.client.post(f"/_latet/engine/v1/{route}", json=body, headers={"x-latet-token": "token"})

    def close(self) -> None:
        self.client.close()
        self.mediator.bridge_executor.shutdown(wait=True)
        self.mediator.executor.shutdown(wait=True)
        self.mediator.close()


@pytest.fixture
def plugin():
    made = _Plugin()
    yield made
    made.close()


@pytest.mark.parametrize("text", [f"pin={PIN}", f'pin="{PIN}"', f"pin={PIN} shift=night"])
def test_the_plugins_mask_masks_a_lone_pair_a_secret_rule_names(plugin, text):
    """``/mask`` of a tool's output: the pair alone masked as the run of two is, and the masked text passes
    ``/verify``."""
    answer = plugin.post("mask", {"session": SESSION, "items": [{"text": text, "kind": "tool_result", "tool": "Bash"}]})
    assert answer.status_code == 200, answer.text
    [item] = answer.json()["items"]
    assert PIN not in item["text"] and item["count"] >= 1
    fake = plugin.built.engine.vault.by_original(PIN)
    assert fake is not None and fake.surrogate in item["text"]
    checked = plugin.post("verify", {"session": SESSION, "slots": [{"text": item["text"], "kind": "tool_result"}]})
    assert checked.status_code == 200 and checked.json()["blocking"] == []


@pytest.mark.parametrize("text", [f"pin={PIN}", f'pin="{PIN}"'])
def test_the_plugins_verify_stops_a_lone_pair_a_secret_rule_names_left_in_clear(plugin, text):
    """``/verify`` of a request whose tool output holds the pair in clear: it blocks, naming the type and length,
    never the value; a lone pair no rule names passes."""
    checked = plugin.post("verify", {"session": SESSION, "slots": [{"text": text, "kind": "tool_result"}]})
    assert checked.status_code == 200, checked.text
    assert checked.json()["blocking"] == [{"type": "FIELD", "kind": "tool_result", "preview": "FIELD[6]", "new": True}]
    assert PIN not in checked.text
    clean = plugin.post("verify", {"session": SESSION, "slots": [{"text": "code=ROSSI-88123", "kind": "tool_result"}]})
    assert clean.json()["blocking"] == []
