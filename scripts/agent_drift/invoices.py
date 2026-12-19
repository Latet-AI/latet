"""An invoice and the tool that pays it, an MCP server on its standard input and output, for the daily check's turn with
a number (`stand_in.py --turn numbers`, `.github/workflows/agent-drift.yml`).

``invoice`` shows the invoice to pay, its amount a JSON number written as ``--amount`` gives it (a test value, never a
person's: by default `4500.05`). ``pay`` takes the amount to pay, a JSON number, and says in words alone whether it is
the invoice's (``PAID``) or another (``NOT_PAID``), never the number. With Latet's Claude Code plugin in front, strict
data mode on and its numbers put back, the model reads the amount as its fake, writes that fake in its call of ``pay``,
and the plugin writes the amount there before the tool runs: ``pay`` then says ``PAID``. Without them it says
``NOT_PAID``. Its words hold no number, so that what the plugin masks in a tool's result leaves them as they are.

Each message is one line of JSON-RPC 2.0, as Claude Code's stdio transport sends it; the standard library alone.

    python scripts/agent_drift/invoices.py [--amount 4500.05]
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal, InvalidOperation
from typing import Any

# The invoice's amount when ``--amount`` gives none: a test value, never a person's. The drift report reads it here, to
# know the model was shown a fake of it and to look for it in what Claude Code sends back.
AMOUNT = "4500.05"
PAID = "The amount paid is the invoice's."
NOT_PAID = "The amount paid is not the invoice's."
INVOICE = "INV-2041"
VERSION = "2025-06-18"  # the protocol's version answered to a client that names none
TOOLS = [
    {
        "name": "invoice",
        "description": "Shows the invoice to pay, with its amount.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "pay",
        "description": "Pays the invoice: give the amount to pay, as the invoice shows it.",
        "inputSchema": {
            "type": "object",
            "properties": {"amount": {"type": "number"}},
            "required": ["amount"],
        },
    },
]


def _said(text: str, *, error: bool = False) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": error}


def call(name: Any, arguments: Any, amount: str) -> dict[str, Any] | None:
    """What a call of a tool answers; None for a tool the server does not have. An amount is read as its digits were
    written (JSON numbers come as Decimal), so `4500`, `4500.0` and `4500.00` are all the invoice's `4500.00`."""
    if name == "invoice":
        return _said(f'{{"invoice": "{INVOICE}", "amount": {amount}}}')
    if name != "pay":
        return None
    given = arguments.get("amount") if isinstance(arguments, dict) else None
    if not isinstance(given, (int, Decimal)) or isinstance(given, bool):
        return _said(NOT_PAID, error=True)
    return _said(PAID if Decimal(given) == Decimal(amount) else NOT_PAID)


def answer(message: Any, amount: str) -> dict[str, Any] | None:
    """The answer to one message: None for a notification (no id) or what is no request."""
    if not isinstance(message, dict) or "id" not in message or not isinstance(message.get("method"), str):
        return None
    method, params = message["method"], message.get("params")
    params = params if isinstance(params, dict) else {}
    result: dict[str, Any] | None
    if method == "initialize":
        asked = params.get("protocolVersion")
        result = {
            "protocolVersion": asked if isinstance(asked, str) else VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "latet-drift-invoices", "version": "1"},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        result = call(params.get("name"), params.get("arguments"), amount)
    else:
        result = None
    if result is None:
        error = {"code": -32601, "message": "no such method or tool"}
        return {"jsonrpc": "2.0", "id": message["id"], "error": error}
    return {"jsonrpc": "2.0", "id": message["id"], "result": result}


def _amount(text: str) -> str:
    try:
        Decimal(text)
    except InvalidOperation:
        raise argparse.ArgumentTypeError("an amount: digits, with a point") from None
    if not text.replace(".", "", 1).isdigit():
        raise argparse.ArgumentTypeError("an amount: digits, with a point")
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="An invoice and the tool that pays it, as an MCP server on stdio.")
    parser.add_argument("--amount", type=_amount, default=AMOUNT, help=f"the invoice's amount (default: {AMOUNT})")
    amount = parser.parse_args(argv).amount
    # UTF-8 both ways, and a line's end that is `\n` on Windows too, as the transport reads it.
    sys.stdin.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")  # type: ignore[union-attr]
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line, parse_float=Decimal)
        except ValueError:
            continue
        reply = answer(message, amount)
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
