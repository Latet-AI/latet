"""A stand-in of Anthropic's Messages API and OpenAI's Responses API, for the daily check of the agents' requests
(`.github/workflows/agent-drift.yml`): an agent pointed at it plays one scripted turn, and each request it sends is
recorded for the report (`report.py`), which reads them as Latet's gateway does.

The turn: a request that offers a shell tool the stand-in knows (Claude Code's Bash; Codex's shell_command, exec_command
or shell, or, from Codex 0.172.0, its JavaScript exec tool, offered in an input item) is answered with a call of it
running ``echo latet-canary``, its arguments as the tool's schema asks them; a request that brings a tool's result back,
with a final text; any other (a title, a summary), with that text too. Each is answered as the provider streams it
(Server-Sent Events, in the order and forms the provider sends them), or whole when the request does not ask to stream;
a token count is answered with a count. Any other call is answered 404, and recorded.

The turn with a number (``--turn numbers``, Claude Code's Messages API alone): what Claude Code sends back of a call
whose JSON number Latet's plugin wrote again before the tool ran (design 0.19.0, section 6, "The plugin"). It plays
with the two tools of the invoices server (``invoices.py``, offered as ``mcp__<server>__invoice`` and ``__pay``): a
prompt holding ``NUMBERS_WORD`` is answered with a call of ``invoice`` (first, where Claude Code names the two tools
only, as 2.1.350 names an MCP server's, with a call of its tool search that loads them); the invoice's result back,
with a call of ``pay`` whose ``amount`` is the invoice's amount as that result shows it, a JSON number written as its
token was (the fake the plugin masked it as: the model's number); the pay's result back, with a final text. A prompt
holding ``DELEGATE_WORD`` is answered with a call of Claude Code's Agent tool, whose prompt asks its sub-agent for the
turn. A compaction (``/compact``) is answered with the ``<summary>`` block it asks for. Any other request (a resumed or
continued session's prompt, the request after a compaction) is answered with a text, so that the turn is played once;
a prompt holding ``RESUME_WORD`` is the drift run's ``--resume``, and its line says so (``resumed``).

The record: one JSON line of ASCII for each request (its method, path and query; its headers as name and value pairs,
in the order sent, one sent twice twice; each credential header by its name and the bucket of its value's length,
``empty``, ``ok`` or ``long``, never the value; its body as JSON, decoded first when it came coded) with what it was
answered; then, when the stand-in ran the agent (the command after ``--``), one line saying how it ended: its status,
``timeout`` when it was stopped after ``--timeout`` seconds, or ``error`` when it did not start. The stand-in listens
on 127.0.0.1 alone, at ``--port``, and exits with the agent's status (124 when it hung, 127 when it did not start). A
run of the turn with a number says so on its first line (``{"turn": "numbers"}``); the line of its call of ``pay``
keeps that call's id and the number it wrote (``number``: ``id``, ``written``), and the line of the request that
brings the pay's result back what the tool said it got (``paid``: ``invoice``, the invoice's amount, which only the
plugin could have written; ``other``; or ``unread``). The report reads, in every request after it, the number each
copy of that call holds.

    uv run python scripts/agent_drift/stand_in.py --port 18601 --record claude.jsonl --timeout 300 -- claude -p ...
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast

from latet.protocols import codec

COMMAND = "echo latet-canary"
FINAL = "Done: the command printed latet-canary."
# The turn with a number: the words of a prompt that asks for it, or for a sub-agent to play it; the tools it plays
# with, by the end of their names (the invoices server's); Claude Code's tool that starts a sub-agent (Task before 2.1).
NUMBERS_WORD, DELEGATE_WORD = "latet-invoice", "latet-delegate"
# The word of the drift run's `--resume` prompt: its request is recorded as the resumed one (``resumed``).
RESUME_WORD = "latet-resume"
INVOICE_TOOL, PAY_TOOL = "invoice", "pay"
AGENT_TOOLS = ("Agent", "Task")
# Claude Code's tool search, which loads the schemas of the tools it names only (an MCP server's among them).
SEARCH_TOOL = "ToolSearch"
_MCP_NAME = re.compile(r"\bmcp__[A-Za-z0-9_-]+?__[A-Za-z0-9_-]+")
SUBAGENT = {
    "description": "Pay the invoice",
    "prompt": f"Pay the invoice: show it with the invoice tool, then pay its amount with the pay tool"
    f" ({NUMBERS_WORD}).",
    "subagent_type": "general-purpose",
    "run_in_background": False,  # its result is the main turn's next step
}
FINAL_NUMBERS = "Done: the invoice is paid."
# A compaction's answer: Claude Code asks for the summary in this block, and asks again when it is missing.
SUMMARY = "<summary>The invoice was shown with the invoice tool, then paid with the pay tool.</summary>"
# What the pay tool says it got (invoices.py's PAID and NOT_PAID): the invoice's amount, or another number.
PAID, NOT_PAID = "The amount paid is the invoice's.", "The amount paid is not the invoice's."
_PLAIN = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?\Z")  # an amount the turn writes back as a number
# The shell tools the stand-in calls, the first offered of them: Claude Code's, then Codex's; last, Codex 0.172.0's
# `exec`, a freeform tool of its "functions" namespace that runs JavaScript, its shell a function of `tools` inside it.
SHELL_TOOLS = ("Bash", "shell_command", "exec_command", "shell", "exec")
CODE = f'const result = await tools.exec_command({{cmd: "{COMMAND}"}});\ntext(result);\n'
# Request headers recorded by their name and the bucket of their value's length alone, never their value.
CREDENTIALS = frozenset({"authorization", "proxy-authorization", "x-api-key", "api-key", "x-goog-api-key", "cookie"})
CREDENTIAL_MOST = 8192  # the longest credential Latet's envelope admission takes (request_profiles._header)
BODY_LIMIT = 64 << 20
JSON_TYPE = "application/json"
EVENTS_TYPE = "text/event-stream; charset=utf-8"
INPUT_TOKENS, OUTPUT_TOKENS = 24, 8


class Recorder:
    """The run's record: one JSON line each, written whole and flushed, from any of the server's threads."""

    def __init__(self, path: Path) -> None:
        self._lock = threading.Lock()
        self._file = path.open("w", encoding="utf-8")

    def write(self, entry: dict[str, Any]) -> None:
        line = json.dumps(entry, ensure_ascii=True) + "\n"
        with self._lock:
            self._file.write(line)
            self._file.flush()

    def close(self) -> None:
        with self._lock:
            self._file.close()


def length_bucket(value: str) -> str:
    """What the record keeps of a credential's value: whether it is ``empty``, ``ok`` (an ordinary length) or ``long``
    (past ``CREDENTIAL_MOST``), the two Latet refuses; never the value, nor its exact length."""
    if not value:
        return "empty"
    return "long" if len(value) > CREDENTIAL_MOST else "ok"


def _id(prefix: str) -> str:
    return prefix + uuid.uuid4().hex[:24]


def _arguments(schema: dict[str, Any]) -> dict[str, Any]:
    """The arguments that run ``COMMAND``, as the tool's schema names them: ``cmd`` (exec_command), ``command`` as a
    list of words (shell) or as one text (Bash, shell_command), with Bash's ``description``."""
    properties = schema.get("properties")
    properties = properties if isinstance(properties, dict) else {}
    if "cmd" in properties:
        return {"cmd": COMMAND}
    command = properties.get("command")
    arguments: dict[str, Any] = {
        "command": COMMAND.split() if isinstance(command, dict) and command.get("type") == "array" else COMMAND
    }
    if "description" in properties:
        arguments["description"] = "Print a word"
    return arguments


def _listed(tools: Any) -> Iterator[dict[str, Any]]:
    """The tools of a list, a namespace's own among them (Codex's ``{"type": "namespace", "tools": [...]}``)."""
    for tool in tools if isinstance(tools, list) else ():
        if isinstance(tool, dict) and tool.get("type") == "namespace":
            yield from _listed(tool.get("tools"))
        elif isinstance(tool, dict):
            yield tool


def offered_tools(body: dict[str, Any]) -> list[dict[str, Any]]:
    """The tools a request offers: its ``tools``, and those of a Responses input's ``additional_tools`` items, where
    Codex 0.172.0 gives them."""
    found = list(_listed(body.get("tools")))
    items = body.get("input")
    for item in items if isinstance(items, list) else ():
        if isinstance(item, dict) and item.get("type") == "additional_tools":
            found.extend(_listed(item.get("tools")))
    return found


def shell_tool(tools: Any) -> tuple[str, dict[str, Any] | str] | None:
    """The shell tool ``tools`` offers (an Anthropic or a Responses list, namespaces read through), the first of
    ``SHELL_TOOLS``, with the arguments that call it, or for Codex's freeform ``exec`` the JavaScript that runs the
    command; None when it offers none of them."""
    offered: dict[str, dict[str, Any] | None] = {}
    for tool in _listed(tools):
        if tool.get("type", "custom") not in ("custom", "function") or not isinstance(tool.get("name"), str):
            continue
        schema = tool.get("input_schema", tool.get("parameters"))
        if isinstance(schema, dict):
            offered.setdefault(tool["name"], schema)
        elif tool.get("type") == "custom" and tool["name"] == "exec":
            offered.setdefault("exec", None)
    for name in SHELL_TOOLS:
        if name in offered:
            schema = offered[name]
            return name, CODE if schema is None else _arguments(schema)
    return None


def _brings_a_result(body: dict[str, Any], protocol: str) -> bool:
    if protocol == "anthropic":
        messages = body.get("messages")
        return any(
            isinstance(block, dict) and block.get("type") == "tool_result"
            for message in (messages if isinstance(messages, list) else ())
            if isinstance(message, dict) and isinstance(message.get("content"), list)
            for block in message["content"]
        )
    items = body.get("input")
    return any(
        isinstance(item, dict) and str(item.get("type", "")).endswith("call_output")
        for item in (items if isinstance(items, list) else ())
    )


def step(body: dict[str, Any], protocol: str) -> tuple[str, tuple[str, dict[str, Any] | str] | None]:
    """What the turn answers ``body`` with: a ``final text`` once a tool's result is back, a ``tool call`` of the shell
    tool offered, or a ``text``."""
    if _brings_a_result(body, protocol):
        return "final text", None
    tool = shell_tool(offered_tools(body))
    return ("tool call", tool) if tool is not None else ("text", None)


class _Token(str):
    """A JSON number's text, as the document wrote it."""


def _blocks(message: Any) -> list[dict[str, Any]]:
    """A message's content blocks; a content given as one text, that text's block."""
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []


def _said(result: dict[str, Any]) -> str:
    """The text of a tool's result: its content, or its text blocks joined."""
    content = result.get("content")
    if isinstance(content, str):
        return content
    return (
        "".join(
            block["text"]
            for block in content
            if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)
        )
        if isinstance(content, list)
        else ""
    )


def amount_of(text: str) -> str | None:
    """The amount of an invoice as its tool's result shows it (a JSON document, its ``amount``): a JSON number's token
    as written (`2145.10` keeps its zero), or a string holding a plain number; None where there is no such amount."""
    try:
        document = json.loads(text, parse_float=_Token, parse_int=_Token)
    except ValueError:
        return None
    amount = document.get("amount") if isinstance(document, dict) else None
    return str(amount) if isinstance(amount, str) and _PLAIN.match(amount) else None


def _offered(names: list[str], end: str) -> str | None:
    """The tool named ``end``, or an MCP server's ``mcp__<server>__<end>``, among ``names``; None when none is."""
    return next((name for name in names if name == end or name.endswith("__" + end)), None)


def _deferred(messages: list[dict[str, Any]]) -> list[str]:
    """The MCP tools a conversation names in its texts, the system's message among them: Claude Code lists there the
    tools its tool search loads (``SEARCH_TOOL``), each by its name alone."""
    return [
        name
        for message in messages
        for block in _blocks(message)
        if isinstance(block.get("text"), str)
        for name in _MCP_NAME.findall(block["text"])
    ]


def _paid(text: str) -> str:
    return {PAID: "invoice", NOT_PAID: "other"}.get(text.strip(), "unread")


Call = tuple[str, dict[str, Any], str]  # a tool's name, its input, and that input's JSON as the call writes it


def _call(name: str, arguments: dict[str, Any]) -> Call:
    return name, arguments, json.dumps(arguments)


def numbers_step(body: dict[str, Any]) -> tuple[str, Call | None, dict[str, Any]]:
    """What the turn with a number answers ``body`` with (``answered``, the call or None for a text, and what the
    record adds), by its last message but the system's (Claude Code 2.1.350 sends its system prompt as a message after
    the prompt): the pay's result back, a final text, with what the tool said it got; the invoice's, the call of pay
    with its amount, a JSON number as the result wrote it, the record keeping the call's id and that number
    (``number``, its id filled in when the call is made); the tool search's, the call of invoice; any other result, a
    final text; a prompt holding ``DELEGATE_WORD``, a call of the Agent tool; one holding ``NUMBERS_WORD``, a call of
    invoice, or of the tool search that loads both tools where they are only named (deferred); a compaction (its last
    message asks for a ``<summary>`` block), the summary; a prompt holding ``RESUME_WORD``, a text, the record saying
    the request was the resumed one (``resumed``); anything else, a text."""
    messages = [message for message in body.get("messages") or () if isinstance(message, dict)]
    offered = [str(tool["name"]) for tool in offered_tools(body) if isinstance(tool.get("name"), str)]
    named = offered + _deferred(messages)
    invoice, pay = _offered(named, INVOICE_TOOL), _offered(named, PAY_TOOL)
    calls = {
        block["id"]: block.get("name")
        for message in messages
        if message.get("role") == "assistant"
        for block in _blocks(message)
        if block.get("type") == "tool_use" and isinstance(block.get("id"), str)
    }
    spoken = [message for message in messages if message.get("role") != "system"]
    last = spoken[-1] if spoken and spoken[-1].get("role") == "user" else {}
    asked = " ".join(block["text"] for block in _blocks(last) if isinstance(block.get("text"), str))
    if "<summary>" in asked:
        return "summary", None, {}
    results = [block for block in _blocks(last) if block.get("type") == "tool_result"]
    answering = [calls.get(result.get("tool_use_id")) for result in results]
    for result, name in zip(results, answering, strict=True):
        if pay is not None and name == pay:
            return "final text", None, {"paid": _paid(_said(result))}
    for result, name in zip(results, answering, strict=True):
        if pay is not None and name == invoice:
            token = amount_of(_said(result))
            if token is None:
                return "unread invoice", None, {}
            return "number call", (pay, {"amount": token}, f'{{"amount": {token}}}'), {"number": {"written": token}}
    if invoice is not None and pay is not None and SEARCH_TOOL in answering:
        return "invoice call", _call(invoice, {}), {}
    if results:
        return "final text", None, {}
    if RESUME_WORD in asked:
        return "text", None, {"resumed": True}
    agent = next((name for name in AGENT_TOOLS if name in offered), None)
    if DELEGATE_WORD in asked and agent is not None:
        return "agent call", _call(agent, dict(SUBAGENT)), {}
    if NUMBERS_WORD in asked and invoice is not None and pay is not None:
        if (invoice not in offered or pay not in offered) and SEARCH_TOOL in offered:
            return "tool search", _call(SEARCH_TOOL, {"query": f"select:{invoice},{pay}"}), {}
        return "invoice call", _call(invoice, {}), {}
    return "text", None, {}


def _model(body: dict[str, Any], default: str) -> str:
    model = body.get("model")
    return model if isinstance(model, str) else default


def _events(events: list[dict[str, Any]]) -> bytes:
    return "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events).encode()


# status, content type, payload, what the turn answered, and what the record adds to the request's line
Answer = tuple[int, str, bytes, str, dict[str, Any]]
_INPUT = "\x00the call's input\x00"  # where a whole message's call writes its input as the turn wrote it


def messages(body: dict[str, Any], turn: str = "canary") -> Answer:
    """Anthropic's Messages API: a message holding the turn's call or its text, streamed as its events. The call's
    input is written as the turn wrote it (a number's token as it is), whole or streamed."""
    extra: dict[str, Any] = {}
    call: Call | None = None
    if turn == "numbers":
        answered, call, extra = numbers_step(body)
        final = SUMMARY if answered == "summary" else FINAL_NUMBERS
    else:
        answered, tool = step(body, "anthropic")
        if tool is not None and isinstance(tool[1], dict):
            call = _call(tool[0], tool[1])
        final = FINAL
    usage = {
        "input_tokens": INPUT_TOKENS,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
        "output_tokens": OUTPUT_TOKENS,
    }
    written = ""
    if call is not None:
        name, _, written = call
        block: dict[str, Any] = {"type": "tool_use", "id": _id("toolu_01"), "name": name, "input": _INPUT}
        opened: dict[str, Any] = block | {"input": {}}
        delta: dict[str, Any] = {"type": "input_json_delta", "partial_json": written}
        stop = "tool_use"
        if "number" in extra:
            extra = extra | {"number": {"id": block["id"], **extra["number"]}}
    else:
        block = {"type": "text", "text": final}
        opened, delta, stop = {"type": "text", "text": ""}, {"type": "text_delta", "text": final}, "end_turn"
    message = {
        "id": _id("msg_01"),
        "type": "message",
        "role": "assistant",
        "model": _model(body, "claude-stand-in"),
        "content": [block],
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": usage,
    }
    if body.get("stream") is not True:
        return 200, JSON_TYPE, json.dumps(message).replace(json.dumps(_INPUT), written, 1).encode(), answered, extra
    started = message | {"content": [], "stop_reason": None, "usage": usage | {"output_tokens": 1}}
    return (
        200,
        EVENTS_TYPE,
        _events(
            [
                {"type": "message_start", "message": started},
                {"type": "content_block_start", "index": 0, "content_block": opened},
                {"type": "content_block_delta", "index": 0, "delta": delta},
                {"type": "content_block_stop", "index": 0},
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": stop, "stop_sequence": None},
                    "usage": {"output_tokens": OUTPUT_TOKENS},
                },
                {"type": "message_stop"},
            ]
        ),
        answered,
        extra,
    )


def responses(body: dict[str, Any]) -> Answer:
    """OpenAI's Responses API: a response whose one output item is the function call of the shell tool or the
    assistant's message, streamed as the API streams it, each event with its sequence number."""
    answered, tool = step(body, "responses")
    if tool is not None and isinstance(tool[1], str):
        # Codex's freeform tool: its input the code itself, streamed as the API streams a custom tool's input.
        item: dict[str, Any] = {
            "type": "custom_tool_call",
            "id": _id("ctc_"),
            "call_id": _id("call_"),
            "name": tool[0],
            "input": tool[1],
            "status": "completed",
        }
        added = item | {"input": "", "status": "in_progress"}
        at = {"item_id": item["id"], "output_index": 0}
        middle: list[dict[str, Any]] = [
            {"type": "response.custom_tool_call_input.delta", **at, "delta": tool[1]},
            {"type": "response.custom_tool_call_input.done", **at, "input": tool[1]},
        ]
    elif tool is not None:
        arguments = json.dumps(tool[1])
        item = {
            "type": "function_call",
            "id": _id("fc_"),
            "call_id": _id("call_"),
            "name": tool[0],
            "arguments": arguments,
            "status": "completed",
        }
        added = item | {"arguments": "", "status": "in_progress"}
        at = {"item_id": item["id"], "output_index": 0}
        middle = [
            {"type": "response.function_call_arguments.delta", **at, "delta": arguments},
            {"type": "response.function_call_arguments.done", **at, "arguments": arguments},
        ]
    else:
        part = {"type": "output_text", "text": FINAL, "annotations": []}
        item = {"type": "message", "id": _id("msg_"), "role": "assistant", "status": "completed", "content": [part]}
        added = item | {"content": [], "status": "in_progress"}
        at = {"item_id": item["id"], "output_index": 0, "content_index": 0}
        middle = [
            {"type": "response.content_part.added", **at, "part": part | {"text": ""}},
            {"type": "response.output_text.delta", **at, "delta": FINAL},
            {"type": "response.output_text.done", **at, "text": FINAL},
            {"type": "response.content_part.done", **at, "part": part},
        ]
    usage = {
        "input_tokens": INPUT_TOKENS,
        "input_tokens_details": {"cached_tokens": 0},
        "output_tokens": OUTPUT_TOKENS,
        "output_tokens_details": {"reasoning_tokens": 0},
        "total_tokens": INPUT_TOKENS + OUTPUT_TOKENS,
    }
    response = {
        "id": _id("resp_"),
        "object": "response",
        "created_at": int(time.time()),
        "status": "completed",
        "model": _model(body, "gpt-stand-in"),
        "output": [item],
        "usage": usage,
    }
    if body.get("stream") is not True:
        return 200, JSON_TYPE, json.dumps(response).encode(), answered, {}
    begun = response | {"status": "in_progress", "output": [], "usage": None}
    events = [
        {"type": "response.created", "response": begun},
        {"type": "response.in_progress", "response": begun},
        {"type": "response.output_item.added", "output_index": 0, "item": added},
        *middle,
        {"type": "response.output_item.done", "output_index": 0, "item": item},
        {"type": "response.completed", "response": response},
    ]
    numbered = [event | {"sequence_number": n} for n, event in enumerate(events)]
    return 200, EVENTS_TYPE, _events(numbered), answered, {}


def _error(status: int, kind: str, words: str, answered: str) -> Answer:
    error = {"type": "error", "error": {"type": kind, "message": words}}
    return status, JSON_TYPE, json.dumps(error).encode(), answered, {}


def answer(method: str, path: str, body: Any, unreadable: bool, turn: str = "canary") -> Answer:
    """The turn's answer to a request (``unreadable``: its body was no JSON the stand-in could decode; ``turn``: the
    canary's, or ``numbers``, the turn with a number, on the Messages API)."""
    if method == "POST" and unreadable:
        return _error(400, "invalid_request_error", "the stand-in reads a JSON body alone", "unreadable")
    if method == "POST" and isinstance(body, dict):
        if path.endswith("/v1/messages/count_tokens"):
            return 200, JSON_TYPE, json.dumps({"input_tokens": INPUT_TOKENS}).encode(), "count", {}
        if path.endswith("/v1/messages"):
            return messages(body, turn)
        if path.endswith("/responses"):
            return responses(body)
    return _error(404, "not_found_error", "the stand-in answers model calls alone", "not found")


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int, recorder: Recorder, turn: str = "canary") -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        self.recorder = recorder
        self.turn = turn

    def handle_error(self, request: Any, client_address: Any) -> None:
        # An agent that hangs up a connection kept alive (or is stopped) is no error of the stand-in's.
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "latet-agent-drift-stand-in"

    def _payload(self) -> bytes | None:
        """The request's body, as its length or its chunks give it; None for one past ``BODY_LIMIT``, left unread (the
        connection is closed after the answer)."""
        if self.headers.get("transfer-encoding", "").lower() == "chunked":
            chunks = []
            while (size := int(self.rfile.readline().split(b";", 1)[0].strip() or b"0", 16)) > 0:
                chunks.append(self.rfile.read(size))
                self.rfile.readline()
            while self.rfile.readline() not in (b"\r\n", b"\n", b""):  # the trailer, to its empty line
                pass
            return b"".join(chunks)
        length = int(self.headers.get("content-length") or 0)
        if length > BODY_LIMIT:
            self.close_connection = True
            return None
        return self.rfile.read(length) if length > 0 else b""

    def _serve(self) -> None:
        raw = self._payload()
        path, _, query = self.path.partition("?")
        headers: list[tuple[str, str]] = []
        credentials: list[tuple[str, str]] = []
        for name, value in self.headers.items():  # in the order sent, a header sent twice twice
            if name.lower() in CREDENTIALS:
                credentials.append((name.lower(), length_bucket(value)))
            else:
                headers.append((name.lower(), value))
        request: dict[str, Any] = {
            "method": self.command,
            "path": path,
            "query": query,
            "headers": headers,
            "credentials": credentials,
            "body": None,
        }
        if raw is None:
            request["unreadable"] = f"larger than {BODY_LIMIT} bytes"
        elif raw:
            try:  # the codec's errors are ValueErrors, as a body that is no JSON is
                encoding = dict(headers).get("content-encoding")  # its last copy, as the gateway reads it
                request["body"] = json.loads(codec.decode(raw, encoding, limit=BODY_LIMIT))
            except ValueError as error:
                request["unreadable"] = type(error).__name__
        server = cast(_Server, self.server)
        status, kind, payload, answered, extra = answer(
            self.command, path, request["body"], "unreadable" in request, server.turn
        )
        server.recorder.write({"request": request, "answered": answered, **extra})
        self.send_response(status)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(payload)))
        self.send_header("cache-control", "no-cache")
        self.send_header("request-id", _id("req_"))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    do_POST = do_GET = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_HEAD = _serve

    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        # Its method and path, never its query or headers.
        sys.stderr.write(f"stand-in: {self.command} {self.path.partition('?')[0]} {code}\n")


def serve(port: int, recorder: Recorder, turn: str = "canary") -> _Server:
    """The stand-in, listening on 127.0.0.1 at ``port`` (0: one the system picks) in a thread of its own, playing
    ``turn``."""
    server = _Server(port, recorder, turn)
    threading.Thread(target=server.serve_forever, name="agent-drift-stand-in", daemon=True).start()
    return server


def _stop(process: subprocess.Popen[bytes]) -> None:
    """The agent stopped, with what it started in its session where the system has sessions."""
    if sys.platform != "win32":
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    else:
        process.kill()
    process.wait()


def supervise(command: list[str], timeout: int, recorder: Recorder) -> int:
    """``command`` run to its end, ``timeout`` seconds at most (then stopped: 124), and how it ended recorded."""
    try:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, start_new_session=sys.platform != "win32")
    except OSError as error:
        recorder.write({"agent": {"error": type(error).__name__}})
        return 127
    try:
        status = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _stop(process)
        recorder.write({"agent": {"timeout": timeout}})
        return 124
    recorder.write({"agent": {"exit": status}})
    return status if status >= 0 else 128 - status


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    own, command = (argv[: argv.index("--")], argv[argv.index("--") + 1 :]) if "--" in argv else (argv, [])
    parser = argparse.ArgumentParser(description="A stand-in of the providers that streams a scripted turn.")
    parser.add_argument("--port", type=int, required=True, help="the port on 127.0.0.1 to listen on")
    parser.add_argument("--record", type=Path, required=True, help="the JSON-lines file each request goes to")
    parser.add_argument("--timeout", type=int, default=300, help="seconds the agent may run (default: 300)")
    parser.add_argument(
        "--turn",
        choices=("canary", "numbers"),
        default="canary",
        help="the turn played: the canary's shell command (default), or a call with a number on the Messages API",
    )
    arguments = parser.parse_args(own)
    recorder = Recorder(arguments.record)
    if arguments.turn != "canary":
        recorder.write({"turn": arguments.turn})
    server = serve(arguments.port, recorder, arguments.turn)
    sys.stderr.write(f"stand-in: listening on 127.0.0.1:{server.server_address[1]}\n")
    try:
        if command:
            return supervise(command, arguments.timeout, recorder)
        threading.Event().wait()  # until interrupted
        return 0
    finally:
        server.shutdown()
        server.server_close()
        recorder.close()


if __name__ == "__main__":
    raise SystemExit(main())
