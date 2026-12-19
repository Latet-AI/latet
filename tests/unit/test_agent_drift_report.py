"""The daily check of the agents' requests (`.github/workflows/agent-drift.yml`), its report
(`scripts/agent_drift/report.py`): each member no profile declares named by its JSON path, and each new value, ID form,
cache key form and model by what a card shows of it, read as the gateway reads the request (its route, its protocol,
Claude Code's checked only; the members under `unknown_members: check`, as before 0.16.0, the new parts under `ask`); a
body the inspection refuses all the same listed by its category; and a run that crashed, hung, sent no request or left
its scripted turn unfinished failed, saying so.

The bodies are synthetic, shaped as the drift fixtures' are (`tests/request_qualification.py`): never a person's."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

_SPEC = importlib.util.spec_from_file_location(
    "agent_drift_report", Path(__file__).resolve().parents[2] / "scripts" / "agent_drift" / "report.py"
)
assert _SPEC is not None and _SPEC.loader is not None
report = importlib.util.module_from_spec(_SPEC)
sys.modules["agent_drift_report"] = report  # its dataclasses look their module up there
_SPEC.loader.exec_module(report)

SESSION = "4f6c1a52-0d1e-4b8e-9a37-2c5e8d0b7a11"
CLAUDE_CODE = {
    "anthropic-version": "2023-06-01",
    "content-type": "application/json",
    "user-agent": "claude-cli/2.1.330 (external, sdk-cli)",
    "x-claude-code-session-id": SESSION,
    "x-app": "cli",
}
CODEX = {
    "accept": "text/event-stream",
    "content-type": "application/json",
    "originator": "codex_exec",
    "user-agent": "codex_exec/0.170.0 (Ubuntu 24.04; x86_64) dumb",
    "session-id": "019a4c2e-7d1b-7c3e-9f2a-6b5d4e3c2a1f",
}
TOOLU = "toolu_01" + "Ab3" * 7
CALL = "call_" + "x7Q" * 8
BASH = {
    "name": "Bash",
    "description": "Runs a shell command.",
    "input_schema": {
        "type": "object",
        "properties": {"command": {"type": "string"}, "description": {"type": "string"}},
        "required": ["command"],
    },
}
EXEC = {
    "type": "function",
    "name": "exec_command",
    "description": "Runs a command in a shell.",
    "strict": False,
    "parameters": {
        "type": "object",
        "properties": {"cmd": {"type": "string", "description": "The command to run."}},
        "required": ["cmd"],
        "additionalProperties": False,
    },
}


def claude_code_body(*, caller: bool = False) -> dict[str, Any]:
    """Claude Code's second request of the scripted turn: its call of Bash, and the result."""
    call: dict[str, Any] = {
        "type": "tool_use",
        "id": TOOLU,
        "name": "Bash",
        "input": {"command": "echo latet-canary", "description": "Print a word"},
    }
    if caller:
        call["caller"] = {"type": "direct"}
    return {
        "model": "claude-sonnet-4-5",
        "messages": [
            {"role": "user", "content": [{"type": "text", "text": "Run the command, then say done."}]},
            {"role": "assistant", "content": [call]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": TOOLU, "content": "latet-canary"}]},
        ],
        "system": [
            {"type": "text", "text": "You are a coding agent."},
            {"type": "text", "text": "Answer briefly.", "cache_control": {"type": "ephemeral"}},
        ],
        "tools": [BASH],
        "metadata": {"user_id": "user_9f2c4e1a_account__session_0b7d"},
        "max_tokens": 32000,
        "thinking": {"type": "adaptive"},
        "context_management": {"edits": [{"type": "clear_thinking_20251015", "keep": "all"}]},
        "output_config": {"effort": "xhigh"},
        "stream": True,
    }


def codex_body(**extra: Any) -> dict[str, Any]:
    """Codex's second request of the scripted turn: its call of exec_command, and the output."""
    return {
        "model": "gpt-5.2-codex",
        "instructions": "You are a coding agent.",
        "input": [
            {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Run the command."}]},
            {
                "type": "function_call",
                "name": "exec_command",
                "arguments": json.dumps({"cmd": "echo latet-canary"}),
                "call_id": CALL,
            },
            {"type": "function_call_output", "call_id": CALL, "output": "latet-canary"},
        ],
        "tools": [EXEC],
        "tool_choice": "auto",
        "parallel_tool_calls": False,
        "reasoning": {"summary": "auto"},
        "store": False,
        "stream": True,
        "include": ["reasoning.encrypted_content"],
        "prompt_cache_key": "019a4c2e-7d1b-7c3e-9f2a-6b5d4e3c2a1f",
        **extra,
    }


def test_a_member_no_profile_declares_is_named_by_its_json_path():
    """Every index written `[*]`: the same member at another index is the same name."""
    assert report.undeclared(claude_code_body(caller=True), "anthropic", headers=CLAUDE_CODE) == [
        "$.messages[*].content[*].caller"
    ]


def test_a_body_of_declared_members_alone_names_none():
    assert report.undeclared(claude_code_body(), "anthropic", headers=CLAUDE_CODE) == []
    assert report.undeclared(codex_body(), "responses", headers=CODEX) == []


def test_a_request_is_read_as_the_gateway_reads_it():
    """Its route and protocol from its path, Claude Code's checked only (a string member is D6's, read as text, and
    named all the same), Codex's rewritten (the same member read by the new rule)."""
    claude = claude_code_body() | {"note": "a text"}
    reading = report.read(claude, "anthropic", headers=CLAUDE_CODE)
    assert reading.paths == ("$.note",) and reading.checked_only and reading.refused is None
    codex = codex_body(drift={"on": True})
    codex["input"][0]["kind-of"] = "x"
    reading = report.read(codex, "responses", path="/openai/v1/responses", headers=CODEX)
    assert reading.paths == ('$.input[*]["kind-of"]', "$.drift") and not reading.checked_only
    assert reading.refused is None


NEW_ID = "toolcallx_3f1d2c4b-5a6e-4f70-8a9b-0c1d2e3f4a5b"
NEW_MODEL = "gpt-6.3-nova"  # outside the vocabulary, in a family Latet reads: a new model


def codex_drifted() -> dict[str, Any]:
    """Codex's second request, sent with a new model, a new value of a control member and a new ID form."""
    body = codex_body(model=NEW_MODEL, reasoning={"summary": "auto", "effort": "ultra"})
    body["input"][1]["id"] = NEW_ID
    return body


def test_a_new_value_id_form_and_model_are_named_as_ask_reads_them():
    """Read under `unknown_members: ask`, the gateway's default: each new part it tells (`observe_part`) named by its
    kind, its place as a JSON path (each index `*`) and what a card shows of it: a control value as it is, an ID form
    by its shape, a model by its name, never the ID itself. Claude Code's request, checked only, alike."""
    reading = report.read(codex_drifted(), "responses", headers=CODEX)
    assert reading.parts == (
        ("model", "$.model", NEW_MODEL),
        ("id", "$.input[*].id", "toolcallx_<uuid>"),
        ("value", "$.reasoning.effort", "ultra"),
    )
    assert reading.paths == () and reading.refused is None
    assert NEW_ID not in repr(reading)
    claude = claude_code_body() | {"output_config": {"effort": "ultra"}}
    reading = report.read(claude, "anthropic", headers=CLAUDE_CODE)
    assert reading.checked_only and reading.refused is None and reading.paths == ()
    assert reading.parts == (("value", "$.output_config.effort", "ultra"),)


def test_a_member_is_named_by_its_path_alone_and_a_part_once_in_a_request():
    """Under `ask` a new member's leaves are new parts too: the member is listed by its path, as before, and never as a
    part. One ID form at one place in two items of a request (an assistant message's id and a call's) is one part."""
    body = codex_body(drift={"on": True})
    message = {"type": "message", "role": "assistant", "id": NEW_ID, "content": [{"type": "output_text", "text": "ok"}]}
    body["input"].insert(1, message)
    body["input"][2]["id"] = "toolcallx_0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
    reading = report.read(body, "responses", headers=CODEX)
    assert reading.paths == ("$.drift",) and reading.refused is None
    assert reading.parts == (("id", "$.input[*].id", "toolcallx_<uuid>"),)


def _main(tmp_path: Path, *arguments: str) -> tuple[int, dict[str, Any], str]:
    """report.py run as the workflow runs it: its status, its findings (``--json``) and its summary."""
    summary, findings = tmp_path / "summary.md", tmp_path / "findings.json"
    summary.unlink(missing_ok=True)
    status = report.main(["--summary", str(summary), "--json", str(findings), *arguments])
    return status, json.loads(findings.read_text(encoding="ascii")), summary.read_text(encoding="utf-8")


def test_the_summary_names_each_new_part():
    found = report.Run("claude-next", requests=4)
    found.parts.update(
        {
            ("value", "$.reasoning.effort", "ultra"): 3,
            ("id", "$.input[*].id", "toolcallx_<uuid>"): 4,
            ("model", "$.model", "gpt-6.3-sol"): 4,
            ("cache-key", "$.prompt_cache_key", "cachex_<uuid>"): 2,
        }
    )
    assert found.verdict() == "news"
    lines = report.summary([found]).splitlines()
    assert "#### New, held for approval" in lines and "#### Stops" not in lines
    assert "- new value `ultra` at `$.reasoning.effort`, in 3 of 4 requests" in lines
    assert "- new ID form `toolcallx_<uuid>` at `$.input[*].id`, in 4 of 4 requests" in lines
    assert "- new model `gpt-6.3-sol`, in 4 of 4 requests" in lines
    assert "- new cache key form `cachex_<uuid>` at `$.prompt_cache_key`, in 2 of 4 requests" in lines


HELD = ("member", "value", "id", "cache-key", "model")


@pytest.mark.parametrize("kind", HELD)
def test_a_part_a_card_holds_stops_people_on_a_released_version_and_is_news_on_a_pre_release(kind):
    """N3: a part a card can hold stops each person on the default once, until it is
    approved. On the `latest` channel, a released version, that is breakage; on `next` it is news. A channel the family
    table does not give is counted as a released one: the job goes red rather than miss a stop."""
    assert report.HELD_PARTS == "N3"
    assert report.classify(kind, "latest") == "breakage"
    assert report.classify(kind, "next") == "news"
    assert report.classify(kind, None) == "breakage"
    assert report.classify(kind, "nightly") == "breakage"


def test_the_other_policies_for_held_parts_are_one_word_away():
    """N1 (news on every channel) and N2 (breakage on every channel), the other policies; no other word."""
    assert [report.classify("model", channel, policy="N1") for channel in ("latest", "next")] == ["news", "news"]
    assert [report.classify("model", channel, policy="N2") for channel in ("latest", "next")] == ["breakage"] * 2
    with pytest.raises(ValueError, match="policy"):
        report.classify("model", "latest", policy="N4")


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        *((kind, "breakage") for kind in ("refused", "hung", "exit", "no-request", "turn")),
        *((kind, "canary") for kind in ("no-record", "record-line", "no-end", "not-started", "report-error")),
        ("a kind the report does not know", "canary"),
    ],
)
def test_every_other_finding_has_its_class_on_every_channel(kind, expected):
    """What stops a person is breakage, what the check could not see is the canary's own, whatever the channel."""
    assert {report.classify(kind, channel) for channel in ("latest", "next", None)} == {expected}


def test_a_run_s_family_and_channel_come_from_its_name():
    """The table's runs, and past it the name split at its last dash, each word of lowercase letters, digits and dashes."""
    assert report.family_channel("claude-latest") == ("claude-code", "latest")
    assert report.family_channel("claude-next") == ("claude-code", "next")
    assert report.family_channel("codex-latest") == ("codex", "latest")
    assert report.family_channel("gemini-cli-next") == ("gemini-cli", "next")
    assert report.family_channel("run") is None
    assert report.family_channel("Codex-Next") is None
    assert report.family_channel("codex-" + "n" * 33) is None


def _claude_drifted() -> dict[str, Any]:
    """Claude Code's second request, with a member no profile declares and a new value of a control member."""
    return claude_code_body(caller=True) | {"output_config": {"effort": "ultra"}}


@pytest.mark.parametrize(("name", "verdict"), [("claude-latest", "breakage"), ("claude-next", "news")])
def test_held_parts_alone_stop_a_released_version_and_are_news_on_its_next(tmp_path, name, verdict):
    """A member no profile declares and a new value, the turn finished and nothing refused: on the `latest` run they
    stop each person on the default (N3), on the `next` run they are news. Either way the report exits 0: the job's
    last step reads its verdict."""
    record = _record(tmp_path, name, *_turn(_claude_drifted()))
    status, findings, written = _main(tmp_path, str(record))
    assert status == 0 and findings["verdict"] == verdict
    [found] = findings["runs"]
    held = [
        {"kind": "member", "path": "$.messages[*].content[*].caller", "shown": "caller", "count": 1},
        {"kind": "value", "path": "$.output_config.effort", "shown": "ultra", "count": 1},
    ]
    other = "news" if verdict == "breakage" else "breakage"
    assert found[verdict] == held and found[other] == [] and found["canary"] == [] and found["complete"]
    section, lead = (
        ("#### Stops", "held for approval: ") if verdict == "breakage" else ("#### New, held for approval", "")
    )
    assert section in written.splitlines()
    assert f"- {lead}new value `ultra` at `$.output_config.effort`, in 1 of 2 requests" in written
    assert f"- {lead}`caller` at `$.messages[*].content[*].caller`, in 1 of 2 requests" in written


def test_new_values_id_forms_and_models_are_named_by_what_a_card_shows(tmp_path):
    """No member no profile declares, no refusal, a turn finished: Codex's new value, ID form and model are held parts,
    each by what a card shows (an ID form by its shape, never the ID), and on Codex's `latest` run they stop people."""
    first = codex_body(model=NEW_MODEL)
    first["input"] = first["input"][:1]
    entries = (
        _request(first, answered="tool call", path="/openai/v1/responses", headers=CODEX),
        _request(codex_drifted(), answered="final text", path="/openai/v1/responses", headers=CODEX),
        {"agent": {"exit": 0}},
    )
    record = _record(tmp_path, "codex-latest", *entries)
    found = report.run(record)
    assert not found.paths and not found.findings and found.verdict() == "breakage"
    status, findings, written = _main(tmp_path, str(record))
    assert status == 0 and findings["verdict"] == "breakage"
    assert findings["runs"][0]["breakage"] == [
        {"kind": "model", "path": "$.model", "shown": NEW_MODEL, "count": 2},
        {"kind": "id", "path": "$.input[*].id", "shown": "toolcallx_<uuid>", "count": 1},
        {"kind": "value", "path": "$.reasoning.effort", "shown": "ultra", "count": 1},
    ]
    assert f"- held for approval: new model `{NEW_MODEL}`, in 2 of 2 requests" in written
    assert "- held for approval: new ID form `toolcallx_<uuid>` at `$.input[*].id`, in 1 of 2 requests" in written
    assert "- held for approval: new value `ultra` at `$.reasoning.effort`, in 1 of 2 requests" in written
    assert NEW_ID not in written and NEW_ID not in json.dumps(findings)


def _codex_run(tmp_path: Path, second: dict[str, Any], **first_extra: Any) -> Path:
    first = codex_body(**first_extra)
    first["input"] = first["input"][:1]
    entries = (
        _request(first, answered="tool call", path="/openai/v1/responses", headers=CODEX),
        _request(second, answered="final text", path="/openai/v1/responses", headers=CODEX),
        {"agent": {"exit": 0}},
    )
    return _record(tmp_path, "codex-latest", *entries)


def test_a_refusal_under_ask_hides_no_member(tmp_path, capsys):
    """Under `ask` the walk stops at the first part it refuses, here a control value a card cannot show (`Ultra`):
    listed by its code and the reading that refused it (`ask`: everyone on the default), never itself (the job's output
    is public), and the member after it named all the same, as the reading under `check` finds it, where the value
    passes read by the new rule. What came after it is unseen under `ask`: the run is not complete."""
    body = codex_body(reasoning={"summary": "auto", "effort": "Ultra"}, zdrift={"on": True})
    reading = report.read(body, "responses", headers=CODEX)
    assert reading.paths == ("$.zdrift",) and reading.refusals == (("ask", "body-new-value"),) and reading.parts == ()
    assert reading.refused == "body-new-value"
    status, findings, written = _main(tmp_path, str(_codex_run(tmp_path, body)))
    [found] = findings["runs"]
    assert status == 0 and findings["verdict"] == "breakage" and not found["complete"]
    assert found["breakage"] == [
        {
            "kind": "refused",
            "reading": "ask",
            "code": "body-new-value",
            "request": "POST /openai/v1/responses",
            "count": 1,
        },
        {"kind": "member", "path": "$.zdrift", "shown": "zdrift", "count": 1},
    ]
    assert "- held for approval: `zdrift` at `$.zdrift`, in 1 of 2 requests" in written
    assert "- request 2, `POST /openai/v1/responses`: refused under ask (body-new-value)" in written
    assert "Ultra" not in written and "Ultra" not in json.dumps(findings) and "Ultra" not in capsys.readouterr().out


NEW_CACHE_KEY = "cachex_9e8d7c6b-5a4f-4e3d-8c2b-1a0f9e8d7c6b"


def test_a_new_cache_key_form_is_named_by_its_shape(tmp_path):
    """Codex sends its cache key with every request: a key outside the agents' forms is a new cache key form, named by
    its shape at its place, never the key itself."""
    body = codex_body(prompt_cache_key=NEW_CACHE_KEY)
    reading = report.read(body, "responses", headers=CODEX)
    assert reading.parts == (("cache-key", "$.prompt_cache_key", "cachex_<uuid>"),)
    assert reading.paths == () and reading.refused is None
    record = _codex_run(tmp_path, body, prompt_cache_key=NEW_CACHE_KEY)
    status, findings, written = _main(tmp_path, str(record))
    assert status == 0
    assert (
        "- held for approval: new cache key form `cachex_<uuid>` at `$.prompt_cache_key`, in 2 of 2 requests" in written
    )
    for text in (written, json.dumps(findings)):
        assert NEW_CACHE_KEY not in text and "9e8d7c6b" not in text


def test_a_body_both_readings_refuse_is_refused_whatever_the_setting():
    """A member a dedicated reader refuses (`stream_options`) never reaches the walk's new rule: refused under `check`
    and under `ask` alike, it is one refusal, `both`, which stops everyone whatever their setting."""
    reading = report.read(codex_body(stream_options={"include_usage": "yes"}), "responses", headers=CODEX)
    assert reading.refusals == (("both", "body-stream_options"),) and reading.refused == "body-stream_options"


def _readings_stood_in(monkeypatch, codes: dict[str, str | None]) -> None:
    """Each body reading's refusal stood in by ``codes`` (by mode), the reading itself still run for what it observes:
    no body is known today that `check` refuses and `ask` reads."""
    real = report._refusal

    def refusal(body, protocol, upstream, scan, checked_only, mode, **observers):
        real(body, protocol, upstream, scan, checked_only, mode, **observers)
        return codes[mode]

    monkeypatch.setattr(report, "_refusal", refusal)


def test_which_reading_refused_is_kept(monkeypatch):
    """A refusal under `check` alone stops only those who chose `check`; one under `ask` alone everyone on the
    default."""
    _readings_stood_in(monkeypatch, {"check": "body-x", "ask": None})
    assert report.read(codex_body(), "responses", headers=CODEX).refusals == (("check", "body-x"),)
    _readings_stood_in(monkeypatch, {"check": "body-x", "ask": "body-y"})
    assert report.read(codex_body(), "responses", headers=CODEX).refusals == (("check", "body-x"), ("ask", "body-y"))


def test_a_refusal_under_check_alone_leaves_the_run_incomplete(tmp_path, monkeypatch):
    """A refusal stops its walk where it is: under `check` the members after it go unseen, as the parts after one under
    `ask` do. The run is not complete, whichever reading refused."""
    _readings_stood_in(monkeypatch, {"check": "body-x", "ask": None})
    _, findings, _ = _main(tmp_path, str(_record(tmp_path, "codex-latest", *_codex_today())))
    [found] = findings["runs"]
    refused = {"kind": "refused", "reading": "check", "code": "body-x", "request": "POST /openai/v1/responses"}
    assert found["breakage"] == [refused | {"count": 2}] and not found["complete"]


def _request(body: Any, *, answered: str, path: str = "/anthropic/v1/messages", headers=CLAUDE_CODE) -> dict:
    """A request as the stand-in records it: Claude Code's with its `?beta=true` and its key by name, Codex's with its
    bearer token by name."""
    anthropic = path.startswith("/anthropic/")
    return _envelope(
        body,
        answered=answered,
        path=path,
        query="beta=true" if anthropic else "",
        headers=headers,
        credentials=["x-api-key" if anthropic else "authorization"],
    )


Headers = dict[str, str] | list[tuple[str, str]]
Credentials = list[str] | tuple[str | tuple[str, str], ...]


def _envelope(
    body: Any,
    *,
    answered: str,
    path: str,
    method: str = "POST",
    query: str = "",
    headers: Headers,
    credentials: Credentials = (),
    older: bool = False,
) -> dict:
    """A request as the stand-in records it: its headers as name and value pairs in the order sent, one sent twice
    twice; each credential header by its name and the bucket of its value's length (`ok` unless one is given), never
    its value. ``older``: as the stand-in recorded it until 2026-12-07, its headers by name and each credential by its
    name alone."""
    pairs = list(headers.items()) if isinstance(headers, dict) else list(headers)
    named = [(credential, "ok") if isinstance(credential, str) else credential for credential in credentials]
    if older:
        recorded = {"headers": dict(pairs), "credentials": [name for name, _ in named]}
    else:
        recorded = {"headers": [list(pair) for pair in pairs], "credentials": [list(pair) for pair in named]}
    request = {"method": method, "path": path, "query": query} | recorded
    return {"request": request | {"body": body}, "answered": answered}


def _record(folder: Path, name: str, *entries: dict) -> Path:
    path = folder / f"{name}.jsonl"
    path.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
    return path


def _first() -> dict[str, Any]:
    body = claude_code_body()
    body["messages"] = body["messages"][:1]
    return body


def _turn(second: dict[str, Any]) -> tuple[dict, ...]:
    return (
        _request(_first(), answered="tool call"),
        _request(second, answered="final text"),
        {"agent": {"exit": 0}},
    )


def test_the_cli_writes_the_paths_to_the_summary(tmp_path, monkeypatch):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    record = _record(tmp_path, "claude-latest", *_turn(claude_code_body(caller=True)))
    assert report.main([str(record)]) == 0
    written = summary.read_text(encoding="utf-8")
    assert "`caller` at `$.messages[*].content[*].caller`, in 1 of 2 requests" in written
    assert "claude-latest" in written and "claude-cli/2.1.330" in written


def test_the_cli_passes_a_run_of_declared_members_alone(tmp_path):
    record = _record(tmp_path, "claude-latest", *_turn(claude_code_body()))
    status, findings, written = _main(tmp_path, str(record))
    assert status == 0 and findings["verdict"] == "clean" and findings["runs"][0]["complete"]
    assert "2 requests, each holding only what a profile declares" in written


def test_the_cli_lists_a_refused_request_by_its_category(tmp_path):
    first = codex_body()
    first["input"] = first["input"][:1]
    entries = (
        _request(first, answered="tool call", path="/openai/v1/responses", headers=CODEX),
        _request(
            codex_body(stream_options={"include_usage": "yes"}),
            answered="final text",
            path="/openai/v1/responses",
            headers=CODEX,
        ),
        {"agent": {"exit": 0}},
    )
    record = _record(tmp_path, "codex-latest", *entries)
    status, findings, written = _main(tmp_path, str(record))
    assert status == 0 and findings["verdict"] == "breakage"
    assert findings["runs"][0]["breakage"] == [
        {
            "kind": "refused",
            "reading": "both",
            "code": "body-stream_options",
            "request": "POST /openai/v1/responses",
            "count": 1,
        }
    ]
    assert "- request 2, `POST /openai/v1/responses`: refused (body-stream_options)" in written


SILENT = [
    pytest.param((), "no record of it: the run did not start", "canary", {"kind": "no-record"}, id="no-record"),
    pytest.param(({"agent": {"exit": 0}},), "it sent no request", "breakage", {"kind": "no-request"}, id="no-request"),
    pytest.param(
        ({"agent": {"timeout": 300}},),
        "it hung: stopped after 300 s",
        "breakage",
        {"kind": "hung", "seconds": 300},
        id="hung",
    ),
    pytest.param(
        (*_turn(claude_code_body())[:2], {"agent": {"exit": 3}}),
        "it exited with status 3",
        "breakage",
        {"kind": "exit", "status": 3},
        id="crash",
    ),
    pytest.param(
        ({"agent": {"error": "FileNotFoundError"}},),
        "it did not start (FileNotFoundError)",
        "canary",
        {"kind": "not-started", "error": "FileNotFoundError"},
        id="not-started",
    ),
    pytest.param(
        _turn(claude_code_body())[:2],
        "its end was not recorded: the stand-in stopped before the agent",
        "canary",
        {"kind": "no-end"},
        id="no-end",
    ),
    pytest.param(
        (_request(_first(), answered="text"), {"agent": {"exit": 0}}),
        "it called no shell tool: the stand-in found none it knows in its requests",
        "breakage",
        {"kind": "turn", "what": "no-shell-tool"},
        id="no-tool-call",
    ),
    pytest.param(
        (_request(_first(), answered="tool call"), {"agent": {"exit": 0}}),
        "no request brought the tool's result back",
        "breakage",
        {"kind": "turn", "what": "no-result"},
        id="no-result",
    ),
]


@pytest.mark.parametrize(("entries", "words", "expected", "entry"), SILENT)
def test_a_run_that_saw_nothing_says_why_in_its_class(tmp_path, entries, words, expected, entry):
    """A canary that silently sees nothing is worse than none. An agent that crashed, hung, sent no request or left its
    turn unfinished stops a person (breakage); a run whose record is missing or has no end, or whose agent never
    started, is the check's own failure (the canary class), never said to be the agent's."""
    record = _record(tmp_path, "codex-latest", *entries) if entries else tmp_path / "codex-latest.jsonl"
    status, findings, written = _main(tmp_path, str(record))
    [found] = findings["runs"]
    assert status == 0 and findings["verdict"] == expected and not found["complete"]
    assert entry in found[expected]
    if expected == "canary":
        assert found["breakage"] == []  # an agent that never ran sent no request: that is not said of it
    assert words in written, written
    section = {"breakage": "#### Stops", "canary": "#### The check could not see"}[expected]
    assert section in written.splitlines()


def test_a_record_cut_short_is_the_canary_s(tmp_path):
    record = _record(tmp_path, "claude-latest", *_turn(claude_code_body()))
    record.write_text(record.read_text(encoding="utf-8") + '{"request": {"meth', encoding="utf-8")
    status, findings, written = _main(tmp_path, str(record))
    assert status == 0 and findings["verdict"] == "canary"
    assert findings["runs"][0]["canary"] == [{"kind": "record-line"}]
    assert "its record holds a line that is no entry of the stand-in's" in written


@pytest.mark.parametrize("byte", [b"\xff", "\N{LATIN SMALL LETTER E WITH ACUTE}".encode()], ids=["not-utf-8", "utf-8"])
def test_a_record_line_that_is_not_ascii_is_the_canary_s(tmp_path, byte):
    """The stand-in writes ASCII alone (`ensure_ascii`): a line holding any other byte is no entry of its own, even one
    that would parse (a byte that is no UTF-8 would be read as U+FFFD), and the request on it is not read."""
    marked = _request(claude_code_body() | {"note": "MARK"}, answered="text")
    record = _record(tmp_path, "claude-latest", *_turn(claude_code_body()))
    lines = record.read_bytes().split(b"\n")
    lines.insert(1, json.dumps(marked).encode("ascii").replace(b"MARK", b"MARK" + byte))
    record.write_bytes(b"\n".join(lines))
    status, findings, written = _main(tmp_path, str(record))
    [found] = findings["runs"]
    assert status == 0 and findings["verdict"] == "canary"
    assert found["canary"] == [{"kind": "record-line"}] and found["breakage"] == [] and found["requests"] == 2
    assert "its record holds a line that is no entry of the stand-in's" in written and "note" not in written


def test_no_record_named_is_the_canary_s(tmp_path):
    status, findings, written = _main(tmp_path)
    assert status == 0 and findings == {"schema": 1, "verdict": "canary", "runs": []}
    assert "no run was recorded" in written


def test_a_request_the_report_cannot_read_is_named_by_its_error_s_type_and_the_others_are_read(tmp_path, monkeypatch):
    """An unexpected exception reading one request is the canary's (`report-error`), named by its type alone
    (its message could quote the body), and the run's other requests are read all the same."""
    real, calls = report.read, []

    def read(body, protocol, **selection):
        calls.append(body)
        if len(calls) == 2:
            raise RuntimeError("the body said sk-ant-api03-secret")
        return real(body, protocol, **selection)

    monkeypatch.setattr(report, "read", read)
    entries = (
        _request(_first(), answered="tool call"),
        _request(claude_code_body(), answered="final text"),
        _request(claude_code_body(caller=True), answered="final text"),
        {"agent": {"exit": 0}},
    )
    status, findings, written = _main(tmp_path, str(_record(tmp_path, "claude-next", *entries)))
    [found] = findings["runs"]
    assert status == 0 and findings["verdict"] == "canary" and not found["complete"]
    assert found["canary"] == [{"kind": "report-error", "error": "RuntimeError"}]
    assert found["news"] == [
        {"kind": "member", "path": "$.messages[*].content[*].caller", "shown": "caller", "count": 1}
    ]
    assert "- request 2: the report could not read it (RuntimeError)" in written
    assert "sk-ant-api03-secret" not in written and "sk-ant-api03-secret" not in json.dumps(findings)


def test_a_record_the_report_cannot_read_at_all_is_the_canary_s(tmp_path, monkeypatch):
    def run(record):
        raise ValueError("a line of the record: sk-ant-api03-secret")

    monkeypatch.setattr(report, "run", run)
    record = _record(tmp_path, "codex-latest", *_turn(claude_code_body()))
    status, findings, written = _main(tmp_path, str(record))
    assert status == 0 and findings["verdict"] == "canary"
    assert findings["runs"][0]["name"] == "codex-latest"
    assert findings["runs"][0]["canary"] == [{"kind": "report-error", "error": "ValueError"}]
    assert "the report could not read its record (ValueError)" in written and "sk-ant" not in written


AGENT_TEXT = "claude-cli/2.1.336 (external, sdk-cli)\r\n# heading `x` @owner" + "A" * 5000


def test_the_findings_are_one_line_of_ascii_json_with_no_value_in_them(tmp_path):
    """Schema 1, the verdict, each run with the version the workflow installed (validated), whether it is
    complete, and its three classes; written with `ensure_ascii` and no newline, so that it is one line of
    `$GITHUB_OUTPUT`. Never an ID, a cache key, a member's value, a header's value or the user agent's text:
    the user agent goes to the summary alone, capped and escaped in its code span. (Its control characters stop the
    request at the envelope too, as the gateway stops it: by the code alone.)"""
    headers = CLAUDE_CODE | {"user-agent": AGENT_TEXT}
    entries = (
        _request(_first(), answered="tool call", headers=headers),
        _request(_claude_drifted(), answered="final text", headers=headers),
        {"agent": {"exit": 0}},
    )
    record = _record(tmp_path, "claude-next", *entries)
    versions = ("--agent-version", "claude-next=2.1.337-rc.1", "--agent-version", "codex-latest=0.175.0")
    status, findings, written = _main(tmp_path, *versions, str(record))
    line = (tmp_path / "findings.json").read_text(encoding="ascii")
    assert status == 0 and "\n" not in line and line.isascii() and len(line) <= report.JSON_MOST
    refused = {"kind": "refused", "reading": "envelope", "code": "envelope-header-syntax"}
    assert findings == {
        "schema": 1,
        "verdict": "breakage",
        "runs": [
            {
                "name": "claude-next",
                "version": "2.1.337-rc.1",
                "requests": 2,
                "complete": True,
                "breakage": [refused | {"request": "POST /anthropic/v1/messages", "count": 2}],
                "canary": [],
                "news": [
                    {"kind": "member", "path": "$.messages[*].content[*].caller", "shown": "caller", "count": 1},
                    {"kind": "value", "path": "$.output_config.effort", "shown": "ultra", "count": 1},
                ],
            }
        ],
    }
    for value in ("claude-cli", "heading", SESSION, TOOLU, "direct", "Run the command", "latet-canary", "2023-06-01"):
        assert value not in line, value
    [heading] = [text for text in written.splitlines() if text.startswith("### claude-next")]
    assert heading.startswith(
        "### claude-next 2.1.337-rc.1: `claude-cli/2.1.336 (external, sdk-cli)\\u000d\\u000a# heading \\u0060x\\u0060"
    )
    assert heading.endswith("...`") and heading.count("`") == 2 and len(heading) < 200
    assert not any(text.startswith("# heading") for text in written.splitlines())


@pytest.mark.parametrize(
    "given", ["codex-latest=0.175.0 x", "codex-latest=", "codex-latest=" + "1" * 65, "codex-latest"]
)
def test_a_version_outside_its_grammar_is_left_out(tmp_path, given):
    record = _record(tmp_path, "codex-latest", *_turn(claude_code_body()))
    status, findings, _ = _main(tmp_path, "--agent-version", given, str(record))
    assert status == 0 and "version" not in findings["runs"][0]


def test_the_findings_and_the_verdict_go_to_the_step_s_outputs(tmp_path, monkeypatch, capsys):
    """`--github-output findings` appends `findings=<json>` and `verdict=<word>` to the file `$GITHUB_OUTPUT` names,
    one line each; without that file, or with a name no output takes, it stops before writing anything, so the verdict
    is empty and the job fails."""
    output = tmp_path / "output"
    output.write_text("earlier=1\n", encoding="utf-8")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    record = _record(tmp_path, "claude-latest", *_turn(claude_code_body()))
    arguments = ["--summary", str(tmp_path / "summary.md"), "--github-output", "findings", str(record)]
    assert report.main(arguments) == 0
    lines = output.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3 and lines[0] == "earlier=1" and lines[2] == "verdict=clean"
    name, _, value = lines[1].partition("=")
    assert name == "findings" and json.loads(value)["verdict"] == "clean"
    monkeypatch.delenv("GITHUB_OUTPUT")
    with pytest.raises(SystemExit) as stopped:
        report.main(arguments)
    assert stopped.value.code == 2
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    capsys.readouterr()
    with pytest.raises(SystemExit) as stopped:
        report.main(["--summary", str(tmp_path / "summary.md"), "--github-output", "a=b", str(record)])
    # Refused by the name's own rule (``_output_name``): `a=b` would write the output `a`, its value `b=<json>`.
    assert stopped.value.code == 2 and "an output's name" in capsys.readouterr().err
    assert len(output.read_text(encoding="utf-8").splitlines()) == 3


def test_the_findings_stay_one_bounded_line_however_much_a_run_finds():
    """The findings' bounds: at most 200 news entries and 50 breakage entries a run, each string capped, what was left out
    counted, and the whole line under JSON_MOST (it is an environment value of the issues job, 128 KiB at most on
    Linux), however many runs."""
    runs = []
    for _ in range(8):
        found = report.Run("claude-next", requests=1)
        for member in range(500):
            path = f"$.m{member}{'m' * 300}"
            found.paths[path] = 1
            found.names[path] = f"m{member}{'m' * 300}"
        for request in range(80):
            entry = {"kind": "refused", "reading": "ask", "code": "body-new-value", "request": f"POST /{request}"}
            found.add(entry, f"request {request}: refused under ask (body-new-value)")
        runs.append(found)
    document = report.document(runs)
    line = report.one_line(document)
    assert len(line) <= report.JSON_MOST and line.isascii() and "\n" not in line
    assert document["verdict"] == "breakage"
    for found in document["runs"]:
        assert len(found["news"]) <= 200 and len(found["breakage"]) <= 50
        assert found["omitted"]["news"] == 500 - len(found["news"])
        assert found["omitted"]["breakage"] == 80 - len(found["breakage"])
        assert len({entry["path"] for entry in found["news"]}) == len(found["news"])  # held parts: never merged
        for entry in found["news"]:
            assert len(entry["path"]) <= report.STRING_MOST + 3 and entry["path"].endswith("...")


def test_an_odd_member_name_is_quoted_in_its_path():
    assert report.json_path(("messages", 0, "a`b", "c d", "ok_1")) == '$.messages[*]["a\\u0060b"]["c d"].ok_1'


def test_a_member_at_two_indexes_in_two_requests_is_one_name_met_twice(tmp_path):
    """A member at `messages[1]` in one request and at `messages[3]` in another is one entry, count 2."""
    second = claude_code_body(caller=True)
    third = claude_code_body()
    third["messages"] += [
        {"role": "assistant", "content": [{"type": "text", "text": "ok"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "ok", "caller": {"type": "direct"}}]},
    ]
    record = _record(
        tmp_path, "claude-next", *_turn(second)[:2], _request(third, answered="text"), {"agent": {"exit": 0}}
    )
    found = report.run(record)
    assert dict(found.paths) == {"$.messages[*].content[*].caller": 2}


def test_a_new_parts_place_is_written_as_a_json_path():
    """A JSON pointer whose indexes are `*` (`NewPart.place`), its escapes read back, any key no plain name quoted."""
    assert report.part_path("/input/*/id") == "$.input[*].id"
    assert report.part_path("/a~1b/*/c~0d/ok_1") == '$["a/b"][*]["c~d"].ok_1'
    assert report.part_path("") == "$"


CODEX_THREAD = "019a4c2e-7d1b-7c3e-9f2a-6b5d4e3c2a1f"
# The envelopes the three runs send today, as the stand-in records them (names lowercased, each credential header by
# its name alone): Claude Code's, its preconnect to /api/hello (Bun's fetch) and then its SDK's calls; Codex's, its
# model list and its calls. Their names and order are those tests/data/request-coverage/observed-calls.json observed,
# their values of each agent's forms (tests/unit/test_request_profiles_observed.py), at today's versions. The runs' own
# records stay on the runner: the first run after an agent changes them shows what Latet makes of them.
CLAUDE_CODE_ENVELOPE = {
    "host": "127.0.0.1:18601",
    "connection": "keep-alive",
    "accept": "application/json",
    "content-type": "application/json",
    "user-agent": "claude-cli/2.1.336 (external, sdk-cli)",
    "x-claude-code-session-id": SESSION,
    "x-stainless-arch": "x64",
    "x-stainless-lang": "js",
    "x-stainless-os": "Linux",
    "x-stainless-package-version": "0.71.2",
    "x-stainless-retry-count": "0",
    "x-stainless-runtime": "node",
    "x-stainless-runtime-version": "v24.3.0",
    "x-stainless-timeout": "600",
    "anthropic-beta": "claude-code-20250219,interleaved-thinking-2025-05-14,prompt-caching-scope-2026-01-05",
    "anthropic-dangerous-direct-browser-access": "true",
    "anthropic-version": "2023-06-01",
    "x-app": "cli",
    "accept-encoding": "gzip, deflate, br, zstd",
    "content-length": "2817",
}
HELLO = {
    "host": "127.0.0.1:18601",
    "connection": "keep-alive",
    "user-agent": "Bun/1.3.4",
    "accept": "*/*",
    "accept-encoding": "gzip, deflate, br, zstd",
}
CODEX_ENVELOPE = {
    "x-codex-beta-features": "remote_compaction_v2",
    "x-codex-window-id": f"{CODEX_THREAD}:0",
    "x-codex-turn-metadata": json.dumps({"session_id": CODEX_THREAD, "turn_id": CODEX_THREAD, "sandbox": "read-only"}),
    "x-client-request-id": CODEX_THREAD,
    "session-id": CODEX_THREAD,
    "thread-id": CODEX_THREAD,
    "accept": "text/event-stream",
    "content-type": "application/json",
    "originator": "codex_exec",
    "user-agent": "codex_exec/0.175.0 (Ubuntu 24.04; x86_64) dumb (codex_exec; 0.175.0)",
    "host": "127.0.0.1:18603",
    "content-length": "3011",
}
CODEX_MODELS = {
    "accept": "application/json",
    "originator": "codex_exec",
    "user-agent": CODEX_ENVELOPE["user-agent"],
    "host": "127.0.0.1:18603",
}


def _claude_code_today(
    headers: Headers = CLAUDE_CODE_ENVELOPE, credentials: Credentials = ("x-api-key",), *, older: bool = False
) -> tuple[dict, ...]:
    def call(body: dict[str, Any], answered: str) -> dict:
        return _envelope(
            body,
            answered=answered,
            path="/anthropic/v1/messages",
            query="beta=true",
            headers=headers,
            credentials=credentials,
            older=older,
        )

    hello = _envelope(
        None, answered="not found", method="HEAD", path="/anthropic/api/hello", headers=HELLO, older=older
    )
    return (
        hello,
        call(_first(), "tool call"),
        call(claude_code_body(), "final text"),
        {"agent": {"exit": 0}},
    )


def _codex_today(
    headers: Headers = CODEX_ENVELOPE,
    query: str = "",
    credentials: Credentials = ("authorization",),
    *,
    older: bool = False,
) -> tuple[dict, ...]:
    first = codex_body()
    first["input"] = first["input"][:1]

    def call(body: dict[str, Any], answered: str) -> dict:
        path = "/openai/v1/responses"
        selection = {"query": query, "headers": headers, "credentials": credentials, "older": older}
        return _envelope(body, answered=answered, path=path, **selection)

    models = _envelope(
        None,
        answered="not found",
        method="GET",
        path="/openai/v1/models",
        query="client_version=0.175.0",
        headers=CODEX_MODELS,
        credentials=["authorization"],
        older=older,
    )
    return (models, call(first, "tool call"), call(codex_body(), "final text"), {"agent": {"exit": 0}})


def test_the_envelopes_the_three_runs_send_today_are_admitted(tmp_path):
    """Each request's method, path, query and headers go through Latet's own envelope admission, each
    credential header a placeholder of its form: what the three runs send today passes, and each run is complete."""
    runs = (
        ("claude-latest", _claude_code_today()),
        ("claude-next", _claude_code_today()),
        ("codex-latest", _codex_today()),
    )
    records = [str(_record(tmp_path, name, *entries)) for name, entries in runs]
    status, findings, written = _main(tmp_path, *records)
    assert status == 0 and findings["verdict"] == "clean", written
    assert [(found["name"], found["requests"], found["complete"]) for found in findings["runs"]] == [
        ("claude-latest", 2, True),
        ("claude-next", 2, True),
        ("codex-latest", 2, True),
    ]
    assert "agent-drift-placeholder" not in written + json.dumps(findings)
    # The agent's own user agent heads its run, not that of the runtime that sent its preconnect.
    assert "### claude-latest: `claude-cli/2.1.336 (external, sdk-cli)`" in written.splitlines()


ENVELOPE_REFUSALS = [
    pytest.param(
        _codex_today(CODEX_ENVELOPE | {"x-codex-installation-id": "secret-019a4c2e"}),
        {"code": "envelope-header-unknown", "header": "x-codex-installation-id"},
        "header `x-codex-installation-id`",
        id="unknown-codex-header",
    ),
    pytest.param(
        _codex_today(CODEX_ENVELOPE | {"originator": "codex exec; secret"}),
        {"code": "envelope-header-value", "header": "originator"},
        "header `originator`",
        id="header-value-outside-its-grammar",
    ),
    pytest.param(
        _codex_today(query="drift=secret-value"),
        {"code": "envelope-query-unknown", "query": "drift"},
        "query parameter `drift`",
        id="unknown-query-parameter",
    ),
    pytest.param(
        _codex_today(credentials=("authorization", "x-api-key")),
        {"code": "envelope-header-unknown", "header": "x-api-key"},
        "header `x-api-key`",
        id="another-family-s-credential",
    ),
    pytest.param(
        _codex_today(CODEX_ENVELOPE | {"x-drift-abcdefghijklmnopqrstuvwxyz0123": "1"}),
        {"code": "envelope-header-unknown", "header": "x-drift-<30 characters>"},
        "header `x-drift-<30 characters>`",
        id="a-long-word-told-by-its-length",
    ),
]


@pytest.mark.parametrize(("entries", "refused", "named"), ENVELOPE_REFUSALS)
def test_an_envelope_latet_refuses_stops_each_request_of_it(tmp_path, entries, refused, named):
    """A refusal of the envelope is breakage: no card lifts it, and every person meets it. It is listed with the header's
    or the query parameter's name as Latet tells its agent (a word past 16 characters by its length), never a value,
    and the request's method and path. The bodies are read all the same: the run is complete."""
    status, findings, written = _main(tmp_path, str(_record(tmp_path, "codex-latest", *entries)))
    [found] = findings["runs"]
    assert status == 0 and findings["verdict"] == "breakage" and found["complete"]
    request = "POST /openai/v1/responses"
    assert found["breakage"] == [{"kind": "refused", "reading": "envelope", "request": request, "count": 2, **refused}]
    words = f"`{request}`: refused at the envelope ({refused['code']}): {named}"
    assert f"- request 2, {words}" in written and f"- request 3, {words}" in written
    for text in (written, json.dumps(findings)):
        assert "secret" not in text and "abcdefghijklmnopqrstuvwxyz" not in text and "placeholder" not in text


def test_a_new_anthropic_header_passes_on_claude_code_s_requests_alone(tmp_path):
    """The envelope's open list: on a request Latet only checks (Claude Code's, known by its session header) a new
    anthropic-* header passes checked and a new x-claude-code-* one is removed; on any other Anthropic request the
    gateway's preparation refuses the first of them, by the refusal it had."""
    headers = CLAUDE_CODE_ENVELOPE | {"anthropic-client-platform": "cli", "x-claude-code-wiggly-dove": "1"}
    _, findings, _ = _main(tmp_path, str(_record(tmp_path, "claude-latest", *_claude_code_today(headers))))
    assert findings["verdict"] == "clean"
    other = {name: value for name, value in headers.items() if name != "x-claude-code-session-id"}
    _, findings, _ = _main(tmp_path, str(_record(tmp_path, "claude-latest", *_claude_code_today(other))))
    assert findings["runs"][0]["breakage"][0] == {
        "kind": "refused",
        "reading": "envelope",
        "code": "envelope-header-unknown",
        "header": "anthropic-client-platform",
        "request": "POST /anthropic/v1/messages",
        "count": 2,
    }


@pytest.mark.parametrize(
    ("body", "unreadable", "refused"),
    [
        (None, "JSONDecodeError", {"code": "unreadable body", "error": "JSONDecodeError"}),
        ([1, 2], None, {"code": "not an object"}),
    ],
    ids=["unreadable", "not-an-object"],
)
def test_the_open_list_is_never_reached_by_a_body_the_gateway_refuses_first(tmp_path, body, unreadable, refused):
    """The gateway's preparation refuses a body it cannot read, or one that is not an object, before it looks at what
    the open list let through (mediate.py's `_prepare`): such a request is listed once, by its body's refusal."""
    headers = CLAUDE_CODE_ENVELOPE | {"anthropic-client-platform": "cli"}
    other = {name: value for name, value in headers.items() if name != "x-claude-code-session-id"}
    entry = _envelope(
        body,
        answered="unreadable",
        path="/anthropic/v1/messages",
        query="beta=true",
        headers=other,
        credentials=["x-api-key"],
    )
    if unreadable is not None:
        entry["request"]["unreadable"] = unreadable
    _, findings, _ = _main(tmp_path, str(_record(tmp_path, "claude-latest", entry, {"agent": {"exit": 0}})))
    stops = [found for found in findings["runs"][0]["breakage"] if found["kind"] == "refused"]
    request = "POST /anthropic/v1/messages"
    assert stops == [{"kind": "refused", "reading": "both", "request": request, "count": 1, **refused}]


@pytest.mark.parametrize("bucket", ["empty", "long"])
def test_a_credential_empty_or_past_its_bound_is_refused(tmp_path, bucket):
    """The stand-in records a credential header by its name and the bucket of its value's length, never the value:
    each request is admitted with a placeholder of that bucket, so an empty one, or one past 8192 bytes, is refused as
    the gateway refuses it, here an `authorization` beside Claude Code's `x-api-key`."""
    entries = _claude_code_today(credentials=("x-api-key", ("authorization", bucket)))
    status, findings, written = _main(tmp_path, str(_record(tmp_path, "claude-latest", *entries)))
    [found] = findings["runs"]
    assert status == 0 and findings["verdict"] == "breakage"
    refused = {"kind": "refused", "reading": "envelope", "code": "envelope-credential"}
    assert found["breakage"] == [refused | {"request": "POST /anthropic/v1/messages", "count": 2}]
    assert "placeholder" not in written + json.dumps(findings) and "xxxx" not in written + json.dumps(findings)


def test_a_header_sent_twice_is_refused_as_the_gateway_refuses_it(tmp_path):
    """The stand-in records the headers as sent, in order, one sent twice twice: the admission refuses it."""
    entries = _codex_today([*CODEX_ENVELOPE.items(), ("originator", "codex_exec")])
    _, findings, _ = _main(tmp_path, str(_record(tmp_path, "codex-latest", *entries)))
    refused = {"kind": "refused", "reading": "envelope", "code": "envelope-header-duplicate"}
    assert findings["runs"][0]["breakage"] == [refused | {"request": "POST /openai/v1/responses", "count": 2}]


def test_a_record_of_the_older_shape_reads_as_before(tmp_path):
    """A record the stand-in wrote until 2026-12-07 (its headers by name, each credential by its name alone) reads as
    it did then: each credential is taken as one of an ordinary length."""
    runs = (("claude-latest", _claude_code_today(older=True)), ("codex-latest", _codex_today(older=True)))
    records = [str(_record(tmp_path, name, *entries)) for name, entries in runs]
    assert isinstance(
        json.loads(Path(records[0]).read_text(encoding="utf-8").splitlines()[1])["request"]["headers"], dict
    )
    _, findings, written = _main(tmp_path, *records)
    assert findings["verdict"] == "clean", written


@pytest.mark.parametrize(
    "credentials",
    [("x-api-key", ("authorization", "huge")), ("x-api-key", ("authorization",)), (("x-api-key", 9),)],
    ids=["no-such-bucket", "no-bucket", "not-a-word"],
)
def test_a_credential_recorded_in_no_known_form_is_no_entry_of_the_stand_in_s(tmp_path, credentials):
    """Fail closed: a credential that is neither a name nor a name and a known bucket is the canary's."""
    _, findings, _ = _main(
        tmp_path, str(_record(tmp_path, "claude-latest", *_claude_code_today(credentials=credentials)))
    )
    [found] = findings["runs"]
    assert {"kind": "record-line"} in found["canary"] and not found["complete"]


def test_a_call_no_route_of_latet_s_takes_is_refused(tmp_path):
    """The gateway answers a path none of its routes takes with 404: a call the agent makes there is refused."""
    entries = (
        _envelope(None, answered="not found", method="GET", path="/v1/flags", headers=HELLO),
        *_claude_code_today(),
    )
    _, findings, written = _main(tmp_path, str(_record(tmp_path, "claude-latest", *entries)))
    assert findings["runs"][0]["breakage"] == [
        {
            "kind": "refused",
            "reading": "envelope",
            "code": "no route of Latet's",
            "request": "GET /v1/flags",
            "count": 1,
        }
    ]
    assert "- request 1, `GET /v1/flags`: refused at the envelope (no route of Latet's)" in written


WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "agent-drift.yml"


def _workflow() -> tuple[str, Any, list[dict[str, Any]]]:
    text = WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    return text, workflow, workflow["jobs"]["agent-drift"]["steps"]


def _tagged(text: str) -> dict[str, str]:
    """Each action as the workflow runs it, by its commit, and as the tag in its line's comment names it:
    ``actions/checkout@<commit>`` to ``actions/checkout@v7``."""
    found = re.findall(r"([\w.-]+/[\w.-]+)@([0-9a-f]{40}) # (v[0-9][\w./-]*)", text)
    return {f"{action}@{commit}": f"{action}@{tag}" for action, commit, tag in found}


def test_the_workflow_runs_daily_and_by_hand_reads_only_and_holds_no_secret():
    """Never on a pull request, its token read-only, no secret; each agent run through its stand-in, at the port its
    base URL names, with a timeout of its own; the agents' nonessential traffic off."""
    text, workflow, steps = _workflow()
    assert set(workflow[True]) == {"schedule", "workflow_dispatch"}  # YAML 1.1 reads the key `on` as True
    assert workflow["permissions"] == {"contents": "read"}
    assert "secrets." not in text and "pull_request" not in text
    # The records stay on the runner: they hold the agents' own prompts and tools, never uploaded.
    assert "upload-artifact" not in text
    job = workflow["jobs"]["agent-drift"]
    assert job["env"]["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1"
    runs = [step for step in steps if "stand_in.py" in step.get("run", "")]
    assert len(runs) == 4
    for step in runs:
        found = re.search(r"--port (\d+)", step["run"])
        assert found is not None and step["timeout-minutes"] and "--timeout 300" in step["run"], step["name"]
        # Never unless every step before the agents succeeded, the providers' hosts shut off among them.
        assert "steps.ready.outcome == 'success'" in step["if"], step["name"]
        base = step["env"].get("ANTHROPIC_BASE_URL", "")
        assert base == f"http://127.0.0.1:{found[1]}/anthropic" or (
            "CODEX_HOME" in step["env"] and f'base_url = "http://127.0.0.1:{found[1]}/openai/v1"' in text
        ), step["name"]
    assert _tagged(text)[steps[0]["uses"]] == "actions/checkout@v7"
    assert steps[0]["with"] == {"persist-credentials": False}
    # No cache of uv's: the job runs the agents' newest code from npm on the default branch, and other workflows of the
    # repository would restore what it saved.
    [setup] = [step for step in steps if step.get("uses", "").startswith("astral-sh/setup-uv@")]
    assert setup.get("with", {}).get("enable-cache") is False
    # Nor of npm's, which setup-node turns on by itself where a package.json names npm as its package manager.
    [node] = [step for step in steps if step.get("uses", "").startswith("actions/setup-node@")]
    assert node["with"]["package-manager-cache"] is False
    # The step the agents wait for runs only when every step before it succeeded (no `if` of its own), and the step
    # that shuts the providers' hosts off is among them.
    names = [step.get("name") for step in steps]
    ready = next(index for index, step in enumerate(steps) if step.get("id") == "ready")
    assert "if" not in steps[ready] and names.index("No provider reachable from this runner") < ready


def test_the_drift_job_can_write_nothing_of_the_repository():
    """The drift job runs the agents' newest code, so its token reads and nothing more: no permission of
    its own, no `issues`, no GH_TOKEN in any step, no push. Nowhere in the workflow a push or a write of its contents."""
    text, workflow, _ = _workflow()
    job = workflow["jobs"]["agent-drift"]
    dumped = yaml.safe_dump(job)
    assert "permissions" not in job and "issues" not in dumped
    assert "GH_TOKEN" not in dumped and "github.token" not in dumped and "vars." not in dumped
    assert "git push" not in text and "contents: write" not in text


def test_a_manual_run_files_issues_only_when_asked():
    """A manual run is a dry run unless `file_issues` is set; a scheduled run files."""
    _, workflow, _ = _workflow()
    assert workflow[True]["workflow_dispatch"] == {
        "inputs": {
            "file_issues": {
                "description": "File and update the canary's issues (otherwise only list what would be done)",
                "type": "boolean",
                "default": False,
            }
        }
    }


def test_the_drift_job_hands_its_findings_to_the_issues_job():
    _, workflow, _ = _workflow()
    assert set(workflow["jobs"]) == {"agent-drift", "issues"}
    assert workflow["jobs"]["agent-drift"]["outputs"] == {"findings": "${{ steps.report.outputs.findings }}"}


def test_the_issues_job_writes_issues_alone_and_runs_no_agent_code():
    """The token that writes issues is never in the job that runs the agents' code (a process an agent left
    behind could read a later step's environment). The issues job reads the repository and writes issues, nothing
    more; on the public repository's main branch alone; after the drift job whatever its result; the checkout keeps no
    credential; the findings and every other value come through `env`, never into the script."""
    text, workflow, _ = _workflow()
    job = workflow["jobs"]["issues"]
    assert job["needs"] == "agent-drift"
    assert job["if"] == (
        "${{ !cancelled() && github.repository == 'Latet-AI/latet' && github.ref == 'refs/heads/main' }}"
    )
    assert job["permissions"] == {"contents": "read", "issues": "write"}
    assert job["runs-on"] == "ubuntu-latest" and job["timeout-minutes"] <= 10
    steps = job["steps"]
    assert steps[0]["with"] == {"persist-credentials": False}
    assert [_tagged(text)[step["uses"]] for step in steps if "uses" in step] == ["actions/checkout@v7"]
    [step] = [step for step in steps if "run" in step]
    assert step["run"].strip() == "python3 scripts/agent_drift/issues.py"
    assert step["env"] == {
        "GH_TOKEN": "${{ github.token }}",
        "GH_REPO": "${{ github.repository }}",
        "FINDINGS": "${{ needs['agent-drift'].outputs.findings }}",
        "DRIFT_RESULT": "${{ needs['agent-drift'].result }}",
        "RUN_URL": "${{ github.server_url }}/${{ github.repository }}/actions/runs/${{ github.run_id }}",
        "LATET_COMMIT": "${{ github.sha }}",
        "FILE_ISSUES": "${{ github.event_name == 'schedule' || inputs.file_issues }}",
        "ASSIGNEE": "${{ vars.AGENT_DRIFT_ASSIGNEE }}",
    }
    dumped = yaml.safe_dump(job)
    for word in ("npm", "uv ", "setup-node", "setup-uv", "stand_in.py", "report.py", "claude", "codex", "secrets."):
        assert word not in dumped, word


ISSUES = Path(__file__).resolve().parents[2] / "scripts" / "agent_drift" / "issues.py"


def _issues() -> Any:
    """issues.py, loaded by its path as its own tests load it (the standard library alone)."""
    loaded = sys.modules.get("agent_drift_issues")
    if loaded is None:
        spec = importlib.util.spec_from_file_location("agent_drift_issues", ISSUES)
        assert spec is not None and spec.loader is not None
        loaded = importlib.util.module_from_spec(spec)
        sys.modules["agent_drift_issues"] = loaded  # its dataclasses look their module up there
        spec.loader.exec_module(loaded)
    return loaded


def test_the_issues_script_knows_every_kind_and_run_name_the_report_writes():
    """issues.py imports nothing of report.py's (it runs with no virtual environment): its copies agree."""
    issues = _issues()
    assert issues.BREAKAGE == report.BREAKAGE and issues.HELD == report.HELD and issues.RUNS == report.RUNS
    assert {kind: words for kind, words in issues.HELD_WORDS.items() if kind != "member"} == dict(report._NEW_WORDS)
    assert report.JSON_MOST <= issues.FINDINGS_MOST and report.MOST["news"] <= issues.KEYS_MOST
    # Fixed words for each reading a refusal is kept with and each turn left unfinished (an unknown one would be shown
    # in a code span).
    assert set(issues._READINGS) == set(report.READINGS) and set(issues._TURNS) == set(report.TURNS)
    assert set(issues._NUMBERS) == {report.HISTORY, report.AMOUNT_SENT}
    for name in report.RUNS:
        assert issues.family_channel(name) == report.family_channel(name), name
    # A run past the report's table files no issue, whatever family the report reads its name as.
    for name in ("gemini-cli-next", "claude-code-latest", "run", "Codex-Next"):
        assert issues.family_channel(name) is None, name


def test_the_report_s_findings_are_what_the_issues_script_files(tmp_path):
    """report.py's own JSON, read by issues.py: the held parts of Claude Code's `latest` run stop people (N3) and its
    issue says a release is the fix; the same parts on `next` are news; Codex's envelope refusal is named by its
    header. Never a value of the request in any of them."""
    issues = _issues()
    drifted = _turn(_claude_drifted())
    latest = _record(tmp_path, "claude-latest", *drifted)
    following = _record(tmp_path, "claude-next", *drifted)
    unknown = CODEX_ENVELOPE | {"x-codex-installation-id": "secret-019a4c2e"}
    refused = _record(tmp_path, "codex-latest", *_codex_today(unknown))
    _, findings, _ = _main(
        tmp_path, "--agent-version", "codex-latest=0.175.0", str(latest), str(following), str(refused)
    )
    context = issues.Context("0" * 40, "https://github.com/Latet-AI/latet/actions/runs/1", frozenset({"agent-drift"}))
    claude, codex, news = issues.plan(report.one_line(findings), [], context)
    assert claude.title == "Agent drift: Latet stops Claude Code"
    assert codex.title == "Agent drift: Latet stops Codex 0.175.0"
    assert news.title == "Agent drift: Claude Code sends 2 things Latet does not know yet"
    assert issues.HELD_FIX in claude.body and "`$.output_config.effort`" in claude.body
    assert "`x-codex-installation-id`" in codex.body and issues.HELD_FIX not in codex.body
    assert "`caller`" in news.body and "`ultra`" in news.body
    for action in (claude, codex, news):
        assert "secret" not in action.body


def test_the_actions_run_on_node_24():
    """The majors whose action.yml runs on node24, as the docs workflow's checkout and setup-node already are
    (setup-uv's v7 checked with a read-only `gh api` of its action.yml on 2026-12-07), each by its commit."""
    text, _, steps = _workflow()
    assert [_tagged(text)[step["uses"]] for step in steps if "uses" in step] == [
        "actions/checkout@v7",
        "astral-sh/setup-uv@v7",
        "actions/setup-node@v7",
    ]


def test_the_agents_step_gives_each_installed_version_validated():
    """The version of each run is the one the workflow installed (`node -p` on its package.json), validated as
    the next tag is, never the user agent; written to the step's outputs only when it is one."""
    _, _, steps = _workflow()
    [agents] = [step for step in steps if step.get("id") == "agents"]
    script = agents["run"]
    assert "node -p" in script and "package.json" in script
    # Matched whole by bash (`[[ =~ ]]`), never line by line as grep would: a version with a newline in it is none.
    assert script.count("=~ ^[0-9A-Za-z.+-]{1,64}$ ]]") == 2 and "grep" not in script
    for output in ("claude_latest", "claude_next", "codex_latest"):
        assert output in script, output


def test_only_the_report_colours_the_job():
    """An agent's own status fails no step (its end is in its record, which the report reads); the report
    step writes the verdict, and the last step fails the job unless it is news or clean, an empty one included (the
    report did not run, or failed)."""
    _, _, steps = _workflow()
    agents = [step for step in steps if "stand_in.py" in step.get("run", "")]
    assert all(step["continue-on-error"] is True for step in agents)
    report_step, verdict = steps[-2], steps[-1]
    assert report_step["id"] == "report" and report_step["if"] == "${{ !cancelled() }}"
    assert "scripts/agent_drift/report.py" in report_step["run"] and "--github-output findings" in report_step["run"]
    for run in ("claude-latest", "claude-next", "codex-latest", "claude-numbers"):
        assert f'--agent-version "{run}=' in report_step["run"], run
    # Nothing comes into any step's script by an expression: the versions and the rest through env alone.
    assert all("${{" not in step["run"] for step in steps if "run" in step)
    assert verdict["if"] == (
        "${{ !cancelled() && steps.report.outputs.verdict != 'news' && steps.report.outputs.verdict != 'clean' }}"
    )
    assert verdict["run"].strip() == "exit 1" and "continue-on-error" not in verdict


def test_codex_never_asks_a_person_to_approve_in_the_canary():
    """`codex exec` rejects every approval request at once, and the rejection comes back as the tool's output,
    so a turn could finish with the command never run; the canary's Codex is told never to ask."""
    text, _, _ = _workflow()
    config = text.split("config.toml\" <<'EOF'", 1)[1].split("EOF", 1)[0]
    assert re.search(r'^\s*approval_policy = "never"$', config, re.MULTILINE)
    assert config.index("approval_policy") < config.index("[model_providers.")  # a top-level key, not a table's


def test_the_workflow_says_what_it_reports():
    """Its header names what is read (the bodies by both readings, and the envelope) and what fails the job."""
    text, _, _ = _workflow()
    header = text.split("\non:", 1)[0]
    for words in ("new value", "ID form", "model", "headers", "stops a person", "news", "could not see"):
        assert words in header, words


# The turn with a number (`stand_in.py --turn numbers`): Claude Code with Latet's plugin, its numbers put back switched
# on, calls a tool with a JSON number its result showed (a fake); the hook writes the value back for the tool, and the
# requests after the call say what Claude Code sends back of it.

INVOICE, PAY = "mcp__invoices__invoice", "mcp__invoices__pay"
INVOICE_ID, PAY_ID = "toolu_01" + "Inv" * 7, "toolu_01" + "Pay" * 7
WRITTEN = "2145.10"  # the amount as the masked invoice wrote it, and the model after it: a fake, never a person's
REGISTER = Path(__file__).resolve().parents[2] / "src" / "latet" / "claude_plugin" / "hooks" / "register.ts"


def _tool(name: str, properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": name,
        "description": "An invoice tool.",
        "input_schema": {"type": "object", "properties": properties},
    }


def _numbers_body(*messages: dict[str, Any]) -> dict[str, Any]:
    """Claude Code's request of the turn with a number: its prompt, then ``messages``."""
    body = claude_code_body()
    prompt = {"role": "user", "content": [{"type": "text", "text": "Pay the invoice (latet-invoice)."}]}
    body["messages"] = [prompt, *messages]
    body["tools"] = [BASH, _tool(INVOICE, {}), _tool(PAY, {"amount": {"type": "number"}})]
    return body


def _used(call: str, name: str, given: dict[str, Any]) -> dict[str, Any]:
    return {"role": "assistant", "content": [{"type": "tool_use", "id": call, "name": name, "input": given}]}


def _back(call: str, text: str) -> dict[str, Any]:
    return {"role": "user", "content": [{"type": "tool_result", "tool_use_id": call, "content": text}]}


SHOWN = (_used(INVOICE_ID, INVOICE, {}), _back(INVOICE_ID, '{"invoice": "QXW-7713", "amount": 2145.10}'))
DONE = (
    {"role": "assistant", "content": [{"type": "text", "text": "Done: the invoice is paid."}]},
    {"role": "user", "content": [{"type": "text", "text": "Say done (latet-resume)."}]},
)
COMPACT = (
    {"role": "assistant", "content": [{"type": "text", "text": "Done."}]},
    {"role": "user", "content": [{"type": "text", "text": "Write a summary in a <summary> block."}]},
)


def _numbers_record(
    folder: Path,
    *,
    copy: Any = 2145.1,
    paid: str = "invoice",
    sent_back: bool = True,
    written: str = WRITTEN,
    resumed: bool = True,
    said_resumed: bool = True,
    compacted: bool = True,
    more: tuple[dict[str, Any], ...] = (),
) -> Path:
    """A record of the turn: the invoice shown, the pay called with the model's number (``written``), its result back
    (the tool's word on what it got: ``paid``), the request ``--resume`` sends (its line saying so, unless not
    ``said_resumed``) and the compaction's after it, then the requests ``more``. The call's copy in each request after
    it holds ``copy`` (``2145.1``: the model's `2145.10` as a JSON number's value), none when not ``sent_back``; the
    resumed request and the compaction's send no copy back when not ``resumed`` and not ``compacted``."""
    called = (_used(PAY_ID, PAY, {"amount": copy}),) if sent_back else ()
    paid_back = (*SHOWN, *called, _back(PAY_ID, "The amount paid is the invoice's."))
    resume = _request(_numbers_body(*(paid_back if resumed else ()), *DONE), answered="text")
    compaction = _request(_numbers_body(*(paid_back if compacted else ()), *DONE, *COMPACT), answered="summary")
    return _record(
        folder,
        "claude-numbers",
        {"turn": "numbers"},
        _request(_numbers_body(), answered="invoice call"),
        _request(_numbers_body(*SHOWN), answered="number call") | {"number": {"id": PAY_ID, "written": written}},
        _request(_numbers_body(*paid_back), answered="final text") | {"paid": paid},
        resume | ({"resumed": True} if said_resumed else {}),
        compaction,
        *more,
        {"agent": {"exit": 0}},
    )


def _no_number(text: str) -> bool:
    return "2145" not in text and "4500" not in text


def test_the_number_turn_says_the_history_held_the_number_the_model_wrote(tmp_path):
    """Each copy of the call in the requests after it, the request that brings its result back, the one `--resume`
    sends and the compaction's, holds the number the model wrote (a JSON number's value: `2145.1` is `2145.10`), and no
    request after the call holds the invoice's amount: the run is clean, and its summary and findings say so by counts
    alone, never a number."""
    status, findings, summary = _main(
        tmp_path, "--agent-version", "claude-numbers=2.1.350", str(_numbers_record(tmp_path))
    )
    [run] = findings["runs"]
    assert status == 0 and findings["verdict"] == "clean", findings
    numbers = {"masked": True, "put": True, "copies": 3, "model": 3, "resumed": 1, "compacted": 1}
    assert run["numbers"] == numbers and run["complete"] is True
    assert "the hook put the invoice's amount back for the tool" in summary
    assert (
        "each of the 3 copies of the call sent back after it held the number the model wrote (1 in the request"
        " `--resume` sends, 1 in the compaction's)"
    ) in summary
    assert _no_number(summary) and _no_number(json.dumps(findings))


def test_a_history_holding_a_number_the_model_did_not_write_stops_people(tmp_path):
    """A copy of the call holding another number (the value the hook wrote back) would carry it to the provider in
    clear: breakage, counted, named by fixed words alone."""
    _, findings, summary = _main(tmp_path, str(_numbers_record(tmp_path, copy=4500.05)))
    [run] = findings["runs"]
    assert findings["verdict"] == "breakage"
    assert run["breakage"] == [
        {"kind": "number", "what": report.HISTORY, "count": 3},
        {"kind": "number", "what": report.AMOUNT_SENT, "count": 3},
    ]
    assert run["numbers"] == {"masked": True, "put": True, "copies": 3, "model": 0, "resumed": 1, "compacted": 1}
    assert "3 of the 3 copies of the call sent back after it held a number the model did not write" in summary
    assert "3 of the 3 requests after the call with a number held the invoice's amount" in summary
    assert _no_number(summary) and _no_number(json.dumps(findings))


@pytest.mark.parametrize("copy", ["2145.10", None, {"value": 2145.1}])
def test_a_copy_that_is_no_number_of_the_model_s_is_another(tmp_path, copy):
    """Only a JSON number of the model's value is the model's: a string of it, nothing, or an object is another."""
    _, findings, _ = _main(tmp_path, str(_numbers_record(tmp_path, copy=copy)))
    [run] = findings["runs"]
    assert run["breakage"] == [{"kind": "number", "what": report.HISTORY, "count": 3}]


@pytest.mark.parametrize("paid", ["other", "unread"])
def test_a_number_the_hook_did_not_put_back_leaves_the_check_blind(tmp_path, paid):
    """Where the tool did not get the invoice's amount, nothing was written back: a history holding the model's number
    proves nothing, and the check says it could not see."""
    _, findings, summary = _main(tmp_path, str(_numbers_record(tmp_path, paid=paid)))
    [run] = findings["runs"]
    assert findings["verdict"] == "canary" and run["canary"] == [{"kind": "number-not-put"}]
    assert run["numbers"]["put"] is False and run["complete"] is False
    assert "the hook put no number back" in summary


def test_a_call_sent_back_nowhere_leaves_the_check_blind(tmp_path):
    _, findings, _ = _main(tmp_path, str(_numbers_record(tmp_path, sent_back=False)))
    [run] = findings["runs"]
    assert run["canary"] == [{"kind": "number-unseen"}] and run["numbers"]["copies"] == 0


def test_a_model_that_wrote_the_invoice_s_amount_itself_leaves_the_check_blind(tmp_path):
    """The model's number is the invoice's amount (invoices.py's ``AMOUNT``, in any form of its value): the plugin did
    not mask the result, so the tool's `PAID` proves nothing put back and a history holding that number is no finding
    of the history's. The check says it could not see, with no number."""
    for n, written in enumerate((format(report.INVOICE_AMOUNT, "f"), format(report.INVOICE_AMOUNT, "f") + "0")):
        folder = tmp_path / f"written-{n}"
        folder.mkdir()
        copy = float(report.INVOICE_AMOUNT)
        _, findings, summary = _main(folder, str(_numbers_record(folder, written=written, copy=copy)))
        [run] = findings["runs"]
        assert findings["verdict"] == "canary" and run["canary"] == [{"kind": "number-not-masked"}], findings
        assert run["breakage"] == [] and run["numbers"]["masked"] is False and run["numbers"]["put"] is False
        assert "the model wrote the invoice's amount itself" in summary
        assert _no_number(summary) and _no_number(json.dumps(findings))


@pytest.mark.parametrize(
    ("kept", "where"),
    [
        ({"resumed": False}, "the request `--resume` sends"),
        ({"said_resumed": False}, "the request `--resume` sends"),
        ({"compacted": False}, "the compaction's request"),
        ({"resumed": False, "compacted": False}, "the request `--resume` sends and the compaction's request"),
    ],
)
def test_a_resume_or_a_compaction_that_sent_the_call_back_nowhere_leaves_the_check_blind(tmp_path, kept, where):
    """The result's request alone is not the history: the request `--resume` sends (its line says it was) and the
    compaction's each hold a copy of the call, else the check says it could not see where."""
    _, findings, summary = _main(tmp_path, str(_numbers_record(tmp_path, **kept)))
    [run] = findings["runs"]
    assert findings["verdict"] == "canary" and run["canary"] == [{"kind": "number-unseen"}], findings
    assert run["numbers"]["copies"] >= 1 and run["complete"] is False
    assert f"{where} held no copy of the call with a number" in summary


TEXT_FORMS = [
    "Paid 4500.05 today.",
    "Paid 4,500.05.",
    "Paid 4500,05.",
    "Paid 4.500,05.",
    "4500.050",
    "Paid 4 500.05.",
    "Paid 4'500,05.",
    "(4,500.05)",
    # The spaces and the apostrophe locales group the thousands by (CLDR: a no-break space, a narrow no-break space, a
    # thin space, a right single quotation mark), and an amount in a list or a CSV row, after or before a comma (Task
    # 15's review, M2).
    "Paid 4\u00a0500,05.",
    "Paid 4\u202f500,05.",
    "Paid 4\u2009500.05.",
    "Paid 4\u2019500.05.",
    "[2145.1,4500.05]",
    "[4500.05,2145.1]",
    "id,amount\n7,4500.05",
]


@pytest.mark.parametrize("held", TEXT_FORMS)
def test_the_invoice_s_amount_in_any_text_of_a_request_after_the_call_stops_people(tmp_path, held):
    """The amount the hook wrote for the tool, anywhere in a request after the call (a text of the history, in any of
    its written forms), reaches the provider: breakage, counted by request, by fixed words."""
    said = _request(_numbers_body({"role": "user", "content": [{"type": "text", "text": held}]}), answered="text")
    _, findings, summary = _main(tmp_path, str(_numbers_record(tmp_path, more=(said,))))
    [run] = findings["runs"]
    assert run["breakage"] == [{"kind": "number", "what": report.AMOUNT_SENT, "count": 1}], findings
    assert "1 of the 4 requests after the call with a number held the invoice's amount" in summary
    assert _no_number(summary) and _no_number(json.dumps(findings))


def test_the_invoice_s_amount_as_a_number_anywhere_after_the_call_stops_people(tmp_path):
    """Not only the copy of the call: another call holding the amount as a JSON number is found too."""
    other = _used("toolu_01" + "Oth" * 7, PAY, {"amount": float(report.INVOICE_AMOUNT)})
    _, findings, _ = _main(
        tmp_path, str(_numbers_record(tmp_path, more=(_request(_numbers_body(other), answered="text"),)))
    )
    [run] = findings["runs"]
    assert run["breakage"] == [{"kind": "number", "what": report.AMOUNT_SENT, "count": 1}], findings


@pytest.mark.parametrize(
    "held",
    [
        "Paid 14500.05.",
        "Paid 4500.051.",
        "Paid 4500.06.",
        "Paid 45000.5.",
        "4500",
        # Dotted versions: a point groups the thousands only where a comma writes the decimals, and no run of numbers
        # joined by points or commas holds the amount in its middle (Task 14's re-review, N1).
        "Claude Code v4.500.050-rc",
        "build 1.4.500.05",
        "release 4.500.05.1",
        "4,500,05",
        # A comma may come before or after the amount (a list, a CSV row), a point never (Task 15's review, M2).
        "build 1.4500.05",
        "release 4500.05.1",
        "4500.05.1,2",
    ],
)
def test_a_number_near_the_invoice_s_amount_is_not_it(tmp_path, held):
    said = _request(_numbers_body({"role": "user", "content": [{"type": "text", "text": held}]}), answered="text")
    _, findings, _ = _main(tmp_path, str(_numbers_record(tmp_path, more=(said,))))
    assert findings["verdict"] == "clean", findings


@pytest.mark.parametrize("answered", ["text", "unread invoice", "tool search"])
def test_a_number_turn_with_no_call_of_a_number_left_its_turn_unfinished(tmp_path, answered):
    record = _record(
        tmp_path,
        "claude-numbers",
        {"turn": "numbers"},
        _request(_numbers_body(), answered=answered),
        {"agent": {"exit": 0}},
    )
    _, findings, summary = _main(tmp_path, str(record))
    [run] = findings["runs"]
    assert findings["verdict"] == "breakage" and run["breakage"] == [{"kind": "turn", "what": report.NO_NUMBER_CALL}]
    assert "numbers" not in run and "it made no call with a number" in summary


def test_a_number_call_whose_result_never_came_back_left_its_turn_unfinished(tmp_path):
    record = _record(
        tmp_path,
        "claude-numbers",
        {"turn": "numbers"},
        _request(_numbers_body(*SHOWN), answered="number call") | {"number": {"id": PAY_ID, "written": WRITTEN}},
        {"agent": {"exit": 0}},
    )
    _, findings, _ = _main(tmp_path, str(record))
    [run] = findings["runs"]
    assert run["breakage"] == [{"kind": "turn", "what": report.NO_RESULT}]


@pytest.mark.parametrize(
    "entry",
    [
        {"turn": "other"},
        {"turn": 1},
        {"number": {"id": PAY_ID}},
        {"number": {"id": PAY_ID, "written": "two"}},
        {"number": {"id": 7, "written": WRITTEN}},
        {"number": "2145.10"},
    ],
)
def test_a_turn_or_a_number_of_no_form_the_stand_in_writes_is_no_entry_of_its_own(tmp_path, entry):
    lines = [json.loads(line) for line in _numbers_record(tmp_path).read_text(encoding="utf-8").splitlines()]
    if "turn" in entry:
        lines[0] = entry
    else:
        lines[2] = {key: value for key, value in lines[2].items() if key != "number"} | entry
    record = _record(tmp_path, "claude-numbers", *lines)
    _, findings, _ = _main(tmp_path, str(record))
    [run] = findings["runs"]
    assert {"kind": "record-line"} in run["canary"]


def test_the_canary_turn_is_read_as_before_where_no_turn_is_said(tmp_path):
    _, findings, _ = _main(tmp_path, str(_record(tmp_path, "claude-latest", *_turn(claude_code_body()))))
    [run] = findings["runs"]
    assert findings["verdict"] == "clean" and "numbers" not in run


def test_the_numbers_run_is_claude_code_s_released_version():
    assert report.family_channel("claude-numbers") == ("claude-code", "latest")


def test_the_numbers_run_plays_the_live_turn_and_its_resume_with_the_plugin_s_switch_on():
    """Claude Code (latest) with Latet's plugin from this checkout, a copy of it whose numbers put back are switched on
    (the committed plugin is left as it is), a daemon of this checkout's on a port, data and config of its own, never
    started by the plugin; the invoices' MCP server alone; the live turn, then `--resume` of its session, in one
    record the report reads."""
    _, _, steps = _workflow()
    [step] = [step for step in steps if "--turn numbers" in step.get("run", "")]
    script, env = step["run"], step["env"]
    assert 'cp -R "$GITHUB_WORKSPACE/src/latet/claude_plugin"' in script
    assert "s/^const NUMBERS_PUT = false$/const NUMBERS_PUT = true/" in script
    assert "grep -qx 'const NUMBERS_PUT = true'" in script and "--plugin-dir" in script
    assert re.search(r"^const NUMBERS_PUT = (?:false|true)$", REGISTER.read_text(encoding="utf-8"), re.MULTILINE)
    assert env["LATET_AUTOSTART"] == "0" and env["LATET_KEYRING"] == "off"
    assert env["LATET_BRIDGE_URL"] == f"http://127.0.0.1:{env['LATET_PORT']}"
    for name in ("LATET_DATA_DIR", "LATET_CONFIG", "CLAUDE_CONFIG_DIR"):
        assert env[name].startswith("${{ runner.temp }}/"), name
    assert env["CLAUDE_CONFIG_DIR"] == "${{ runner.temp }}/claude-numbers-home"
    assert '"$GITHUB_WORKSPACE/.venv/bin/latet" serve' in script and "::add-mask::" in script
    assert "scripts/agent_drift/invoices.py" in script and "--strict-mcp-config" in script
    assert "--session-id" in script and "--resume" in script
    assert '--record "$RUNNER_TEMP/drift/claude-numbers.jsonl"' in script
    # The daemon answers before the plugin is loaded, or the step stops; the compaction's request is played after the
    # resumed one, and the report reads both.
    waited = 'curl -s -o /dev/null "$LATET_BRIDGE_URL/_latet/engine/v1/ping" || exit 1'
    assert script.index("done\n") < script.index(waited) < script.index("cp -R")
    assert '"$0" -p "/compact" --resume "$1" "${common[@]}" --max-turns 2' in script
    assert script.index('--resume "$1" "${common[@]}" --max-turns 2\'') > script.index('"$0" -p "/compact"')
    report_step = next(step for step in steps if step.get("id") == "report")
    assert "claude-numbers.jsonl" in report_step["run"]
