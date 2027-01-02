"""A conversation that lost entries and was shown others as many (0.19.0's security review, carried 264): what the step
read of a model's text is kept under the conversation's marked entries (``LastStep.step_conversation``), which counted
them. A conversation let go from memory (``LocalConversations``' LRU, a record Valkey lost, a Forget that takes its
entries out), then shown another marked value, held as many marked entries as before: the reading kept while it held
the first (nothing written) was used for a text that holds the second's integer, which left in clear. The entries are
now named by what they are, not by how many."""

from __future__ import annotations

import json

import pytest

from latet.engine.masker import MaskReport
from latet.engine.types import EntityClass, SlotKind

from .test_given_back import AMOUNT, AMOUNT_FAKE, _given, _mediator
from .test_unmask_checked import _learn

OTHER, OTHER_FAKE = "7300.00", "2861.39"  # another amount: its integer `7300` is read for the conversation's entries


@pytest.mark.parametrize("json_mode", [False, True])
def test_a_conversation_let_go_and_shown_another_amount_reads_the_text_again(json_mode):
    """A conversation shown one amount reads a model's text holding another's integer and writes nothing (not its
    entry); let go from memory, then shown the other amount alone (as many marked entries), the same text is read again
    and leaves the other amount hidden."""
    mediator = _mediator()
    [amount, other] = _given(mediator, (AMOUNT, AMOUNT_FAKE), (OTHER, OTHER_FAKE))
    engine = mediator.engine
    if json_mode:
        text, kind = '{"total": 7300, "page": 1}', SlotKind.TOOL_INPUT
    else:
        text, kind = "I paid 7300 today.", SlotKind.ASSISTANT_TEXT

    def readings() -> list[str]:
        session = engine.session("mine")
        new = mediator._mask_new(text, kind, session, MaskReport(), True, None, None, json_mode, False, ())
        left = mediator.mask_value(text, kind, session, MaskReport(), from_model=True, json_mode=json_mode)
        return [new.text, left.text]

    engine.show(engine.session("mine"), [amount.id])
    assert readings() == [text, text]  # not the conversation's: it stays
    engine.conversations._sessions.discard("mine")  # let go from memory: made anew at its next request
    engine.show(engine.session("mine"), [other.id])
    for done in readings():
        if json_mode:
            assert json.loads(done) == {"total": float(OTHER_FAKE), "page": 1}
        else:
            assert done == f"I paid {OTHER_FAKE} today."


def test_the_name_of_a_conversations_marked_entries_is_what_they_are():
    """The name ``step_conversation`` gives a conversation's marked entries changes where they are others as many (the
    conversation let go and made anew, or its entries taken out where it stands, ``Session.drop``), and stays where they
    are the same (made anew with the same entries: what was read of it is used again)."""
    mediator = _mediator()
    engine = mediator.engine
    [a, b] = _given(mediator, (AMOUNT, AMOUNT_FAKE), (OTHER, OTHER_FAKE))
    plain = _learn(engine, "DATA", EntityClass.STRUCT, "ORD-2291-7740", "QWE-1182-6620")  # never marked
    session = engine.session("mine")
    session.add([a.id, plain.id])
    first = engine.last_step.step_conversation(session)
    engine.conversations._sessions.discard("mine")
    again = engine.session("mine")
    again.add([a.id])
    assert engine.last_step.step_conversation(again) == first  # the same marked entries, the same name
    engine.conversations._sessions.discard("mine")
    other = engine.session("mine")
    other.add([b.id, plain.id])
    assert engine.last_step.step_conversation(other) != first
    # Taken out where it stands, then shown the first again: as many entries, as many marked.
    other.drop([b.id])
    other.add([a.id])
    assert engine.last_step.step_conversation(other) == first
    other.drop([a.id])
    other.add([b.id])
    assert engine.last_step.step_conversation(other) != first
