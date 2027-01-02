"""The marks and their count, published in order (0.19.0's Task 16, fix round 2): the last step keeps what it read of a
text under the marks' count it read first (``Vault.marks_count``: K, S, V, the conversation's reads), so the count must
move only once the marks it names are held (``Vault.marks``), and a reader must read the count before the marks. A
reading made by another thread while a mark is being held (the reading ahead on the engine's thread while an answer's
marks are written on the marks' thread; another conversation's request on a server) is made here on the same thread,
at the point it would fall, with no sleep: kept under the count it read, it never stands for the marks after the mark,
and the text is read again, its value given back written as its fake."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from typing import Any

import pytest

from latet.engine.last_step import LastStep
from latet.engine.marks import Marked, Marks
from latet.engine.types import EntityClass, SlotKind

from .test_given_back import _given, _masked, _mediator
from .test_given_back_speed import ZERO_PHONE, ZERO_PHONE_FAKE, _gate_shut, _learn, _read_kept

PHONE_DIGITS, FAKE_DIGITS = "3389140200", "3136976854"  # the zero phone's national number, and its fake's


def _document(rows: int) -> str:
    """A tool's result holding the zero phone as a JSON number, its rows making it long (``KEYED_BEFORE_PARSED``) or
    short."""
    return json.dumps({"phone": int(PHONE_DIGITS), "rows": [{"ref": f"pallet {k}", "qty": k} for k in range(rows)]})


PROSE = f"Call {PHONE_DIGITS} about the pallet."  # read as one text (``Mediator._step``, its key S)
# The phone in a string of a document: a place V keys (a number holding no marked value is dropped before the key).
NOTED = json.dumps({"note": PROSE, "rows": [{"ref": "pallet 1", "qty": 1}]})


def _inside_mark(vault: Any, read: Callable[[], object]) -> None:
    """``read`` made inside ``Vault.mark``, at both ends of the holding of its readings (``_marks_read``): before them
    and after them, as another thread's reading may fall there."""
    real = vault._marks_read

    def holding(readings: list[Marked]) -> None:
        read()
        real(readings)
        read()

    vault._marks_read = holding


def _given_back(text: str) -> bool:
    return text is not None and PHONE_DIGITS not in text and FAKE_DIGITS in text


@pytest.mark.parametrize(
    ("marked_before", "text", "kept_dropped"),
    [
        (False, _document(300), False),  # the vault's first phone: K's exit (``_may_be_read``), asked before parsed
        (True, _document(300), False),  # a later phone, a long document: K, at the end of its reading by value
        (True, _document(2), False),  # a later phone, a short document: K asked after ``_may_be_read``
        (True, NOTED, True),  # a later phone in a string, K dropped: V (``_step_values``) answers
        (True, PROSE, False),  # a later phone, a text read as one: S (``_step``)
    ],
    ids=["first-K-exit", "later-K-long", "later-K-short", "later-V", "later-S"],
)
def test_a_reading_made_while_a_phone_is_marked_never_stands_for_the_marks_after(marked_before, text, kept_dropped):
    """A kept tool's text read while the zero phone is being marked (before its reading is held, and after), then read
    again once the mark is done: its digits are written as the phone's fake, as a reading made after the mark alone
    writes them."""
    mediator, session = _gate_shut(digits=marked_before)
    try:
        engine = mediator.engine
        zero = _learn(engine, "PHONE", EntityClass.PII, ZERO_PHONE, ZERO_PHONE_FAKE)
        vault = engine.vault
        assert _read_kept(mediator, session, text) is None or marked_before  # nothing the step writes yet
        _inside_mark(vault, lambda: _read_kept(mediator, session, text))
        assert vault.mark([zero.id]) == [zero.id]
        del vault._marks_read
        if kept_dropped:
            mediator._stepped.discard_if()
        after = _read_kept(mediator, session, text)
        assert after is not None and _given_back(after), after
    finally:
        mediator.close()


def test_a_reading_made_while_another_instances_marks_are_held_never_stands_for_them(monkeypatch):
    """The same with the marks another instance committed, read at a refresh (``Vault.marks_caught_up``): a reading
    made while their readings are added (``Marks.plus``, under the vault's lock, which a reader takes no part of) is
    kept under the count it read, and the text is read again after."""
    mediator, session = _gate_shut(digits=False)
    try:
        engine = mediator.engine
        zero = _learn(engine, "PHONE", EntityClass.PII, ZERO_PHONE, ZERO_PHONE_FAKE)
        text = _document(300)
        assert _read_kept(mediator, session, text) is None
        real = Marks.plus
        made: list[bool] = []

        def plus(self: Marks, marked: Iterable[Marked]) -> Marks:
            marked = list(marked)
            if not made and any(found.entity_id == zero.id for found in marked):
                made.append(True)
                _read_kept(mediator, session, text)
            return real(self, marked)

        monkeypatch.setattr(Marks, "plus", plus)
        engine.vault.marks_caught_up(lambda read: (read + 1, [zero.id], False))
        monkeypatch.undo()
        assert made and engine.vault.is_marked(zero.id)
        after = _read_kept(mediator, session, text)
        assert after is not None and _given_back(after), after
    finally:
        mediator.close()


def test_the_count_moves_again_once_a_forgets_readings_are_dropped():
    """A Forget of a marked entry drops its mark at once (the count moves) and its reading at the Forget's end
    (``Vault.forgetting``): the count moves again then, so that nothing read in between, with the reading still held,
    is kept under the count the marks have after it."""
    mediator, _ = _gate_shut(digits=True)
    try:
        vault = mediator.engine.vault
        zero = _learn(mediator.engine, "PHONE", EntityClass.PII, ZERO_PHONE, ZERO_PHONE_FAKE)
        assert vault.mark([zero.id]) == [zero.id]
        before = vault.marks_count
        with vault.forgetting():
            vault.forget(zero.id)
            during = vault.marks_count
            assert during > before and zero.id in vault.marks  # its reading held until the Forget's end
        assert zero.id not in vault.marks
        assert vault.marks_count > during
    finally:
        mediator.close()


def test_a_mark_read_before_its_entry_is_learnt_moves_the_count_once_its_reading_is_held():
    """A mark another instance committed of an entry this vault does not hold yet (``marks_caught_up``: kept by its
    id, with no reading) has its reading held once the entry is learnt (``Vault._marks_read_anew``): the count moves
    then, so that a text read before, when nothing of it was marked here, is read again, the value written as its
    fake."""
    mediator, session = _gate_shut(digits=True)
    try:
        engine = mediator.engine
        vault = engine.vault
        zero_id = vault.entity_id("PHONE", ZERO_PHONE)
        vault.marks_caught_up(lambda read: (read + 1, [zero_id], False))
        assert vault.is_marked(zero_id) and zero_id not in vault.marks
        for text in (_document(300), _document(2), NOTED, PROSE):
            assert _read_kept(mediator, session, text) is None  # the phone known to nobody here
        zero = _learn(engine, "PHONE", EntityClass.PII, ZERO_PHONE, ZERO_PHONE_FAKE)
        assert zero.id == zero_id and zero.id in vault.marks
        for text in (_document(300), _document(2), NOTED, PROSE):
            after = _read_kept(mediator, session, text)
            assert after is not None and _given_back(after), (text[:40], after)
    finally:
        mediator.close()


def test_the_conversations_reads_are_kept_under_the_count_read_before_the_marks(monkeypatch):
    """A model's text read for the rest of the conversation's values (``LastStep._conversation_reads``, kept by the
    marks' count): a word the conversation was shown, marked while the step reads (after it took the marks, before it
    reads the conversation), is hidden when the text is read again."""
    mediator = _mediator()
    try:
        engine = mediator.engine
        (integer,) = _given(mediator, ("2048", "7319"))
        word = _learn(engine, "DATA", EntityClass.STRUCT, "pending", "qorvex")
        engine.show(engine.session("mine"), [integer.id, word.id])
        real = LastStep._conversation_reads
        made: list[bool] = []

        def reads(self: LastStep, *args: Any, **kwargs: Any) -> Any:
            if not made:
                made.append(True)
                assert engine.vault.mark([word.id]) == [word.id]
            return real(self, *args, **kwargs)

        monkeypatch.setattr(LastStep, "_conversation_reads", reads)
        text = "Status pending, 2048 rows."
        _masked(mediator, text, SlotKind.ASSISTANT_TEXT, from_model=True, session="mine")
        assert made
        assert _masked(mediator, text, SlotKind.ASSISTANT_TEXT, from_model=True, session="mine") == (
            "Status qorvex, 7319 rows."
        )
    finally:
        mediator.close()
