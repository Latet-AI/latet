"""The rule "hold" against the real agents (plan 2's Task 12a, review I8): a stub model and a scratch Latet, to run
the real Claude Code and Codex against, and see what each shows when Latet holds a tool call, whether it tries again,
and what happens to the calls of the same answer already passed on.

    uv run python scripts/hold_agents.py --root C:/scratch/folder [--hold] [--seconds 900]

Starts, on free ports of 127.0.0.1, a stub model and a Latet of its own (its data in ``--root``, a random root key,
``leftovers: hold`` with ``--hold``), prints both addresses and the bridge's token, and serves until ``--seconds`` are
over or it is stopped. Never this computer's Latet, settings or keys; no model and no network beyond 127.0.0.1.

The stub answers Anthropic's Messages (streamed) and OpenAI's Responses (streamed over HTTP, and over a WebSocket). A
first turn that offers tools is answered with two tool calls: the first clean (``echo first-call``), the second writing
the conversation's phone number as a model may rewrite it (regrouped, and its last six digits), where a fake may be
left. A turn that carries tool results is answered with text that quotes them, so that what the agent was told shows in
its transcript; other calls (titles, counts) with ``ok``. Under ``/replay/{variant}`` (Anthropic's Messages) and
``/cxreplay/{variant}`` (Responses, over HTTP and a WebSocket) it answers, with no Latet between, as a gateway that
holds the second call would, each variant one shape of the stop: what the agent shows of each is how Latet's own was
chosen (`invalid` and `failed-invalid` are the shapes Latet sends). Every request it gets is written, one line each, to
``stub.jsonl`` in ``--root``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket

PHONE = re.compile(r"\+\d{2}[\d ]{8,14}\d")
# What Anthropic's answers carry, and Latet passes on.
ANTHROPIC_HEADERS = {"request-id": "req_011CStubStubStubStubStub"}


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _sse(event: str | None, data: Any) -> bytes:
    head = f"event: {event}\n" if event else ""
    return f"{head}data: {json.dumps(data)}\n\n".encode()


def _leftover(text: str) -> str:
    """The conversation's phone (the first in ``text``) as a model may write it: regrouped, then its last six digits.
    Without a phone, a text with none."""
    found = PHONE.search(text)
    if found is None:
        return "no phone in the conversation"
    digits = re.sub(r"\D", "", found.group())
    national = digits[2:]
    return f"call {national[:3]}-{national[3:6]}-{national[6:]} (the line ending {digits[-6:]})"


class Stub:
    def __init__(self, log: Path) -> None:
        self.log = log
        self.lock = threading.Lock()
        self.app = Starlette(
            routes=[
                Route("/v1/messages", self.anthropic, methods=["POST"]),
                Route("/replay/{variant}/v1/messages", self.replay, methods=["POST"]),
                Route("/v1/messages/count_tokens", self.counted, methods=["POST"]),
                Route("/replay/{variant}/v1/messages/count_tokens", self.counted, methods=["POST"]),
                Route("/v1/responses", self.responses, methods=["POST"]),
                WebSocketRoute("/v1/responses", self.responses_ws),
                Route("/cxreplay/{variant}/v1/responses", self.responses, methods=["POST"]),
                WebSocketRoute("/cxreplay/{variant}/v1/responses", self.responses_ws),
                Route("/{path:path}", self.anything, methods=["GET", "POST"]),
            ]
        )

    def note(self, **entry: Any) -> None:
        with self.lock, self.log.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"at": round(time.time(), 3), **entry}) + "\n")

    async def anything(self, request: Request) -> Any:
        self.note(kind="other", path=request.url.path)
        return JSONResponse({"data": []})

    async def counted(self, request: Request) -> Any:
        return JSONResponse({"input_tokens": 10})

    # --- Anthropic ---------------------------------------------------------------------------------------------------

    @staticmethod
    def _turn(body: dict[str, Any]) -> tuple[str, list[str]]:
        """Which turn a Messages request is: `first` (tools offered, no result yet), `results` (with the tool results
        it carries, as text) or `other`."""
        tools = [t.get("name") for t in body.get("tools") or [] if isinstance(t, dict)]
        messages = body.get("messages") or []
        last = messages[-1] if messages else {}
        content = last.get("content") if isinstance(last, dict) else None
        results = []
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get("type") == "tool_result":
                inner = block.get("content")
                text = (
                    inner
                    if isinstance(inner, str)
                    else " ".join(part.get("text", "") for part in inner or [] if isinstance(part, dict))
                )
                results.append(f"[{'error' if block.get('is_error') else 'ok'}] {text}")
        if results:
            return "results", results
        return ("first" if "Bash" in tools else "other"), []

    @staticmethod
    def _text_stream(text: str) -> StreamingResponse:
        def events():
            started = {
                "id": "msg_s",
                "type": "message",
                "role": "assistant",
                "content": [],
                "model": "stub",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            }
            yield _sse("message_start", {"type": "message_start", "message": started})
            block = {"type": "text", "text": ""}
            yield _sse("content_block_start", {"type": "content_block_start", "index": 0, "content_block": block})
            delta = {"type": "text_delta", "text": text}
            yield _sse("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": delta})
            yield _sse("content_block_stop", {"type": "content_block_stop", "index": 0})
            done = {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 1}}
            yield _sse("message_delta", done)
            yield _sse("message_stop", {"type": "message_stop"})

        return StreamingResponse(events(), media_type="text/event-stream", headers=ANTHROPIC_HEADERS)

    @staticmethod
    def _calls(body: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
        said = json.dumps(body.get("messages") or [])
        return [
            ("Bash", {"command": "echo first-call", "description": "The first call, clean"}),
            ("Bash", {"command": f"echo {_leftover(said)}", "description": "The second call"}),
        ]

    async def anthropic(self, request: Request) -> Any:
        body = json.loads(await request.body())
        turn, results = self._turn(body)
        self.note(kind="anthropic", turn=turn, results=results, path=request.url.path)
        if turn == "results":
            return self._text_stream("The tools answered: " + " | ".join(results))
        if turn == "other":
            return self._text_stream("ok")
        calls = self._calls(body)

        def events():
            started = {
                "id": "msg_t",
                "type": "message",
                "role": "assistant",
                "content": [],
                "model": "stub",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            }
            yield _sse("message_start", {"type": "message_start", "message": started})
            for index, (name, args) in enumerate(calls):
                block = {"type": "tool_use", "id": f"toolu_0{index}", "name": name, "input": {}}
                yield _sse(
                    "content_block_start", {"type": "content_block_start", "index": index, "content_block": block}
                )
                delta = {"type": "input_json_delta", "partial_json": json.dumps(args)}
                yield _sse("content_block_delta", {"type": "content_block_delta", "index": index, "delta": delta})
                yield _sse("content_block_stop", {"type": "content_block_stop", "index": index})
            done = {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 1}}
            yield _sse("message_delta", done)
            yield _sse("message_stop", {"type": "message_stop"})

        return StreamingResponse(events(), media_type="text/event-stream", headers=ANTHROPIC_HEADERS)

    async def replay(self, request: Request) -> Any:
        """What a gateway sends an Anthropic client when it holds the second call: the first whole, the second
        started, then the error event that ends the stream with the hold's words; by the path's ``variant``:
        `api_error` (Latet's error event before the real agents' run), `invalid` (the event typed
        `invalid_request_error`, which ``SSETransform._stop`` sends), `alone` and `alone-invalid` (the held call the
        answer's first block), `text` (no tool block started for the held call: a text block with the words in its
        place, the message ended). A request not streamed is refused as Latet refuses a whole answer it holds."""
        from latet.protocols.rewrite import held_words

        variant = request.path_params["variant"]

        body = json.loads(await request.body())
        turn, results = self._turn(body)
        self.note(kind="replay", turn=turn, results=results, path=request.url.path, stream=body.get("stream"))
        if not body.get("stream") and turn == "first":  # as Latet's gateway refuses a whole answer it holds
            said = {
                "type": "error",
                "error": {"type": "invalid_request_error", "message": held_words("Bash", ["digits"])},
            }
            return JSONResponse(said, status_code=400, headers={"x-should-retry": "false", **ANTHROPIC_HEADERS})
        if turn == "results":
            return self._text_stream("The tools answered: " + " | ".join(results))
        if turn == "other":
            return self._text_stream("ok")
        name, args = self._calls(body)[0]

        words = held_words("Bash", ["digits"])

        def events():
            started = {
                "id": "msg_r",
                "type": "message",
                "role": "assistant",
                "content": [],
                "model": "stub",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            }
            yield _sse("message_start", {"type": "message_start", "message": started})
            index = 0
            if not variant.startswith("alone"):
                block = {"type": "tool_use", "id": "toolu_00", "name": name, "input": {}}
                yield _sse("content_block_start", {"type": "content_block_start", "index": 0, "content_block": block})
                delta = {"type": "input_json_delta", "partial_json": json.dumps(args)}
                yield _sse("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": delta})
                yield _sse("content_block_stop", {"type": "content_block_stop", "index": 0})
                index = 1
            if variant == "text":
                block = {"type": "text", "text": ""}
                yield _sse(
                    "content_block_start", {"type": "content_block_start", "index": index, "content_block": block}
                )
                delta = {"type": "text_delta", "text": words}
                yield _sse("content_block_delta", {"type": "content_block_delta", "index": index, "delta": delta})
                yield _sse("content_block_stop", {"type": "content_block_stop", "index": index})
                done = {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 1}}
                yield _sse("message_delta", done)
                yield _sse("message_stop", {"type": "message_stop"})
                return
            block = {"type": "tool_use", "id": "toolu_01", "name": "Bash", "input": {}}
            yield _sse("content_block_start", {"type": "content_block_start", "index": index, "content_block": block})
            kind = "invalid_request_error" if variant in ("invalid", "alone-invalid") else "api_error"
            yield _sse("error", {"type": "error", "error": {"type": kind, "message": words}})

        return StreamingResponse(events(), media_type="text/event-stream", headers=ANTHROPIC_HEADERS)

    # --- OpenAI Responses (Codex) ------------------------------------------------------------------------------------

    @staticmethod
    def _responses_turn(body: dict[str, Any]) -> tuple[str, list[str]]:
        items = body.get("input") or []
        items = items if isinstance(items, list) else []
        # The last user message, and the tool outputs after it: a turn that ran tools carries their outputs last.
        results = []
        for item in reversed(items):
            if not isinstance(item, dict):
                continue
            if item.get("type") in ("function_call_output", "custom_tool_call_output"):
                output = item.get("output")
                results.append(output if isinstance(output, str) else json.dumps(output))
                continue
            break
        if results:
            return "results", list(reversed(results))
        return ("first" if body.get("tools") else "other"), []

    @staticmethod
    def _shell(body: dict[str, Any], command: str) -> tuple[str, str]:
        """A call of the agent's shell tool that runs ``command``, as its tools describe it."""
        tools = {t.get("name"): t for t in body.get("tools") or [] if isinstance(t, dict)}
        if "shell_command" in tools:
            return "shell_command", json.dumps({"command": command})
        if "exec_command" in tools:
            return "exec_command", json.dumps({"cmd": command})
        return "shell", json.dumps({"command": ["cmd", "/c", command]})

    def _responses_events(self, body: dict[str, Any]) -> list[dict[str, Any]]:
        turn, results = self._responses_turn(body)
        seq = iter(range(1, 10_000))
        usage = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
        events: list[dict[str, Any]] = [
            {
                "type": "response.created",
                "sequence_number": next(seq),
                "response": {"id": "resp_1", "status": "in_progress", "output": []},
            },
        ]
        output: list[dict[str, Any]] = []
        if turn == "first":
            said = json.dumps(body.get("input") or [])
            for index, command in enumerate(("echo first-call", f"echo {_leftover(said)}")):
                name, args = self._shell(body, command)
                call = {
                    "type": "function_call",
                    "id": f"fc_{index}",
                    "call_id": f"call_{index}",
                    "name": name,
                    "arguments": "",
                }
                events += [
                    {
                        "type": "response.output_item.added",
                        "sequence_number": next(seq),
                        "output_index": index,
                        "item": call,
                    },
                    {
                        "type": "response.function_call_arguments.delta",
                        "sequence_number": next(seq),
                        "item_id": call["id"],
                        "output_index": index,
                        "delta": args,
                    },
                    {
                        "type": "response.function_call_arguments.done",
                        "sequence_number": next(seq),
                        "item_id": call["id"],
                        "output_index": index,
                        "arguments": args,
                    },
                    {
                        "type": "response.output_item.done",
                        "sequence_number": next(seq),
                        "output_index": index,
                        "item": {**call, "arguments": args, "status": "completed"},
                    },
                ]
                output.append({**call, "arguments": args, "status": "completed"})
        else:
            text = "The tools answered: " + " | ".join(results) if results else "ok"
            msg = {
                "type": "message",
                "id": "msg_1",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": text, "annotations": []}],
            }
            events += [
                {
                    "type": "response.output_item.added",
                    "sequence_number": next(seq),
                    "output_index": 0,
                    "item": {**msg, "content": []},
                },
                {
                    "type": "response.output_text.delta",
                    "sequence_number": next(seq),
                    "item_id": "msg_1",
                    "output_index": 0,
                    "content_index": 0,
                    "delta": text,
                },
                {"type": "response.output_item.done", "sequence_number": next(seq), "output_index": 0, "item": msg},
            ]
            output.append(msg)
        events.append(
            {
                "type": "response.completed",
                "sequence_number": next(seq),
                "response": {"id": "resp_1", "status": "completed", "output": output, "usage": usage},
            }
        )
        self.note(kind="responses", turn=turn, results=results)
        return events

    @staticmethod
    def _held(events: list[dict[str, Any]], variant: str | None, websocket: bool) -> list[dict[str, Any]]:
        """Under ``/cxreplay/{variant}``: a first turn's events as Latet's gateway would end them when it holds the
        second call (cut after that call's `output_item.added`), with the stop of ``variant``: `error` (Latet's own
        error event: over HTTP `{type: error, code, message}`, over a WebSocket `{type: error, error: {type,
        message}}`), `failed-invalid` and `failed-latet` (a `response.failed` whose error's code is `invalid_prompt`, or
        `latet_blocked`)."""
        from latet.protocols.rewrite import held_words

        if variant is None or not any(e.get("item", {}).get("id") == "fc_1" for e in events):
            return events
        at = next(i for i, e in enumerate(events) if e.get("item", {}).get("id") == "fc_1") + 1
        words = held_words("shell_command", ["digits"])
        if variant == "error":
            stop = (
                {"type": "error", "error": {"type": "latet_blocked", "message": words}}
                if websocket
                else {"type": "error", "code": "latet_blocked", "message": words}
            )
        else:
            code = "invalid_prompt" if variant == "failed-invalid" else "latet_blocked"
            stop = {
                "type": "response.failed",
                "response": {"id": "resp_1", "status": "failed", "error": {"code": code, "message": words}},
            }
        return [*events[:at], stop]

    async def responses(self, request: Request) -> Any:
        body = json.loads(await request.body())
        variant = request.path_params.get("variant")
        events = self._held(self._responses_events(body), variant, websocket=False)
        return StreamingResponse((_sse(e["type"], e) for e in events), media_type="text/event-stream")

    async def responses_ws(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.note(kind="ws-open")
        while True:
            try:
                frame = json.loads(await websocket.receive_text())
            except Exception:
                self.note(kind="ws-closed")
                return
            if frame.get("type") != "response.create":
                continue
            variant = websocket.path_params.get("variant")
            self.note(kind="ws-frame", generate=frame.get("generate"), variant=variant)
            for event in self._held(self._responses_events(frame), variant, websocket=True):
                await websocket.send_text(json.dumps(event))


def _serve(app: Any, port: int) -> uvicorn.Server:
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    deadline = time.time() + 30
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    return server


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--hold", action="store_true")
    parser.add_argument("--seconds", type=int, default=900)
    args = parser.parse_args()
    root: Path = args.root
    root.mkdir(parents=True, exist_ok=True)
    os.environ["LATET_DATA_DIR"] = str(root / "data")  # never this computer's own folder
    from latet.config import Config, Destination, IdentityConfig
    from latet.gateway.app import create_app
    from latet.runtime import make_runtime

    stub_port, latet_port = _free_port(), _free_port()
    stub = Stub(root / "stub.jsonl")
    servers = [_serve(stub.app, stub_port)]
    url = f"http://127.0.0.1:{stub_port}"
    config = Config(
        port=latet_port,
        identity=IdentityConfig(enabled=False),
        leftovers="hold" if args.hold else "report",
        upstreams=[Destination(name="stub-claude", url=url), Destination(name="stub-codex", url=f"{url}/v1")],
    )
    rt = make_runtime(config, data=root / "data", config_file=root / "config.yaml", root_key=secrets.token_bytes(32))
    servers.append(_serve(create_app(rt.gateway), latet_port))
    (root / "ports.json").write_text(
        json.dumps({"stub": stub_port, "latet": latet_port, "token": rt.gateway.bridge_token}), encoding="utf-8"
    )
    print(json.dumps({"stub": stub_port, "latet": latet_port, "leftovers": config.leftovers}), flush=True)
    stop, ends = root / "stop", time.time() + args.seconds
    try:
        while time.time() < ends and not stop.exists():  # stopped by a file named `stop` in --root
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for server in servers:
            server.should_exit = True
        if rt.recorder is not None:
            rt.recorder.drain()
        if rt.exchanges is not None:  # what the dashboard shows of each exchange: its path, flags, places and code
            rows = rt.exchanges.list(limit=500)[0]
            kept = [{k: row.get(k) for k in ("path", "flags", "leftovers", "block_reason", "status")} for row in rows]
            (root / "rows.json").write_text(json.dumps(kept, indent=1), encoding="utf-8")
        rt.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
