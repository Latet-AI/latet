"""A stand-in for a Latet server's applications API, over ``httpx.MockTransport``: it answers the shape the server
answers (``{"results": [...]}``, ``{"forgotten", "unknown"}`` for a forget, an error as ``{"error": words}``) for any
texts, keeps every call it was made, and gives the answers a test scripts before it behaves. A value, for it, is an
e-mail address; a text that holds ``BLOCK`` is one the local reviewer stopped. An unmask takes ``shown`` as the server
does (a list as long as ``texts``, each a text or null, else 400) and ``check`` (true or false, else 400), and answers
``unrestored`` and ``restored_parts`` (0: it knows no person's name) where it has either: a fake written in capitals is
one in another layout, put back only where its entry of ``shown`` holds it. An unmask with neither answers as Latet
0.17 did, its text and how many values alone."""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field
from typing import Any

import httpx

from latet_client import AsyncLatet, Latet

URL = "https://latet.acme.lan"
TOKEN = "latet_key_" + "T0kenOfTheTests" * 3
PREFIX = "/_latet/apps/v1/"
VALUE = re.compile(r"[\w.]+@[\w.]+\w")
FAKE = re.compile(r"person\d+@masked\.test", re.IGNORECASE)  # a fake of the stand-in, in any case
SHOWN = "shown is a list as long as texts, each the masked text the model was given or null"  # the server's 400
CHECK = "check is true or false: true checks each text and answers unrestored, as shown does"  # the server's 400


@dataclass
class Call:
    operation: str
    headers: httpx.Headers
    content: bytes
    body: dict[str, Any]


def error(status: int, words: str | None = None, **headers: str) -> httpx.Response:
    """What the server answers a refused call: its words in ``error``, or nothing at all."""
    if words is None:
        return httpx.Response(status, headers=headers)
    return httpx.Response(status, json={"error": words}, headers=headers)


@dataclass
class Fake:
    calls: list[Call] = field(default_factory=list)
    scripted: list[httpx.Response] = field(default_factory=list)
    degraded: list[str] = field(default_factory=list)
    fakes: dict[str, str] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)  # a chain's batch calls from several threads

    def __call__(self, request: httpx.Request) -> httpx.Response:
        with self.lock:
            return self._answer(request)

    def _answer(self, request: httpx.Request) -> httpx.Response:
        assert request.method == "POST" and PREFIX in request.url.path, request.url
        operation = request.url.path.rpartition("/")[2]
        body = json.loads(request.content)
        self.calls.append(Call(operation, request.headers, request.content, body))
        if self.scripted:
            return self.scripted.pop(0)
        if operation == "forget":
            return httpx.Response(200, json=self._forget(body["values"]))
        if operation == "unmask":
            shown = _shown(body)
            if shown is None:
                return error(400, SHOWN)
            check = body.get("check", False)
            if not isinstance(check, bool):
                return error(400, CHECK)
            results = [self._unmask(text, entry) for text, entry in zip(body["texts"], shown, strict=True)]
            if not check and "shown" not in body:  # not checked: as 0.17 answered
                results = [{"text": result["text"], "restored": result["restored"]} for result in results]
        else:
            results = [getattr(self, f"_{operation}")(text) for text in body["texts"]]
        answer: dict[str, Any] = {"results": results}
        if operation == "mask" and self.degraded:
            answer["degraded"] = self.degraded
        return httpx.Response(200, json=answer)

    def _scan(self, text: str) -> dict[str, Any]:
        found = [(m.start(), m.end()) for m in VALUE.finditer(text)]
        return {"findings": [_place(start, end) for start, end in found], "counts": _counts(found)}

    def _mask(self, text: str) -> dict[str, Any]:
        if "BLOCK" in text:
            return {"blocked": "the local reviewer stopped this text"}
        out, places, last = [], [], 0
        length = 0
        for match in VALUE.finditer(text):
            fake = self.fakes.setdefault(match.group(), f"person{len(self.fakes) + 1}@masked.test")
            before = text[last : match.start()]
            out.append(before)
            length += len(before)
            places.append(_place(length, length + len(fake)))
            out.append(fake)
            length += len(fake)
            last = match.end()
        out.append(text[last:])
        return {"text": "".join(out), "replacements": places, "counts": _counts(places)}

    def _forget(self, values: list[str]) -> dict[str, int]:
        """Each value taken out of the stand-in's vault, its fake with it: how many it held, how many it did not."""
        asked = list(dict.fromkeys(values))
        gone = [value for value in asked if self.fakes.pop(value, None) is not None]
        return {"forgotten": len(gone), "unknown": len(asked) - len(gone)}

    def _unmask(self, text: str, shown: str | None = None) -> dict[str, Any]:
        """``text`` with the stand-in's fakes replaced by their values, each counted. A fake written in capitals is one
        in another layout: put back, in capitals, when ``shown`` (the masked text the model was given) holds it, else
        left as written and answered ``ambiguous`` in ``unrestored``. A text that holds a fake ``shown`` does not says
        ``shown_mismatch``, and is answered as without ``shown``."""
        values = {fake: value for value, fake in self.fakes.items()}
        found = [match for match in FAKE.finditer(text) if match.group().lower() in values]
        mismatch = shown is not None and any(m.group() in values and m.group() not in shown for m in found)
        scope = set() if shown is None or mismatch else {fake for fake in values if fake in shown}
        out: list[str] = []
        places: list[dict[str, Any]] = []
        restored = last = length = 0
        for match in found:
            written, fake = match.group(), match.group().lower()
            before = text[last : match.start()]
            out.append(before)
            length += len(before)
            if written == fake or fake in scope:
                put = values[fake] if written == fake else values[fake].upper()
                restored += 1
            else:
                put = written
                places.append({**_place(length, length + len(put)), "reason": "ambiguous"})
            out.append(put)
            length += len(put)
            last = match.end()
        out.append(text[last:])
        answer: dict[str, Any] = {"text": "".join(out), "restored": restored, "restored_parts": 0, "unrestored": places}
        if mismatch:
            answer["shown_mismatch"] = True
        return answer

    def client(self, **options: Any) -> Latet:
        """A ``Latet`` over this stand-in; ``options`` are its own (``retries``, ``max_bytes``...)."""
        return Latet(URL, TOKEN, client=httpx.Client(transport=httpx.MockTransport(self)), **options)

    def aclient(self, **options: Any) -> AsyncLatet:
        return AsyncLatet(URL, TOKEN, client=httpx.AsyncClient(transport=httpx.MockTransport(self)), **options)


def _shown(body: dict[str, Any]) -> list[str | None] | None:
    """An unmask's entries of ``shown``, one for each text (None for each where the body has none); None for a
    ``shown`` the server refuses: not a list as long as ``texts`` of texts or nulls, null itself too."""
    texts = body["texts"]
    if "shown" not in body:
        return [None] * len(texts)
    shown = body["shown"]
    if not isinstance(shown, list) or len(shown) != len(texts):
        return None
    if not all(entry is None or isinstance(entry, str) for entry in shown):
        return None
    return shown


def _place(start: int, end: int) -> dict[str, Any]:
    return {"type": "EMAIL", "class": "pii", "start": start, "end": end}


def _counts(found: list[Any]) -> dict[str, int]:
    return {"EMAIL": len(found)} if found else {}


def holds(root: Any, needle: str) -> bool:
    """Whether ``needle`` is in anything reachable from ``root`` by attributes, arguments, items, an exception's cause
    and context: what a handler that logs ``vars(error)`` or walks ``error.__cause__`` would see. Frames are not
    walked."""
    wanted = needle.encode()
    seen: set[int] = set()
    stack = [root]
    while stack:
        item = stack.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        if isinstance(item, str):
            if needle in item:
                return True
        elif isinstance(item, bytes | bytearray):
            if wanted in item:
                return True
        elif isinstance(item, dict):
            stack += [*item.keys(), *item.values()]
        elif isinstance(item, list | tuple | set | frozenset):
            stack += list(item)
        elif isinstance(item, int | float | type(None) | type):
            continue
        else:
            stack += list(getattr(item, "__dict__", {}).values())
            if isinstance(item, BaseException):
                stack += [item.args, item.__cause__, item.__context__]
    return False
