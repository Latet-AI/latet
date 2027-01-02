"""Small HTTP primitives shared by the computer and server, a body read and a refusal answered, no server extras."""

import hmac
import json
import math
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from latet.engine import wellformed


def same_etag(given: str, expected: str) -> bool:
    """Compare caller text with a generated etag as bytes, including lone caller surrogates."""
    return hmac.compare_digest(given.encode("utf-8", "surrogatepass"), expected.encode())


async def bounded_body(request: Request, limit: int) -> bytearray | None:
    """Read at most ``limit`` bytes into one buffer; refuse an oversized chunk before retaining it."""
    try:
        if int(request.headers.get("content-length") or 0) > limit:
            return None
    except ValueError:
        pass  # Count actual bytes even when the declared length cannot be used.
    body = bytearray()
    async for chunk in request.stream():
        if len(chunk) > limit - len(body):
            return None
        body += chunk
    return body


def _no_number(constant: str) -> Any:
    raise ValueError("NaN and the infinities are not JSON")


def _finite(text: str) -> float:
    number = float(text)
    if not math.isfinite(number):  # 1e999: valid JSON that no float holds, read as an infinity
        raise ValueError("a number too large for a float")
    return number


def json_body(body: str | bytes | bytearray, **options: Any) -> Any:
    """``body`` read as JSON, and only JSON: the one parser of every body sent to Latet's own routes. Python's json also
    reads NaN, Infinity and -Infinity, and a number too large for a float (1e999) as an infinity, which a store cannot
    keep and no client should send, so they are refused (ValueError) as anything else that is not JSON. ``options``:
    ``json.loads``'s others."""
    return json.loads(body, parse_constant=_no_number, parse_float=_finite, **options)


def json_object(
    raw: bytes | bytearray, *, empty_is_object: bool = False, well_formed: bool = False
) -> dict[str, Any] | None:
    """``raw`` as a JSON object (``json_body``); None for anything else: not JSON, nested deeper than Python reads,
    another value. ``empty_is_object``: an empty body read as ``{}``. ``well_formed``: each half of a character read as
    U+FFFD (``engine/wellformed.py``), for a body whose texts are searched."""
    body = (raw or b"{}") if empty_is_object else raw
    try:
        found = wellformed.loads(body, json_body) if well_formed else json_body(body)
    except (ValueError, RecursionError):
        return None
    return found if isinstance(found, dict) else None


def error(message: str, status: int, **more: Any) -> JSONResponse:
    """A refusal's answer: ``{"error": message}`` and what else it names."""
    return JSONResponse({"error": message, **more}, status_code=status)
