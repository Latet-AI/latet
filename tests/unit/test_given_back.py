"""The last step of masking (0.19.0's Task 7; design sections 1 and 4): a strict value given back to an agent (marked)
is looked for as the last step of masking every text of a request, and leaves as its fake wherever the agent sends it
back: the model's text with a line added, a call's argument written anew, the history after a restart, a stopped
answer, a compaction's summary, a sub-agent's prompt, a later system prompt, a file read back in another conversation, a
tool that repeats it. Read by where it sits (section 4's table): the vault's codes and phrases everywhere but in a
tool's definition, the vault's amounts and the conversation's integers in what the model wrote, phones and cards as
digits in what the model wrote in every project; never what Latet itself wrote, a fake of the conversation, what you
let through. A text sent before to the same provider leaves as it left; another provider gets the fake. The probes were
``probe_restart``, ``probe_client_rewrites``, ``probe_compaction``, ``probe_r2_paths``, ``probe_r2_echo``,
``probe_r2_collide``, ``probe_r3_written`` and ``probe_r3_words``."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest

from latet.config import Config, FieldRule, IdentityConfig, ProjectEntry
from latet.engine.build import build
from latet.engine.loose import loose_key, number_key
from latet.engine.marks import Marks
from latet.engine.masker import MaskReport
from latet.engine.reviewer.reviewer import Finding
from latet.engine.reviewer.view import view_of
from latet.engine.session import Session
from latet.engine.types import EntityClass, SlotKind
from latet.engine.vault import Entity, Vault
from latet.gateway.approvals import ApprovedChanged, Decision, HumanMask, batch_version
from latet.gateway.mediate import LiveItem, Mediator, ReviewItem
from latet.gateway.prepared import Prepared
from latet.gateway.response_transforms import WSResponseRewriter
from latet.gateway.routes import Upstream
from latet.projects import Projects

from ..conftest import ROOT_KEY
from .test_conversation_loose import (
    ANTHROPIC,
    BEARER,
    CLAUDE,
    GEMINI,
    GPT,
    OPENAI,
    PROTOCOLS,
    _streamed_answer,
    _whole_answer,
)
from .test_unmask_checked import PHONE, _learn

CODE, CODE_FAKE = "AFT-8659-3438", "EES-1878-6009"  # a strict value (`DATA`, ``STRUCT``), a code
AMOUNT, AMOUNT_FAKE = "4500.00", "9974.76"  # an amount
DOC = json.dumps({"invoice": CODE, "amount": AMOUNT})  # a tool's result: strict data mode masks its values
LOCAL = Upstream("llm", "/llm", "http://127.0.0.1:2")  # a model of this computer, on a route of its own
Turn = tuple[str, Any]


def _mediator(profile: str = "max", vault: Vault | None = None, **settings: Any) -> Mediator:
    config = Config(**{"profile": profile, "ner": "off", "identity": IdentityConfig(enabled=False), **settings})
    built = build(config, vault or Vault(ROOT_KEY))
    if config.projects:
        built.engine.scopes = Projects(config, built.engine.vault, files=False)
    return Mediator(built.engine, built.verifier)


def _given(mediator: Mediator, *values: tuple[str, str]) -> list[Entity]:
    """``values`` known with their fakes (strict data mode's `DATA`) and marked: given back to an agent before."""
    learnt = [_learn(mediator.engine, "DATA", EntityClass.STRUCT, value, fake) for value, fake in values]
    assert mediator.engine.vault.mark([e.id for e in learnt]) == [e.id for e in learnt]
    return learnt


# --- a request of each protocol, any history ------------------------------------------------------------------------


def _body(protocol: str, turns: list[Turn], stream: bool = False, system: str | None = None) -> dict[str, Any]:
    """A request of ``protocol`` holding ``turns``: ("user", text), ("said", text), ("call", (name, args)), args a
    JSON text, ("result", text), each call followed by its result."""
    calls = 0
    if protocol in ("anthropic", "chat"):
        messages: list[dict[str, Any]] = []
        for role, value in turns:
            if role == "user":
                messages.append({"role": "user", "content": value})
            elif role == "said":
                messages.append({"role": "assistant", "content": value})
            elif role == "call":
                calls += 1
                name, args = value
                if protocol == "anthropic":
                    use = {"type": "tool_use", "id": f"toolu_0{calls}", "name": name, "input": json.loads(args)}
                    messages.append({"role": "assistant", "content": [use]})
                else:
                    call = {"id": f"call_{calls}", "type": "function", "function": {"name": name, "arguments": args}}
                    messages.append({"role": "assistant", "content": None, "tool_calls": [call]})
            elif protocol == "anthropic":
                answer = {"type": "tool_result", "tool_use_id": f"toolu_0{calls}", "content": value}
                messages.append({"role": "user", "content": [answer]})
            else:
                messages.append({"role": "tool", "tool_call_id": f"call_{calls}", "content": value})
        if protocol == "anthropic":
            body: dict[str, Any] = {"model": CLAUDE, "max_tokens": 10, "messages": messages, "stream": stream}
            return body | ({"system": system} if system else {})
        head = [{"role": "system", "content": system}] if system else []
        return {"model": GPT, "messages": [*head, *messages], "stream": stream}
    if protocol == "responses":
        items: list[dict[str, Any]] = []
        for role, value in turns:
            if role == "user":
                items.append({"type": "message", "role": "user", "content": [{"type": "input_text", "text": value}]})
            elif role == "said":
                content = [{"type": "output_text", "text": value}]
                items.append({"type": "message", "role": "assistant", "content": content})
            elif role == "call":
                calls += 1
                name, args = value
                items.append({"type": "function_call", "call_id": f"call_{calls}", "name": name, "arguments": args})
            else:
                items.append({"type": "function_call_output", "call_id": f"call_{calls}", "output": value})
        return {"model": GPT, "input": items, "stream": stream} | ({"instructions": system} if system else {})
    contents: list[dict[str, Any]] = []
    for role, value in turns:
        if role == "user":
            contents.append({"role": "user", "parts": [{"text": value}]})
        elif role == "said":
            contents.append({"role": "model", "parts": [{"text": value}]})
        elif role == "call":
            name, args = value
            contents.append({"role": "model", "parts": [{"functionCall": {"name": name, "args": json.loads(args)}}]})
        else:
            response = {"name": "pay", "response": {"output": value}}
            contents.append({"role": "user", "parts": [{"functionResponse": response}]})
    body = {"contents": contents}
    return body | ({"systemInstruction": {"parts": [{"text": system}]}} if system else {})


def _prepare(
    mediator: Mediator,
    protocol: str,
    turns: list[Turn],
    *,
    session: str = "one",
    stream: bool = False,
    system: str | None = None,
    upstream: Upstream | None = None,
) -> Prepared:
    body = json.dumps(_body(protocol, turns, stream, system)).encode()
    headers = {"session-id": session}
    if protocol == "anthropic":
        route, path, headers = ANTHROPIC, "/anthropic/v1/messages", {**headers, "x-api-key": "sk-ant-api-test"}
    elif protocol == "gemini":
        route, path = (
            GEMINI,
            f"/gemini/v1beta/models/gemini-3-pro:{'streamGenerateContent' if stream else 'generateContent'}",
        )
        headers = {**headers, "x-goog-api-key": "AIzaSyFAKE"}
    else:
        route = OPENAI
        path = "/openai/v1/chat/completions" if protocol == "chat" else "/openai/v1/responses"
        headers = {**headers, **BEARER}
    if upstream is not None:
        route, path = upstream, path.replace(route.prefix, upstream.prefix, 1)
    query = "alt=sse" if protocol == "gemini" and stream else ""
    prepared = mediator.prepare(route, "POST", path, headers, body, query=query)
    assert prepared.block_reason is None, prepared.block_reason
    return prepared


def _clear(prepared: Prepared, *values: str) -> list[str]:
    """Which of ``values`` leave in clear, as written, in any case, or regrouped (by their letters and digits); an
    amount by its digits too (`4500`)."""
    sent = prepared.body.decode()
    keys = loose_key(sent)
    out = []
    for value in values:
        number = number_key(value)
        digits = number.rstrip("0").rstrip(".") if number is not None else None
        if (
            value.lower() in sent.lower()
            or (len(loose_key(value)) > 8 and loose_key(value) in keys)
            or (digits is not None and digits in sent)
        ):
            out.append(value)
    return out


# --- design section 1, row by row ---------------------------------------------------------------------------------


def _first_answer(mediator: Mediator, protocol: str, stream: bool) -> tuple[str, Any]:
    """The first turn: the tool's result masked, the model's answer restored (its text and its call), the values it
    gave back marked as the gateway marks them."""
    asked: list[Turn] = [("user", "Pay the invoice, please."), ("call", ("invoice", "{}")), ("result", DOC)]
    first = _prepare(mediator, protocol, asked, stream=stream)
    assert _clear(first, CODE, AMOUNT) == []
    said = f"I pay {AMOUNT_FAKE} for {CODE_FAKE}."
    args = json.dumps({"invoice": CODE_FAKE, "note": f"Invoice {CODE_FAKE}, total {AMOUNT_FAKE}"})
    answer = _streamed_answer if stream else _whole_answer
    back = answer(mediator, first, protocol, said, args)
    assert back == (f"I pay {AMOUNT} for {CODE}.", {"invoice": CODE, "note": f"Invoice {CODE}, total {AMOUNT}"})
    vault = mediator.engine.vault
    vault.mark([e.id for e in vault.entities() if e.original in (CODE, AMOUNT)])
    return back


def _history(said: str, args: Any) -> list[Turn]:
    return [
        ("user", "Pay the invoice, please."),
        ("call", ("invoice", "{}")),
        ("result", DOC),
        ("said", said),
        ("call", ("pay", json.dumps(args, separators=(",", ":")))),
        ("result", "ok"),
        ("user", "Thanks. Anything else?"),
    ]


def _engine_learnt(protocol: str) -> Mediator:
    mediator = _mediator()
    _learn(mediator.engine, "DATA", EntityClass.STRUCT, CODE, CODE_FAKE)
    _learn(mediator.engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE)
    return mediator


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
def test_section_1_each_row_sends_nothing_real(protocol, stream):
    """Each way of section 1's table that the agent sends a given value back: the model's text with a line added, an
    argument written anew with a space, the person who stopped the answer, a later system prompt in the same
    conversation, a tool that repeats it in prose, under a wrapper's `metadata` or through a file tool."""
    mediator = _engine_learnt(protocol)
    said, args = _first_answer(mediator, protocol, stream)
    as_given = _prepare(mediator, protocol, _history(said, args), stream=stream)
    assert _clear(as_given, CODE, AMOUNT) == []
    rows: dict[str, list[Turn]] = {
        "a line added": _history(f"{said}\nI will tell you when it is done.", args),
        "an argument with a space": [
            *_history(said, args)[:4],
            ("call", ("pay", json.dumps(args))),
            *_history(said, args)[5:],
        ],
        "a stopped answer": _history(said[:-1], args),
        "a tool in prose": [*_history(said, args), ("call", ("read", "{}")), ("result", f"Paid {CODE} today.")],
        "under metadata": [
            *_history(said, args),
            ("call", ("read", "{}")),
            ("result", json.dumps({"ok": True, "metadata": {"ref": f"invoice {CODE}"}})),
        ],
        "a file tool": [*_history(said, args), ("call", ("Read", "{}")), ("result", f"1\tinvoice: {CODE}\n2\tdone")],
    }
    for row, turns in rows.items():
        sent = _prepare(mediator, protocol, turns, stream=stream)
        assert _clear(sent, CODE) == [], row
        if row in ("a line added", "an argument with a space", "a stopped answer"):
            assert _clear(sent, AMOUNT) == [], row  # the model's own amount
    later = _prepare(mediator, protocol, _history(said, args), stream=stream, system=f"Earlier: paid {CODE}.")
    assert _clear(later, CODE) == []


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_given_values_stay_hidden_after_a_restart(protocol):
    """Review Focus 2: the conversation resumed the next morning, the daemon restarted (its conversations gone, the
    vault and its marks read again): yesterday's given-back code and amount, in the model's turns as the client keeps
    them, leave as fakes, and the model's own code in those turns comes back from the next answer equal."""
    mediator = _engine_learnt(protocol)
    said, args = _first_answer(mediator, protocol, stream=False)
    vault = mediator.engine.vault
    entities, marked = vault.entities(), [e.id for e in vault.entities() if vault.is_marked(e.id)]
    again = _mediator(vault=Vault(ROOT_KEY, entities=entities, marked=marked))
    turns = [*_history(said, args)[3:], ("user", "Pay it again.")]  # the result left the history (a compaction)
    sent = _prepare(again, protocol, turns)
    assert _clear(sent, CODE, AMOUNT) == []
    back = _whole_answer(again, sent, protocol, f"Paying {CODE_FAKE} again.", json.dumps({"invoice": CODE_FAKE}))
    assert back == (f"Paying {CODE} again.", {"invoice": CODE})


def test_a_compaction_a_sub_agent_and_a_file_in_another_conversation():
    """A compaction's summary as the user's message of a new conversation, a sub-agent started with the value in its
    prompt, a file the agent wrote read back in another conversation: the code leaves as its fake in each."""
    mediator = _engine_learnt("chat")
    _first_answer(mediator, "chat", stream=False)
    summary = _prepare(mediator, "chat", [("user", f"Summary: invoice {CODE} was paid.")], session="compacted")
    assert _clear(summary, CODE) == []
    agent = _prepare(mediator, "anthropic", [("user", "Go on.")], session="sub", system=f"Check invoice {CODE}.")
    assert _clear(agent, CODE) == []
    file = [("user", "Read notes.md"), ("call", ("Read", "{}")), ("result", f"# Notes\n\nPaid {CODE.lower()}.")]
    assert _clear(_prepare(mediator, "responses", file, session="other"), CODE) == []


def test_a_websocket_turn_sends_nothing_real():
    """A Codex WebSocket turn whose input holds the model's text with a line added: the step reads it as the HTTP
    request's."""
    mediator = _engine_learnt("responses")
    said, args = _first_answer(mediator, "responses", stream=True)
    session = mediator.engine.session("ws:given")
    items = _body("responses", _history(f"{said}\nDone.", args))["input"]
    frame = json.dumps({"type": "response.create", "model": GPT, "input": items})
    sent, prepared = mediator.mask_ws_frame(frame, session, OPENAI)
    assert prepared is not None and prepared.block_reason is None
    assert CODE not in sent and AMOUNT not in sent and "4500" not in sent
    rewriter = WSResponseRewriter(mediator, session)
    rewriter.observe(prepared)


# --- section 4's table, cell by cell -------------------------------------------------------------------------------


def _masked(
    mediator: Mediator, text: str, kind: SlotKind, *, from_model: bool = False, session: str = "cells", **options: Any
) -> str:
    engine = mediator.engine
    return mediator.mask_value(text, kind, engine.session(session), MaskReport(), from_model=from_model, **options).text


def test_a_tools_definition_is_never_read():
    mediator = _mediator()
    _given(mediator, (CODE, CODE_FAKE), (AMOUNT, AMOUNT_FAKE))
    text = f"Pays an invoice such as {CODE}, up to {AMOUNT}."
    assert _masked(mediator, text, SlotKind.TOOL_DESCRIPTION) == text


def test_a_persons_text_hides_the_vaults_codes_and_leaves_its_amounts():
    """A person's text and the system prompt, new to the conversation: the vault's codes and phrases; its amounts,
    integers and the rest stay (an amount the person types is theirs)."""
    mediator = _mediator()
    _given(mediator, (CODE, CODE_FAKE), (AMOUNT, AMOUNT_FAKE), ("2048", "7319"), ("refused the treatment", "jkl"))
    for kind in (SlotKind.USER_TEXT, SlotKind.SYSTEM):
        text = f"Pay {CODE} ({AMOUNT}), 2048 rows; she refused the treatment."
        assert _masked(mediator, text, kind) == f"Pay {CODE_FAKE} ({AMOUNT}), 2048 rows; she jkl."


def test_a_code_of_digits_alone_is_left_in_a_persons_and_a_tools_text():
    """`00123`: a code of digits alone waits for the one test of both sides (Task 12, P7) in what a person or a tool
    wrote; a model's text hides it."""
    mediator = _mediator()
    _given(mediator, ("00123", "75850"), (CODE, CODE_FAKE))
    text = f"Order for the store 00123, invoice {CODE}."
    for kind in (SlotKind.USER_TEXT, SlotKind.TOOL_RESULT):
        assert _masked(mediator, text, kind) == f"Order for the store 00123, invoice {CODE_FAKE}."
    assert _masked(mediator, text, SlotKind.ASSISTANT_TEXT, from_model=True) == (
        f"Order for the store 75850, invoice {CODE_FAKE}."
    )


def test_a_models_integers_and_the_rest_are_the_conversations():
    """A model's text: an integer of 4 digits and the rest (a word, a short number) are hidden in the conversation that
    was shown them, and stay in another (`2048` of a table is not this conversation's `2048`)."""
    mediator = _mediator()
    integer, word = _given(mediator, ("2048", "7319"), ("pending", "qorvex"))
    text = "Status pending, 2048 rows."
    assert _masked(mediator, text, SlotKind.ASSISTANT_TEXT, from_model=True, session="other") == text
    mediator.engine.show(mediator.engine.session("mine"), [integer.id, word.id])
    assert _masked(mediator, text, SlotKind.ASSISTANT_TEXT, from_model=True, session="mine") == (
        "Status qorvex, 7319 rows."
    )


def test_a_models_amount_glued_to_a_unit_or_with_an_exponent_is_left():
    """An amount glued to a word (a unit) or written with an exponent is another number: the model's text keeps it."""
    mediator = _mediator()
    _given(mediator, (AMOUNT, AMOUNT_FAKE))
    text = f"Paid {AMOUNT}EUR, then x{AMOUNT} and {AMOUNT}e3."
    assert _masked(mediator, text, SlotKind.ASSISTANT_TEXT, from_model=True) == text
    assert _masked(mediator, f"Paid {AMOUNT} EUR.", SlotKind.ASSISTANT_TEXT, from_model=True) == (
        f"Paid {AMOUNT_FAKE} EUR."
    )


def test_a_phone_given_back_as_digits_is_hidden_in_every_project():
    """P10: a phone or a card given back as digits alone, in a model's text or its call's string, is hidden in a
    project without strict data mode too; the gate of the other kinds is shut there."""
    mediator = _mediator(profile="balanced")
    phone = _learn(mediator.engine, "PHONE", EntityClass.PII, PHONE, "+39 348 8641092")
    code = _learn(mediator.engine, "DATA", EntityClass.STRUCT, CODE, CODE_FAKE)
    mediator.engine.vault.mark([phone.id, code.id])
    session = mediator.engine.session("plain")
    assert not mediator.engine.last_step.step_open(session)
    # As the detectors do not read it (a phone without its `+`, grouped by points): the step's alone.
    text = f"Call 39.347.555.1234 about {CODE}."
    assert _masked(mediator, text, SlotKind.ASSISTANT_TEXT, from_model=True, session="plain") == (
        f"Call 39.348.864.1092 about {CODE}."
    )
    args = json.dumps({"to": "39.347.555.1234"})
    assert _masked(mediator, args, SlotKind.TOOL_INPUT, from_model=True, session="plain", json_mode=True) == (
        json.dumps({"to": "39.348.864.1092"})  # in its string's place, the rest of the call as it came (0.19.0)
    )


@pytest.mark.parametrize(
    ("place", "written"),
    [
        ("aft-8659-3438", "ees-1878-6009"),
        ("AFT 8659 3438", "EES 1878 6009"),
        ("AFT86593438", "EES18786009"),
        ("inv_AFT-8659-3438_v2", "inv_EES-1878-6009_v2"),
        ("4,500.00", AMOUNT_FAKE),
        ("4500", "4500"),  # an integer token: the conversation's alone, and this one was not shown it
    ],
)
def test_each_layout_is_written_and_comes_back_equal(place, written):
    """``probe_r3_written``: a code's fake in the place's layout, an amount's fake in its exact text, each restored by
    the next answer equal in value, in its text and in a call's string, streamed."""
    mediator = _mediator()
    _given(mediator, (CODE, CODE_FAKE), (AMOUNT, AMOUNT_FAKE))
    turns: list[Turn] = [("user", "Go."), ("said", f"Paid {place}."), ("user", "Again.")]
    sent = _prepare(mediator, "chat", turns, stream=True)
    assert f"Paid {written}." in sent.body.decode()
    if written == place:
        return
    said, args = _streamed_answer(mediator, sent, "chat", f"Paid {written}.", json.dumps({"ref": written}))
    value = CODE if "-" in CODE and loose_key(CODE) in loose_key(place) else AMOUNT
    back = said.removeprefix("Paid ").removesuffix(".")
    if value == CODE:
        assert loose_key(CODE) in loose_key(back) and loose_key(CODE) in loose_key(args["ref"])
    else:
        assert number_key(back) == number_key(AMOUNT) and number_key(args["ref"]) == number_key(AMOUNT)


@pytest.mark.parametrize("protocol", ["anthropic", "chat"])
def test_a_given_code_reaches_another_provider_as_its_fake(protocol):
    """Review Focus 4 (P2): a person who moves a conversation from a model of this computer to a cloud one. The code
    they wrote in clear before it was given back leaves to the local model as it left (its cache holds), and reaches
    the cloud as its fake."""
    mediator = _mediator()
    _learn(mediator.engine, "DATA", EntityClass.STRUCT, CODE, CODE_FAKE)
    turns: list[Turn] = [("user", f"What about {CODE}?")]
    first = _prepare(mediator, protocol, turns, upstream=LOCAL)
    assert CODE in first.body.decode()  # not given back yet: a person's strict value stays
    mediator.record_left(first)
    mediator.engine.vault.mark([mediator.engine.vault.by_original(CODE).id])  # type: ignore[union-attr]
    later = [*turns, ("said", f"It is paid: {CODE}."), ("user", "Thanks.")]
    local = _prepare(mediator, protocol, later, upstream=LOCAL)
    assert f"What about {CODE}?" in local.body.decode()  # as it left there
    assert f"It is paid: {CODE_FAKE}." in local.body.decode()  # the model's text has no such pass
    cloud = _prepare(mediator, protocol, later)
    assert _clear(cloud, CODE) == []


def _collide() -> tuple[Mediator, Entity, Entity]:
    """``probe_r2_collide``: an amount whose fake is another marked value's real number."""
    mediator = _mediator()
    shown = _learn(mediator.engine, "DATA", EntityClass.STRUCT, "8812.40", "2145.10")
    other = _learn(mediator.engine, "DATA", EntityClass.STRUCT, "2145.1", "6602.3")
    mediator.engine.vault.mark([other.id, shown.id])
    return mediator, shown, other


@pytest.mark.parametrize("written", ["2145.10", "2145.1"])
def test_the_step_never_reads_a_fake_of_the_conversation(written):
    """676 of 18,910 ledger amounts had a fake equal to another's real number: the model's text holds the fake of an
    amount the conversation was shown (as written, or another layout of its number), which is that amount's, never
    the other value's."""
    mediator, _, _ = _collide()
    turns: list[Turn] = [
        ("user", "Totals?"),
        ("call", ("totals", "{}")),
        ("result", json.dumps({"total": "8812.40"})),
        ("said", f"The total is {written}."),
        ("user", "Thanks."),
    ]
    sent = _prepare(mediator, "chat", turns)
    assert f"The total is {written}." in sent.body.decode() and "6602.3" not in sent.body.decode()
    assert "8812.40" not in sent.body.decode()


@pytest.mark.parametrize("written", ["2145.10", "2145.1"])
def test_the_step_never_reads_a_fake_of_the_conversation_after_a_restart(written):
    """P13: after a restart the conversation is shown nothing; the fakes the request's model turns hold are adopted, as
    written or a `DATA` number's in another layout of its number, so that the step reads past them all the same."""
    mediator, shown, other = _collide()
    vault = mediator.engine.vault
    again = _mediator(vault=Vault(ROOT_KEY, entities=vault.entities(), marked=[other.id, shown.id]))
    turns: list[Turn] = [("user", "Totals?"), ("said", f"The total is {written}."), ("user", "Thanks.")]
    sent = _prepare(again, "chat", turns)
    assert f"The total is {written}." in sent.body.decode() and "6602.3" not in sent.body.decode()
    restarted = again.engine.session("session-id:one")
    assert shown.id in restarted.entity_ids


@pytest.mark.parametrize("written", ["2145.1", "2,145.1"])
def test_another_conversations_fake_by_its_number_leaves_a_given_amount_hidden(written):
    """The fake of a `DATA` number is adopted by its number in another layout only where a restart is what the
    conversation looks like (it holds none of its entities, and its request carries a history): a conversation that
    holds its entities hides a given-back amount the model writes whose number is another conversation's fake's
    (`2145.10`, never shown to it), as a fake of its own alone is read past."""
    mediator, shown, _ = _collide()
    code = _learn(mediator.engine, "DATA", EntityClass.STRUCT, CODE, CODE_FAKE)
    mediator.engine.vault.mark([code.id])
    mediator.engine.show(mediator.engine.session("session-id:one"), [code.id])  # it holds an entity of its own
    turns: list[Turn] = [("user", "Totals?"), ("said", f"The total is {written}."), ("user", "Thanks.")]
    body = _prepare(mediator, "chat", turns).body.decode()
    assert "The total is 6602.3." in body
    assert shown.id not in mediator.engine.session("session-id:one").entity_ids


@pytest.mark.parametrize("ref", ["inv_QTP-9921-0047_v2", "inv_\\u0051TP-9921-0047_v2"])
def test_a_fake_around_a_code_in_a_call_after_a_restart_is_read_past(ref):
    """P13: a model's call holds a fake of the conversation drawn in its value's shape, around another marked value's
    real code (as written, or in escapes). After a restart the step adopts that fake as it reads the call (from a word's
    edge to a word's edge of the place's run), and leaves the code inside it."""
    mediator = _mediator()
    shown = _learn(mediator.engine, "DATA", EntityClass.STRUCT, "inv_BKR-4410-2981_v2", "inv_QTP-9921-0047_v2")
    other = _learn(mediator.engine, "DATA", EntityClass.STRUCT, "QTP-9921-0047", "ZZW-1180-5523")
    mediator.engine.vault.mark([other.id, shown.id])
    vault = mediator.engine.vault
    again = _mediator(vault=Vault(ROOT_KEY, entities=vault.entities(), marked=[other.id, shown.id]))
    args = json.dumps({"ref": ref}).replace("\\\\", "\\")  # the escape as the model wrote it
    turns: list[Turn] = [("user", "Look it up."), ("call", ("lookup", args)), ("result", "Found."), ("user", "Thanks.")]
    body = _prepare(again, "chat", turns).body.decode()
    assert "ZZW-1180-5523" not in body
    assert shown.id in again.engine.session("session-id:one").entity_ids


@pytest.mark.parametrize("written", ["QTP-9921-0047", "Q\\u0054P-9921-0047"])
def test_a_fake_of_the_conversation_far_into_a_long_text_is_never_read(written):
    """A long text is read for the conversation's fakes around each place alone (``step.Fakes.within``): the fake a
    conversation was shown, which is another marked value's real code, stays where the model writes it, past the
    first ten thousand characters, as written or in escapes."""
    mediator = _mediator()
    shown = _learn(mediator.engine, "DATA", EntityClass.STRUCT, "BKR-4410-2981", "QTP-9921-0047")
    other = _learn(mediator.engine, "DATA", EntityClass.STRUCT, "QTP-9921-0047", "ZZW-1180-5523")
    mediator.engine.vault.mark([other.id, shown.id])
    mediator.engine.show(mediator.engine.session("cells"), [shown.id])
    filler = "Nothing to report on this line.\n" * 400
    text = f"{filler}Ref {written}, then {CODE}.\n{filler}"
    _given(mediator, (CODE, CODE_FAKE))
    done = _masked(mediator, text, SlotKind.ASSISTANT_TEXT, from_model=True)
    assert done == f"{filler}Ref {written}, then {CODE_FAKE}.\n{filler}"


def test_a_fake_of_the_conversation_inside_a_given_code_leaves_the_code_hidden():
    """A place is read past only where it lies wholly inside a fake of the conversation: an integer's fake shown to
    the conversation, which is four digits of a code given back to an agent, never leaves that code in clear."""
    mediator = _mediator()
    engine = mediator.engine
    shown = _learn(engine, "DATA", EntityClass.STRUCT, "5531", "8659")
    _given(mediator, (CODE, CODE_FAKE))
    engine.vault.mark([shown.id])
    engine.show(engine.session("cells"), [shown.id])
    done = _masked(mediator, f"Paid {CODE} today.", SlotKind.ASSISTANT_TEXT, from_model=True)
    assert done == f"Paid {CODE_FAKE} today."


def test_a_fake_of_the_conversation_given_anew_is_read_as_what_it_is_now():
    """What the step read of a conversation holds while each of its entities is the one memory holds: a value of the
    conversation given another fake since (learnt from another instance) leaves its old fake no fake of the
    conversation, which is read as the marked value it is too."""
    mediator = _mediator()
    engine = mediator.engine
    shown = _learn(engine, "DATA", EntityClass.STRUCT, "BKR-4410-2981", "QTP-9921-0047")
    other = _learn(engine, "DATA", EntityClass.STRUCT, "QTP-9921-0047", "ZZW-1180-5523")
    engine.vault.mark([other.id, shown.id])
    engine.show(engine.session("cells"), [shown.id])
    _given(mediator, (CODE, CODE_FAKE))
    text = "Ref QTP-9921-0047, then {}."
    assert _masked(mediator, text.format(CODE), SlotKind.ASSISTANT_TEXT, from_model=True) == text.format(CODE_FAKE)
    engine.vault.learn(replace(shown, surrogate="WWR-3310-7782"))
    done = _masked(mediator, text.format(AMOUNT), SlotKind.ASSISTANT_TEXT, from_model=True)
    assert done == f"Ref ZZW-1180-5523, then {AMOUNT}."


def _counted(monkeypatch) -> list[int]:
    """How many texts the marks are read in (``Marks.find``), from now on."""
    calls: list[int] = []
    find = Marks.find

    def counted(self, text, wanted):
        calls.append(len(text))
        return find(self, text, wanted)

    monkeypatch.setattr(Marks, "find", counted)
    return calls


def test_a_documents_values_and_keys_are_read_at_once(monkeypatch):
    """A JSON document's values and keys, the values of a JSON document in one of them (an MCP tool's text) too, are
    read by one reading of the marks, each as it would be alone; read again with the same marks, it is written as it
    was without a reading."""
    mediator = _mediator(profile="balanced", projects=[ProjectEntry(path="/site", data="normal")])
    (code,) = _given(mediator, (CODE, CODE_FAKE))
    engine = mediator.engine
    session = engine.session("plain")
    engine.attach(session, "/site")
    engine.show(session, [code.id])
    inner = json.dumps({"ref": CODE})
    doc = json.dumps({"rows": [{"ref": CODE, "n": 7}, {"note": f"paid {CODE} today"}], CODE: "a key", "text": inner})
    calls = _counted(monkeypatch)
    out = json.loads(_masked(mediator, doc, SlotKind.TOOL_RESULT, session="plain", tool="mcp__erp__invoices"))
    assert out == {
        "rows": [{"ref": CODE_FAKE, "n": 7}, {"note": f"paid {CODE_FAKE} today"}],
        CODE_FAKE: "a key",
        "text": json.dumps({"ref": CODE_FAKE}),
    }
    assert len(calls) == 1
    calls.clear()
    report = MaskReport()
    again = mediator._mask_new(
        doc, SlotKind.TOOL_RESULT, session, report, False, None, "mcp__erp__invoices", False, False, ()
    )
    assert json.loads(again.text) == out and calls == []


def test_a_value_let_through_stays():
    """What you let through: the allow list, and a field your rule keeps in clear (`mask: false`)."""
    mediator = _mediator(allow_values=[CODE], fields=[FieldRule(name="ref", mask=False)])
    _given(mediator, (CODE, CODE_FAKE), ("BKR-4410-2981", "QTP-9921-0047"))
    text = f"Paid {CODE}."
    assert _masked(mediator, text, SlotKind.ASSISTANT_TEXT, from_model=True) == text
    doc = json.dumps({"ref": "BKR-4410-2981", "other": "BKR-4410-2981"})
    assert json.loads(_masked(mediator, doc, SlotKind.TOOL_RESULT, tool="Bash")) == {
        "ref": "BKR-4410-2981",
        "other": "QTP-9921-0047",
    }


def test_a_value_of_your_exceptions_regrouped_stays_too():
    """Your exceptions are asked of the value as written and as it reads (``Masker.lets_through``): a code of yours
    the model regroups stays as it wrote it, as the code as written does."""
    mediator = _mediator(allow_values=[CODE])
    _given(mediator, (CODE, CODE_FAKE))
    for text in (f"Paid {CODE}.", "Paid AFT86593438.", "Paid aft 8659 3438."):
        assert _masked(mediator, text, SlotKind.ASSISTANT_TEXT, from_model=True) == text


def test_frozen_keeps_the_text_without_the_step():
    """``_frozen``, shared by conversations, keeps a text as masked without the step: a conversation whose gate is shut
    (a project with no strict data mode, shown no strict value) gets it as it is, after one whose gate is open."""
    projects = [ProjectEntry(path="/work", data="strict"), ProjectEntry(path="/site", data="normal")]
    mediator = _mediator(profile="balanced", projects=projects)
    _given(mediator, (CODE, CODE_FAKE))
    engine = mediator.engine
    strict, plain = engine.session("strict"), engine.session("plain")
    engine.attach(strict, "/work")
    engine.attach(plain, "/site")
    text = f"About {CODE}."
    assert _masked(mediator, text, SlotKind.USER_TEXT, session="strict") == f"About {CODE_FAKE}."
    assert not engine.last_step.step_open(plain)
    assert _masked(mediator, text, SlotKind.USER_TEXT, session="plain") == text


def test_a_tools_result_kept_while_the_gate_was_shut_is_read_once_it_opens():
    """A tool's result kept while its conversation's gate was shut, which never left (its request stopped), is read
    again once the conversation is shown a strict value: the gate opened with no mark made, and the result kept as it
    was checked to leave does not leave with the given code in clear."""
    mediator = _mediator(profile="balanced", projects=[ProjectEntry(path="/site", data="normal")])
    (code,) = _given(mediator, (CODE, CODE_FAKE))
    engine = mediator.engine
    engine.attach(engine.session("plain"), "/site")
    text = f"Paid {CODE} today."
    for _ in range(2):  # masked, then kept as it left
        assert _masked(mediator, text, SlotKind.TOOL_RESULT, session="plain", tool="Bash") == text
    engine.show(engine.session("plain"), [code.id])
    assert engine.last_step.step_open(engine.session("plain"))
    assert _masked(mediator, text, SlotKind.TOOL_RESULT, session="plain", tool="Bash") == f"Paid {CODE_FAKE} today."


def _reviewed(**settings: Any) -> tuple[Mediator, Session]:
    """A conversation of a project that masks no structure, its gate open (shown a code given back): a tool's result
    keeps a marked code in clear as masked, and the step writes its fake."""
    projects = [ProjectEntry(path="/site", data="normal")]
    mediator = _mediator(profile="balanced", projects=projects, **settings)
    (code,) = _given(mediator, (CODE, CODE_FAKE))
    engine = mediator.engine
    session = engine.session("reviewed")
    engine.attach(session, "/site")
    engine.show(session, [code.id])
    assert engine.last_step.step_open(session)
    return mediator, session


def test_a_reviewers_finding_and_a_live_approval_in_the_same_tools_result():
    """One tool's result holding a code given back, masked again from its original by the local reviewer with what it
    found (``remask``: a name), then by the Live Reviewer's approval (``apply_live``) with the value the person masked
    (a company), while another the reviewer found and the person let through (a value of the allow list) leaves in
    clear: the step reads it each time, the code written as its fake."""
    mediator, session = _reviewed(allow_values=["Ada Byron"])
    text = f"Ada Byron and Ottavio Brambilla paid {CODE} to Brambilla Holding."
    item = ReviewItem(0, text, SlotKind.TOOL_RESULT, "Bash", None, False, view_of(text, []), True, text)
    found = [Finding("Ottavio Brambilla", "person"), Finding("Ada Byron", "person")]
    reviewed = mediator.remask(session, item, found, MaskReport(), keep=False)
    assert reviewed.text.startswith("Ada Byron and ") and "Ottavio Brambilla" not in reviewed.text
    assert CODE not in reviewed.text and f" paid {CODE_FAKE} to Brambilla Holding." in reviewed.text
    extra = [f.extra() for f in found]
    waiting = LiveItem(0, text, SlotKind.TOOL_RESULT, "Bash", None, False, reviewed.text, extra=extra)
    decision = Decision(True, masks=[HumanMask(0, "Brambilla Holding", "org")])
    (done,) = mediator.apply_live(session, [waiting], decision, keep=False)
    assert done.text.startswith("Ada Byron and ") and "Ottavio Brambilla" not in done.text
    assert "Brambilla Holding" not in done.text and CODE not in done.text and f" paid {CODE_FAKE} to " in done.text


def test_a_mark_made_after_a_deciders_approval_withholds_the_tools_result():
    """A decider of the company approved a tool's result as masking gave it then (``Decision.version``); a value in it
    given back to an agent since (marked) changes what masking gives: it is withheld (``ApprovedChanged``) and waits
    again, never sent with that value in clear. Approved as masking gives it now, it leaves with the value's fake."""
    mediator, session = _reviewed()
    other = _learn(mediator.engine, "DATA", EntityClass.STRUCT, "BKR-4410-2981", "QTP-9921-0047")
    text = "Found BKR-4410-2981 in the ledger."
    item = LiveItem(0, text, SlotKind.TOOL_RESULT, "Bash", None, False, text)
    approved = batch_version(mediator._views_now(session, [item], False))
    assert mediator.engine.vault.mark([other.id]) == [other.id]
    with pytest.raises(ApprovedChanged):
        mediator.apply_live(session, [item], Decision(True, version=approved), keep=False)
    now = batch_version(mediator._views_now(session, [item], False))
    (done,) = mediator.apply_live(session, [item], Decision(True, version=now), keep=False)
    assert done.text == "Found QTP-9921-0047 in the ledger."


@pytest.mark.parametrize("protocol", ["chat", "anthropic"])
def test_a_history_sent_three_times_with_a_mark_between_keeps_its_bytes(protocol):
    """A person's text sent before, holding a value given back since, leaves as it left to the same provider: the
    first message does not change at each turn, and the provider's cache holds."""
    mediator = _mediator()
    code = _learn(mediator.engine, "DATA", EntityClass.STRUCT, CODE, CODE_FAKE)
    turns: list[Turn] = [("user", f"Status of {CODE}?")]
    first = _prepare(mediator, protocol, turns)
    mediator.record_left(first)
    mediator.engine.vault.mark([code.id])
    later = [*turns, ("said", "Paid."), ("user", "Thanks.")]
    second = _prepare(mediator, protocol, later)
    mediator.record_left(second)
    third = _prepare(mediator, protocol, [*later, ("said", "Welcome."), ("user", "Bye.")])
    body = lambda p: json.dumps(_messages(protocol, p)[:1])  # noqa: E731
    assert body(first) == body(second) == body(third)


def _messages(protocol: str, prepared: Prepared) -> list[Any]:
    sent = json.loads(prepared.body)
    return sent["messages"]


def test_a_kept_step_result_is_read_again_after_a_mark():
    """P16: what the step read of a model's text is kept with the marks' count; a mark made since has it read again."""
    mediator = _mediator()
    _given(mediator, (CODE, CODE_FAKE))
    other = _learn(mediator.engine, "DATA", EntityClass.STRUCT, "BKR-4410-2981", "QTP-9921-0047")
    text = f"Paid {CODE} and BKR-4410-2981."
    assert _masked(mediator, text, SlotKind.ASSISTANT_TEXT, from_model=True) == f"Paid {CODE_FAKE} and BKR-4410-2981."
    mediator.engine.vault.mark([other.id])
    assert _masked(mediator, text, SlotKind.ASSISTANT_TEXT, from_model=True) == (f"Paid {CODE_FAKE} and QTP-9921-0047.")


@pytest.mark.parametrize("json_mode", [False, True])
def test_a_kept_step_result_is_read_again_once_the_conversation_is_shown_more(json_mode):
    """What the step read of a model's text, or of its call's arguments, is kept with the conversation too: its
    integers and the rest are the conversation's, so one shown the entries after the first reading has them read again
    (the same text, the same session, the same marks)."""
    mediator = _mediator()
    integer, word = _given(mediator, ("2048", "7319"), ("pending", "qorvex"))
    session = mediator.engine.session("mine")
    if json_mode:
        text, kind = json.dumps({"rows": "2048", "status": "pending"}), SlotKind.TOOL_INPUT
    else:
        text, kind = "Status pending, 2048 rows.", SlotKind.ASSISTANT_TEXT

    def readings() -> list[str]:
        """The text masked anew (``_mask_new``: a document's values read at once) and as it left (its record)."""
        new = mediator._mask_new(text, kind, session, MaskReport(), True, None, None, json_mode, False, ())
        left = mediator.mask_value(text, kind, session, MaskReport(), from_model=True, json_mode=json_mode)
        return [new.text, left.text]

    for _ in range(2):  # the second time, each as it was read
        assert all("2048" in done and "pending" in done for done in readings())  # not the conversation's: they stay
    mediator.engine.show(session, [integer.id, word.id])
    for done in readings():
        if json_mode:
            assert json.loads(done) == {"rows": "7319", "status": "qorvex"}
        else:
            assert done == "Status qorvex, 7319 rows."


@pytest.mark.parametrize("json_mode", [False, True])
def test_an_amount_shown_after_a_first_reading_is_hidden_when_sent_again(json_mode):
    """An amount's entry (`4500.00`, marked an amount) is hit by a plain 4-digit token (`4500`, a JSON `4500`), which
    the step reads for the conversation's entries alone: a text read and kept while the conversation was not shown the
    amount, then sent again once it was, is read again and leaves the amount hidden (Task 10's re-review:
    ``LastStep.step_conversation`` counted the integers and the rest alone, and the kept "nothing written" stood). A JSON
    `4500.0` is an amount by its token, the vault's, hidden from the first reading (Task 11's review 1)."""
    mediator = _mediator()
    [amount] = _given(mediator, (AMOUNT, AMOUNT_FAKE))
    _given(mediator, ("BKR-4410-2981", "QTP-9921-0047"))
    session = mediator.engine.session("mine")
    if json_mode:
        text, kind = '{"total": 4500, "page": 1}', SlotKind.TOOL_INPUT
    else:
        text, kind = "I paid 4500 today.", SlotKind.ASSISTANT_TEXT

    def readings() -> list[str]:
        """The text masked anew (``_mask_new``) and as it left (its record), from the model."""
        new = mediator._mask_new(text, kind, session, MaskReport(), True, None, None, json_mode, False, ())
        left = mediator.mask_value(text, kind, session, MaskReport(), from_model=True, json_mode=json_mode)
        return [new.text, left.text]

    for _ in range(2):  # the second time, each as it was read and kept
        assert readings() == [text, text]  # not the conversation's: it stays
    mediator.engine.show(session, [amount.id])
    for done in readings():
        if json_mode:
            assert json.loads(done) == {"total": 9974.76, "page": 1}
            assert "4500" not in done
        else:
            assert done == f"I paid {AMOUNT_FAKE} today."


def _readings(monkeypatch: pytest.MonkeyPatch, mediator: Mediator) -> list[tuple[bool, bool]]:
    """Each reading the last step of masking makes from now on (``LastStep.given_back_many``): whether its request's calls
    put numbers back, and whether it read the marks (else it wrote the places a reading kept before, unread)."""
    seen: list[tuple[bool, bool]] = []
    engine = mediator.engine
    real = engine.last_step.given_back_many

    def counted(*args: Any, **options: Any) -> Any:
        seen.append((options["numbers_back"], options.get("read", True)))
        return real(*args, **options)

    monkeypatch.setattr(engine.last_step, "given_back_many", counted)
    return seen


@pytest.mark.parametrize("where", ["a text", "a document's values", "a document kept as it left"])
@pytest.mark.parametrize("written", [True, False], ids=["written", "nothing written"])
def test_a_reading_kept_for_one_word_on_numbers_is_never_reused_for_the_other(monkeypatch, where, written):
    """What the step read of a text (``Mediator._step``, its ``S`` key), of a document's values (``_step_values``, its
    ``V`` key) and of a document kept as it left (``_step_kept``, its ``K`` key) is kept by whether the request's calls
    put numbers back too (``Call.numbers_back``), which decides what the step hides of the numbers a client writes
    (design section 4's (*) rule): the same text read with the word yes, then no, is read twice, never kept from one for
    the other; asked again with yes, it is the first reading's."""
    from latet.engine.session import SlotResult
    from latet.state.protocols import Left

    mediator = _mediator()
    [code] = _given(mediator, (CODE, CODE_FAKE))
    session = mediator.engine.session("numbers")
    # Shown to it first: a reading for the word yes is named by the conversation's marked entries too, where the one
    # test of both sides reads a tool's numbers (``LastStep.step_conversation``), which the first reading's write would
    # move (its fake shown to the conversation), the third then read afresh for that alone.
    mediator.engine.show(session, [code.id])
    text = f"Invoice {CODE} is due." if written else "Nothing is due."
    document = json.dumps({"note": text})
    seen = _readings(monkeypatch, mediator)
    kind = SlotKind.TOOL_RESULT

    def read(numbers_back: bool) -> None:
        if where == "a text":
            mediator._step(
                SlotResult(text, [], True), kind, session, from_model=False, tool=None, path=None, field=None,
                number=False, typed=frozenset(), numbers_back=numbers_back,
            )  # fmt: skip
        elif where == "a document's values":
            mediator._step_values(
                {(text, "note", False): SlotResult(text, [], True)}, kind, session, from_model=False, tool=None,
                path=None, typed=frozenset(), numbers_back=numbers_back,
            )  # fmt: skip
        else:
            mediator._step_kept(Left(document, (), False), document, kind, session, False, None, None, frozenset(), numbers_back)  # fmt: skip

    for numbers_back in (True, False, True):
        read(numbers_back)
    assert [numbers_back for numbers_back, fresh in seen if fresh] == [True, False]
    # Asked with yes again: the first reading's places written unread, or nothing at all where it wrote none.
    assert seen[2:] == ([(True, False)] if written else [])


def test_a_text_that_leaves_as_it_left_is_asked_again_for_the_other_word_on_numbers(monkeypatch):
    """Whether a client's text sent before leaves as it left (``Mediator._leaves_as_it_left``) is kept by whether the
    request's calls put numbers back too: what the step writes in it (``_step_kept``) depends on that word, so a text
    checked for one is checked again for the other, never taken from the first's answer."""
    mediator = _mediator()
    _given(mediator, (CODE, CODE_FAKE))
    session = mediator.engine.session("numbers")
    text = "Nothing is due this week, as far as I can see."
    asked: list[bool] = []
    real = mediator._step_kept

    def counted(*args: Any) -> Any:
        asked.append(args[8])  # its ``numbers_back``
        return real(*args)

    def masked(numbers_back: bool) -> str:
        call = mediator.call(numbers_back=numbers_back, upstream="test")
        return mediator.mask_value(text, SlotKind.TOOL_RESULT, session, MaskReport(), call=call).text

    assert masked(True) == text  # new: kept as it left
    monkeypatch.setattr(mediator, "_step_kept", counted)
    for numbers_back in (False, True, False, True):
        assert masked(numbers_back) == text
    assert asked == [False, True]


def test_marked_common_numbers_leave_a_projects_files_as_they_are():
    """Review Focus 1 (``probe_r3_words``): a coding agent in a strict project whose vault marked `2048.00`, `8080`,
    `2024`, `active`, `base64` and `sha256`: its source files, `package.json` and test logs leave byte for byte, in a
    tool's result and in a person's paste."""
    mediator = _mediator()
    _given(
        mediator,
        ("2048.00", "6143.17"),
        ("8080", "3917"),
        ("2024", "5281"),
        ("active", "qorvex"),
        ("base64", "dsm450"),
        ("sha256", "kqt811"),
    )
    files = [
        json.dumps({"name": "app", "version": "1.0.0", "scripts": {"dev": "vite --port 8080"}, "year": 2024}),
        "import base64, hashlib\nport = 8080\ndigest = hashlib.sha256(base64.b64encode(data)).hexdigest()\n",
        "PASSED tests/test_api.py::test_limit_2048 in 2024 ms (active: 3)\n",
    ]
    for text in files:
        assert _masked(mediator, text, SlotKind.TOOL_RESULT, tool="Read") == text
        assert _masked(mediator, text, SlotKind.USER_TEXT) == text


def test_strict_off_with_marks_leaves_the_history_byte_for_byte():
    """A vault marked with `active`, `200`, `2024` and `8080`, a project without strict data mode, after a restart:
    the history leaves as the client sent it."""
    vault = Vault(ROOT_KEY)
    mediator = _mediator(profile="balanced", vault=vault)
    learnt = _given(mediator, ("active", "qorvex"), ("200", "517"), ("2024", "5281"), ("8080", "3917"))
    again = _mediator(
        profile="balanced", vault=Vault(ROOT_KEY, entities=vault.entities(), marked=[e.id for e in learnt])
    )
    turns: list[Turn] = [
        ("user", "Is the service active on 8080?"),
        ("said", "Yes: active since 2024, 200 OK on port 8080."),
        ("user", "Thanks."),
    ]
    for each in (mediator, again):
        sent = _prepare(each, "chat", turns)
        assert json.loads(sent.body)["messages"] == _body("chat", turns)["messages"]
