"""An amount the person types stays, and stays from there on (0.19.0's Task 7; design section 4, "An amount the person
types stays"): the agent asks "Invoice AFT-8659-3438 is 4500.00. Shall I pay it?", the person answers "Yes, pay half of
4500.00". Reckoned on the fake, the tool would pay half of another number with no report: the person's instruction
leaves as they wrote it, their code hidden, and the model's calls and texts after it keep the amount. What came before
the person's text does not change. A conversation that does not send its history (the Responses API's
`previous_response_id`, the Claude Code plugin) remembers it in its session. The probes were ``probe_r3_person`` and
``probe_r4_turns``."""

from __future__ import annotations

import json
import threading
from typing import Any

import pytest

from latet.bridge.api import Bridge
from latet.config import Config, IdentityConfig, Profile
from latet.engine.types import EntityClass, SlotKind
from latet.gateway.mediate import Mediator

from ..conftest import ROOT_KEY
from .test_conversation_loose import BEARER, GPT, OPENAI, PROTOCOLS
from .test_given_back import AMOUNT, AMOUNT_FAKE, CODE, CODE_FAKE, DOC, Turn, _mediator, _prepare
from .test_unmask_checked import _learn

OTHER = "7310.25"  # another marked amount


def _paying() -> Any:
    mediator = _mediator()
    code = _learn(mediator.engine, "DATA", EntityClass.STRUCT, CODE, CODE_FAKE)
    amount = _learn(mediator.engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE)
    assert mediator.engine.vault.mark([code.id, amount.id]) == [code.id, amount.id]
    return mediator


def _asked(answer: str) -> list[Turn]:
    """The agent read the invoice, asked, and the person answered ``answer``."""
    return [
        ("user", "Check the invoice."),
        ("call", ("invoice", "{}")),
        ("result", DOC),
        ("said", f"Invoice {CODE} is {AMOUNT}. Shall I pay it?"),
        ("user", answer),
    ]


def _sent(prepared: Any) -> str:
    return prepared.body.decode()


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_yes_pay_4500_for_a_code_gives_the_tool_4500(protocol):
    """The person's code is hidden, their amount is theirs: the model reads 4500.00 and calls with it, and the tool gets
    4500.00 (nothing to put back) and the code (its fake put back)."""
    mediator = _paying()
    sent = _sent(_prepare(mediator, protocol, _asked(f"Yes, pay {AMOUNT} for {CODE}.")))
    assert f"Yes, pay {AMOUNT} for {CODE_FAKE}." in sent and CODE not in sent
    assert f"Invoice {CODE_FAKE} is {AMOUNT_FAKE}." in sent  # what came before


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_half_of_4500_is_reckoned_on_the_real_amount(protocol):
    mediator = _paying()
    sent = _sent(_prepare(mediator, protocol, _asked(f"Yes, pay half of {AMOUNT}.")))
    assert f"Yes, pay half of {AMOUNT}." in sent


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_the_next_request_still_says_4500_in_the_call_and_the_tools_answer(protocol):
    """The model paid what the person said; at the next turn its call, the tool's answer and its text still say 4500.00:
    words it wrote, never the fake it did not write."""
    mediator = _paying()
    turns = [
        *_asked(f"Yes, pay {AMOUNT}."),
        ("call", ("pay", json.dumps({"invoice": CODE, "amount": AMOUNT}))),
        ("result", f"Paid {AMOUNT} for invoice {CODE}."),
        ("said", f"Done: {AMOUNT} paid."),
        ("user", "Thanks."),
    ]
    sent = _sent(_prepare(mediator, protocol, turns))
    assert f"Done: {AMOUNT} paid." in sent
    assert f"Paid {AMOUNT} for invoice {CODE_FAKE}." in sent
    assert CODE not in sent
    # The amount's fake only where it was before the person typed it: the tool's invoice and the model's question.
    assert sent.count(AMOUNT_FAKE) == 2 and sent.count(CODE_FAKE) == 4


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_what_came_before_the_typed_text_does_not_change(protocol):
    mediator = _paying()
    first = _sent(_prepare(mediator, protocol, _asked("Let me think.")))
    later = _sent(
        _prepare(mediator, protocol, [*_asked("Let me think."), ("said", "Sure."), ("user", f"Pay {AMOUNT}.")])
    )
    said = f"Invoice {CODE_FAKE} is {AMOUNT_FAKE}. Shall I pay it?"
    assert said in first and said in later
    assert f"Pay {AMOUNT}." in later


def test_the_responses_api_keeps_it_in_the_session():
    """A Responses request that continues a response by its id sends no history: the session remembers what the
    person typed, and the model's text sent with the next request keeps the amount."""
    mediator = _paying()
    first = _prepare(mediator, "responses", _asked(f"Yes, pay half of {AMOUNT}."))
    session = mediator.engine.session("session-id:one")
    assert session.typed == {mediator.engine.vault.by_original(AMOUNT).id}  # type: ignore[union-attr]
    mediator.engine.conversations.name("resp_1", session.key)
    said = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": f"Paying {AMOUNT}."}]}
    body = {"model": GPT, "previous_response_id": "resp_1", "input": [said]}
    later = mediator.prepare(OPENAI, "POST", "/openai/v1/responses", BEARER, json.dumps(body).encode())
    assert later.block_reason is None, later.block_reason
    assert f"Paying {AMOUNT}." in later.body.decode()
    assert first.body != later.body


def test_the_plugin_keeps_it_in_the_session():
    """The plugin sends each prompt alone: the prompt that types the amount sets it in the session, and a model's text
    the plugin masks later keeps it; another conversation's does not."""
    mediator = _paying()
    bridge = Bridge(mediator, "token")
    prompt = {"text": f"Yes, pay half of {AMOUNT} for {CODE}.", "kind": "user_text"}
    _, out, _, _, _ = bridge._mask({"session": "s1", "items": [prompt]})
    assert out[0]["text"] == f"Yes, pay half of {AMOUNT} for {CODE_FAKE}."
    said = {"text": f"Paying {AMOUNT}.", "kind": "assistant_text", "from_model": True}
    _, out, _, _, _ = bridge._mask({"session": "s1", "items": [said]})
    assert out[0]["text"] == f"Paying {AMOUNT}."
    _, out, _, _, _ = bridge._mask({"session": "s2", "items": [said]})
    assert out[0]["text"] == f"Paying {AMOUNT_FAKE}."


def test_a_forget_drops_a_typed_id_on_a_computer(tmp_path):
    """After a Forget nothing is kept: the ids a computer's conversations say the person typed lose the entries
    forgotten (``Runtime.forget`` and ``forget_all``, through ``LocalConversations.forgotten``), and what the last step
    read of a conversation drops the entities forgotten (``Engine.forgotten``)."""
    from latet.runtime import make_runtime

    config = Config(profile=Profile.MAX, ner="off", identity=IdentityConfig(enabled=False))
    rt = make_runtime(config, data=tmp_path / "data", config_file=tmp_path / "config.yaml", root_key=ROOT_KEY)
    try:
        mediator = Mediator(rt.built.engine, rt.built.verifier)
        engine = mediator.engine
        learnt = [
            engine.vault.intern("DATA", EntityClass.STRUCT, value, rule="strict:data")
            for value in (CODE, AMOUNT, OTHER)
        ]
        assert engine.vault.mark([e.id for e in learnt]) == [e.id for e in learnt]
        _prepare(mediator, "chat", _asked(f"Pay {AMOUNT}, then {OTHER}."))
        session = engine.session("session-id:one")
        code, amount, other = learnt
        assert session.typed == {amount.id, other.id}
        assert any(code.id in read.of for read in engine.last_step._step_reads.values())
        rt.forget(code.id)
        assert not any(code.id in read.of for read in engine.last_step._step_reads.values())
        assert session.typed == {amount.id, other.id}
        assert any(amount.id in kept[1] for kept in engine.last_step._typed_reads.values())
        rt.forget(amount.id)
        assert session.typed == {other.id}
        assert not any(amount.id in kept[1] for kept in engine.last_step._typed_reads.values())
        rt.forget_all([other.id])
        assert session.typed == frozenset()
    finally:
        rt.close()


def test_a_forget_as_a_request_keeps_what_the_person_typed_loses_neither():
    """A Forget takes an entry out of the ids a conversation's person typed in clear as a request of the conversation,
    in another thread, keeps those its person typed now: the entry stays out, and the request's own are kept."""
    mediator = _paying()
    engine = mediator.engine
    other = engine.vault.intern("DATA", EntityClass.STRUCT, OTHER, rule="strict:data")
    assert engine.vault.mark([other.id]) == [other.id]
    _prepare(mediator, "chat", _asked(f"Pay {AMOUNT}."))
    session = engine.session("session-id:one")
    amount = engine.vault.by_original(AMOUNT)
    assert amount is not None and session.typed == {amount.id}
    kept = threading.Event()
    slots = [(f"Then pay {OTHER}.", SlotKind.USER_TEXT, False)]
    request = threading.Thread(target=lambda: (mediator.typed_before(session, slots), kept.set()))

    class Typed(frozenset):
        """The conversation's typed ids, whose Forget lets the request run as it takes the entry out of them."""

        def __sub__(self, gone):
            request.start()
            kept.wait(0.5)  # done at once, unless the Forget's change holds the conversation meanwhile
            return frozenset(self) - gone

    session.typed = Typed(session.typed)
    engine.conversations.forgotten([amount.id])
    request.join()
    assert session.typed == {other.id}
