"""A phrase that reads as a code too (0.19.0's security review, carried 119): `Pier 7 Dock 448219` is a phrase (a blank
and 16 characters), found as written in any case by the automata, never by its loose key. Given back by a restore that
regrouped it (`PIER7DOCK448219`, as a model regrouped its fake), it came back in that layout and left in clear. Such a
value is now found by its loose key too, where that key holds ``PHRASE_LOOSE_DIGITS`` digits or more, and its fake is
written in the place's layout."""

from __future__ import annotations

import pytest

from latet.engine.marks import PHRASE_LOOSE_DIGITS, Marks, marked
from latet.engine.masker import MaskReport
from latet.engine.types import SlotKind

from .test_given_back import _given, _mediator
from .test_marks_readings import _entry, _found

PHRASE, PHRASE_FAKE = "Pier 7 Dock 448219", "Kxbq 3 Zqkx 912345"  # 7 digits in its loose key
FEW = "Bay of Biscay dock 3456"  # a phrase that reads as a code, 4 digits in its loose key


@pytest.mark.parametrize("compiled", [False, True], ids=["by-find", "compiled"])
def test_a_phrase_that_reads_as_a_code_is_found_regrouped(compiled):
    """Found as written once (the automata's hit and the loose key's are one), and regrouped, in any case, by its loose
    key; never inside a longer word. One whose loose key holds fewer digits is found as written alone."""
    entries = [_entry(PHRASE, fake=PHRASE_FAKE), _entry(FEW)]
    readings = [marked(entry) for entry in entries]
    assert [(found.kind, found.keys) for found in readings if found is not None] == [
        ("phrase", (PHRASE, "pier7dock448219")),  # 7 digits: at least PHRASE_LOOSE_DIGITS
        ("phrase", (FEW,)),
    ]
    assert PHRASE_LOOSE_DIGITS == 6
    marks = Marks().plus([found for found in readings if found is not None])
    marks = marks.compiled() if compiled else marks
    assert _found(marks, f"Berth {PHRASE} is free.") == [(PHRASE, "phrase", PHRASE)]
    assert _found(marks, "Berth PIER7DOCK448219, then pier-7-dock 448219.") == [
        ("PIER7DOCK448219", "phrase", PHRASE),
        ("pier-7-dock 448219", "phrase", PHRASE),
    ]
    assert _found(marks, "xPIER7DOCK448219 and PIER7DOCK4482190") == []
    assert _found(marks, f"{FEW} and BAYOFBISCAYDOCK3456") == [(FEW, "phrase", FEW)]


@pytest.mark.parametrize(
    ("text", "written"),
    [
        ("Berth PIER7DOCK448219 is free.", "Berth KXBQ3ZQKX912345 is free."),
        ("Berth pier-7-dock-448219 is free.", "Berth kxbq-3-zqkx-912345 is free."),
        (f"Berth {PHRASE} is free.", f"Berth {PHRASE_FAKE} is free."),
    ],
    ids=["regrouped", "joined", "as-written"],
)
def test_a_phrase_given_back_regrouped_leaves_as_its_fake(text, written):
    """A model's text that holds the phrase given back, regrouped as a restore wrote it, leaves with its fake laid out
    as the place is, never in clear."""
    mediator = _mediator()
    _given(mediator, (PHRASE, PHRASE_FAKE))
    session = mediator.engine.session("mine")
    new = mediator._mask_new(text, SlotKind.ASSISTANT_TEXT, session, MaskReport(), True, None, None, False, False, ())
    left = mediator.mask_value(text, SlotKind.ASSISTANT_TEXT, session, MaskReport(), from_model=True)
    assert [new.text, left.text] == [written, written]
