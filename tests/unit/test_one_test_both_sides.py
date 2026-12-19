"""One test for both sides (0.19.0's Task 12; design section 4's (*) rule): a number, or a code of digits alone, is
hidden in what a person or a tool wrote only where its fake, written as a JSON number in that conversation, would be put
back by its answer's calls (``json_numbers.puts_back``, which the step and the answer side both ask); else it stays. A
tool's result reads the conversation's amounts and integers so (the vault's amounts where its history is unread), and a
phone's or a card's digits, the vault's, in every project; a known line of a person's text or the system prompt reads
its own amounts and integers so; a person's text new to the conversation leaves them. Without it a sub-agent told
`Order 120 pieces of AFT-8659-3438 to the store 00123` would order for the store 75850. The probes were
``probe_r4_subagent`` and ``probe_r4_phone``."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from typing import Any

import pytest
from hypothesis import HealthCheck, event, example, given, settings
from hypothesis import strategies as st

from latet.config import LiveReview, LlmReview, ProjectEntry
from latet.engine import json_numbers
from latet.engine.loose import loose_key, national_key
from latet.engine.masker import MaskReport
from latet.engine.reviewer.reviewer import Finding
from latet.engine.types import EntityClass, SlotKind
from latet.engine.vault import Entity
from latet.gateway.approvals import Decision, HumanMask
from latet.gateway.mediate import Mediator, Prepared

from .test_call_numbers_answer import _answer, _client_args, _reported
from .test_conversation_loose import BEARER, GPT, OPENAI, PROTOCOLS, _whole_answer
from .test_given_back import CODE, CODE_FAKE, _given, _masked, _mediator, _prepare
from .test_reviewer import FakeServer, reviewer
from .test_unmask_checked import _learn

AMOUNT, AMOUNT_FAKE = "4500.00", "9974.76"
PHONE, CARD = "+39 338 914 0233", "4539 1488 0343 6467"


@pytest.fixture(autouse=True)
def put_back(monkeypatch):
    """``NUMBERS_PUT_BACK`` on, as Task 12's last commit sets it: every test here is of the switch's side."""
    monkeypatch.setattr(json_numbers, "NUMBERS_PUT_BACK", True)


def _entity(mediator: Mediator, original: str) -> Entity:
    [found] = [e for e in mediator.engine.vault.entities() if e.original == original]
    return found


def _marked(mediator: Mediator, prepared: Prepared) -> None:
    """What the answer put back marked as given back, as the gateway marks it before the answer goes out."""
    ctx = prepared.restored_by
    assert ctx is not None
    mediator.engine.vault.mark(sorted(ctx.to_mark))


def _called(mediator: Mediator, prepared: Prepared, protocol: str, args: str, stream: bool = False) -> Any:
    """The provider's answer calling a tool with ``args``: what the agent's tool gets, its numbers as written; the
    values it put back marked."""
    wire = _answer(mediator, prepared, protocol, stream, args)
    _marked(mediator, prepared)
    return json.loads(_client_args(protocol, stream, wire), parse_float=Decimal)


def _plain(called: Any) -> str:
    """A call's arguments as the agent sends them back in its history: a JSON text, each number as it was put back
    (`4500.00`, a JSON number still)."""
    if isinstance(called, Decimal):
        return str(called)
    if isinstance(called, dict):
        return "{" + ",".join(f"{json.dumps(key)}:{_plain(value)}" for key, value in called.items()) + "}"
    if isinstance(called, list):
        return "[" + ",".join(_plain(value) for value in called) + "]"
    return json.dumps(called)


# --- the sub-agent of probe_r4_subagent -----------------------------------------------------------------------------


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
def test_order_120_pieces_for_the_store_00123_reaches_the_tool_as_written(protocol, stream):
    """The model of one conversation, shown `AFT-8659-3438`, `120` and `00123` by a tool, starts a sub-agent with
    `Order 120 pieces of AFT-8659-3438 to the store 00123.` (put back, a known line). The sub-agent's provider reads the
    code's fake, but `120` (under 4 digits) and `00123` (a code of digits alone, whose fake would never come back as a
    JSON number: a value that begins with 0) as written; its call reaches the tool with 120 and 00123, not with fakes a
    call cannot put back."""
    mediator = _mediator()
    doc = json.dumps({"item": CODE, "qty": 120, "zip": "00123"})
    first = _prepare(mediator, protocol, [("user", "Look."), ("call", ("stock", "{}")), ("result", doc)], stream=stream)
    fake = {
        name: _entity(mediator, value).surrogate for name, value in (("item", CODE), ("qty", "120"), ("zip", "00123"))
    }
    told = f"Order {fake['qty']} pieces of {fake['item']} to the store {fake['zip']}."
    called = _called(mediator, first, protocol, json.dumps({"prompt": told}), stream)
    prompt = "Order 120 pieces of AFT-8659-3438 to the store 00123."
    assert called == {"prompt": prompt}
    sub = _prepare(mediator, protocol, [("user", prompt)], session="sub", stream=stream)
    read = sub.body.decode()
    assert CODE not in read and fake["item"] in read
    assert "Order 120 pieces of" in read and "the store 00123." in read
    asked = json.dumps({"item": fake["item"], "qty": 120, "zip": "00123"})
    assert _called(mediator, sub, protocol, asked, stream) == {"item": CODE, "qty": 120, "zip": "00123"}


# --- the phones and cards of probe_r4_phone --------------------------------------------------------------------------

_REPEATS = {
    "a JSON number": lambda n: json.dumps({"to": int(n), "status": "queued"}),
    "under metadata": lambda n: json.dumps({"metadata": {"to": int(n)}}),
    "a JSON string": lambda n: json.dumps({"to": n}),
    "prose": lambda n: f"Message to {n} queued.",
}


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("what", ["phone", "national", "card"])
@pytest.mark.parametrize("repeat", list(_REPEATS))
def test_a_phone_and_a_card_a_tool_repeats_leave_nothing_real_and_refuse_nothing(protocol, what, repeat):
    """A project without strict data mode: a phone (with its country code, or its national number) and a card given in
    the person's text, put back as digits in a JSON number of a call (marked), then repeated by the tool as a JSON
    number, under `metadata`, as a string and in prose: the request leaves none of their digits, the next request
    neither, and neither is refused (0.18.0 sent the phone in clear and refused the card as a JSON number)."""
    mediator = _mediator("balanced")
    value = CARD if what == "card" else PHONE
    asked: list[tuple[str, Any]] = [("user", f"Send the receipt to {value}, please.")]
    first = _prepare(mediator, protocol, asked)
    fake = _entity(mediator, value).surrogate
    assert value not in first.body.decode()
    digits = national_key(value, ()) if what == "national" else loose_key(value)
    fake_digits = national_key(fake, ()) if what == "national" else loose_key(fake)
    assert digits is not None and fake_digits is not None
    called = _called(mediator, first, protocol, f'{{"to":{fake_digits}}}')
    assert called == {"to": int(digits)}
    turns = [*asked, ("call", ("send", _plain(called))), ("result", _REPEATS[repeat](digits))]
    real = {loose_key(value), national_key(value, ()) or loose_key(value)}
    for later in (turns, [*turns, ("said", "Sent."), ("user", "Thanks.")]):
        sent = _prepare(mediator, protocol, later).body.decode()  # refused: its block reason fails here
        assert not [found for found in real if found in sent]


def _given_back_as_digits(protocol: str, what: str) -> tuple[Mediator, list[tuple[str, Any]], str, str]:
    """A project without strict data mode whose person gave a phone (``what``: with its country code, or its national
    number) or a card, which the model's call wrote as its fake's digits in a JSON number, put back as the value's
    digits and marked: the mediator, the turns so far, the value's digits and the fake's."""
    mediator = _mediator("balanced")
    value = CARD if what == "card" else PHONE
    asked: list[tuple[str, Any]] = [("user", f"Send the receipt to {value}, please.")]
    first = _prepare(mediator, protocol, asked)
    fake = _entity(mediator, value).surrogate
    digits = national_key(value, ()) if what == "national" else loose_key(value)
    fake_digits = national_key(fake, ()) if what == "national" else loose_key(fake)
    assert digits is not None and fake_digits is not None
    called = _called(mediator, first, protocol, f'{{"to":{fake_digits}}}')
    assert called == {"to": int(digits)}
    return mediator, [*asked, ("call", ("send", _plain(called)))], digits, fake_digits


def _result_sent(protocol: str, prepared: Prepared) -> str:
    """The last tool's result of the request as it leaves."""
    body = json.loads(prepared.body)
    if protocol == "chat":
        return body["messages"][-1]["content"]
    if protocol == "responses":
        return body["input"][-1]["output"]
    if protocol == "anthropic":
        return body["messages"][-1]["content"][0]["content"]
    return body["contents"][-1]["parts"][0]["functionResponse"]["response"]["output"]


# A tool's number whose digits, read across its point or after it, are a phone's or a card's (Task 12's review).
_DECIMALS = {
    "a point among its digits": lambda d: f"{d[:8]}.{d[8:]}",
    "after its point": lambda d: f"0.{d}",
    "a fraction after them": lambda d: f"{d}.5",
}


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("what", ["phone", "national", "card"])
@pytest.mark.parametrize("form", list(_DECIMALS))
def test_a_tools_decimal_holding_a_phones_or_a_cards_digits_leaves_as_the_tool_wrote_it(protocol, what, form):
    """Task 12's review: inside a JSON number's place a point is the number's own, never a separator of a phone's
    groups. A tool's number whose digits, read across its point (`33891402.33`) or after it (`0.3389140233`), or before
    a fraction (`3389140233.5`), are a phone's or a card's given back is no phone: it leaves as the tool wrote it. Before,
    the step wrote the fake's digits in its place (`3136976854` for `33891402.33`), and a call that copied them got the
    phone's digits back, never the tool's number. A card's 16 digits that stand unbroken in such a number (`0.4539...`,
    `4539...67.5`) get no fake either, and the gateway's final check, which reads a card wherever its digits run, stops
    the request, as for any card a tool repeats in clear: fail closed."""
    mediator, turns, digits, _ = _given_back_as_digits(protocol, what)
    number = _DECIMALS[form](digits)
    result = f'{{"x": {number}, "status": "queued"}}'
    if what == "card" and form != "a point among its digits":
        with pytest.raises(AssertionError, match=r"would leave in clear: CREDIT_CARD\[16\]\n"):
            _prepare(mediator, protocol, [*turns, ("result", result)])
        return
    assert _result_sent(protocol, _prepare(mediator, protocol, [*turns, ("result", result)])) == result


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("what", ["phone", "national", "card"])
def test_a_tools_whole_integer_of_a_phones_or_a_cards_digits_is_hidden_and_comes_back(protocol, what):
    """The same digits as a whole JSON integer (`3389140233`) are the phone's or the card's: the tool's result leaves
    them as the fake's digits, and the model's call that copies those gives the tool the value's digits. An integral
    float (`3389140233.0`) is read as its digits too (design section 6: a model's call's `393389140233.0` is a phone's
    digits)."""
    mediator, turns, digits, fake_digits = _given_back_as_digits(protocol, what)
    for number in (digits, f"{digits}.0"):
        sent = _prepare(mediator, protocol, [*turns, ("result", f'{{"x": {number}, "status": "queued"}}')])
        read = _result_sent(protocol, sent)
        assert digits not in sent.body.decode() and fake_digits in read, number
    sent = _prepare(mediator, protocol, [*turns, ("result", f'{{"x": {digits}, "status": "queued"}}')])
    assert _called(mediator, sent, protocol, f'{{"to":{fake_digits}}}') == {"to": int(digits)}


def test_in_a_tools_prose_a_point_still_joins_a_phones_groups():
    """Outside a JSON number's place a point between digits is a phone's separator, as people write one
    (`338.914.0233`): a tool's prose repeat so is hidden by the phone's fake, in the same layout."""
    mediator, turns, digits, fake_digits = _given_back_as_digits("chat", "national")
    dotted = f"{digits[:3]}.{digits[3:6]}.{digits[6:]}"
    sent = _result_sent("chat", _prepare(mediator, "chat", [*turns, ("result", f"Message to {dotted} queued.")]))
    assert sent == f"Message to {fake_digits[:3]}.{fake_digits[3:6]}.{fake_digits[6:]} queued."


# --- a compaction -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_compaction_then_a_call_with_the_summarys_fake_gives_the_tool_the_real_value(protocol):
    """The model's summary of a conversation, put back, is the person's text of a new one (a compaction): its lines
    are known, and the amount in it is hidden there (the line's, by the one test), not left as the person's. The model
    calls the tool with the summary's fakes: the tool gets the real code and amount, and the next request sends
    neither (an amount hidden in a person's text is no amount the person typed)."""
    mediator = _mediator()
    _given(mediator, (CODE, CODE_FAKE), (AMOUNT, AMOUNT_FAKE))
    doc = json.dumps({"invoice": CODE, "amount": AMOUNT})
    first = _prepare(mediator, protocol, [("user", "Sum it up."), ("call", ("invoice", "{}")), ("result", doc)])
    said = f"Summary: invoice {CODE_FAKE} totals {AMOUNT_FAKE}, still unpaid."
    summary = f"Summary: invoice {CODE} totals {AMOUNT}, still unpaid."
    assert _whole_answer(mediator, first, protocol, said, '{"done":true}')[0] == summary
    _marked(mediator, first)
    compacted: list[tuple[str, Any]] = [("user", summary)]
    new = _prepare(mediator, protocol, compacted, session="compacted")
    read = new.body.decode()
    assert CODE not in read and "4500" not in read
    assert CODE_FAKE in read and AMOUNT_FAKE in read
    called = _called(mediator, new, protocol, f'{{"invoice":"{CODE_FAKE}","amount":{AMOUNT_FAKE}}}')
    assert called == {"invoice": CODE, "amount": Decimal(AMOUNT)}
    later = [*compacted, ("call", ("pay", _plain(called))), ("result", "ok"), ("user", "Thanks.")]
    sent = _prepare(mediator, protocol, later, session="compacted").body.decode()
    assert CODE not in sent and "4500" not in sent


# --- a history Latet has not read (P16) -------------------------------------------------------------------------------


def _responses(mediator: Mediator, previous: str | None, output: str) -> Prepared:
    """A Responses request that sends a tool's result alone, continuing ``previous`` (None: its call with it)."""
    items: list[dict[str, Any]] = []
    if previous is None:
        items += [
            {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Pay it."}]},
            {"type": "function_call", "call_id": "call_9", "name": "pay", "arguments": "{}"},
        ]
    items.append({"type": "function_call_output", "call_id": "call_9", "output": output})
    body: dict[str, Any] = {"model": GPT, "input": items, "prompt_cache_key": f"pck_{'7' * 24}"}
    if previous is not None:
        body["previous_response_id"] = previous
    prepared = mediator.prepare(OPENAI, "POST", "/openai/v1/responses", BEARER, json.dumps(body).encode())
    assert prepared.block_reason is None, prepared.block_reason
    return prepared


def test_an_unknown_previous_response_id_then_a_tools_prose_amount_is_hidden():
    """A request that continues a response Latet cannot name (its history on the provider's side, unread here) reads
    the vault's amounts in its tools' results, not the conversation's alone: an amount given back in another
    conversation, repeated in a tool's prose, leaves as its fake, and the call with that fake gives the tool the
    value. A conversation whose history Latet read, never shown it, leaves it as the tool wrote it."""
    mediator = _mediator()
    _given(mediator, (AMOUNT, AMOUNT_FAKE))
    prose = f"Paid {AMOUNT} to the supplier."
    read = _responses(mediator, None, prose)
    assert read.session is not None and read.session.history_unread is False
    assert prose in json.loads(read.body)["input"][2]["output"]
    unread = _responses(mediator, "resp_unknown", prose)
    assert unread.session is not None and unread.session.history_unread is True
    sent = unread.body.decode()
    assert "4500" not in sent and AMOUNT_FAKE in sent
    assert _called(mediator, unread, "responses", f'{{"amount":{AMOUNT_FAKE}}}') == {"amount": Decimal(AMOUNT)}


# --- the property: what is hidden comes back -------------------------------------------------------------------------

_GATE = ("QZX-7781-2290", "JHW-4410-7713")  # a strict code shown to every conversation here: its step's gate open


@st.composite
def _cases(draw: st.DrawFn) -> dict[str, Any]:
    """A marked value of a kind (an amount, an integer of 4 digits, a phone written with its country code or as its
    national number, a card, a code of digits alone), its fake, the slot it is written in (a tool's result, a known
    line of a person's text or of the system prompt) and its layout there. A phone's or a card's digits are read in a
    tool's result alone (design section 4: a person's text is read for them by the detectors, as a new value). An
    amount's fake may end in 0 (`2145.10`), as ``gen_data`` draws 200 of 2,000 two-decimal fakes (Task 13's review)."""
    slot = draw(st.sampled_from(["result", "line", "system"]))
    kinds = (
        ["amount", "integer", "phone", "national", "card", "zeros"]
        if slot == "result"
        else ["amount", "integer", "zeros"]
    )
    kind = draw(st.sampled_from(kinds))
    if kind == "amount":
        size = draw(st.integers(4, 12))
        whole = str(draw(st.integers(10 ** (size - 1), 10**size - 1)))
        decimals = draw(st.text("0123456789", min_size=1, max_size=3))
        fake_size = draw(st.integers(4, 12))
        fake_whole = str(draw(st.integers(10 ** (fake_size - 1), 10**fake_size - 1)))
        fake_decimals = draw(st.text("0123456789", max_size=2)) + draw(st.sampled_from("0123456789"))
        etype, value, fake = "DATA", f"{whole}.{decimals}", f"{fake_whole}.{fake_decimals}"
    elif kind == "integer":
        number = draw(st.integers(1000, 9999))
        etype, value, fake = "DATA", str(number), str(draw(st.integers(1000, 9999).filter(lambda n: n != number)))
    elif kind in ("phone", "national"):
        etype = "PHONE"
        value = f"+39 3{draw(st.text('0123456789', min_size=2, max_size=2))} {_three(draw)} {_four(draw)}"
        fake = f"+39 3{draw(st.text('0123456789', min_size=2, max_size=2))} {_three(draw)} {_four(draw)}"
    elif kind == "card":
        etype = "CREDIT_CARD"
        value = " ".join(f"{n:04d}" for n in (4539, *draw(st.lists(st.integers(0, 9999), min_size=3, max_size=3))))
        fake = " ".join(f"{n:04d}" for n in (4916, *draw(st.lists(st.integers(0, 9999), min_size=3, max_size=3))))
    else:
        etype = "DATA"
        value = "00" + draw(st.text("0123456789", min_size=3, max_size=4))
        fake = draw(st.sampled_from(["7", "0"])) + draw(st.text("0123456789", min_size=4, max_size=5))
    if value == fake or loose_key(value) == loose_key(fake) or (kind == "amount" and Decimal(value) == Decimal(fake)):
        fake = fake[:-1] + ("1" if fake[-1] != "1" else "2")  # another number (`1000.00` is `1000.0`)
    layouts = ["prose"] if slot != "result" else ["prose", "string", *(["number"] if kind != "zeros" else [])]
    if kind == "amount" and slot == "result":
        layouts.append("grouped")
    return {
        "kind": kind,
        "etype": etype,
        "value": value,
        "fake": fake,
        "slot": slot,
        "layout": draw(st.sampled_from(layouts)),
    }


def _three(draw: st.DrawFn) -> str:
    return draw(st.text("0123456789", min_size=3, max_size=3))


def _four(draw: st.DrawFn) -> str:
    return draw(st.text("0123456789", min_size=4, max_size=4))


def _written_as(case: dict[str, Any]) -> str:
    """The value as the slot writes it: an amount as its number (grouped by threes where asked), a phone's or a card's
    digits alone (a phone's national number where asked), a code as it is."""
    value, kind = case["value"], case["kind"]
    if kind in ("phone", "card"):
        return loose_key(value)
    if kind == "national":
        return national_key(value, ()) or ""
    if case["layout"] == "grouped":
        whole, _, decimals = value.partition(".")
        head = len(whole) % 3 or 3
        return ",".join([whole[:head], *(whole[at : at + 3] for at in range(head, len(whole), 3))]) + f".{decimals}"
    return value


def _text_of(case: dict[str, Any], written: str) -> str:
    layout = case["layout"]
    if layout == "number":
        return f'{{"x": {written}, "status": "open"}}'
    if layout == "string":
        return json.dumps({"x": written, "status": "open"})
    return f"Please settle the balance of {written} before Friday."


def _token(replacement: str) -> str | None:
    """What a model writes, as a JSON number, of a fake: its number, its digits; None where no JSON number holds it
    (a leading zero)."""
    digits = "".join(c for c in replacement if c.isdigit() or c == ".")
    if not digits or digits.startswith(".") or digits.count(".") > 1 or re.match(r"0[0-9]", digits):
        return None
    return digits


def _hides(case: dict[str, Any], original: str, written: str) -> bool:
    """Whether a replacement whose original is ``original`` stands for the value as the slot writes it (``written``):
    as written, or, a JSON number, by its value. The step reads a tool's JSON number by its value (``plain_number``,
    one reading for `1000.00`, `1000.0` and `1e3`), and its replacement's original is that reading (`1000.0`)."""
    if original == written:
        return True
    if case["layout"] != "number":
        return False
    try:
        return Decimal(original) == Decimal(written)
    except InvalidOperation:
        return False


def _equal(case: dict[str, Any], got: Any, written: str) -> bool:
    if case["kind"] in ("phone", "national", "card"):
        return str(got) == written
    return Decimal(str(got)) == Decimal(case["value"])


@settings(max_examples=120, deadline=None, suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])
@given(case=_cases(), protocol=st.sampled_from(PROTOCOLS))
# An amount whose decimals end in zero, a JSON number: read by its value, `1000.0` (0.19.0's final fix wave).
@example(
    case={
        "kind": "amount",
        "etype": "DATA",
        "value": "1000.00",
        "fake": "1000.1",
        "slot": "result",
        "layout": "number",
    },
    protocol="anthropic",
)
def test_every_number_hidden_outside_the_models_words_comes_back_equal_in_a_call(case, protocol):
    """For every number (or code of digits alone) the step hides in what a person or a tool wrote (a tool's result,
    as a JSON number, a string or prose; a known line of a person's text or of the system prompt), its fake written as a
    JSON number in a call comes back as the value, equal in value (an amount, an integer) or as its digits (a phone, a
    card); and one it leaves is one whose fake would not come back. A project that masks no structure, its gate open:
    what is hidden is the step's, but a card a detector reads in prose (its Luhn digits), whose fake comes back too."""
    mediator = _mediator("balanced", projects=[ProjectEntry(path="/site", data="normal")])
    engine = mediator.engine
    gate = _learn(engine, "DATA", EntityClass.STRUCT, *_GATE)
    eclass = EntityClass.STRUCT if case["etype"] == "DATA" else EntityClass.PII
    entity = _learn(engine, case["etype"], eclass, case["value"], case["fake"])
    assert engine.vault.mark([gate.id, entity.id]) == [gate.id, entity.id]
    session = engine.session("session-id:one")  # the conversation `_prepare` names
    engine.show(session, [gate.id] + ([entity.id] if case["slot"] == "result" else []))
    written = _written_as(case)
    text = _text_of(case, written)
    if case["slot"] == "result":
        turns: list[tuple[str, Any]] = [("user", "Go on."), ("call", ("look", "{}")), ("result", text)]
        system = None
    else:
        start = text.index(written)
        engine.remember_model_output(
            text[:start] + case["fake"] + text[start + len(written) :],
            text,
            [entity.id],
            [(start, start + len(written))],
        )
        turns, system = (
            [("user", text if case["slot"] == "line" else "Go on.")],
            text if case["slot"] == "system" else None,
        )
    prepared = _prepare(mediator, protocol, turns, system=system)
    steps = [r for _, replacements, _ in prepared.pending for r in replacements if _hides(case, r.original, written)]
    hidden = re.search(rf"(?<![0-9.,]){re.escape(written)}(?![0-9])", prepared.body.decode()) is None
    assert hidden == bool(steps), (hidden, steps)  # hidden by a fake written in its place: the step's, or a detector's
    event(f"{case['kind']} in a {case['slot']}: {'hidden by ' + steps[0].rule if hidden else 'stays'}")
    token = _token(steps[0].replacement) if steps else None
    if hidden:
        assert token is not None
        got = _called(mediator, prepared, protocol, f'{{"x":{token}}}')["x"]
        assert _equal(case, got, written), (got, written)
    elif case["slot"] == "result" and (token := _token(case["fake"])) is not None:
        # Left: its fake, which the conversation was shown, would not come back as the value either.
        got = _called(mediator, prepared, protocol, f'{{"x":{token}}}')["x"]
        assert not _equal(case, got, written)
    elif case["slot"] != "result" and (token := _token(case["fake"])) is not None:
        # Left in a known line, never shown to the conversation: its fake would not come back either, once shown (the
        # one test, with the numbers the answer side would read then: the conversation's fakes and its own).
        shown = engine.vault.get_many({*session.entity_ids, entity.id}).values()
        assert not json_numbers.puts_back(token, entity, session, json_numbers.fake_numbers(shown), True), token


ARGS = '{"s":"1000.1","n":1000.1}'  # a call that writes the fake `1000.1` as a string and as a number


def _amount_in_each_spelling(protocol: str) -> tuple[Mediator, Prepared]:
    """A tool's result that writes the given-back amount `1000.00` (its fake `1000.1`) as JSON numbers of four
    spellings and as a string, masked: (the mediator, the request)."""
    mediator = _mediator("balanced", projects=[ProjectEntry(path="/site", data="normal")])
    engine = mediator.engine
    gate = _learn(engine, "DATA", EntityClass.STRUCT, *_GATE)
    entity = _learn(engine, "DATA", EntityClass.STRUCT, "1000.00", "1000.1")
    assert engine.vault.mark([gate.id, entity.id]) == [gate.id, entity.id]
    engine.show(engine.session("session-id:one"), [gate.id, entity.id])
    shown = '{"a": 1000.00, "b": 1000.0, "c": 1e3, "d": 1.000E+3, "e": "1000.00"}'
    return mediator, _prepare(mediator, protocol, [("user", "Go on."), ("call", ("look", "{}")), ("result", shown)])


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_tools_json_number_is_read_by_its_value_and_comes_back_in_the_tools_spelling(protocol):
    """The step reads a tool's JSON number by its value (``plain_number``): `1000.00`, `1000.0`, `1e3` and `1.000E+3`
    are one reading, `1000.0`, which hides each of them, and which each replacement names as its original; a string is
    read as written (`1000.00`). What is put back is the vault's value, never that reading: the answer's text and a
    call's string give the tool's own `1000.00`; a call's JSON number is written with the model's count of decimals
    (design section 6, condition 6: `1000.0` for the model's `1000.1`), equal in value. Nothing of it is left in
    clear (0.19.0's final fix wave: the hypothesis example `1000.00` of the test above)."""
    mediator, prepared = _amount_in_each_spelling(protocol)
    body = prepared.body.decode()
    assert re.search(r"(?<![0-9.])(1000\.00?|1e3|1\.000E\+3)(?![0-9])", body) is None
    assert body.count("1000.1") == 5
    originals = sorted(r.original for _, replacements, _ in prepared.pending for r in replacements)
    assert originals == ["1000.0"] * 4 + ["1000.00"]
    got = _client_args(protocol, False, _answer(mediator, prepared, protocol, False, ARGS))
    called = json.loads(got, parse_float=Decimal)
    assert called["s"] == "1000.00" and called["n"] == Decimal("1000.00")
    if protocol in ("chat", "responses"):  # the arguments as a text: the number as the client got it
        assert got == '{"s":"1000.00","n":1000.0}'
    mediator, prepared = _amount_in_each_spelling(protocol)
    said, args = _whole_answer(mediator, prepared, protocol, "The balance is 1000.1 today.", ARGS)
    assert said == "The balance is 1000.00 today." and args["s"] == "1000.00"


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
@pytest.mark.parametrize("fake", ["2145.10", "2145.00", "2145.13"])
def test_an_amount_whose_fake_ends_in_zero_comes_back_from_a_call_given_as_an_object(protocol, stream, fake):
    """A tool's prose shows `4500.05`, which the step hides by its fake `2145.10` (the (*) rule reads the fake as
    written: two decimals). The model's call `{"x":2145.10}` gives the tool `4500.05` on every protocol, streamed and
    whole, reported for nothing and marked as given back. Where the call comes as an object (Anthropic's whole answer,
    Gemini's), Python's float reads `2145.10` as `2145.1` (`2145.00` as `2145.0`): the gateway reads it as the one fake
    of the conversation that is that number, written with that fake's decimals (``NumbersBack.as_written``), as the
    plugin's bridge reads JavaScript's (Task 13's review, fix round 1's amendment). Before, the tool got `2145.1` there,
    where 0.18.0's got `4500.05`. `2145.13` drops no zero: as before on every protocol. The agent sends the call back
    as it got it: the next request holds no `4500.05`."""
    mediator = _mediator("balanced", projects=[ProjectEntry(path="/site", data="normal")])
    engine = mediator.engine
    gate = _learn(engine, "DATA", EntityClass.STRUCT, *_GATE)
    entity = _learn(engine, "DATA", EntityClass.STRUCT, "4500.05", fake)
    assert engine.vault.mark([gate.id, entity.id]) == [gate.id, entity.id]
    engine.show(engine.session("session-id:one"), [gate.id, entity.id])  # the conversation `_prepare` names
    turns: list[tuple[str, Any]] = [("user", "Go on."), ("call", ("look", "{}")), ("result", "Paid 4500.05 today.")]
    prepared = _prepare(mediator, protocol, turns, stream=stream)
    assert "4500.05" not in prepared.body.decode()  # hidden by the step, by its fake as written
    called = _called(mediator, prepared, protocol, f'{{"x":{fake}}}', stream)
    assert called == {"x": Decimal("4500.05")}
    assert _reported(prepared) == {}
    ctx = prepared.restored_by
    assert ctx is not None and entity.id in ctx.to_mark
    back = [*turns, ("call", ("pay", _plain(called))), ("result", "ok"), ("user", "Thanks.")]
    assert "4500.05" not in _prepare(mediator, protocol, back, stream=stream).body.decode()


# A refund given back (`-4500.05`, its fake `-2145.10`), as a tool repeats it (Task 13's round 1): its sign stands
# before the number the step reads, outside its place.
_MINUS = chr(0x2212)
_SIGNED = {
    "prose": "Paid -4500.05 today.",
    "the minus sign": f"Paid {_MINUS}4500.05 today.",
    "a JSON number": '{"refund": -4500.05, "status": "done"}',
}


def _refund(fake: str = "-2145.10", value: str = "-4500.05") -> tuple[Mediator, Entity]:
    """A project without strict data mode whose conversation (``_prepare``'s) was shown the amount ``value`` given back
    (its fake ``fake``), the step's gate opened."""
    mediator = _mediator("balanced", projects=[ProjectEntry(path="/site", data="normal")])
    engine = mediator.engine
    gate = _learn(engine, "DATA", EntityClass.STRUCT, *_GATE)
    entity = _learn(engine, "DATA", EntityClass.STRUCT, value, fake)
    assert engine.vault.mark([gate.id, entity.id]) == [gate.id, entity.id]
    engine.show(engine.session("session-id:one"), [gate.id, entity.id])
    return mediator, entity


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
@pytest.mark.parametrize("written", list(_SIGNED))
def test_a_negative_amount_a_tool_repeats_is_hidden_and_comes_back_with_its_sign(protocol, stream, written):
    """Task 13's round 1: a refund given back (`-4500.05`) that a tool repeats (`Paid -4500.05 today.`) stayed in clear,
    against the owner's decision 2 (amounts in what tools repeat are hidden). The step reads the number without its
    sign, which stays outside the place, and the one test of both sides asked whether the fake written there unsigned
    (`2145.10`) would come back: condition 3 (the token's sign is the fake's) said no. It now asks of the fake as the
    place is written, the text's sign before it (`-2145.10`): the tool's repeat is hidden, in prose (the minus sign
    too) and in a JSON number, and the model's call `{"x":-2145.10}` gives the tool `-4500.05`, streamed and whole,
    reported for nothing and marked as given back."""
    mediator, entity = _refund()
    turns: list[tuple[str, Any]] = [("user", "Go on."), ("call", ("look", "{}")), ("result", _SIGNED[written])]
    prepared = _prepare(mediator, protocol, turns, stream=stream)
    assert _result_sent(protocol, prepared) == _SIGNED[written].replace("4500.05", "2145.10")
    called = _called(mediator, prepared, protocol, '{"x":-2145.10}', stream)
    assert called == {"x": Decimal("-4500.05")}
    assert _reported(prepared) == {}
    ctx = prepared.restored_by
    assert ctx is not None and entity.id in ctx.to_mark
    back = [*turns, ("call", ("pay", _plain(called))), ("result", "ok"), ("user", "Thanks.")]
    assert "4500.05" not in _prepare(mediator, protocol, back, stream=stream).body.decode()


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
@pytest.mark.parametrize(("value", "fake"), [("4500.05", "2145.10"), ("-4500.05", "-2145.10"), ("4500.00", "2145.10")])
def test_a_tools_json_number_leaves_as_the_fake_the_test_asked_of(protocol, stream, value, fake):
    """A tool's JSON result holding an amount given back, whose fake ends in a zero (`2145.10` for `4500.05`): the one
    test of both sides asked whether `2145.10` would come back, and the step wrote it; but the document was written
    anew by Python's json, which wrote `2145.1`, and the model's call that copied it, written as a text, was refused
    (condition 6: `4500.05` needs the fake's two decimals), the tool getting the fake, reported. A tool's result whose
    numbers the test reads is written in place now, as a model's call is: its blanks kept, and the fake as the test
    asked of it, which comes back from the call that copies it."""
    mediator, entity = _refund(fake, value)
    result = f'{{"x": {value}, "s": 1}}'
    turns: list[tuple[str, Any]] = [("user", "Go on."), ("call", ("look", "{}")), ("result", result)]
    prepared = _prepare(mediator, protocol, turns, stream=stream)
    assert _result_sent(protocol, prepared) == result.replace(value, fake)
    called = _called(mediator, prepared, protocol, f'{{"x":{fake}}}', stream)
    assert called == {"x": Decimal(value)}
    assert _reported(prepared) == {}
    ctx = prepared.restored_by
    assert ctx is not None and entity.id in ctx.to_mark


_MCP = '{"content": [{"type": "text", "text": "{\\"amount\\": %s, \\"s\\": 1}"}]}'  # a tool's own text holding JSON


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
@pytest.mark.parametrize(("value", "fake"), [("4500.05", "2145.10"), ("-4500.05", "-2145.10")])
@pytest.mark.parametrize("shape", ["a JSON document", "MCP's text"])
def test_strict_data_modes_json_number_leaves_as_its_fake_before_any_mark(protocol, stream, value, fake, shape):
    """Task 16A's review, Important 1: in strict data mode, a vault that holds no mark yet (a fresh one, or one whose
    marked entries were all forgotten), a tool's JSON result `{"amount": 4500.05}` whose fake is `2145.10` left as
    `{"amount":2145.1}`: the document was written anew by Python's json (side fix S2 wrote it in place only where the
    one test of both sides reads it, which needs a mark). The model's call that copied `2145.1`, written as a text
    (chat, Responses, Anthropic streamed), was refused by condition 6 (`4500.05` needs the fake's two decimals): the
    tool got the fake, reported, design section 1's own case. A tool's result whose numbers its rules mask is written
    in place now, mark or none: the fake as drawn, the rest of the tool's bytes as it wrote them, and the call that
    copies it gives the tool the value."""
    mediator = _mediator("max")
    engine = mediator.engine
    entity = _learn(engine, "DATA", EntityClass.STRUCT, value, fake)
    assert len(engine.vault.marks) == 0
    result = f'{{"amount": {value}, "s": 1}}' if shape == "a JSON document" else _MCP % value
    turns: list[tuple[str, Any]] = [("user", "Go on."), ("call", ("look", "{}")), ("result", result)]
    prepared = _prepare(mediator, protocol, turns, stream=stream)
    sent = _result_sent(protocol, prepared)
    # The model copies the number it was shown.
    shown = re.search(r'"amount\\?": ?(-?[0-9.]+)', sent)
    assert shown is not None, sent
    called = _called(mediator, prepared, protocol, f'{{"amount":{shown[1]}}}', stream)
    assert called == {"amount": Decimal(value)}, sent
    assert _reported(prepared) == {}
    ctx = prepared.restored_by
    assert ctx is not None and entity.id in ctx.to_mark
    assert sent == result.replace(value, fake)


@pytest.mark.parametrize("protocol", ["chat", "anthropic"])
@pytest.mark.parametrize(
    ("value", "fake", "result"),
    [
        ("-4500.05", "-2145.10", "Refunded 4500.05 today."),
        ("4500.05", "2145.10", "Paid -4500.05 today."),
        ("4500.05", "2145.10", '{"refund": -4500.05}'),
        ("-4500.05", "-2145.10", "Ref-4500.05 closed."),
    ],
    ids=["a refund, unsigned", "an amount, signed", "an amount, a signed JSON number", "a hyphen, no sign"],
)
def test_an_amount_whose_fake_would_not_come_back_with_the_sign_written_stays(protocol, value, fake, result):
    """The other side of the same test: a tool's repeat whose sign is not its fake's stays as the tool wrote it. Its
    fake written in that place (`2145.10` for a refund repeated unsigned, `-2145.10` for an amount repeated as a
    refund) would not come back from a model's call (condition 3; design section 6: `-2145.1` for the fake `2145.1`
    stays), and a tool never acts on a fake because Latet hid what a tool wrote (the (*) rule). A `-` after a letter
    joins words (`Ref-4500.05`): no sign."""
    mediator, _ = _refund(fake, value)
    turns: list[tuple[str, Any]] = [("user", "Go on."), ("call", ("look", "{}")), ("result", result)]
    assert _result_sent(protocol, _prepare(mediator, protocol, turns)) == result


@pytest.mark.parametrize("protocol", ["chat", "anthropic"])
@pytest.mark.parametrize(
    ("value", "fake", "said", "sent"),
    [
        ("-4500.05", "-2145.10", "The refund is -4500.05.", "The refund is -2145.10."),
        ("-4500.05", "-2145.10", "The refund of 4500.05 is done.", "The refund of 2145.10 is done."),
        ("4500.05", "2145.10", "The refund is -4500.05.", "The refund is -2145.10."),
        ("\N{EURO SIGN}4500.05", "\N{EURO SIGN}2145.10", "Paid \N{EURO SIGN}4500.05.", "Paid \N{EURO SIGN}2145.10."),
    ],
    ids=["a refund, signed", "a refund, unsigned", "an amount, signed", "a currency sign"],
)
def test_the_model_wrote_an_amount_with_its_sign_and_its_currency_kept_once(protocol, value, fake, said, sent):
    """What the model wrote, put back, comes again in the history: the step writes the fake's number in the number's
    place, the sign and the currency the text holds standing outside it, as they were. Before, it wrote the whole fake,
    its sign and its currency with it: `--2145.10` for the model's `-4500.05`, a sign added to its unsigned
    `4500.05`, `\N{EURO SIGN}\N{EURO SIGN}2145.10`."""
    mediator, _ = _refund(fake, value)
    turns: list[tuple[str, Any]] = [("user", "Go on."), ("said", said), ("user", "Thanks.")]
    body = json.loads(_prepare(mediator, protocol, turns).body)
    if protocol == "chat":
        assert body["messages"][1]["content"] == sent
    else:
        assert body["messages"][1]["content"] in (sent, [{"type": "text", "text": sent}])


# --- what is never read ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("slot", ["prose", "a JSON number", "a known line"])
def test_a_fake_equal_to_another_marked_values_number_is_left(slot):
    """Two marked amounts, the fake of the first (`2145.1`) the number of the second's value: a tool's result (its
    history unread, which reads the vault's amounts) or a person's known line that holds `2145.10` in a conversation
    shown the first holds the first one's fake in another layout, and leaves as written: the second value is never read
    there (the tool would get another amount), nor would its fake come back as a JSON number (condition 7). In a
    conversation never shown the first, the same text holds the second value, hidden. (The fake as written, `2145.1`,
    the masker's echo reads as the vault's value before the step, as 0.18.0 did: the value wins.)"""
    mediator = _mediator("balanced", projects=[ProjectEntry(path="/site", data="normal")])
    engine = mediator.engine
    first, second = _given(mediator, ("4500.00", "2145.1"), ("2145.1", "7713.6"))
    gate = _learn(engine, "DATA", EntityClass.STRUCT, *_GATE)
    text = {
        "prose": "Paid 2145.10 today.",
        "a JSON number": '{"x": 2145.10, "status": "open"}',
        "a known line": "The balance of 2145.10 is due before Friday.",
    }[slot]
    if slot == "a known line":  # the second value, as an answer put it back in another conversation
        engine.remember_model_output(text.replace("2145.10", "7713.60"), text, [second.id], [(15, 22)])
        turns: list[tuple[str, Any]] = [("user", text)]
    else:
        turns = [("user", "Go on."), ("call", ("look", "{}")), ("result", text)]
    for name, shown, left in (("one", [gate.id, first.id], True), ("two", [gate.id], False)):
        session = engine.session(f"session-id:{name}")  # the conversation `_prepare` names
        engine.show(session, shown)
        engine.unread_history(session)
        sent = _prepare(mediator, "chat", turns, session=name).body.decode()
        assert ("2145.10" in sent and "7713.6" not in sent) is left, name


@pytest.mark.parametrize("order", [("a", "b"), ("b", "a")], ids=["a first", "b first"])
def test_a_value_whose_number_is_another_given_back_values_fake_stays_whatever_the_order(order):
    """Two amounts given back, neither shown to the conversation, its history unread (a tool's result reads the vault's
    amounts): A `4500.00` (fake `2145.1`) and B `7319.5`, whose fake `4500.0` is A's number. A tool's JSON result
    holding both hides B, and leaves A whatever the order of its keys: once B is shown, A's fake would not come back as
    A (condition 7, B's fake being `4500`). The step and the answer side read condition 7 alike, with the numbers of
    the fakes the whole document may show, so it hides A in neither order (Task 12's review, Important 1)."""
    mediator = _mediator("balanced", projects=[ProjectEntry(path="/site", data="normal")])
    engine = mediator.engine
    a, b = _given(mediator, ("4500.00", "2145.1"), ("7319.5", "4500.0"))
    gate = _learn(engine, "DATA", EntityClass.STRUCT, *_GATE)
    session = engine.session("probe")
    engine.show(session, [gate.id])
    engine.unread_history(session)
    texts = {"a": "Paid 4500.00 today.", "b": "Paid 7319.5 today."}
    doc = json.dumps({key: texts[key] for key in order})
    out = mediator.mask_value(doc, SlotKind.TOOL_RESULT, session, MaskReport(), numbers_back=True).text
    assert json.loads(out) == {"a": "Paid 4500.00 today.", "b": "Paid 4500.0 today."}
    others = engine.guard_scope(session).numbers()
    assert json_numbers.puts_back("4500.0", b, session, others, True)  # B hidden: its fake comes back
    assert not json_numbers.puts_back("2145.1", a, session, others, True)  # A left: its fake would not


def test_a_documents_values_read_the_conversations_fake_numbers_once_not_once_for_each():
    """A tool's JSON result listing phones given back before (the vault's), each new to a conversation of many values:
    the step hides each, and reads the numbers of the conversation's fakes (condition 7) once for the document, not
    once for each phone it hides, which would make them again as each is shown to the conversation (Task 12's review,
    Important 1: 627 ms for 100 phones in a conversation of 1,000 values)."""
    mediator = _mediator("balanced")
    engine = mediator.engine
    shown = [_learn(engine, "DATA", EntityClass.STRUCT, f"{1000 + n}.25", f"{5000 + n}.75").id for n in range(300)]
    phones = [
        _learn(engine, "PHONE", EntityClass.PII, f"+39 338 914 {1000 + n:04d}", f"+39 313 697 {2000 + n:04d}")
        for n in range(20)
    ]
    engine.vault.mark([p.id for p in phones])
    session = engine.session("many")
    engine.show(session, shown)
    sizes: list[int] = []
    real = json_numbers.fake_numbers

    def counted(entities: Any) -> dict[str, str]:
        listed = list(entities)
        sizes.append(len(listed))
        return real(listed)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(json_numbers, "fake_numbers", counted)
        doc = json.dumps({"rows": [{"to": int(loose_key(p.original)), "status": "sent"} for p in phones]})
        out = mediator.mask_value(doc, SlotKind.TOOL_RESULT, session, MaskReport(), numbers_back=True).text
    assert not any(loose_key(p.original) in out for p in phones)
    assert all(loose_key(p.surrogate) in out for p in phones)
    assert len([size for size in sizes if size >= len(shown)]) <= 1, sizes  # the conversation's, once at most


def test_where_the_gate_is_shut_a_tools_numbers_of_fewer_than_ten_digits_are_not_read():
    """Where the step's gate is shut (a project that masks no structure, no strict value shown), a tool's numbers are
    read for a phone's or a card's digits alone, ten at least (``marks.DIGITS_SHORTEST``): one of fewer digits is not
    read at all (Task 12's review, Important 2), and a phone among them is still hidden, its national number's ten
    digits too."""
    mediator = _mediator("balanced")
    engine = mediator.engine
    phone = _learn(engine, "PHONE", EntityClass.PII, PHONE, "+39 313 697 6854")
    engine.vault.mark([phone.id])
    session = engine.session("cells")
    assert not engine.step_open(session)
    asked: list[str] = []
    real = engine.marked_in

    def spied(texts: Any, kinds: Any) -> set[int]:
        asked.extend(texts)
        return real(texts, kinds)

    engine.marked_in = spied  # type: ignore[method-assign]
    doc = '{"id": 123456789, "price": 1234.5, "qty": 12, "tax": 1e+16, "to": 393389140233, "home": 3389140233}'
    out = mediator.mask_value(doc, SlotKind.TOOL_RESULT, session, MaskReport(), numbers_back=True).text
    assert json.loads(out) == {
        "id": 123456789, "price": 1234.5, "qty": 12, "tax": 1e16, "to": 393136976854, "home": 3136976854,
    }  # fmt: skip
    assert sorted(asked) == ["10000000000000000.0", "3389140233", "393389140233"]  # `1e+16`: its 17 digits


@pytest.mark.parametrize("switch", [True, False], ids=["switch on", "switch off"])
def test_with_the_switch_off_the_step_reads_no_number_as_in_0_18(monkeypatch, switch):
    """The step's side of the switch (``NUMBERS_PUT_BACK``): off, a tool's prose amount given back before and a phone
    given back as a JSON number leave as the tool wrote them, as in 0.18.0, in a project that masks no structure; on,
    each is hidden as its fake (Task 12's review, Minor 1)."""
    monkeypatch.setattr(json_numbers, "NUMBERS_PUT_BACK", switch)
    mediator = _mediator("balanced", projects=[ProjectEntry(path="/site", data="normal")])
    engine = mediator.engine
    [amount] = _given(mediator, (AMOUNT, AMOUNT_FAKE))
    phone = _learn(engine, "PHONE", EntityClass.PII, PHONE, "+39 313 697 6854")
    gate = _learn(engine, "DATA", EntityClass.STRUCT, *_GATE)
    engine.vault.mark([phone.id, gate.id])
    session = engine.session("cells")
    engine.show(session, [gate.id, amount.id])
    prose = f"Paid {AMOUNT} to the supplier."
    doc = '{"to": 393389140233, "status": "sent"}'
    for text, real, fake in ((prose, AMOUNT, AMOUNT_FAKE), (doc, "393389140233", "393136976854")):
        out = mediator.mask_value(text, SlotKind.TOOL_RESULT, session, MaskReport(), numbers_back=True).text
        assert (out == text) is not switch, out
        assert (real in out) is not switch and (fake in out) is switch, out


def test_the_allow_list_is_honoured():
    """What you let through stays wherever the one test would hide it: an amount and a phone on the allow list,
    repeated by a tool after a call put them back, leave as the tool wrote them; another amount beside them is
    hidden."""
    mediator = _mediator(allow_values=[AMOUNT, PHONE])
    other = ("7311.40", "1802.55")
    amount, kept = _given(mediator, (AMOUNT, AMOUNT_FAKE), other)
    phone = _learn(mediator.engine, "PHONE", EntityClass.PII, PHONE, "+39 313 697 6854")
    mediator.engine.vault.mark([phone.id])
    session = mediator.engine.session("cells")
    mediator.engine.show(session, [amount.id, kept.id, phone.id])
    text = f"Paid {AMOUNT} and 7311.40; receipt sent to 393389140233."
    out = _masked(mediator, text, SlotKind.TOOL_RESULT, tool="Bash", numbers_back=True)
    assert out == "Paid 4500.00 and 1802.55; receipt sent to 393389140233."


# --- the leak of 0.17 (P7) --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize(
    "repeat",
    ["Paid {} to the supplier.", "Paid 4,500.00 to the supplier.", '{"paid": {}, "ok": true}'],
    ids=["prose", "prose, grouped", "a JSON number"],
)
def test_a_tools_prose_repeat_of_a_number_put_back_is_hidden(protocol, repeat):
    """0.17 put `4500.0` back in a call and sent it in clear with the next request; 0.18.0 kept the fake in the call.
    Once it is put back again, the tool that repeats it (in prose, grouped, as a JSON number) sends it to the model as
    its fake, never in clear: the number put back and the tool's repeat leave the same way."""
    mediator = _mediator()
    doc = json.dumps({"invoice": CODE, "amount": AMOUNT})
    asked: list[tuple[str, Any]] = [("user", "Pay the invoice."), ("call", ("invoice", "{}")), ("result", doc)]
    first = _prepare(mediator, protocol, asked)
    fake = _entity(mediator, AMOUNT).surrogate
    called = _called(mediator, first, protocol, f'{{"amount":{fake}}}')
    assert called == {"amount": Decimal(AMOUNT)}
    result = repeat.replace("{}", AMOUNT) if "{}" in repeat else repeat
    turns = [*asked, ("call", ("pay", _plain(called))), ("result", result), ("user", "Thanks.")]
    sent = _prepare(mediator, protocol, turns).body.decode()
    assert "4500" not in sent and "4,500" not in sent


@pytest.mark.parametrize("token", ["9e3", "9E3", "9000.0", "9000"])
def test_a_tools_json_number_is_read_by_its_value_whatever_its_token(token):
    """A tool's JSON number is read by its plain value, whatever its token: `9e3` is `9000.0`, an amount given back
    to the conversation, hidden as its fake like `9000.0` itself, and so is the integer `9000`, four characters (one of
    fewer, `7`, holds no number the step reads, and is not read at all)."""
    mediator = _mediator("balanced", projects=[ProjectEntry(path="/site", data="normal")])
    engine = mediator.engine
    [amount] = _given(mediator, ("9000.00", "6174.38"))
    gate = _learn(engine, "DATA", EntityClass.STRUCT, *_GATE)
    session = engine.session("session-id:one")  # the conversation `_prepare` names
    engine.show(session, [gate.id, amount.id])
    turns = [("user", "Go on."), ("call", ("look", "{}")), ("result", f'{{"x": {token}, "n": 7, "status": "open"}}')]
    sent = json.loads(_prepare(mediator, "chat", turns, session="one").body)
    [result] = [m["content"] for m in sent["messages"] if m["role"] == "tool"]
    assert json.loads(result) == {"x": 6174.38, "n": 7, "status": "open"}


# --- the reviewers mask again as the request was masked ---------------------------------------------------------------


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_reviewers_masking_again_hides_the_number_the_step_hid(protocol):
    """A tool's result repeating an amount given back to the conversation, masked again by the local reviewer
    (``remask``), by the Live Reviewer's approval (``apply_live``) and for its preview (``_masked_now``): each hides it
    as the request's masking did, its items keeping the request's word on numbers (``ReviewItem.numbers_back``,
    ``LiveItem.numbers_back``); a reviewer's change never leaves in clear a number the last step hid. A project that
    masks no structure, its gate open: without that word the amount would stay as the tool wrote it."""
    mediator = _mediator("balanced", projects=[ProjectEntry(path="/site", data="normal")])
    config = LlmReview(enabled=True, model="fake-model")
    mediator.reviewer, mediator.llm_review = reviewer(FakeServer(found={}), config), config
    mediator.live_review = LiveReview(enabled=True)
    engine = mediator.engine
    gate = _learn(engine, "DATA", EntityClass.STRUCT, *_GATE)
    (amount,) = _given(mediator, (AMOUNT, AMOUNT_FAKE))
    assert engine.vault.mark([gate.id]) == [gate.id]
    engine.show(engine.session("session-id:one"), [gate.id, amount.id])
    prose = f"Paid {AMOUNT} to Ottavio Brambilla."
    prepared = _prepare(mediator, protocol, [("user", "Go on."), ("call", ("pay", "{}")), ("result", prose)])
    session = prepared.session
    assert session is not None and prepared.numbers_back and "4500" not in prepared.body.decode()
    (item,) = [item for item in prepared.reviews if item.original == prose]
    assert item.numbers_back
    found = [Finding("Ottavio Brambilla", "person")]
    reviewed = mediator.remask(session, item, found, MaskReport(), keep=False)
    assert reviewed.text.startswith(f"Paid {AMOUNT_FAKE} to ") and "Ottavio Brambilla" not in reviewed.text
    live = mediator.live_config(session)
    assert live is not None
    (waiting,) = [item for item in mediator._live_items(prepared, live) if item.original == prose]
    assert waiting.numbers_back
    waiting = replace(waiting, extra=[f.extra() for f in found])
    (shown,) = mediator._masked_now(session, [waiting], False)
    decision = Decision(True, masks=[HumanMask(0, "Ottavio", "person")])
    (done,) = mediator.apply_live(session, [waiting], decision, keep=False)
    assert shown.text == done.text == reviewed.text
    # The word is what hides it: masked again without it, the tool's amount would stay as the tool wrote it.
    again = mediator.remask(session, replace(item, numbers_back=False), found, MaskReport(), keep=False)
    assert again.text.startswith(f"Paid {AMOUNT} to ")
