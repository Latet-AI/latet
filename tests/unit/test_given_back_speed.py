"""The last step of masking and the event loop (0.19.0's Task 16): the step reads every text of a request against the
vault's marks (``LastStep.given_back``, ``given_back_many``) and a person's texts for the amounts they typed
(``LastStep.typed_in``), work that grows with the request and the marks. It runs on the engine's thread, never on the
event loop, where it would stall every other agent's stream: on the gateway, on each protocol, streamed and whole, and on
the Claude Code plugin's bridge, on its own thread."""

from __future__ import annotations

import asyncio
import gc
import importlib.util
import json
import random
import statistics
import sys
import threading
import time
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st
from starlette.applications import Starlette
from starlette.testclient import TestClient

from latet.bridge.api import Bridge
from latet.config import ProjectEntry
from latet.engine import step
from latet.engine.last_step import LastStep
from latet.engine.masker import MaskReport
from latet.engine.pipeline import Engine
from latet.engine.types import EntityClass, SlotKind
from latet.engine.vault import Entity
from latet.gateway import mediate
from latet.gateway.app import GatewayConfig, create_app
from latet.gateway.mediate import Mediator

from .. import engine_oracles
from . import test_given_back_next as next_request
from .test_call_numbers_answer import _anthropic
from .test_conversation_loose import GEMINI, OPENAI, PROTOCOLS, _sse, _stream, _whole
from .test_given_back import CODE, CODE_FAKE, _body, _given, _mediator, _prepare
from .test_unmask_checked import PHONE, _learn

STEP = ("given_back", "given_back_many", "typed_in")
AMOUNT, AMOUNT_FAKE = "4500.05", "2145.13"
GATE = ("9182.74", "7713.62")  # a value shown and given back: the step's gate opened (``LastStep._gate``)
SESSION = "0195c2a4-5b6d-7e7f-8a9b-0c1d2e3f4a5b"  # a session header of its form (a UUID): the envelope reads it


@pytest.fixture
def where(monkeypatch) -> list[tuple[str, str, bool]]:
    """Each run of the step, as it ran: the method, its thread's name, and whether an event loop runs on that thread."""
    found: list[tuple[str, str, bool]] = []
    for name in STEP:
        method: Callable[..., Any] = getattr(LastStep, name)

        def noted(
            self: LastStep, *args: Any, _name: str = name, _method: Callable[..., Any] = method, **kw: Any
        ) -> Any:
            try:
                asyncio.get_running_loop()
                on_loop = True
            except RuntimeError:
                on_loop = False
            found.append((_name, threading.current_thread().name, on_loop))
            return _method(self, *args, **kw)

        monkeypatch.setattr(LastStep, name, noted)
    return found


def _conversation() -> Mediator:
    """A project without strict data mode whose conversation was shown a code and an amount given back, the step's gate
    opened: every text of a request is read by the step."""
    mediator = _mediator("balanced", projects=[ProjectEntry(path="/site", data="normal")])
    engine = mediator.engine
    gate = _learn(engine, "DATA", EntityClass.STRUCT, *GATE)
    code, amount = _given(mediator, (CODE, CODE_FAKE), (AMOUNT, AMOUNT_FAKE))
    assert engine.vault.mark([gate.id]) == [gate.id]
    engine.show(engine.session(f"session-id:{SESSION}"), [gate.id, code.id, amount.id])
    return mediator


# A history the step reads all of: a person's text with an amount (``typed_in``), the model's text and a call holding
# what was given back (``given_back``), a tool's JSON result that repeats them (``given_back_many``, value by value).
TURNS: list[tuple[str, Any]] = [
    ("user", f"Pay {AMOUNT} for {CODE}, please."),
    ("said", f"Paying {AMOUNT} for {CODE}."),
    ("call", ("pay", json.dumps({"invoice": CODE, "amount": float(AMOUNT)}))),
    ("result", json.dumps({"paid": float(AMOUNT), "invoice": CODE, "note": f"Paid {AMOUNT} today."})),
    ("user", "Thanks."),
]


async def _through_the_gateway(mediator: Mediator, protocol: str, stream: bool) -> httpx.Response:
    body = json.dumps(_body(protocol, TURNS, stream)).encode()
    headers: dict[str, str] = {"session-id": SESSION}
    if protocol == "anthropic":
        route, path, key, query = _anthropic()
        headers |= key
    elif protocol == "gemini":
        call = "streamGenerateContent" if stream else "generateContent"
        route, path = GEMINI, f"/gemini/v1beta/models/gemini-3-pro:{call}"
        headers |= {"x-goog-api-key": "AIzaSyFAKE"}
        query = "alt=sse" if stream else ""
    else:
        route, query = OPENAI, ""
        headers |= {"authorization": "Bearer sk-test"}
        path = "/openai/v1/chat/completions" if protocol == "chat" else "/openai/v1/responses"

    def provider(request: httpx.Request) -> httpx.Response:
        # The step hid the code given back; the amount the person typed stays, from there on (design section 4).
        assert CODE not in request.content.decode()
        if stream:
            events = _sse(_stream(protocol, "ok", '{"x":1}'))
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=httpx.ByteStream(events))
        out = json.dumps(_whole(protocol, "ok", '{"x":1}')).encode()
        return httpx.Response(200, headers={"content-type": "application/json"}, stream=httpx.ByteStream(out))

    app = create_app(
        GatewayConfig(
            mediator=mediator,
            fixed_routes=[route],
            client=lambda: httpx.AsyncClient(transport=httpx.MockTransport(provider), trust_env=False),
        )
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:5283") as client,
    ):
        url = f"{path}?{query}" if query else path
        return await asyncio.wait_for(
            client.post(url, headers={**headers, "content-type": "application/json"}, content=body), 30
        )


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
def test_the_step_never_runs_on_the_event_loop(where, protocol, stream):
    """Each run of the step for a request through the gateway, on each protocol, streamed and whole: on the engine's
    thread (``Mediator.executor``, `latet-engine`), never on the event loop's; each of the three ran."""
    mediator = _conversation()
    try:
        response = asyncio.run(_through_the_gateway(mediator, protocol, stream))
    finally:
        mediator.bridge_executor.shutdown(wait=True)
        mediator.executor.shutdown(wait=True)
        mediator.close()
    assert response.status_code == 200, response.text
    assert {name for name, _, _ in where} == set(STEP), where
    assert all(thread.startswith("latet-engine") and not on_loop for _, thread, on_loop in where), where


def test_the_step_never_runs_on_the_event_loop_of_the_plugins_bridge(where):
    """The plugin's bridge masks a turn's texts (``/mask``: a person's text, a tool's JSON result) on its own thread
    (``Mediator.bridge_executor``, `latet-bridge`), so that its hooks never wait behind a large proxied request, nor on
    the event loop's."""
    mediator = _mediator("balanced", projects=[ProjectEntry(path="/site", data="normal")])
    engine = mediator.engine
    gate = _learn(engine, "DATA", EntityClass.STRUCT, *GATE)
    code, amount = _given(mediator, (CODE, CODE_FAKE), (AMOUNT, AMOUNT_FAKE))
    assert engine.vault.mark([gate.id]) == [gate.id]
    engine.show(engine.session("cc:plugin"), [gate.id, code.id, amount.id])
    bridge = Bridge(mediator, "token")
    items = [
        {"text": f"Pay {AMOUNT} for {CODE}, please.", "kind": "user_text"},
        {"text": json.dumps({"paid": float(AMOUNT), "invoice": CODE}), "kind": "tool_result", "tool": "pay"},
        {"text": f"Paid {AMOUNT} for {CODE} today.", "kind": "tool_result", "tool": "pay"},
    ]
    try:
        with TestClient(Starlette(routes=bridge.routes())) as client:
            answer = client.post(
                "/_latet/engine/v1/mask",
                json={"session": "plugin", "items": items, "numbers_back": True},
                headers={"x-latet-token": "token"},
            )
    finally:
        mediator.bridge_executor.shutdown(wait=True)
        mediator.executor.shutdown(wait=True)
        mediator.close()
    assert answer.status_code == 200, answer.text
    assert CODE not in answer.text  # the step hid the code given back
    assert {name for name, _, _ in where} == set(STEP), where
    assert all(thread.startswith("latet-bridge") and not on_loop for _, thread, on_loop in where), where


# --- what the step need not read (0.19.0's Task 16B: the speed gate) ------------------------------------------------

CARD, CARD_FAKE = "4567 8945 6789 4567", "4929 1234 5678 9012"


def _gate_shut(*, digits: bool = True) -> tuple[Mediator, Any]:
    """A project without strict data mode, its step's gate shut: a phone, a card (``digits``) and a code marked."""
    mediator = _mediator(profile="balanced")
    engine = mediator.engine
    learnt = [_learn(engine, "DATA", EntityClass.STRUCT, CODE, CODE_FAKE)]
    if digits:
        learnt += [
            _learn(engine, "PHONE", EntityClass.PII, PHONE, "+39 348 8641092"),
            _learn(engine, "CREDIT_CARD", EntityClass.PII, CARD, CARD_FAKE),
        ]
    engine.vault.mark([entity.id for entity in learnt])
    session = engine.session("shut")
    assert not engine.last_step.step_open(session)
    return mediator, session


def _read_texts(monkeypatch) -> list[str]:
    """The texts each run of the step reads (``LastStep.given_back_many``)."""
    read: list[str] = []
    real = LastStep.given_back_many

    def spy(self, texts, *args, **kwargs):
        read.extend(result.text for result, _, _ in texts)
        return real(self, texts, *args, **kwargs)

    monkeypatch.setattr(LastStep, "given_back_many", spy)
    return read


def test_with_the_gate_shut_a_value_that_cannot_hold_a_phones_digits_is_not_read(monkeypatch):
    """Its gate shut, the step reads a model's text and a client's tool result for a phone's or a card's digits alone:
    a value with fewer than 10 digits and no escape is read by no reading of the marks (``may_hold_digits``), and is
    neither keyed nor read; the phone in the call is written as before."""
    mediator, session = _gate_shut()
    read = _read_texts(monkeypatch)
    args = json.dumps({"to": "39.347.555.1234", "note": "order 12 for the north warehouse", "page": 3})
    masked = mediator.mask_value(args, SlotKind.TOOL_INPUT, session, MaskReport(), from_model=True, json_mode=True).text
    assert json.loads(masked)["to"] == "39.348.864.1092"
    assert read == ["39.347.555.1234"]
    read.clear()
    said = "Status pending, 2048 rows."
    assert mediator.mask_value(said, SlotKind.ASSISTANT_TEXT, session, MaskReport(), from_model=True).text == said
    assert read == []


def test_a_kept_call_is_not_parsed_where_no_phone_nor_card_is_marked(monkeypatch):
    """Its gate shut, the step reads a model's call for a phone's or a card's digits alone: where the vault marks none,
    the call kept as it left is not parsed again on the next request (``_step_kept``), and leaves as it left."""
    mediator, session = _gate_shut(digits=False)
    args = json.dumps({"to": "39.347.555.1234", "page": 3})
    first = mediator.mask_value(args, SlotKind.TOOL_INPUT, session, MaskReport(), from_model=True, json_mode=True)
    parsed: list[str] = []
    real = Mediator._step_values

    def spy(self, values, *a, **k):
        parsed.append("read")
        return real(self, values, *a, **k)

    monkeypatch.setattr(Mediator, "_step_values", spy)
    again = mediator.mask_value(args, SlotKind.TOOL_INPUT, session, MaskReport(), from_model=True, json_mode=True)
    assert again.text == first.text
    assert parsed == []


# A phone's and a card's digits that end in zeros, so that a JSON number writes them with fewer than 10 digits by an
# exponent (`3.3891402E9` is 3389140200): the step reads a tool's number by its value (``plain_number``).
ZERO_PHONE, ZERO_PHONE_FAKE = "+39 338 914 0200", "+39 313 697 6854"
ZERO_CARD, ZERO_CARD_FAKE = "4567 8900 0000 0000", CARD_FAKE


RESULT_OPTIONS: dict[str, Any] = {"json_mode": True, "numbers_back": True}  # a tool's result, its numbers read
CALL_OPTIONS: dict[str, Any] = {"from_model": True, "json_mode": True}  # a model's call
Slot = tuple[str, SlotKind, dict[str, Any]]


def _kept_then_marked(slots: list[Slot], read_all: bool) -> tuple[list[str], list[str]]:
    """Each text of ``slots``, its step's gate shut, masked new (no phone nor card marked yet), then kept as it left
    once a phone and a card that end in zeros are given back since (marked): the texts each time, the second read with
    every shortcut of the step off where ``read_all`` (``marks._READ_ALL``)."""
    from latet.engine import marks as marks_module

    mediator, session = _gate_shut(digits=False)
    engine = mediator.engine
    zeros = [
        _learn(engine, "PHONE", EntityClass.PII, ZERO_PHONE, ZERO_PHONE_FAKE),
        _learn(engine, "CREDIT_CARD", EntityClass.PII, ZERO_CARD, ZERO_CARD_FAKE),
    ]
    try:
        first = [mediator.mask_value(t, kind, session, MaskReport(), **options).text for t, kind, options in slots]
        assert engine.vault.mark([e.id for e in zeros]) == [e.id for e in zeros]
        assert not engine.last_step.step_open(session)
        marks_module._READ_ALL = read_all
        try:
            again = [mediator.mask_value(t, kind, session, MaskReport(), **options).text for t, kind, options in slots]
        finally:
            marks_module._READ_ALL = False
    finally:
        mediator.close()
    return first, again


@pytest.mark.parametrize("call", [False, True], ids=["result", "call"])
@pytest.mark.parametrize(
    "document",
    [
        '{"phone": 3.3891402E9}',
        '{"phone": 3.3891402e+9, "n": 1}',
        '{"card": 4.56789e15}',
        '{"rows": [{"card": 4.56789E+15, "phone": 3.3891402e9}]}',
        '{"output": "[3.3891402E9]"}',  # a tool's own text that is a JSON document, read as one
        '{"content": [{"type": "text", "text": "[4.56789e15]"}]}',
    ],
)
def test_a_kept_document_whose_number_writes_a_value_by_an_exponent_leaves_as_reading_everything_sends_it(
    document, call
):
    """Its gate shut, the step reads a tool's numbers, and a model's call's, by their value: `3.3891402E9` holds a
    phone's 10 digits in 8 written, `4.56789e15` a card's 16 in 6. A document kept as it left, read again once that
    phone and card are given back, leaves as it does with every shortcut of the step off: the fake in the number's
    place, never the value."""
    slots: list[Slot] = [
        (document, SlotKind.TOOL_INPUT, CALL_OPTIONS) if call else (document, SlotKind.TOOL_RESULT, RESULT_OPTIONS)
    ]
    (first,), (less,) = _kept_then_marked(slots, read_all=False)
    _, (everything,) = _kept_then_marked(slots, read_all=True)
    assert first == document  # nothing marked yet: the number left as written
    assert less == everything
    if not call or ("output" not in document and "content" not in document):  # a call's own text is no tool's text
        assert less != document
        assert "3389140200" not in less and "4567890000000000" not in less


# A JSON number's token: an integer's, or one written with an exponent, the zeros of a phone's or a card's digits
# dropped (`3.3891402E9`), or another value's.
_EXPONENTS = (
    "3.3891402E9", "3.3891402e+9", "33891402e2", "-3.3891402E9", "3.3891402E09", "4.56789e15", "4.56789E+15",
    "45678.9e11", "3.47555123E9", "1E9", "2.5e-3", "4.50005E3", "0e0",
)  # fmt: skip
_TOKENS = st.one_of(st.integers(0, 99999).map(str), st.sampled_from(_EXPONENTS))


_PIECES = (
    "39.347.555.1234", PHONE, "3475551234", "347 555 1234", CARD, "4567894567894567", CODE, "aft 8659 3438",
    "".join(f"&#x{0xAE6 + int(d):x};" for d in "4567894567894567"),  # the card's digits in Gujarati: no ASCII digit
    "4500.05", "2048", "12", "order", "north warehouse", " ", ", ", "\n", "%20", "&amp;", "\\u0033", "+",
)  # fmt: skip


def test_reading_less_writes_what_reading_everything_writes():
    """Every shortcut of 16B off (``marks._READ_ALL``: ``find`` reads every kind, ``holds`` and ``may_hold_digits``
    say yes), the step writes the same bytes: a model's text, its call, and a client's tool result whose numbers the one
    test of both sides reads, each new and then kept, with the gate shut, over random texts of a phone's, a card's and
    a code's forms, escapes, short numbers and words."""
    from hypothesis import HealthCheck, given, settings
    from hypothesis import strategies as st

    from latet.engine import marks as marks_module

    @settings(max_examples=40, deadline=None, derandomize=True, database=None,
              suppress_health_check=[HealthCheck.too_slow])  # fmt: skip
    @given(st.lists(st.sampled_from(_PIECES), min_size=1, max_size=10), _TOKENS, st.booleans())
    def check(pieces, number, digits):
        text = "".join(pieces)
        mediator, _ = _gate_shut(digits=digits)
        engine = mediator.engine
        if digits:
            zeros = [
                _learn(engine, "PHONE", EntityClass.PII, ZERO_PHONE, ZERO_PHONE_FAKE),
                _learn(engine, "CREDIT_CARD", EntityClass.PII, ZERO_CARD, ZERO_CARD_FAKE),
            ]
            engine.vault.mark([e.id for e in zeros])
        slots: list[Slot] = [
            (text, SlotKind.ASSISTANT_TEXT, {"from_model": True}),
            (f'{{"to": {json.dumps(text)}, "n": {number}}}', SlotKind.TOOL_INPUT, CALL_OPTIONS),
            (f'{{"rows": [{{"note": {json.dumps(text)}, "id": {number}}}]}}', SlotKind.TOOL_RESULT, RESULT_OPTIONS),
            (text, SlotKind.TOOL_RESULT, {"numbers_back": True}),
        ]

        def masked(name: str) -> list[str]:
            session = engine.session(name)
            return [
                mediator.mask_value(value, kind, session, MaskReport(), **options).text
                for _ in range(2)  # new, then kept
                for value, kind, options in slots
            ]

        masked("warm")  # what the detectors learn from the texts, learnt before either reading
        less = masked("less")
        marks_module._READ_ALL = True
        try:
            everything = masked("everything")
        finally:
            marks_module._READ_ALL = False
        assert less == everything

    check()


@settings(max_examples=30, deadline=None, derandomize=True, database=None,
          suppress_health_check=[HealthCheck.too_slow])  # fmt: skip
@given(st.lists(st.sampled_from(_PIECES), max_size=4), _TOKENS, _TOKENS)
def test_a_kept_document_read_once_values_are_given_back_since_writes_what_reading_everything_writes(pieces, a, b):
    """A model's call and a client's tool results whose numbers the one test of both sides reads, its gate shut, kept as
    they left and read again once a phone and a card are given back since: the same bytes with every shortcut of the
    step off (``marks._READ_ALL``), over random texts and numbers written as integers or with an exponent, a phone's or
    a card's digits among them in fewer than 10 digits written."""
    text = json.dumps("".join(pieces))
    slots: list[Slot] = [
        (f'{{"to": {text}, "n": {a}}}', SlotKind.TOOL_INPUT, CALL_OPTIONS),
        (f'{{"n": [{b}]}}', SlotKind.TOOL_INPUT, CALL_OPTIONS),  # a number alone: its digits all the document writes
        (f'{{"rows": [{{"note": {text}, "id": {a}}}]}}', SlotKind.TOOL_RESULT, RESULT_OPTIONS),
        (f'{{"total": {b}}}', SlotKind.TOOL_RESULT, RESULT_OPTIONS),
        (f'{{"output": {json.dumps(f"[{a}, {b}]")}}}', SlotKind.TOOL_RESULT, RESULT_OPTIONS),
    ]
    less = _kept_then_marked(slots, read_all=False)
    everything = _kept_then_marked(slots, read_all=True)
    assert less == everything


# --- a text kept as it left, asked again (0.19.0's Task 16, its review) ------------------------------------------------


def _asked_by_the_kept_step(monkeypatch) -> dict[str, int]:
    """How many times ``Mediator._step_kept`` itself asks the step's gate (``LastStep.step_open``) and what the step
    hides of a client's numbers (``LastStep.hides_numbers``), how many times ``_kept_kinds`` makes the kinds it reads
    for (``step.kinds_read``), and how many texts ``_may_be_read`` tests for digits (``may_hold_digits``)."""
    import sys

    from latet.gateway import mediate

    asked = {"step_open": 0, "hides_numbers": 0, "kinds_read": 0, "may_hold_digits": 0}

    def counted(name: str, real: Callable[..., Any], caller: str) -> Callable[..., Any]:
        def spy(*args: Any, **kwargs: Any) -> Any:
            if sys._getframe(1).f_code.co_name == caller:
                asked[name] += 1
            return real(*args, **kwargs)

        return spy

    monkeypatch.setattr(LastStep, "step_open", counted("step_open", LastStep.step_open, "_step_kept"))
    monkeypatch.setattr(
        LastStep, "hides_numbers", staticmethod(counted("hides_numbers", LastStep.hides_numbers, "_step_kept"))
    )
    monkeypatch.setattr(step, "kinds_read", counted("kinds_read", step.kinds_read, "<genexpr>"))
    monkeypatch.setattr(mediate, "may_hold_digits", counted("may_hold_digits", mediate.may_hold_digits, "_may_be_read"))
    monkeypatch.setattr(mediate, "_KEPT_KINDS", {}, raising=False)
    return asked


@pytest.mark.parametrize("call", [False, True], ids=["result", "call"])
def test_a_kept_document_asks_the_gate_and_the_numbers_rule_once_and_its_kinds_once_for_all(monkeypatch, call):
    """A JSON document kept as it left, read again (``Mediator._step_kept``): the step's gate asked once a text, and
    what it hides of a client's numbers once a client's text (never a model's call: it hides none of those), the kinds
    it reads for made once for all the texts that share what decides them; each leaves as it left."""
    texts = [json.dumps({"rows": [{"note": f"call 39.347.555.{n:04d}", "id": n}]}) for n in range(1230, 1235)]
    kind, options = (SlotKind.TOOL_INPUT, CALL_OPTIONS) if call else (SlotKind.TOOL_RESULT, RESULT_OPTIONS)
    mediator, session = _gate_shut()
    try:
        first = [mediator.mask_value(t, kind, session, MaskReport(), **options).text for t in texts]
        asked = _asked_by_the_kept_step(monkeypatch)
        calls: list[str] = []
        real = Mediator._step_kept

        def kept(self: Mediator, *args: Any, **kwargs: Any) -> Any:
            calls.append("kept")
            return real(self, *args, **kwargs)

        monkeypatch.setattr(Mediator, "_step_kept", kept)
        again = [mediator.mask_value(t, kind, session, MaskReport(), **options).text for t in texts]
    finally:
        mediator.close()
    assert len(calls) == len(texts)
    assert asked["step_open"] == len(calls)
    assert asked["hides_numbers"] == (0 if call else len(calls))
    assert asked["kinds_read"] == 2  # a string's and a number's, once
    assert again == first


def test_where_no_phone_nor_card_is_marked_a_kept_texts_digits_are_not_counted(monkeypatch):
    """Its gate shut, the step reads a kept document for a phone's or a card's digits alone: where the vault marks
    none, the text is not tested for them (``may_hold_digits``, which reads it whole), nor read; it leaves as it left."""
    mediator, session = _gate_shut(digits=False)
    texts = [json.dumps({"to": f"39.347.555.{n:04d}", "page": 3}) for n in range(1230, 1235)]
    try:
        first = [mediator.mask_value(t, SlotKind.TOOL_INPUT, session, MaskReport(), **CALL_OPTIONS).text for t in texts]
        asked = _asked_by_the_kept_step(monkeypatch)
        again = [mediator.mask_value(t, SlotKind.TOOL_INPUT, session, MaskReport(), **CALL_OPTIONS).text for t in texts]
    finally:
        mediator.close()
    assert again == first
    assert asked["may_hold_digits"] == 0


def _read_kept(mediator: Mediator, session: Any, text: str, exact: bool = True) -> str | None:
    """``text`` kept as it left (``exact``: its replacements' places in it; none here), a tool's result whose numbers
    the one test of both sides reads, read again by the step (``Mediator._step_kept``): its text as the step writes it,
    None where it writes nothing."""
    from latet.state.protocols import Left

    done = mediator._step_kept(Left(text, (), exact), text, SlotKind.TOOL_RESULT, session, False, None, None,
                               frozenset(), True)  # fmt: skip
    return None if done is None else done.text


def _long_result(n: int = 200) -> str:
    return json.dumps({"rows": [{"ref": f"pallet 98765{k:05d}", "qty": k, "note": "shipped"} for k in range(n)]})


def test_a_long_kept_document_read_before_with_these_marks_is_not_parsed_again(monkeypatch):
    """A kept tool result longer than ``KEYED_BEFORE_PARSED`` (the 1.1 MB result: 16 ms parsed) whose way of reading a
    JSON parse decides is asked of what was read of it first (K): read with these marks and nothing written, it is not
    parsed again; once a mark moved the count, it is, and read again."""
    from latet.gateway import mediate

    text = _long_result()
    assert len(text) > mediate.KEYED_BEFORE_PARSED
    parsed: list[int] = []
    real = mediate._json_document

    def spy(value: str) -> bool:
        if value == text:
            parsed.append(len(value))
        return real(value)

    monkeypatch.setattr(mediate, "_json_document", spy)
    mediator, session = _gate_shut()
    try:
        assert _read_kept(mediator, session, text) is None  # read, nothing written: kept so
        assert parsed == [len(text)]
        parsed.clear()
        assert _read_kept(mediator, session, text) is None
        assert parsed == []
        other = _learn(mediator.engine, "DATA", EntityClass.STRUCT, "PO-5512-0098", "QX-7741-2290")
        mediator.engine.vault.mark([other.id])
        assert _read_kept(mediator, session, text) is None
        assert parsed == [len(text)]
    finally:
        mediator.close()


def test_a_long_kept_document_no_phone_nor_card_given_back_is_not_parsed_again(monkeypatch):
    """Strict data mode off and no phone nor card given back, the step reads none of a kept tool result's values (its
    gate shut: digits alone, ``_may_be_read``): a text longer than ``KEYED_BEFORE_PARSED`` keeps so (K) the first time,
    and is not parsed again (12 ms for the 1.1 MB result, K 3); once a phone is given back, it is, and read."""
    from latet.gateway import mediate

    text = _long_result()
    parsed: list[int] = []
    real = mediate._json_document

    def spy(value: str) -> bool:
        if value == text:
            parsed.append(len(value))
        return real(value)

    monkeypatch.setattr(mediate, "_json_document", spy)
    mediator, session = _gate_shut(digits=False)
    try:
        assert _read_kept(mediator, session, text) is None
        assert parsed == [len(text)]
        parsed.clear()
        assert _read_kept(mediator, session, text) is None
        assert parsed == []
        zero = _learn(mediator.engine, "PHONE", EntityClass.PII, ZERO_PHONE, ZERO_PHONE_FAKE)
        mediator.engine.vault.mark([zero.id])
        assert _read_kept(mediator, session, text) is None  # its digits are no phone's
        assert parsed == [len(text)]
    finally:
        mediator.close()


def test_a_long_kept_text_that_opens_no_document_is_not_keyed_first(monkeypatch):
    """A kept text longer than ``KEYED_BEFORE_PARSED`` whose first sign is no `{` nor `[` is no JSON document, which a
    look at that sign says (``_json_document``): it is read as one text (``_step``, its own key) with no K asked first,
    which would hash the whole text for nothing; what the step writes is the same."""
    from latet.gateway import mediate

    prose = "Order lines for the north warehouse, call 39.347.555.1234 for pallet 9876543210.\n" * 160
    assert len(prose) > mediate.KEYED_BEFORE_PARSED
    asked: list[int] = []
    real = Mediator._kept_key

    def spy(self, left, *args, **kwargs):
        asked.append(len(left.text))
        return real(self, left, *args, **kwargs)

    mediator, session = _gate_shut()
    try:
        first = _read_kept(mediator, session, prose)
        monkeypatch.setattr(Mediator, "_kept_key", spy)
        assert _read_kept(mediator, session, prose) == first
        _read_kept(mediator, session, " \n" + prose)  # white space first: the same look at its first sign
        assert asked == []
    finally:
        mediator.close()


def test_a_kept_texts_key_names_whether_its_replacements_stand_in_it():
    """K names ``Left.exact``: an exact text that is no model's call is read value by value where a JSON parse says it
    is a document, one whose replacements stand inside its values is read so whatever it is, and a key that named
    neither could stand for the other's reading, asked before the parse."""
    from latet.state.protocols import Left

    mediator, session = _gate_shut()
    text = _long_result(3)
    try:
        flags = {"gated": False, "numbers": False, "both": True}
        args = (SlotKind.TOOL_RESULT, session, False, None, None, frozenset(), True, False)
        keys = {mediator._kept_key(Left(text, (), exact), *args, **flags)[0] for exact in (True, False)}
    finally:
        mediator.close()
    assert len(keys) == 2


_PROSE = ("order ", "pallet 9876543210 ", "call 39.347.555.1234 ", "3.3891402E9", " total 4500.05", "\n")


@settings(max_examples=40, deadline=None, derandomize=True, database=None,
          suppress_health_check=[HealthCheck.too_slow])  # fmt: skip
@given(
    st.lists(st.sampled_from(_PROSE), min_size=1, max_size=6),
    _TOKENS,
    st.booleans(),
    st.lists(st.tuples(st.booleans(), st.booleans()), min_size=1, max_size=4),
)
def test_a_kept_text_asked_before_it_is_parsed_reads_as_one_parsed_first(pieces, number, document, readings):
    """Asking a kept text's key before it is parsed (``KEYED_BEFORE_PARSED`` 0: every text) and after (never), the step
    writes the same in each of a sequence of readings of it, exact or not, a phone given back between two where said:
    over JSON documents and prose."""
    import contextlib

    from latet.gateway import mediate

    prose = "".join(pieces)
    text = json.dumps({"rows": [{"note": prose, "n": 1}]})[:-2] + f', "m": {number}}}]}}' if document else prose
    outs = []
    for most in (0, 10**9):
        with contextlib.ExitStack() as undo:
            undo.callback(setattr, mediate, "KEYED_BEFORE_PARSED", mediate.KEYED_BEFORE_PARSED)
            mediate.KEYED_BEFORE_PARSED = most
            mediator, session = _gate_shut(digits=False)
            zero = _learn(mediator.engine, "PHONE", EntityClass.PII, ZERO_PHONE, ZERO_PHONE_FAKE)
            undo.callback(mediator.close)
            read = []
            for exact, marked in readings:
                if marked:
                    mediator.engine.vault.mark([zero.id])
                read.append(_read_kept(mediator, session, text, exact))
            outs.append(read)
    assert outs[0] == outs[1]


# --- the numbers of a conversation's fakes (0.19.0's Task 16B) ---------------------------------------------------------

# Characters a number is written with and around (digits of three scripts, the separators, the blanks, the signs, the
# currency signs), and others that are none: letters of three scripts (an exponent's `e` and `E` among them: a number
# written with one is no number of a text, ``loose.number_key``), digits that are no decimal ones, an underscore.
_NUMBER_CHARACTERS = list("0123456789" + "\N{ARABIC-INDIC DIGIT ONE}\N{DEVANAGARI DIGIT SEVEN}\N{FULLWIDTH DIGIT TWO}")
_NUMBER_CHARACTERS += list(
    " \u00a0\u2009\u202f'\N{RIGHT SINGLE QUOTATION MARK}.,\N{FULLWIDTH FULL STOP}\N{FULLWIDTH COMMA}"
)
_NUMBER_CHARACTERS += list("+-\N{MINUS SIGN}\N{EURO SIGN}$\N{POUND SIGN}")
_NO_NUMBER_CHARACTERS = list("aZQeE_\N{LATIN SMALL LETTER E WITH ACUTE}\N{CYRILLIC CAPITAL LETTER ZHE}")
_NO_NUMBER_CHARACTERS += list("\N{SUPERSCRIPT TWO}\N{VULGAR FRACTION ONE HALF}\N{ROMAN NUMERAL ONE}")


def _read_whole(text: str) -> tuple[str, ...]:
    """``loose.number_readings`` as it read before it stopped at a letter: every text parsed."""
    from latet.engine.loose import _number_parts, _readings, number_core

    parts = _number_parts(number_core(text))
    return _readings(*parts) if parts is not None else ()


@settings(max_examples=2000, derandomize=True, suppress_health_check=[HealthCheck.too_slow])
@given(st.text(alphabet=st.sampled_from(_NUMBER_CHARACTERS + _NO_NUMBER_CHARACTERS), max_size=14))
@example("4500.05")
@example("-\N{EURO SIGN} 9.974,76")
@example("QZX-4410-2981")
@example("4500\N{SUPERSCRIPT TWO}")
@example("\N{VULGAR FRACTION ONE HALF}4500")
@example("_4500")
@example("\N{FULLWIDTH DIGIT TWO}\N{FULLWIDTH COMMA}145")
@example("3.3891402E9")
@example("4.5e3")
@example("- 1e+05")
def test_a_number_is_read_as_it_was_where_its_text_holds_a_letter_or_not(text: str) -> None:
    """A text holding a letter, or a digit that is no decimal one, is read no further (the fakes of a conversation's
    codes, most of its fakes, each read at its first step): it reads as every text was read before, whole; and a text
    holding no digit reads as no number (a conversation's first reading asks every fake, ``LastStep._conversation_reads``)."""
    from latet.engine.loose import number_readings

    assert number_readings(text) == _read_whole(text)
    if not any(c.isdigit() for c in text):
        assert step.number_values(text) == set()


def _old_tables(entities: list[Entity]) -> tuple[dict[str, str], frozenset[str]]:
    """``json_numbers.fake_numbers`` and ``shared_numbers`` as they were made before, each in a pass of its own."""
    from latet.engine.json_numbers import _fake_readings

    found: dict[str, str] = {}
    for number, entity_id in _fake_readings(entities):
        found.setdefault(number, entity_id)
    first: dict[str, str] = {}
    shared: set[str] = set()
    for number, entity_id in _fake_readings(entities):
        if first.setdefault(number, entity_id) != entity_id:
            shared.add(number)
    return found, frozenset(shared)


_FAKES = [
    ("DATA", EntityClass.STRUCT, "2145.10"),
    ("DATA", EntityClass.STRUCT, "2145.1"),
    ("DATA", EntityClass.STRUCT, "2,145.10"),
    ("DATA", EntityClass.STRUCT, "QZX-4410-2981"),
    ("DATA", EntityClass.STRUCT, "9,974"),
    ("PHONE", EntityClass.PII, "+39 347 555 1234"),
    ("PHONE", EntityClass.PII, "347 555 1234"),
    ("CREDIT_CARD", EntityClass.PII, "4567 8945 6789 4567"),
    ("EMAIL", EntityClass.PII, "k.r4500@example.org"),
]


@settings(max_examples=300, derandomize=True)
@given(st.lists(st.sampled_from(range(len(_FAKES))), max_size=12))
def test_a_conversations_two_number_tables_made_in_one_pass_are_those_made_in_two(picked: list[int]) -> None:
    """``fake_numbers`` and ``shared_numbers`` (condition 7 of ``comes_back``, and the numbers two fakes read as),
    made in one pass (``json_numbers.number_tables``), are those each made in a pass of its own, the first fake's id
    with each number, whichever is asked first of a conversation's scope."""
    from latet.engine import json_numbers
    from latet.engine.guard import ConversationScope

    entities = [
        Entity(f"{n:032x}", etype, eclass, f"value-{n}", fake, 0, 0.0)
        for n, (etype, eclass, fake) in enumerate(_FAKES[i] for i in picked)
    ]
    expected = _old_tables(entities)
    assert json_numbers.number_tables(entities) == expected
    assert (json_numbers.fake_numbers(entities), json_numbers.shared_numbers(entities)) == expected
    numbers_first, shared_first = ConversationScope(entities), ConversationScope(entities)
    assert (numbers_first.numbers(), numbers_first.shared_numbers()) == expected
    assert (shared_first.shared_numbers(), shared_first.numbers())[::-1] == expected


def test_a_conversations_scope_reads_its_fakes_numbers_once_for_both_tables(monkeypatch) -> None:
    """A conversation's guard asks both tables of each request it prepares (``Engine.ready_guard``): its fakes are
    read once for the two (some 30 ms for 10,000 entities, before)."""
    from latet.engine import json_numbers
    from latet.engine.guard import ConversationScope

    passes: list[int] = []
    real = json_numbers._fake_readings

    def counted(entities):
        passes.append(1)
        return real(entities)

    monkeypatch.setattr(json_numbers, "_fake_readings", counted)
    entities = [Entity(f"{n:032x}", etype, eclass, f"value-{n}", fake, 0, 0.0) for n, (etype, eclass, fake) in
                enumerate(_FAKES)]  # fmt: skip
    for asked in (("numbers", "shared_numbers"), ("shared_numbers", "numbers")):
        scope = ConversationScope(entities)
        for name in asked * 2:
            getattr(scope, name)()
        assert len(passes) == 1, asked
        passes.clear()


# --- the ceiling (globals.md) ----------------------------------------------------------------------------------------

STEP_CEILING = 0.050  # the whole step on a tool's result of 1.1 MB and 24,000 numbers, with 100,000 marks
# The gate on the ceiling is the bench (``bench_agent_path.py --case step``): 0.19.1 measures the step there at 36.8 to
# 37.5 ms, the median of three runs (0.19.1's Task 10), where 0.19.0 measured 47 to 53 ms. This test guards against a
# step that grows, on runners slower than the developer's computer too (GitHub's Linux runner read 0.19.0's step 1 to
# 5 % slower than here, 50.5 to 53.2 ms against 50.1 to 50.9, and the bare ceiling failed its CI there; one reading
# here took 50.2 ms): the median of three readings, with a tenth more room.
STEP_ROOM = 1.1


def _bench() -> Any:
    """``scripts/bench_agent_path.py``, whose step's case measures the same shapes against main."""
    script = Path(__file__).resolve().parents[2] / "scripts" / "bench_agent_path.py"
    spec = importlib.util.spec_from_file_location("bench_agent_path", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _megabyte() -> tuple[Mediator, str]:
    """The benchmark's step's shapes (``bench_agent_path.py --case step``): a mediator whose vault marks its 100,000
    values (codes, amounts, integers and phrases), strict data mode on (every kind read: the step's gate open), and its
    tool result of 1.1 MB and 24,000 numbers (its notes holding them as written, regrouped, in capitals and in escapes,
    a marked amount as a JSON number)."""
    from latet.config import Config, IdentityConfig, Profile
    from latet.engine.build import build
    from latet.engine.vault import Vault

    from ..conftest import ROOT_KEY

    values, result, _ = _bench().step_shapes()
    assert len(values) == 100_000 and len(result) > 1_100_000
    rng = random.Random(13)

    def fake(value: str) -> str:
        return "".join(
            rng.choice("0123456789") if c.isdigit() else rng.choice("KXBQZ") if c.isalpha() else c for c in value
        )

    entities = [Entity(f"{n:032x}", "DATA", EntityClass.STRUCT, v, fake(v), 0, 0.0) for n, v in enumerate(values)]
    vault = Vault(ROOT_KEY, entities=entities, marked=[e.id for e in entities])
    vault.compile_marks()  # as at a start, off the answer's path
    built = build(Config(profile=Profile.MAX, ner="off", identity=IdentityConfig(enabled=False)), vault)
    return Mediator(built.engine, built.verifier), result


@pytest.mark.timing
def test_the_step_on_a_megabyte_stays_under_its_ceiling(monkeypatch):
    """globals.md's ceiling: the whole step on a tool's result of 1.1 MB and 24,000 numbers under 50 ms on the engine's
    thread, leaf by leaf, with 100,000 marks, strict data mode on (every kind read: the step's gate open). The
    benchmark's shapes (``_megabyte``); the time of the mediator's two readings (``_step``, ``_step_values``) in the
    masking of the result, the median of three, each with what the step kept of an earlier reading dropped (cold, as
    the benchmark and Task 12b measure it). The conversation is the same: its first reading of a result also reads the
    fakes the result showed it (``_conversation_reads``, once per conversation), which the task's report gives apart."""
    mediator, result = _megabyte()
    spent: list[float] = []
    for name in ("_step", "_step_values"):
        original = getattr(Mediator, name)

        def timed(self: Mediator, *args: Any, _original: Any = original, **kwargs: Any) -> Any:
            started = time.perf_counter()
            try:
                return _original(self, *args, **kwargs)
            finally:
                spent.append(time.perf_counter() - started)

        monkeypatch.setattr(Mediator, name, timed)
    session = mediator.engine.session("megabyte")
    assert mediator.engine.last_step.step_open(session)
    steps: list[float] = []
    for n in range(4):  # the first masks the result's values anew and reads the conversation's fakes: not counted
        mediator._stepped.discard_if()
        mediator._stepped_values.discard_if()
        spent.clear()
        gc.collect()
        mediator._mask_new(result, SlotKind.TOOL_RESULT, session, MaskReport(), False, None, "prices", True, False, (),
                           numbers_back=True)  # fmt: skip
        if n:
            steps.append(sum(spent))
    mediator.close()
    assert statistics.median(steps) < STEP_CEILING * STEP_ROOM, (
        f"the step took {statistics.median(steps) * 1000:.1f} ms, the median of {len(steps)} readings"
        f" ({', '.join(f'{s * 1000:.1f}' for s in steps)})"
    )


# --- the conversation's fakes read once for a call's texts (0.19.0's Task 16C) -----------------------------------------

_FAKE_PIECES = [*"AQKZ09-", "\N{LATIN SMALL LETTER E WITH ACUTE}", "e\N{COMBINING ACUTE ACCENT}", "\N{KELVIN SIGN}"]


def _holding_alone(fakes: step.Fakes, groups: Any) -> list[Any]:
    return [fakes.holding(group) for group in groups]


@pytest.mark.parametrize("parted", [False, True], ids=["one-part", "parts"])
def test_the_fakes_holding_each_texts_readings_are_those_each_reads_alone(monkeypatch, parted):
    """``Fakes.holding_each`` answers each group of readings (a text's places) what ``holding`` answers it alone: one
    reading of the fakes where no two readings are written alike, each group alone where two are (`é` composed and
    decomposed, the Kelvin sign and `K`), over random fakes and readings, the terms in one alternation or in parts."""
    from latet.engine.detectors import terms

    if parted:
        monkeypatch.setattr(terms, "PART_CHARS", 12)
    piece = st.sampled_from(_FAKE_PIECES)
    word = st.lists(piece, min_size=1, max_size=6).map("".join)

    @settings(max_examples=300, deadline=None, derandomize=True, database=None,
              suppress_health_check=[HealthCheck.too_slow])  # fmt: skip
    @given(st.lists(word, min_size=1, max_size=12), st.lists(st.lists(word, max_size=5), min_size=2, max_size=5))
    def check(written: list[str], groups: list[list[str]]) -> None:
        fakes = step.Fakes((text, "DATA", EntityClass.STRUCT) for text in written)
        sets = [set(group) for group in groups]
        assert fakes.holding_each(sets) == _holding_alone(fakes, sets)

    check()


def test_the_places_of_a_text_with_a_letter_beyond_ascii_are_read_alone(monkeypatch):
    """The texts whose places' readings are ASCII alone are read for the fakes at once; one with another reading (`é`,
    composed or decomposed, which the alternations may part or name for another reading written alike) alone, as
    before."""
    fakes = step.Fakes([("Caf\N{LATIN SMALL LETTER E WITH ACUTE}-4410", "DATA", EntityClass.STRUCT)])
    calls: list[int] = []
    real = step.Fakes.holding

    def counted(self: step.Fakes, readings: Any) -> Any:
        calls.append(len(readings))
        return real(self, readings)

    monkeypatch.setattr(step.Fakes, "holding", counted)
    composed, decomposed = "Caf\N{LATIN SMALL LETTER E WITH ACUTE}", "Cafe\N{COMBINING ACUTE ACCENT}"
    held = fakes.holding_each([{composed}, {decomposed, "4410"}])
    assert calls == [1, 2]
    assert held == [{composed: [0]}, {decomposed: [0], "4410": [0]}]
    calls.clear()
    held = fakes.holding_each([{"4410"}, {"Caf", "4410"}, {composed}, {"Z"}])
    assert calls == [3, 1]  # one reading for the three texts of ASCII readings, one for the other
    assert held == [{"4410": [0]}, {"Caf": [0], "4410": [0]}, {composed: [0]}, {}]


# The shown fakes `QTP-9921-0047` and `MRX-5521-7730` are other marked values' codes: read past wherever they stand;
# `CODE` stands alone.
_SHOWN = (("BKR-4410-2981", "QTP-9921-0047"), ("LNV-3307-1164", "MRX-5521-7730"))
_INSIDE = (("QTP-9921-0047", "ZZW-1180-5523"), ("MRX-5521-7730", "WPC-6630-0418"))
_DOCUMENT_PIECES = (
    "QTP-9921-0047", "Q\\u0054P-9921-0047", "qtp 9921 0047", "MRX-5521-7730", "mrx-5521-7730", CODE, "AFT 8659 3438",
    "8659", " ", ", ", "ref ", "\n", "inv_QTP-9921-0047_v2",
)  # fmt: skip


def _document_step(values: list[str], *, alone: bool) -> tuple[str, list[Any]]:
    """A model's call of ``values`` (a JSON document) through the step, value by value in one call of it, in a
    conversation shown the fakes `QTP-9921-0047` and `MRX-5521-7730`, the codes they are and `CODE` marked; each
    value's places read for the conversation's fakes in one reading for all of them, or each by ``Fakes.within``
    itself (``alone``). The call as written, and each value's places with where the fakes that may hold one stand
    (``Fakes.within``), in the order read: a model's text adopts a fake of the vault where it stands too
    (``_adopted``), which writes the same where one reading of the fakes missed a place."""
    from latet.gateway.mediate import Mediator as _Mediator

    mediator: _Mediator = _mediator()
    engine = mediator.engine
    shown = [_learn(engine, "DATA", EntityClass.STRUCT, *pair).id for pair in _SHOWN]
    inside = [_learn(engine, "DATA", EntityClass.STRUCT, *pair).id for pair in _INSIDE]
    _given(mediator, (CODE, CODE_FAKE))
    engine.vault.mark([*inside, *shown])
    session = engine.session("cells")
    engine.show(session, shown)
    document = json.dumps({f"v{n}": value for n, value in enumerate(values)})
    real, within = step.Fakes.holding_each, step.Fakes.within
    read: list[Any] = []

    def noted(self: step.Fakes, text: str, places: Any, *args: Any) -> step.Within:
        found = within(self, text, places, *args)
        read.append((text, list(places), found._starts, found._reach))
        return found

    if alone:  # each text's places read by ``within`` itself, as before 0.19.0's Task 16C
        step.Fakes.holding_each = lambda _, groups: [None] * len(groups)  # type: ignore[method-assign]
    step.Fakes.within = noted  # type: ignore[method-assign]
    try:
        done = mediator.mask_value(
            document, SlotKind.TOOL_INPUT, session, MaskReport(), from_model=True, json_mode=True
        )
        return done.text, read
    finally:
        step.Fakes.holding_each, step.Fakes.within = real, within  # type: ignore[method-assign]


def test_a_documents_values_are_read_for_the_conversations_fakes_at_once(monkeypatch):
    """A model's call of three values, each with a place inside a fake of the conversation: the fakes are read once for
    the three (``Fakes.holding``), the code inside the fake left, the one given back alone hidden."""
    calls: list[int] = []
    real = step.Fakes.holding

    def counted(self: step.Fakes, readings: Any) -> Any:
        calls.append(len(readings))
        return real(self, readings)

    monkeypatch.setattr(step.Fakes, "holding", counted)
    done = json.loads(
        _document_step([f"ref QTP-9921-0047, {CODE}", "QTP-9921-0047", "inv_QTP-9921-0047_v2"], alone=False)[0]
    )
    assert calls == [2]  # the code and the code given back, once for the three values
    assert done == {"v0": f"ref QTP-9921-0047, {CODE_FAKE}", "v1": "QTP-9921-0047", "v2": "inv_QTP-9921-0047_v2"}


def test_the_values_read_at_once_are_written_as_each_read_alone():
    """Over random values of a fake of the conversation (as written, in escapes, regrouped, inside a word), a code given
    back and its pieces, each value's places are found inside the same fakes, and a model's call is written the same,
    whether its values' places are read for the fakes at once or each alone."""

    @settings(max_examples=40, deadline=None, derandomize=True, database=None,
              suppress_health_check=[HealthCheck.too_slow])  # fmt: skip
    @given(st.lists(st.lists(st.sampled_from(_DOCUMENT_PIECES), min_size=1, max_size=5).map("".join), min_size=1,
                    max_size=6))  # fmt: skip
    def check(values: list[str]) -> None:
        assert _document_step(values, alone=False) == _document_step(values, alone=True)

    check()


# --- a conversation's reads, its entities read before asked of memory no more (0.19.0's Task 16C) -------------------

_READ_VALUES = ["AFT-8659-3438", "4500.00", "QZX-4410-2981", "north bay 1204", "7319", "2145.10", "pending", "ORD-22"]


def _engine_of(vault: Any) -> Engine:
    from latet.config import Config, IdentityConfig, Profile
    from latet.engine.build import build

    return build(Config(profile=Profile.MAX, ner="off", identity=IdentityConfig(enabled=False)), vault).engine


def _fakes_of(fakes: step.Fakes) -> tuple[set[Any], frozenset[str]]:
    return set(fakes._fakes), fakes.whole


@settings(max_examples=200, deadline=None, derandomize=True, database=None)
@example([("show", 6), ("read", 0), ("mark", 6), ("read", 0)])  # nothing new to read, a word shown marked since
@given(
    st.lists(
        st.tuples(
            st.sampled_from(["show", "other", "again", "rule", "letgo", "mark", "compile", "read"]), st.integers(0, 7)
        ),
        min_size=1,
        max_size=30,
    )
)
def test_a_conversations_reads_ask_the_vault_again_as_the_check_of_each_entity_says(steps: list[tuple[str, int]]):
    """``LastStep._conversation_reads`` asks the vault for the entities the check of every entity read before says
    (each still the one memory holds, ``Vault.in_memory``), the check left out where the vault replaced and let go of
    none since (``Vault.swaps``): over random steps (a value shown, another value learnt, one given another fake, its
    rule kept anew, let go of, marked, the marks compiled), each read asks for exactly the ids the check asks for, and
    reads what a read of the conversation from nothing reads. ``LastStep.step_conversation`` names what it named when
    it read the conversation's entries whole, each time (``Marks.entries``: those it was shown since alone)."""
    from dataclasses import replace

    from latet.engine.last_step import _ids_digest
    from latet.engine.vault import Vault

    from ..conftest import ROOT_KEY

    vault = Vault(ROOT_KEY)
    engine = _engine_of(vault)
    session = engine.session("reads")
    asked: list[frozenset[str]] = []
    get_many = vault.get_many

    def counted(ids: Any) -> dict[str, Entity]:
        ids = list(ids)
        asked.append(frozenset(ids))
        return get_many(ids)

    vault.get_many = counted  # type: ignore[method-assign]
    counts: list[tuple[int, int, int, str]] = []

    def counted_whole() -> str:  # as it counted before: every entry, once the count, the rules or the entries moved
        size, count, rules = len(session.entity_ids), vault.marks_count, engine.rules_version
        if counts and counts[-1][:3] == (size, count, rules):
            return counts[-1][3]
        held = [i for i in tuple(session.entity_ids) if vault.marks.kind(i) is not None]
        counts.append((size, count, rules, f"{len(held)}:{_ids_digest(held):032x}"))
        return counts[-1][3]

    for n, (what, at) in enumerate([*steps, ("read", 0)]):
        value = _READ_VALUES[at]
        held = vault.in_memory(vault.entity_id("DATA", value))
        if what == "show":
            session.add([vault.intern("DATA", EntityClass.STRUCT, value, rule="strict:data").id])
        elif what == "other":
            vault.intern("DATA", EntityClass.STRUCT, f"INV-{n:04d}-7731", rule="strict:data")
        elif held is not None and what == "again":
            vault.learn(replace(held, surrogate=f"KXB-{n:04d}-{at}"))
        elif held is not None and what == "rule":
            with vault._lock:
                vault._learn_rule(held, f"test:{n}")
        elif held is not None and what == "letgo":
            with vault._lock:
                vault._unindex(held)
                vault._moved()
        elif what == "mark":  # shown or not: shown later, its mark counted then
            vault.mark([vault.intern("DATA", EntityClass.STRUCT, value, rule="strict:data").id])
        elif what == "compile":
            vault.compile_marks()
        elif what == "read":
            ids, version, count = frozenset(session.entity_ids), vault.version, vault.marks_count
            kept = engine.last_step._step_reads.get(session.key)
            if kept is not None and kept.version == version and kept.ids == ids and kept.marks_count == count:
                expected = []
            else:
                since = (
                    kept
                    if kept is not None
                    and kept.ids <= ids
                    and (kept.version == version or all(vault.in_memory(i) is e for i, e in kept.of.items()))
                    else None
                )
                expected = [ids - since.ids | (since.ids - since.of.keys()) if since is not None else ids]
            asked.clear()
            got = engine.last_step._conversation_reads(session, vault.marks, vault.marks_count)
            assert asked == expected
            read = engine.last_step._step_reads.get(session.key)
            engine.last_step._step_reads.discard_if(lambda _: True)
            whole = engine.last_step._conversation_reads(session, vault.marks, vault.marks_count)
            assert got[:3] == whole[:3] and _fakes_of(got[3]) == _fakes_of(whole[3])
            engine.last_step._step_reads.discard_if(lambda _: True)
            if read is not None:
                engine.last_step._step_reads.put(session.key, read)
        assert engine.last_step.step_conversation(session) == counted_whole()


def test_a_conversations_new_value_is_the_one_asked_of_memory():
    """A conversation shown one more value asks memory for it alone, where the vault replaced and let go of none of its
    entities since its last read (``Vault.swaps``); once one is given another fake, every one is asked again, and the
    conversation read again whole, the new fake among its fakes."""
    from dataclasses import replace

    from latet.engine.vault import Vault

    from ..conftest import ROOT_KEY

    vault = Vault(ROOT_KEY)
    engine = _engine_of(vault)
    session = engine.session("reads")
    shown = [vault.intern("DATA", EntityClass.STRUCT, f"AFT-{n:04d}-3438", rule="strict:data") for n in range(50)]
    session.add(entity.id for entity in shown)
    engine.last_step._conversation_reads(session, vault.marks, vault.marks_count)
    asked: list[str] = []
    in_memory = vault.in_memory

    def counted(entity_id: str) -> Entity | None:
        asked.append(entity_id)
        return in_memory(entity_id)

    vault.in_memory = counted  # type: ignore[method-assign]
    new = vault.intern("DATA", EntityClass.STRUCT, "ORD-2291-7740", rule="strict:data")
    session.add([new.id])
    engine.last_step._conversation_reads(session, vault.marks, vault.marks_count)
    assert asked == [new.id]
    asked.clear()
    vault.learn(replace(shown[0], surrogate="QZX-0000-1111"))
    newer = vault.intern("DATA", EntityClass.STRUCT, "INV-1042-7731", rule="strict:data")
    session.add([newer.id])
    _, _, _, fakes = engine.last_step._conversation_reads(session, vault.marks, vault.marks_count)
    assert {entity.id for entity in shown} <= set(asked)
    written = {fake[0] for fake in fakes._fakes}
    assert "QZX-0000-1111" in written and shown[0].surrogate not in written


def test_a_conversations_count_of_marked_entries_holds_no_table_of_the_marks():
    """``LastStep.step_conversation`` keeps, for each of up to 1,000 conversations, what named the marks' entries at its
    count (``Marks.entries``): a number, never the marks' table of entries, which a hundred thousand marks make a few
    megabytes of, weighed nowhere. The marks moved 60 times, each with another conversation counted, no table of the
    marks is held by the counts, nor anywhere in the engine and its vault but by the marks the vault holds now (what
    each reaches, however deep: what other tests or threads of the process hold is never counted); a compile keeps
    what names the same entries, a mark does not."""
    from latet.engine.marks import _Layered
    from latet.engine.vault import Vault

    from ..conftest import ROOT_KEY

    def tables(*roots: object) -> dict[int, object]:  # the tables of marks ``roots`` reach, however deep
        reached, seen, todo = {}, set(), list(roots)
        while todo:
            o = todo.pop()
            if id(o) in seen or isinstance(o, type | types.ModuleType | types.FunctionType):
                continue
            seen.add(id(o))
            if isinstance(o, _Layered):
                reached[id(o)] = o
            todo.extend(gc.get_referents(o))
        return reached

    vault = Vault(ROOT_KEY)
    engine = _engine_of(vault)
    for n in range(60):
        entity = vault.intern("DATA", EntityClass.STRUCT, f"INV-{n:04d}-7731", rule="strict:data")
        assert vault.mark([entity.id]) == [entity.id]
        session = engine.session(f"conversation-{n}")
        session.add([entity.id])
        assert engine.last_step.step_conversation(session).startswith("1:")
        if n % 3 == 0:
            vault.compile_marks()
    counted = [engine.last_step._step_conversations.get(f"conversation-{n}") for n in range(60)]
    assert all(c is not None and isinstance(c.entries, int) for c in counted)
    assert tables(*counted) == {}
    held = tables(vault.marks)
    assert 0 < len(held) <= 3  # the vault's marks' own: its entries, its digits, its terms
    assert tables(engine, vault).keys() == held.keys()
    named = vault.marks.entries
    entity = vault.intern("DATA", EntityClass.STRUCT, "INV-9999-7731", rule="strict:data")
    vault.mark([entity.id])
    assert vault.marks.entries != named  # one more entry
    named = vault.marks.entries
    vault.compile_marks()
    assert vault.marks.entries == named  # the same entries, made whole
    assert vault.marks.minus([entity.id]).entries not in {named, vault.marks.entries}  # one entry fewer
    assert vault.marks.minus(["no-such-id"]).entries == named  # none: the same marks


def test_the_vault_counts_an_entity_replaced_or_let_go_of_in_memory():
    """``Vault.swaps`` moves where an entity memory held under its id is replaced by another (another fake, its rule
    kept anew) or let go of, once it is; not where a value is learnt, nor where the same entity is learnt again."""
    from dataclasses import replace

    from latet.engine.vault import Vault

    from ..conftest import ROOT_KEY

    vault = Vault(ROOT_KEY)
    code = vault.intern("DATA", EntityClass.STRUCT, "AFT-8659-3438", rule="strict:data")
    vault.intern("DATA", EntityClass.STRUCT, "4500.00", rule="strict:data")
    vault.learn(code)
    assert vault.swaps == 0
    vault.learn(replace(code, surrogate="QZX-0000-1111"))
    assert vault.swaps == 1
    with vault._lock:
        held = vault.in_memory(code.id)
        assert held is not None
        vault._learn_rule(held, "test:other")
    assert vault.swaps == 2
    assert vault.forget(code.id) is not None
    assert vault.swaps == 3 and vault.in_memory(code.id) is None


# --- a tool's short numbers not given to the leaf (0.19.0's Task 16C) -----------------------------------------------

_JSON_VALUES = st.recursive(
    st.one_of(
        st.integers(-(10**20), 10**20),
        st.floats(allow_nan=False, allow_infinity=False),
        st.text(alphabet='ab 4\\"é', max_size=6),
        st.booleans(),
        st.none(),
    ),
    lambda inner: st.lists(inner, max_size=4) | st.dictionaries(st.text(alphabet="kq", max_size=3), inner, max_size=4),
    max_leaves=20,
)


@settings(max_examples=300, deadline=None, derandomize=True, database=None)
@given(_JSON_VALUES, st.integers(1, 12), st.booleans(), st.booleans())
def test_a_number_said_kept_is_given_to_no_transform_and_the_document_is_the_same(value, shortest, in_place, indent):
    """``map_json_values``'s ``kept_number``: a number's text it says the transform gives back as it is is not given to
    the transform, and the document comes out as it does where every number is given to it: over random documents
    (numbers of every size, floats, nested), written compact or indented, in place or not, a transform that writes the
    others anew (a string where it is no number)."""
    from latet.protocols.base import map_json_values

    raw = json.dumps(value, indent=2 if indent else None, ensure_ascii=False)

    def kept(text: str) -> bool:
        return len(text) < shortest

    def transform(seen: list[str]) -> Callable[[str, str, bool], str]:
        def written(text: str, _path: str, number: bool) -> str:
            if number:
                seen.append(text)
                return text if kept(text) else f"9{text.lstrip('-')}" if text[-1].isdigit() else "x"
            return text.upper()

        return written

    every: list[str] = []
    asked: list[str] = []
    whole = map_json_values(raw, transform(every), True, in_place=in_place)
    assert map_json_values(raw, transform(asked), True, in_place=in_place, kept_number=kept) == whole
    assert asked == [text for text in every if not kept(text)]


@pytest.mark.parametrize("gate", ["shut", "open", "strict"])
def test_a_tools_numbers_too_short_to_read_are_not_asked_and_leave_as_before(monkeypatch, gate):
    """A tool's result whose numbers the one test of both sides reads (its rules reading none): those too short for the
    step to read there (fewer than ten digits with its gate shut, four with it open: ``_short_number``) are not given to
    the masking's leaf, and the result leaves as it did where each was (a phone's digits among them hidden still). With
    strict data mode, whose rules read every number, each is given to it."""
    import latet.gateway.mediate as mediate_module

    numbers_asked: list[list[str]] = []
    original = mediate_module.map_json_values

    def counted(raw: str, transform: Any, *args: Any, kept_number: Any = None, **kwargs: Any) -> str:
        seen: list[str] = []
        numbers_asked.append(seen)

        def asked(text: str, path: str, number: bool) -> str:
            if number:
                seen.append(text)
            return transform(text, path, number)

        return original(raw, asked, *args, kept_number=kept_number if keep[0] else None, **kwargs)

    monkeypatch.setattr(mediate_module, "map_json_values", counted)
    keep = [True]
    doc = json.dumps(
        {
            "rows": [
                {"id": 10_000 + n, "price": n * 13.25, "qty": n % 50, "tax": 1e16, "home": 3389140233}
                for n in range(40)
            ]
        }
    )

    def masked() -> tuple[str, list[str]]:
        mediator = _mediator("max" if gate == "strict" else "balanced")
        engine = mediator.engine
        phone = _learn(engine, "PHONE", EntityClass.PII, "+39 338 914 0233", "+39 313 697 6854")
        engine.vault.mark([phone.id])
        session = engine.session("cells")
        if gate == "open":
            engine.show(session, [_learn(engine, "DATA", EntityClass.STRUCT, CODE, CODE_FAKE).id])
        assert engine.last_step.step_open(session) == (gate != "shut")
        numbers_asked.clear()
        out = mediator.mask_value(doc, SlotKind.TOOL_RESULT, session, MaskReport(), numbers_back=True).text
        mediator.close()
        return out, [text for seen in numbers_asked for text in seen]

    out, asked = masked()
    keep[0] = False
    before, every = masked()
    assert out == before and "3389140233" not in out
    if gate == "strict":
        assert asked == every
        return
    assert "3136976854" in out
    shortest = 10 if gate == "shut" else 4
    assert asked == [text for text in every if "e" in text or len(text) >= shortest] and len(asked) < len(every)


# --- the reading ahead bounded in bytes (0.19.1's Task 9) -----------------------------------------------------------


def _read_ahead_done(mediator: Mediator) -> None:
    """The engine's thread done with the texts waiting to be read ahead (``Mediator.read_next``), each turn of it."""
    while True:
        mediator.executor.submit(lambda: None).result()
        with mediator._next_lock:
            if not mediator._next and not mediator._next_running:
                return


def test_the_reading_ahead_stops_at_its_bytes(monkeypatch):
    """Past ``NEXT_READ_BYTES`` waiting to be read ahead (each text as it left and as its client sent it, weighed as the
    engine weighs the texts it keeps, ``sys.getsizeof``, one string once), the oldest are left for their requests to
    read, as past ``NEXT_READ_MOST``: the newest that fit are read on the engine's thread, and the bytes waiting go
    back to none as they are; the next request reads the oldest itself and sends the bytes it sends where none of its
    texts was read ahead. Trimmed by their count, the bytes follow; and none wait once the mediator closes."""
    read: list[Any] = []
    threads: list[str] = []
    real = Mediator._read_next_text

    def noted(self: Mediator, text: Any) -> None:
        read.append(text)
        threads.append(threading.current_thread().name)
        real(self, text)

    monkeypatch.setattr(Mediator, "_read_next_text", noted)
    mediator = next_request._conversation()
    first = _prepare(mediator, "chat", next_request.NAMED)
    ahead = list(first.ahead)
    weights = [
        sys.getsizeof(a.left.text) + (0 if a.original is a.left.text else sys.getsizeof(a.original)) for a in ahead
    ]
    assert len(ahead) == 3 and any(a.original != a.left.text for a in ahead)  # the result's phone masked: two texts
    assert mediate.NEXT_READ_BYTES == 64 * 1024 * 1024 and mediate.NEXT_READ_MOST == 20_000
    monkeypatch.setattr(mediate, "NEXT_READ_BYTES", sum(weights[1:]))  # the newest two, to the byte
    with mediator._next_lock:
        mediator._next_running = True  # a turn already handed: nothing runs meanwhile
    mediator.read_ahead(ahead)
    assert len(mediator._next) == 2 and mediator._next_bytes == sum(weights[1:])
    mediator._hand_next()  # the turn, now
    _read_ahead_done(mediator)
    assert len(read) == 2 and all(was is text for was, text in zip(read, ahead[1:], strict=True))
    assert all(name.startswith("latet-engine") for name in threads), threads
    assert mediator._next_bytes == 0
    again = _prepare(mediator, "chat", next_request.NAMED_MORE).body
    alone = next_request._conversation()
    next_request._left(alone, _prepare(alone, "chat", next_request.NAMED), ahead=False)
    assert again == _prepare(alone, "chat", next_request.NAMED_MORE).body
    monkeypatch.setattr(mediate, "NEXT_READ_MOST", 1)
    with mediator._next_lock:
        mediator._next_running = True
    mediator.read_ahead(ahead)
    assert len(mediator._next) == 1 and mediator._next_bytes == weights[-1]
    mediator.close()
    assert not mediator._next and mediator._next_bytes == 0


def test_a_text_over_a_megabyte_is_read_at_its_request(monkeypatch):
    """A text over ``NEXT_READ_LARGEST`` (a megabyte, as it left) is not read ahead: read at once, it would hold the
    engine's thread past ``NEXT_READ_SLICE``, which ``read_next`` lets go between two texts only. Its request reads
    it, as where the reading ahead never ran, nothing kept of it before: a tool's result of 1 MB beside a call, the
    call alone read ahead; the next request reads the result itself and sends the bytes it sends where nothing was read
    ahead, and where the step reads every text whole (``read_whole``)."""
    rows = json.loads(next_request.RESULT)["rows"]
    turns: list[tuple[str, Any]] = [
        *next_request.TURNS[:2],
        ("result", json.dumps({"rows": rows, "log": "ok " * 350_000})),
    ]
    more: list[tuple[str, Any]] = [*turns, ("said", "Two orders are open."), ("user", "Thanks, go on.")]
    read: list[SlotKind] = []
    real = Mediator._step_values

    def spy(self: Mediator, values: Any, kind: SlotKind, *args: Any, **kwargs: Any) -> Any:
        read.append(kind)
        return real(self, values, kind, *args, **kwargs)

    monkeypatch.setattr(Mediator, "_step_values", spy)
    bodies: dict[tuple[bool, bool], bytes] = {}
    for whole in (False, True):
        for ahead in (True, False):
            with engine_oracles.read_whole(whole):
                mediator = next_request._conversation()
                first = _prepare(mediator, "chat", turns)
                (result,) = [a for a in first.ahead if a.kind == SlotKind.TOOL_RESULT]
                assert sys.getsizeof(result.left.text) > 1024 * 1024  # over a megabyte as it left
                read.clear()
                stepped = next_request._left(mediator, first, ahead=ahead)
                assert len(stepped) == (len(first.ahead) - 1 if ahead else 0)  # each but the result read ahead
                assert read == ([SlotKind.TOOL_INPUT] if ahead else [])
                assert not mediator._next and mediator._next_bytes == 0
                read.clear()
                bodies[whole, ahead] = _prepare(mediator, "chat", more).body
                assert read.count(SlotKind.TOOL_RESULT) == 1  # read by its request: nothing kept of it ahead
                mediator.close()
    assert len(set(bodies.values())) == 1
    assert mediate.NEXT_READ_LARGEST == 1024 * 1024
