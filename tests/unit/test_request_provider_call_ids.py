"""Tool call ids that OpenAI-compatible providers issue, sent back in the next request: each provider's own form passes
by its own grammar, with its anchor, on Chat Completions and on the Messages, Responses and Gemini protocols, where a
gateway that serves an agent such a provider's model hands the id on (free-claude-code before Claude Code, Codex or
Gemini CLI, issue #27), and so does the gateway's own (``tool_`` and a UUID) for a call the provider gave no id; on
Chat Completions, Messages and Responses anything else stays a correlation-identifier refusal, and on Gemini what its
own grammars do not admit either.

- Mistral: ``^[a-zA-Z0-9]{9}$`` (mistral-common 5bd2a815 ``protocol/instruct/validator.py:50``, enforced on the
  assistant's tool calls and the tool messages, 544-584).
- llama.cpp's server: ``gen_tool_call_id()`` is ``random_string()``, 32 of ``[0-9A-Za-z]`` (7071ba37
  ``tools/server/server-common.cpp:168-188``).
- vLLM: ``make_tool_call_id`` gives ``chatcmpl-tool-{random_uuid()}``, 16 hex digits at 81a28794
  (``vllm/renderers/chat_utils/tool_call.py:27-32``, ``vllm/utils/__init__.py:11-12``; earlier releases 32), and for
  Kimi K2 ``functions.{name}:{index}`` (the same function), as Moonshot's API names them.
- free-claude-code 88a00ba038: ``f"tool_{uuid.uuid4()}"`` where the provider gave no id, or one the history already
  holds (``src/free_claude_code/core/chat_completions/tool_calls.py:636-638``).
"""

from __future__ import annotations

import pytest

from latet.gateway.body_coverage import Ledger, UnknownMembers, inspect_body
from latet.gateway.routes import Upstream
from latet.protocols.base import BodyScan

LOCAL = Upstream("llama", "/llama", "http://192.168.1.20:8080/v1")
# A gateway on this computer that Claude Code is routed to, as the issue's free-claude-code on its default port.
GATEWAY = Upstream("anthropic", "/anthropic", "http://127.0.0.1:8082")
GEMINI = Upstream("gemini", "/gemini", "https://generativelanguage.googleapis.com", refuses_unread=True)


def _chat(call_id: str, name: str = "read_file") -> dict:
    call = {"id": call_id, "type": "function", "function": {"name": name, "arguments": '{"path": "notes.txt"}'}}
    return {
        "model": "gpt-4.1-mini",
        "messages": [
            {"role": "user", "content": "Who wrote notes.txt?"},
            {"role": "assistant", "content": None, "tool_calls": [call]},
            {"role": "tool", "tool_call_id": call_id, "content": "Written by the team."},
        ],
    }


def _responses(call_id: str) -> dict:
    return {
        "model": "gpt-4.1-mini",
        "input": [
            {"type": "function_call", "call_id": call_id, "name": "read_file", "arguments": "{}"},
            {"type": "function_call_output", "call_id": call_id, "output": "done"},
        ],
    }


def _messages(call_id: str) -> dict:
    """Claude Code's request after the model called Bash through the gateway: the call, and its result."""
    call = {"type": "tool_use", "id": call_id, "name": "Bash", "input": {"command": "ls"}}
    return {
        "model": "claude-sonnet-4-5",
        "max_tokens": 1024,
        "messages": [
            {"role": "user", "content": [{"type": "text", "text": "List the files here."}]},
            {"role": "assistant", "content": [call]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": call_id, "content": "notes.txt"}]},
        ],
    }


def _gemini(call_id: str) -> dict:
    """Gemini CLI's request after the model read a file through the gateway: the call, and its response."""
    call = {"functionCall": {"id": call_id, "name": "read_file", "args": {"absolute_path": "notes.txt"}}}
    answer = {"functionResponse": {"id": call_id, "name": "read_file", "response": {"output": "Written by the team."}}}
    return {
        "contents": [
            {"role": "user", "parts": [{"text": "Who wrote notes.txt?"}]},
            {"role": "model", "parts": [call]},
            {"role": "user", "parts": [answer]},
        ]
    }


def _problem(body: dict, protocol: str = "chat") -> str | None:
    return inspect_body(body, protocol, LOCAL, BodyScan(), False, Ledger()).problem


def _messages_problem(call_id: str, verify: bool, unknown_members: UnknownMembers = "check") -> str | None:
    return inspect_body(
        _messages(call_id), "anthropic", GATEWAY, BodyScan(), verify, Ledger(), unknown_members=unknown_members
    ).problem


PROVIDERS = {
    "mistral": "D681PevKs",
    "llama.cpp": "aZ3kQ9mB7xT2vW5nR8pL1cF4hJ6dS0yE",
    "vllm": "chatcmpl-tool-9f8e7d6c5b4a3210",
    "vllm, earlier": "chatcmpl-tool-0123456789abcdef0123456789abcdef",
    "kimi": "functions.read_file:0",
    "free-claude-code's own": "tool_3f2b8c1e-9a4d-4e7f-8b6a-1c2d3e4f5a6b",
}


@pytest.mark.parametrize("call_id", PROVIDERS.values(), ids=PROVIDERS.keys())
def test_a_providers_own_tool_call_id_passes_on_chat_completions(call_id):
    assert _problem(_chat(call_id)) is None


def test_kimis_id_names_a_tool_and_its_index():
    assert _problem(_chat("functions.mcp__crm__list-accounts:12", "mcp__crm__list-accounts")) is None


OUTSIDE = [
    "D681PevK",  # 8: Mistral's are 9
    "D681PevKs0",  # 10, and not llama.cpp's 32
    "D681PevK-",
    "aZ3kQ9mB7xT2vW5nR8pL1cF4hJ6dS0y",  # 31
    "chatcmpl-tool-9F8E7D6C5B4A3210",  # random_uuid is lowercase hex
    "chatcmpl-tool-9f8e7d6c5b4a321",
    "chatcmpl-tool-mario.rossi",
    "functions.read_file:",
    "functions.read file:0",
    "functions.mario.rossi@example.com:0",
    "tool_3f2b8c1e-9a4d-4e7f-8b6a",  # not a whole UUID
    "tool_mario.rossi",
    "mario.rossi@example.com",
    "the tool call",
]


@pytest.mark.parametrize("call_id", OUTSIDE)
def test_an_id_outside_every_providers_form_is_refused(call_id):
    assert _problem(_chat(call_id)) == "request body refused (correlation identifier)"


@pytest.mark.parametrize("unknown_members", ["check", "ask", "refuse"])
@pytest.mark.parametrize("verify", [True, False])
@pytest.mark.parametrize("call_id", PROVIDERS.values(), ids=PROVIDERS.keys())
def test_a_providers_own_tool_call_id_passes_on_messages(call_id, verify, unknown_members):
    """The id is a known form, not a new part: it passes in every mode, with no card, and the final check reads it."""
    inspection = inspect_body(
        _messages(call_id), "anthropic", GATEWAY, BodyScan(), verify, Ledger(), unknown_members=unknown_members
    )
    assert inspection.problem is None and inspection.new_parts == []
    assert call_id in inspection.semantic


@pytest.mark.parametrize("unknown_members", ["check", "ask"])
@pytest.mark.parametrize("call_id", PROVIDERS.values(), ids=PROVIDERS.keys())
def test_a_providers_own_tool_call_id_passes_on_responses(call_id, unknown_members):
    inspection = inspect_body(
        _responses(call_id), "responses", LOCAL, BodyScan(), False, Ledger(), unknown_members=unknown_members
    )
    assert inspection.problem is None and inspection.new_parts == []
    assert call_id in inspection.semantic


@pytest.mark.parametrize("call_id", PROVIDERS.values(), ids=PROVIDERS.keys())
def test_a_providers_own_tool_call_id_passes_on_gemini(call_id):
    """Kimi K2's form was refused here (its . and :); the others already passed by the model's own id's grammar."""
    inspection = inspect_body(_gemini(call_id), "gemini", GEMINI, BodyScan(), False, Ledger())
    assert inspection.problem is None and call_id in inspection.semantic


@pytest.mark.parametrize("call_id", ["functions.mario.rossi@example.com:0", "mario.rossi@example.com", "the tool call"])
def test_an_id_outside_every_form_is_refused_on_gemini(call_id):
    assert (
        inspect_body(_gemini(call_id), "gemini", GEMINI, BodyScan(), False, Ledger()).problem
        == "request body refused (correlation identifier)"
    )


@pytest.mark.parametrize("verify", [True, False])
@pytest.mark.parametrize("call_id", OUTSIDE)
def test_an_id_outside_every_providers_form_is_refused_on_messages(call_id, verify):
    assert _messages_problem(call_id, verify) == "request body refused (correlation identifier)"


@pytest.mark.parametrize("call_id", OUTSIDE)
def test_an_id_outside_every_providers_form_is_refused_on_responses(call_id):
    assert _problem(_responses(call_id), "responses") == "request body refused (correlation identifier)"


def test_a_result_naming_an_id_no_call_declared_is_still_refused_on_messages():
    """A provider's form passes as an id; a tool result still names one the request's own calls declared."""
    body = _messages("chatcmpl-tool-9f8e7d6c5b4a3210")
    body["messages"][2]["content"][0]["tool_use_id"] = "chatcmpl-tool-0123456789abcdef"
    problem = inspect_body(body, "anthropic", GATEWAY, BodyScan(), True, Ledger()).problem
    assert problem == "request body refused (correlation reference)"
