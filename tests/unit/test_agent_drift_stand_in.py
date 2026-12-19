"""The daily check's stand-in of the providers (`scripts/agent_drift/stand_in.py`): it streams a scripted turn, a call
of a harmless shell command and then a final text, on Anthropic's Messages API and OpenAI's Responses API, in the forms
the agents read; it records each request without a credential's value, in the form the report reads; and it runs the
agent, recording how it ended (its status, or that it hung or never started). The requests are synthetic."""

from __future__ import annotations

import http.client
import importlib.util
import json
import socket
import subprocess
import sys
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from .test_agent_drift_report import BASH, CLAUDE_CODE, CODEX, EXEC, _workflow, claude_code_body, codex_body, report

_SPEC = importlib.util.spec_from_file_location(
    "agent_drift_stand_in", Path(__file__).resolve().parents[2] / "scripts" / "agent_drift" / "stand_in.py"
)
assert _SPEC is not None and _SPEC.loader is not None
stand_in = importlib.util.module_from_spec(_SPEC)
sys.modules["agent_drift_stand_in"] = stand_in
_SPEC.loader.exec_module(stand_in)

ANTHROPIC_KEY = "sk-ant-api03-drift-stand-in-not-a-key"
OPENAI_KEY = "sk-drift-stand-in-not-a-key"


@pytest.fixture
def served(tmp_path) -> Iterator[tuple[int, Path, Any]]:
    path = tmp_path / "run.jsonl"
    recorder = stand_in.Recorder(path)
    server = stand_in.serve(0, recorder)
    try:
        yield server.server_address[1], path, recorder
    finally:
        server.shutdown()
        server.server_close()
        recorder.close()


def _post(port: int, target: str, body: dict[str, Any], headers: dict[str, str]) -> tuple[int, str, str]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.request("POST", target, json.dumps(body).encode(), headers)
        answer = connection.getresponse()
        return answer.status, answer.getheader("content-type") or "", answer.read().decode()
    finally:
        connection.close()


def _events(stream: str) -> list[tuple[str, dict[str, Any]]]:
    """An SSE stream's events, each by its name and its data, which names its type again."""
    events = []
    for block in stream.split("\n\n"):
        if not block.strip():
            continue
        lines = dict(line.split(": ", 1) for line in block.split("\n"))
        data = json.loads(lines["data"])
        assert data["type"] == lines["event"]
        events.append((lines["event"], data))
    return events


def _first_claude() -> dict[str, Any]:
    body = claude_code_body()
    body["messages"] = body["messages"][:1]
    return body


def _first_codex() -> dict[str, Any]:
    body = codex_body()
    body["input"] = body["input"][:1]
    return body


def test_the_messages_stand_in_streams_a_call_of_bash_then_a_final_text(served):
    port, _, _ = served
    headers = CLAUDE_CODE | {"x-api-key": ANTHROPIC_KEY}
    status, kind, stream = _post(port, "/anthropic/v1/messages?beta=true", _first_claude(), headers)
    assert status == 200 and kind.startswith("text/event-stream")
    events = _events(stream)
    assert [name for name, _ in events] == [
        "message_start",
        "content_block_start",
        "content_block_delta",
        "content_block_stop",
        "message_delta",
        "message_stop",
    ]
    message = events[0][1]["message"]
    assert message["role"] == "assistant" and message["model"] == "claude-sonnet-4-5"
    assert message["id"].startswith("msg_") and message["usage"]["input_tokens"] > 0
    call = events[1][1]["content_block"]
    assert call["type"] == "tool_use" and call["name"] == "Bash" and call["id"].startswith("toolu_")
    delta = events[2][1]["delta"]
    assert delta["type"] == "input_json_delta"
    assert json.loads(delta["partial_json"]) == {"command": "echo latet-canary", "description": "Print a word"}
    assert events[4][1]["delta"]["stop_reason"] == "tool_use"

    _, _, stream = _post(port, "/anthropic/v1/messages?beta=true", claude_code_body(), headers)
    events = _events(stream)
    assert events[1][1]["content_block"] == {"type": "text", "text": ""}
    assert events[2][1]["delta"] == {"type": "text_delta", "text": stand_in.FINAL}
    assert events[4][1]["delta"]["stop_reason"] == "end_turn"


def test_the_messages_stand_in_answers_whole_when_not_asked_to_stream(served):
    port, _, _ = served
    status, kind, text = _post(port, "/anthropic/v1/messages", _first_claude() | {"stream": False}, CLAUDE_CODE)
    message = json.loads(text)
    assert status == 200 and kind.startswith("application/json")
    assert message["type"] == "message" and message["stop_reason"] == "tool_use"
    assert message["content"][0]["input"]["command"] == "echo latet-canary"
    status, _, text = _post(port, "/anthropic/v1/messages/count_tokens", _first_claude(), CLAUDE_CODE)
    assert status == 200 and json.loads(text)["input_tokens"] > 0


def test_the_responses_stand_in_streams_a_call_of_the_shell_then_a_final_text(served):
    port, _, _ = served
    headers = CODEX | {"authorization": f"Bearer {OPENAI_KEY}"}
    status, kind, stream = _post(port, "/openai/v1/responses", _first_codex(), headers)
    assert status == 200 and kind.startswith("text/event-stream")
    events = _events(stream)
    assert [name for name, _ in events] == [
        "response.created",
        "response.in_progress",
        "response.output_item.added",
        "response.function_call_arguments.delta",
        "response.function_call_arguments.done",
        "response.output_item.done",
        "response.completed",
    ]
    assert [data["sequence_number"] for _, data in events] == list(range(7))
    assert events[2][1]["item"]["arguments"] == "" and events[2][1]["item"]["status"] == "in_progress"
    call = events[5][1]["item"]
    assert call["type"] == "function_call" and call["name"] == "exec_command" and call["status"] == "completed"
    assert call["call_id"].startswith("call_") and json.loads(call["arguments"]) == {"cmd": "echo latet-canary"}
    assert events[3][1]["delta"] == events[4][1]["arguments"] == call["arguments"]
    completed = events[6][1]["response"]
    assert completed["id"].startswith("resp_") and completed["status"] == "completed"
    assert completed["output"] == [call] and completed["usage"]["total_tokens"] > 0

    _, _, stream = _post(port, "/openai/v1/responses", codex_body(), headers)
    events = _events(stream)
    assert [name for name, _ in events] == [
        "response.created",
        "response.in_progress",
        "response.output_item.added",
        "response.content_part.added",
        "response.output_text.delta",
        "response.output_text.done",
        "response.content_part.done",
        "response.output_item.done",
        "response.completed",
    ]
    message = events[7][1]["item"]
    assert message["type"] == "message" and message["role"] == "assistant" and message["id"].startswith("msg_")
    assert message["content"] == [{"type": "output_text", "text": stand_in.FINAL, "annotations": []}]
    assert events[4][1]["delta"] == events[5][1]["text"] == stand_in.FINAL
    assert events[8][1]["response"]["output"] == [message]


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        (BASH, {"command": "echo latet-canary", "description": "Print a word"}),
        (EXEC, {"cmd": "echo latet-canary"}),
        (
            {"type": "function", "name": "shell", "parameters": {"properties": {"command": {"type": "array"}}}},
            {"command": ["echo", "latet-canary"]},
        ),
        (
            {
                "type": "function",
                "name": "shell_command",
                "parameters": {"properties": {"command": {"type": "string"}}},
            },
            {"command": "echo latet-canary"},
        ),
    ],
)
def test_the_command_is_given_as_the_tools_schema_asks(tool, arguments):
    found = stand_in.shell_tool([{"name": "Read", "input_schema": {}}, tool])
    assert found is not None and found[0] == tool["name"] and found[1] == arguments


# Codex 0.172.0 gives its tools in the input's first item, its shell a function of the JavaScript `exec` tool.
CODE_MODE_TOOLS = {
    "type": "additional_tools",
    "id": "at_01a213d2-676f-7e70-ab6a-36e7d3007472",
    "role": "developer",
    "tools": [
        {
            "type": "namespace",
            "name": "functions",
            "description": "",
            "tools": [
                {
                    "type": "custom",
                    "name": "exec",
                    "description": "Run JavaScript code to orchestrate tool calls.",
                    "format": {"type": "grammar", "syntax": "lark", "definition": "start: /[\\s\\S]+/"},
                }
            ],
        }
    ],
}


def test_a_namespace_s_tools_are_offered_too():
    found = stand_in.shell_tool([{"type": "namespace", "name": "functions", "tools": [EXEC]}])
    assert found == ("exec_command", {"cmd": "echo latet-canary"})


def test_codex_0_172_s_exec_in_its_tools_item_is_called_with_the_code_that_runs_the_command():
    found = stand_in.shell_tool(stand_in.offered_tools({"input": [CODE_MODE_TOOLS]}))
    assert found == ("exec", stand_in.CODE)
    assert 'await tools.exec_command({cmd: "echo latet-canary"})' in stand_in.CODE


def test_the_responses_stand_in_streams_a_freeform_call_of_exec_then_a_final_text(served):
    port, _, _ = served
    headers = CODEX | {"authorization": f"Bearer {OPENAI_KEY}"}
    ask = {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "run it"}]}
    body = {"model": "gpt-6.2-sol", "stream": True, "input": [CODE_MODE_TOOLS, ask]}
    _, _, stream = _post(port, "/openai/v1/responses", body, headers)
    events = _events(stream)
    assert [name for name, _ in events] == [
        "response.created",
        "response.in_progress",
        "response.output_item.added",
        "response.custom_tool_call_input.delta",
        "response.custom_tool_call_input.done",
        "response.output_item.done",
        "response.completed",
    ]
    assert events[2][1]["item"]["input"] == "" and events[2][1]["item"]["status"] == "in_progress"
    call = events[5][1]["item"]
    assert call["type"] == "custom_tool_call" and call["name"] == "exec" and call["input"] == stand_in.CODE
    assert call["id"].startswith("ctc_") and call["call_id"].startswith("call_")
    assert events[3][1]["delta"] == events[4][1]["input"] == stand_in.CODE
    output = {"type": "custom_tool_call_output", "call_id": call["call_id"], "output": "latet-canary"}
    _, _, stream = _post(port, "/openai/v1/responses", body | {"input": [CODE_MODE_TOOLS, ask, call, output]}, headers)
    assert _events(stream)[-1][1]["response"]["output"][0]["content"][0]["text"] == stand_in.FINAL


def test_a_request_without_a_shell_tool_is_answered_with_text(served):
    port, path, _ = served
    body = _first_claude()
    del body["tools"]
    _, _, stream = _post(port, "/anthropic/v1/messages", body, CLAUDE_CODE)
    assert _events(stream)[1][1]["content_block"]["type"] == "text"
    assert json.loads(path.read_text(encoding="utf-8"))["answered"] == "text"


def test_each_request_is_recorded_without_a_credentials_value_as_the_report_reads_it(served):
    port, path, recorder = served
    claude = CLAUDE_CODE | {"x-api-key": ANTHROPIC_KEY}
    codex = CODEX | {"authorization": f"Bearer {OPENAI_KEY}"}
    _post(port, "/anthropic/v1/messages?beta=true", _first_claude(), claude)
    _post(port, "/anthropic/v1/messages?beta=true", claude_code_body(), claude)
    _post(port, "/openai/v1/responses", _first_codex(), codex)
    _post(port, "/openai/v1/responses", codex_body(), codex)
    recorder.write({"agent": {"exit": 0}})
    text = path.read_text(encoding="utf-8")
    assert ANTHROPIC_KEY not in text and OPENAI_KEY not in text
    entries = [json.loads(line) for line in text.splitlines()]
    assert [entry.get("answered") for entry in entries] == ["tool call", "final text", "tool call", "final text", None]
    first = entries[0]["request"]
    assert first["method"] == "POST" and first["path"] == "/anthropic/v1/messages" and first["query"] == "beta=true"
    # Each credential header by its name and the bucket of its value's length, never the value; the others as sent.
    assert first["credentials"] == [["x-api-key", "ok"]] and "x-api-key" not in dict(first["headers"])
    assert dict(first["headers"])["x-claude-code-session-id"] == CLAUDE_CODE["x-claude-code-session-id"]
    assert first["body"] == _first_claude()
    assert entries[2]["request"]["credentials"] == [["authorization", "ok"]]
    assert "authorization" not in dict(entries[2]["request"]["headers"])
    findings = path.with_suffix(".json")
    assert report.main(["--summary", str(path.with_suffix(".md")), "--json", str(findings), str(path)]) == 0
    # Read as the gateway reads them, the envelope included (each credential a placeholder of its form): clean.
    assert json.loads(findings.read_text(encoding="ascii"))["verdict"] == "clean"


LONG_KEY = "sk-drift-stand-in-long-" + "k" * 9000


def test_a_credential_is_recorded_by_the_bucket_of_its_length_and_a_header_sent_twice_twice(served):
    """A credential's value is never recorded, nor its exact length: only whether it is empty, of an ordinary length,
    or past the 8192 bytes Latet takes; the other headers as they were sent, in order, one sent twice twice, so the
    report admits what the gateway would have been given."""
    port, path, recorder = served
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    body = json.dumps(_first_codex()).encode()
    try:
        connection.putrequest("POST", "/openai/v1/responses")
        for name, value in [
            ("Content-Type", "application/json"),
            ("Originator", "codex_exec"),
            ("Authorization", ""),
            ("X-Api-Key", LONG_KEY),
            ("Cookie", f"session={OPENAI_KEY}"),
            ("Originator", "codex_exec"),
            ("Content-Length", str(len(body))),
        ]:
            connection.putheader(name, value)
        connection.endheaders(body)
        assert connection.getresponse().read()
    finally:
        connection.close()
    recorder.write({"agent": {"exit": 0}})
    text = path.read_text(encoding="utf-8")
    assert LONG_KEY[-100:] not in text and OPENAI_KEY not in text and "9023" not in text
    request = json.loads(text.splitlines()[0])["request"]
    assert request["credentials"] == [["authorization", "empty"], ["x-api-key", "long"], ["cookie", "ok"]]
    assert [name for name, _ in request["headers"]].count("originator") == 2
    findings = path.with_suffix(".json")
    assert report.main(["--summary", str(path.with_suffix(".md")), "--json", str(findings), str(path)]) == 0
    [found] = json.loads(findings.read_text(encoding="ascii"))["runs"]
    assert found["breakage"][0] == {
        "kind": "refused",
        "reading": "envelope",
        "code": "envelope-header-duplicate",
        "request": "POST /openai/v1/responses",
        "count": 1,
    }


def test_another_call_is_recorded_and_answered_not_found(served):
    port, path, _ = served
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.request("GET", "/openai/v1/models")
        answer = connection.getresponse()
        assert answer.status == 404 and json.loads(answer.read())["error"]
    finally:
        connection.close()
    entry = json.loads(path.read_text(encoding="utf-8"))
    assert entry["request"]["method"] == "GET" and entry["request"]["body"] is None
    assert entry["answered"] == "not found"


def test_a_body_that_is_no_json_is_recorded_unreadable_and_the_report_fails_it(served):
    port, path, recorder = served
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.request("POST", "/anthropic/v1/messages", b"{not json", CLAUDE_CODE)
        answer = connection.getresponse()
        assert answer.status == 400 and json.loads(answer.read())["error"]["type"] == "invalid_request_error"
    finally:
        connection.close()
    recorder.write({"agent": {"exit": 0}})
    entry = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    assert entry["request"]["body"] is None and entry["request"]["unreadable"] == "JSONDecodeError"
    summary, findings = path.with_suffix(".md"), path.with_suffix(".json")
    assert report.main(["--summary", str(summary), "--json", str(findings), str(path)]) == 0
    written = summary.read_text(encoding="utf-8")
    assert "request 1, `POST /anthropic/v1/messages`: refused (unreadable body: JSONDecodeError)" in written
    [found] = json.loads(findings.read_text(encoding="ascii"))["runs"]
    assert found["breakage"][0] == {
        "kind": "refused",
        "reading": "both",
        "code": "unreadable body",
        "error": "JSONDecodeError",
        "request": "POST /anthropic/v1/messages",
        "count": 1,
    }


def test_an_agent_that_hangs_is_stopped_and_recorded(tmp_path):
    recorder = stand_in.Recorder(tmp_path / "run.jsonl")
    try:
        assert stand_in.supervise([sys.executable, "-c", "import time; time.sleep(60)"], 1, recorder) == 124
    finally:
        recorder.close()
    assert json.loads((tmp_path / "run.jsonl").read_text(encoding="utf-8")) == {"agent": {"timeout": 1}}


def test_an_agent_that_crashes_or_never_starts_is_recorded(tmp_path):
    recorder = stand_in.Recorder(tmp_path / "run.jsonl")
    try:
        assert stand_in.supervise([sys.executable, "-c", "raise SystemExit(3)"], 120, recorder) == 3
        assert stand_in.supervise([str(tmp_path / "no-such-agent")], 120, recorder) == 127
    finally:
        recorder.close()
    entries = [json.loads(line) for line in (tmp_path / "run.jsonl").read_text(encoding="utf-8").splitlines()]
    assert entries == [{"agent": {"exit": 3}}, {"agent": {"error": "FileNotFoundError"}}]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


# An agent of a few lines: one request to the stand-in, at the port it is given, its answer read to the end.
AGENT = """
import http.client, json, sys
connection = http.client.HTTPConnection("127.0.0.1", int(sys.argv[1]), timeout=30)
body = {"model": "claude-sonnet-4-5", "max_tokens": 64, "messages": [{"role": "user", "content": "hello"}]}
connection.request("POST", "/anthropic/v1/messages", json.dumps(body), {"content-type": "application/json"})
assert connection.getresponse().read()
"""


def test_the_stand_in_serves_the_agent_it_runs_and_records_its_end(tmp_path):
    port = _free_port()
    path = tmp_path / "run.jsonl"
    command = [sys.executable, "-c", AGENT, str(port)]
    assert stand_in.main(["--port", str(port), "--record", str(path), "--timeout", "120", "--", *command]) == 0
    entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [entry.get("answered") for entry in entries] == ["text", None]
    assert entries[1] == {"agent": {"exit": 0}}


# The turn with a number (`--turn numbers`, design 0.19.0 section 6, "The plugin"): an invoice's amount shown by one tool
# of the invoices server (`scripts/agent_drift/invoices.py`), its fake written as a JSON number in the call of the
# other, and the requests that carry that call back read for the number their copy holds. The amounts are test values.

INVOICES = Path(__file__).resolve().parents[2] / "scripts" / "agent_drift" / "invoices.py"
_INVOICES_SPEC = importlib.util.spec_from_file_location("agent_drift_invoices", INVOICES)
assert _INVOICES_SPEC is not None and _INVOICES_SPEC.loader is not None
invoices = importlib.util.module_from_spec(_INVOICES_SPEC)
sys.modules["agent_drift_invoices"] = invoices
_INVOICES_SPEC.loader.exec_module(invoices)

INVOICE_TOOL = {
    "name": "mcp__invoices__invoice",
    "description": "Shows the invoice to pay.",
    "input_schema": {"type": "object", "properties": {}},
}
PAY_TOOL = {
    "name": "mcp__invoices__pay",
    "description": "Pays the invoice.",
    "input_schema": {"type": "object", "properties": {"amount": {"type": "number"}}, "required": ["amount"]},
}
AGENT_TOOL = {
    "name": "Agent",
    "description": "Starts a sub-agent.",
    "input_schema": {
        "type": "object",
        "properties": {"description": {"type": "string"}, "prompt": {"type": "string"}},
        "required": ["description", "prompt"],
    },
}
INVOICE_ID, PAY_ID, AGENT_ID = "toolu_01" + "Inv" * 7, "toolu_01" + "Pay" * 7, "toolu_01" + "Agt" * 7
MASKED_INVOICE = '{"invoice": "QXW-7713", "amount": 2145.10}'  # as the plugin hands it on: the amount's fake


@pytest.fixture
def numbers(tmp_path) -> Iterator[tuple[int, Path, Any]]:
    path = tmp_path / "numbers.jsonl"
    recorder = stand_in.Recorder(path)
    server = stand_in.serve(0, recorder, turn="numbers")
    try:
        yield server.server_address[1], path, recorder
    finally:
        server.shutdown()
        server.server_close()
        recorder.close()


def _text(text: str) -> dict[str, Any]:
    return {"role": "user", "content": [{"type": "text", "text": text}]}


def _called(tool_id: str, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {"role": "assistant", "content": [{"type": "tool_use", "id": tool_id, "name": name, "input": arguments}]}


def _result(tool_id: str, content: Any) -> dict[str, Any]:
    return {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tool_id, "content": content}]}


def _numbers_body(*messages: dict[str, Any], tools: tuple[dict[str, Any], ...] = (BASH, INVOICE_TOOL, PAY_TOOL)):
    return {
        "model": "claude-sonnet-4-5",
        "max_tokens": 32000,
        "stream": True,
        "messages": list(messages),
        "tools": list(tools),
    }


ASKED = _text(f"Pay the invoice ({stand_in.NUMBERS_WORD}).")
PAID_TURN = (
    ASKED,
    _called(INVOICE_ID, "mcp__invoices__invoice", {}),
    _result(INVOICE_ID, [{"type": "text", "text": MASKED_INVOICE}]),
    _called(PAY_ID, "mcp__invoices__pay", {"amount": 2145.1}),
    _result(PAY_ID, invoices.PAID),
)


def _entries(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_the_number_turn_shows_the_invoice_then_pays_its_amount_as_the_model_read_it(numbers):
    """The amount's fake is written in the call as the masked result wrote it, `2145.10` with its zero (the token, never
    a float's digits), and the record keeps the call's id and that number."""
    port, path, _ = numbers
    status, _, stream = _post(port, "/anthropic/v1/messages?beta=true", _numbers_body(ASKED), CLAUDE_CODE)
    events = _events(stream)
    assert status == 200 and events[1][1]["content_block"]["name"] == "mcp__invoices__invoice"
    assert json.loads(events[2][1]["delta"]["partial_json"]) == {}

    shown = _numbers_body(*PAID_TURN[:3])
    _, _, stream = _post(port, "/anthropic/v1/messages?beta=true", shown, CLAUDE_CODE)
    events = _events(stream)
    call = events[1][1]["content_block"]
    assert call["type"] == "tool_use" and call["name"] == "mcp__invoices__pay" and call["input"] == {}
    assert events[2][1]["delta"]["partial_json"] == '{"amount": 2145.10}'
    assert events[4][1]["delta"]["stop_reason"] == "tool_use"

    _, _, stream = _post(port, "/anthropic/v1/messages?beta=true", _numbers_body(*PAID_TURN), CLAUDE_CODE)
    assert _events(stream)[2][1]["delta"] == {"type": "text_delta", "text": stand_in.FINAL_NUMBERS}
    entries = _entries(path)
    assert [entry["answered"] for entry in entries] == ["invoice call", "number call", "final text"]
    assert entries[1]["number"] == {"id": call["id"], "written": "2145.10"}
    assert entries[2]["paid"] == "invoice" and "number" not in entries[2]


def test_the_number_call_answered_whole_keeps_the_token_as_written(numbers):
    port, _, _ = numbers
    shown = _numbers_body(*PAID_TURN[:3]) | {"stream": False}
    _, kind, text = _post(port, "/anthropic/v1/messages", shown, CLAUDE_CODE)
    assert kind.startswith("application/json") and '"input": {"amount": 2145.10}' in text
    assert json.loads(text)["content"][0]["input"] == {"amount": 2145.1}


def test_the_tools_word_on_what_it_was_paid_is_recorded(numbers):
    """The pay tool says whether it got the invoice's amount (the number put back) or another (the model's, left), in
    words alone; any other result is unread."""
    port, path, _ = numbers
    for said in (invoices.PAID, invoices.NOT_PAID, [{"type": "text", "text": invoices.PAID}], "Error: refused"):
        body = _numbers_body(*PAID_TURN[:4], _result(PAY_ID, said))
        _post(port, "/anthropic/v1/messages?beta=true", body, CLAUDE_CODE)
    assert [entry["paid"] for entry in _entries(path)] == ["invoice", "other", "invoice", "unread"]


def test_a_request_after_the_turn_resumed_or_compacted_is_answered_with_text(numbers):
    """A request whose last message is a prompt without the turn's word (`--resume`, `--continue`, `/compact`, the
    request after it) is answered with a text: no second invoice call."""
    port, path, _ = numbers
    for body in (
        _numbers_body(
            *PAID_TURN, {"role": "assistant", "content": [{"type": "text", "text": "Paid."}]}, _text("Done?")
        ),
        _numbers_body(_text("This session is being continued: the invoice was paid."), _text("Say done.")),
    ):
        _, _, stream = _post(port, "/anthropic/v1/messages?beta=true", body, CLAUDE_CODE)
        assert _events(stream)[1][1]["content_block"]["type"] == "text"
    assert [entry["answered"] for entry in _entries(path)] == ["text", "text"]


def test_an_invoice_whose_amount_cannot_be_read_ends_the_turn_unpaid(numbers):
    port, path, _ = numbers
    for content in ("[withheld by Latet]", '{"invoice": "QXW-7713", "amount": "two"}', '["2145.10"]'):
        body = _numbers_body(ASKED, _called(INVOICE_ID, "mcp__invoices__invoice", {}), _result(INVOICE_ID, content))
        _, _, stream = _post(port, "/anthropic/v1/messages?beta=true", body, CLAUDE_CODE)
        assert _events(stream)[1][1]["content_block"]["type"] == "text"
    assert [entry["answered"] for entry in _entries(path)] == ["unread invoice"] * 3


def test_an_amount_written_as_a_string_of_digits_is_paid_as_a_number(numbers):
    port, path, _ = numbers
    content = '{"invoice": "QXW-7713", "amount": "2145.10"}'
    body = _numbers_body(ASKED, _called(INVOICE_ID, "mcp__invoices__invoice", {}), _result(INVOICE_ID, content))
    _, _, stream = _post(port, "/anthropic/v1/messages?beta=true", body, CLAUDE_CODE)
    assert _events(stream)[2][1]["delta"]["partial_json"] == '{"amount": 2145.10}'
    assert _entries(path)[0]["number"]["written"] == "2145.10"


def test_a_prompt_that_delegates_has_a_sub_agent_play_the_turn(numbers):
    """The main conversation calls its Agent tool with a prompt that asks for the turn; the sub-agent's own first request
    (that prompt) is answered with the invoice call; the Agent's result back, with a final text."""
    port, path, _ = numbers
    tools = (AGENT_TOOL, INVOICE_TOOL, PAY_TOOL)
    asked = _text(f"Have a sub-agent pay the invoice ({stand_in.DELEGATE_WORD}).")
    _, _, stream = _post(port, "/anthropic/v1/messages?beta=true", _numbers_body(asked, tools=tools), CLAUDE_CODE)
    events = _events(stream)
    call = events[1][1]["content_block"]
    arguments = json.loads(events[2][1]["delta"]["partial_json"])
    assert call["name"] == "Agent" and stand_in.NUMBERS_WORD in arguments["prompt"]
    assert stand_in.DELEGATE_WORD not in arguments["prompt"] and arguments["description"]
    sub = _numbers_body(_text(arguments["prompt"]), tools=(INVOICE_TOOL, PAY_TOOL))
    _, _, stream = _post(port, "/anthropic/v1/messages?beta=true", sub, CLAUDE_CODE)
    assert _events(stream)[1][1]["content_block"]["name"] == "mcp__invoices__invoice"
    back = _numbers_body(asked, _called(AGENT_ID, "Agent", arguments), _result(AGENT_ID, "Paid."), tools=tools)
    _post(port, "/anthropic/v1/messages?beta=true", back, CLAUDE_CODE)
    assert [entry["answered"] for entry in _entries(path)] == ["agent call", "invoice call", "final text"]


def test_the_canary_turn_is_played_where_the_numbers_turn_is_not_asked_for(served):
    """Without `--turn numbers` the invoices' tools and the turn's word change nothing."""
    port, path, _ = served
    _, _, stream = _post(port, "/anthropic/v1/messages", _numbers_body(ASKED), CLAUDE_CODE)
    assert _events(stream)[1][1]["content_block"]["name"] == "Bash"
    assert _entries(path)[0]["answered"] == "tool call"


def test_the_numbers_turn_is_said_first_in_its_record(tmp_path):
    port = _free_port()
    path = tmp_path / "run.jsonl"
    command = [sys.executable, "-c", AGENT, str(port)]
    arguments = ["--port", str(port), "--turn", "numbers", "--record", str(path), "--timeout", "120"]
    assert stand_in.main([*arguments, "--", *command]) == 0
    entries = _entries(path)
    assert entries[0] == {"turn": "numbers"} and entries[1]["answered"] == "text"
    assert entries[2] == {"agent": {"exit": 0}}


def _rpc(*messages: dict[str, Any], amount: str | None = None) -> list[dict[str, Any]]:
    """The invoices server run as Claude Code runs it, each message a line on its standard input; its answers."""
    command = [sys.executable, str(INVOICES), *(["--amount", amount] if amount else [])]
    lines = "".join(json.dumps(message) + "\n" for message in messages)
    done = subprocess.run(command, input=lines, capture_output=True, text=True, timeout=60, check=True)
    assert done.stderr == ""
    return [json.loads(line) for line in done.stdout.splitlines()]


def _call(number: int, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": number, "method": "tools/call", "params": {"name": name, "arguments": arguments}}


def test_the_invoices_server_shows_the_amount_and_says_whether_it_was_paid():
    """Its amount a JSON number as written (`4500.05`); paid with that value, whatever its form, or with another."""
    answers = _rpc(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        _call(3, "invoice", {}),
        _call(4, "pay", {"amount": 4500.05}),
        _call(5, "pay", {"amount": 2145.1}),
        _call(6, "pay", {"amount": "4500.05"}),
        {"jsonrpc": "2.0", "id": 7, "method": "resources/list"},
    )
    assert [answer["id"] for answer in answers] == [1, 2, 3, 4, 5, 6, 7]
    assert answers[0]["result"]["protocolVersion"] == "2025-06-18" and "tools" in answers[0]["result"]["capabilities"]
    tools = {tool["name"]: tool for tool in answers[1]["result"]["tools"]}
    assert set(tools) == {"invoice", "pay"}
    assert tools["pay"]["inputSchema"]["properties"]["amount"] == {"type": "number"}
    shown = answers[2]["result"]["content"][0]["text"]
    assert shown == '{"invoice": "INV-2041", "amount": 4500.05}' and json.loads(shown)["amount"] == 4500.05
    said = [answer["result"]["content"][0]["text"] for answer in answers[3:6]]
    assert said == [invoices.PAID, invoices.NOT_PAID, invoices.NOT_PAID]
    assert answers[5]["result"]["isError"] is True and answers[6]["error"]["code"] == -32601


def test_an_integral_amount_paid_as_javascript_writes_it_is_the_invoices():
    """`4500.00`, shown with its zeros, paid with `4500`: JavaScript writes the number put back so."""
    answers = _rpc(_call(1, "invoice", {}), _call(2, "pay", {"amount": 4500}), amount="4500.00")
    assert json.loads(answers[0]["result"]["content"][0]["text"].replace("4500.00", '"4500.00"'))["amount"] == "4500.00"
    assert answers[1]["result"]["content"][0]["text"] == invoices.PAID


TOOL_SEARCH = {
    "name": "ToolSearch",
    "description": "Fetches full schema definitions for deferred tools.",
    "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
}
# Claude Code 2.1.350's system prompt, a message of the conversation after the prompt: its deferred tools by name.
DEFERRED = {
    "role": "system",
    "content": [
        {"type": "text", "text": "Use ToolSearch to load them:\nWebFetch\nmcp__invoices__invoice\nmcp__invoices__pay\n"}
    ],
}
SEARCH_ID = "toolu_01" + "Sch" * 7


def test_the_prompt_is_read_before_the_conversations_system_message(numbers):
    port, path, _ = numbers
    _, _, stream = _post(port, "/anthropic/v1/messages", _numbers_body(ASKED, DEFERRED), CLAUDE_CODE)
    assert _events(stream)[1][1]["content_block"]["name"] == "mcp__invoices__invoice"
    shown = _numbers_body(*PAID_TURN[:3], DEFERRED)
    _, _, stream = _post(port, "/anthropic/v1/messages", shown, CLAUDE_CODE)
    assert _events(stream)[1][1]["content_block"]["name"] == "mcp__invoices__pay"
    assert [entry["answered"] for entry in _entries(path)] == ["invoice call", "number call"]


def test_deferred_tools_are_loaded_with_tool_search_first(numbers):
    """The invoices' tools named only as deferred (Claude Code's tool search): ToolSearch is called to load both, then,
    its result back, the invoice."""
    port, path, _ = numbers
    tools = (BASH, TOOL_SEARCH)
    _, _, stream = _post(port, "/anthropic/v1/messages", _numbers_body(ASKED, DEFERRED, tools=tools), CLAUDE_CODE)
    events = _events(stream)
    assert events[1][1]["content_block"]["name"] == "ToolSearch"
    query = {"query": "select:mcp__invoices__invoice,mcp__invoices__pay"}
    assert json.loads(events[2][1]["delta"]["partial_json"]) == query
    loaded = (
        ASKED,
        DEFERRED,
        _called(SEARCH_ID, "ToolSearch", query),
        _result(SEARCH_ID, [{"type": "text", "text": "<functions>...</functions>"}]),
    )
    _, _, stream = _post(port, "/anthropic/v1/messages", _numbers_body(*loaded, tools=tools), CLAUDE_CODE)
    assert _events(stream)[1][1]["content_block"]["name"] == "mcp__invoices__invoice"
    assert [entry["answered"] for entry in _entries(path)] == ["tool search", "invoice call"]


def test_a_compaction_is_answered_with_a_summary_block(numbers):
    """`/compact` asks for the conversation's summary in a `<summary>` block, after the pay's result in the same message
    (Claude Code 2.1.350): it gets one, and the turn's word is not in it, so the request after it plays nothing again."""
    port, path, _ = numbers
    asked = {
        "type": "text",
        "text": "CRITICAL: Respond with TEXT ONLY. ... Respond with plain text only: a <summary> block.",
    }
    last = PAID_TURN[-1] | {"content": [*PAID_TURN[-1]["content"], asked]}
    _, _, stream = _post(port, "/anthropic/v1/messages", _numbers_body(*PAID_TURN[:-1], last), CLAUDE_CODE)
    text = _events(stream)[2][1]["delta"]["text"]
    assert text.startswith("<summary>") and text.endswith("</summary>") and stand_in.NUMBERS_WORD not in text
    assert [entry["answered"] for entry in _entries(path)] == ["summary"]


def test_the_resumed_request_says_so_in_the_record(numbers):
    """A prompt holding `RESUME_WORD` (the drift run's `--resume`) is answered with a text, and its line says it was the
    resumed request, so that the report can require the call's copy there; a compaction asked after it is a compaction,
    and any other prompt says nothing of the kind."""
    port, path, _ = numbers
    done = {"role": "assistant", "content": [{"type": "text", "text": "Paid."}]}
    resumed = _text(f"Say done ({stand_in.RESUME_WORD}).")
    compacting = resumed | {
        "content": [*resumed["content"], {"type": "text", "text": "Answer with a <summary> block."}]
    }
    for body in (
        _numbers_body(*PAID_TURN, done, resumed),
        _numbers_body(*PAID_TURN, done, _text("Say done.")),
        _numbers_body(*PAID_TURN, done, compacting),
    ):
        _post(port, "/anthropic/v1/messages?beta=true", body, CLAUDE_CODE)
    entries = _entries(path)
    assert [entry["answered"] for entry in entries] == ["text", "text", "summary"]
    assert [entry.get("resumed") for entry in entries] == [True, None, None]


def test_the_invoices_server_s_amount_is_its_one_constant():
    """The report reads the invoice's amount from `invoices.AMOUNT`, the amount the server shows when none is given."""
    shown = _rpc(_call(1, "invoice", {}))[0]["result"]["content"][0]["text"]
    assert Decimal(json.loads(shown, parse_float=str)["amount"]) == Decimal(invoices.AMOUNT) == report.INVOICE_AMOUNT


def test_the_numbers_run_s_prompts_hold_the_stand_in_s_words():
    """The live turn's prompt holds the turn's word, the `--resume` one the resumed request's word, so that the
    stand-in plays the turn and records the resumed request as such."""
    _, _, steps = _workflow()
    [step] = [step for step in steps if "--turn numbers" in step.get("run", "")]
    [live] = [line for line in step["run"].splitlines() if "--session-id" in line]
    [resumed] = [line for line in step["run"].splitlines() if "--resume" in line and "/compact" not in line]
    assert f"({stand_in.NUMBERS_WORD})" in live and f"({stand_in.RESUME_WORD})" in resumed
