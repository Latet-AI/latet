"""The last step of masking on a JSON document's values (``Mediator._step_values``, 0.19.1's Task 2, the survey's R4):
which of them it reads, decided once for each kind of value (whether it is a number's place, whether a record gave its
bytes back) rather than value by value, and the key of what it read, fed to one keyed hash place by place. Two lists of
places never share a key, and the step reads the same values and writes the same as 0.19.0's filter and key read value
by value (``pipeline.READ_WHOLE``)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from hypothesis import HealthCheck, assume, example, given, settings
from hypothesis import strategies as st

from latet.engine import pipeline
from latet.engine.masker import MaskReport
from latet.engine.pipeline import Engine, SlotResult, WeighedLRU
from latet.engine.types import EntityClass, Policy, Replacement, SlotKind
from latet.gateway.mediate import Mediator

from .test_given_back import CODE, CODE_FAKE, _given, _mediator
from .test_given_back_speed import (
    _PIECES,
    _TOKENS,
    CALL_OPTIONS,
    CARD,
    CARD_FAKE,
    RESULT_OPTIONS,
    _gate_shut,
    _megabyte,
)
from .test_unmask_checked import PHONE, _learn

# --- two lists of places, two keys ------------------------------------------------------------------------------------


class _Keyed(Exception):
    """The key the step asked what it kept by (``Mediator._stepped_values``): it reads no further."""

    def __init__(self, key: bytes) -> None:
        super().__init__()
        self.key = key


class _Asked(WeighedLRU[bytes, Any]):
    """What the step kept, which answers its first question with the key it was asked by."""

    def __init__(self) -> None:
        super().__init__(1, lambda _: 0)

    def get(self, key: bytes) -> Any:
        raise _Keyed(key)


# A value's place as the step keys it: its field, whether it is a number's place, whether a record gave its bytes back,
# its text as masked, and where its replacements stand (start, end, the fake's length: ``_own_places``).
Place = tuple[str | None, bool, bool, str, tuple[tuple[int, int, int], ...]]

# The characters 0.19.0 framed a place's parts with (a length and `:`; a field's `|`; the replacements' `:` and `,`),
# and digits: lists of places whose parts join to one string unframed are many among them.
_CHARS = "a1:|,0"
_SPAN = st.tuples(st.integers(0, 12), st.integers(0, 12), st.integers(0, 12))
_PLACE = st.tuples(
    st.one_of(st.none(), st.text(_CHARS, max_size=3)), st.booleans(), st.booleans(),
    st.text(_CHARS, min_size=1, max_size=6), st.lists(_SPAN, max_size=2).map(tuple),
)  # fmt: skip
_PLACES = st.lists(_PLACE, min_size=1, max_size=4)

# Lists of places whose parts join to one string where only those named are written after their length: with none, a
# text holding the next place's field part, a replacement's place written in a text, a field holding a text; with all
# but one, a text whose length a replacement's place would end in, two texts read as one, a field holding a place.
_ALIKE: list[tuple[frozenset[str], list[Place], list[Place]]] = [
    (
        frozenset(),
        [(None, False, False, "ab", ()), (None, False, False, "c", ())],
        [(None, False, False, "ab|00c", ())],
    ),
    (frozenset(), [(None, False, False, "a", ((0, 1, 1),))], [(None, False, False, "0:1:1a", ())]),
    (frozenset(), [("a|00b", True, False, "t", ())], [("a", False, False, "b|10t", ())]),
    (frozenset({"field", "text"}), [(None, False, False, "0:01:a", ())], [(None, False, False, "a", ((6, 0, 0),))]),
    (
        frozenset({"field", "places"}),
        [(None, False, False, "a", ()), (None, False, False, "1", ())],
        [(None, False, False, "a3:|000:1", ())],
    ),
    (
        frozenset({"places", "text"}),
        [(None, False, False, "x", ()), (None, False, False, "y", ())],
        [("|000:1:x", False, False, "y", ())],
    ),
]


def _joined(places: list[Place], framed: frozenset[str]) -> str:
    """``places``' parts as 0.19.0 keyed them (its field and flags, its replacements' places, its text), joined, those
    named in ``framed`` each after its length."""

    def part(name: str, written: str) -> str:
        return f"{len(written)}:{written}" if name in framed else written

    return "".join(
        part("field", f"{field or ''}|{int(number)}{int(recalled)}")
        + part("places", ",".join(f"{s}:{e}:{n}" for s, e, n in spans))
        + part("text", text)
        for field, number, recalled, text, spans in places
    )


def _read(places: list[Place]) -> list[Place]:
    """``places`` as the step reads them: a field of no name is none (``masker.clear_fields`` reads a field by its
    name, and 0.19.0's key wrote none for both)."""
    return [(field or None, number, recalled, text, spans) for field, number, recalled, text, spans in places]


def _key(mediator: Mediator, places: list[Place]) -> bytes:
    """The key the step reads a model's call of ``places`` by, every place read (the step's gate open)."""
    values = {
        (f"value {at}", field, number): SlotResult(
            text,
            [
                Replacement(s, e, "", "x" * n, "DATA", EntityClass.STRUCT, "test", Policy.MASK, None)
                for s, e, n in spans
            ],
            False,
            recalled,
        )
        for at, (field, number, recalled, text, spans) in enumerate(places)
    }
    session = mediator.engine.session("keys")
    with pytest.raises(_Keyed) as asked:
        mediator._step_values(
            values, SlotKind.TOOL_INPUT, session, from_model=True, tool="lookup", path=None, typed=frozenset(),
            numbers_back=False,
        )  # fmt: skip
    return asked.value.key


def test_two_lists_of_places_never_share_a_key():
    """The key of what the step read of a document (``_step_values``) is one keyed hash of its places, each part after
    its length: two different lists of places never share one, over random lists of fields, numbers' places, recalled
    texts, replacements and texts of the framing's own characters, and over lists whose parts join to one string where
    none or one of them is written with no length before it (a text holding the next place's field part, a
    replacement's place written in a text, two texts read as one)."""
    for framed, first, second in _ALIKE:
        assert _joined(first, framed) == _joined(second, framed) and _read(first) != _read(second)
    mediator = _mediator()
    _given(mediator, (CODE, CODE_FAKE))
    mediator._stepped_values = _Asked()
    assert mediator.engine.step_open(mediator.engine.session("keys"))

    @settings(max_examples=300, deadline=None, derandomize=True, database=None,
              suppress_health_check=[HealthCheck.too_slow])  # fmt: skip
    @example(*_ALIKE[0][1:])
    @example(*_ALIKE[1][1:])
    @example(*_ALIKE[2][1:])
    @example(*_ALIKE[3][1:])
    @example(*_ALIKE[4][1:])
    @example(*_ALIKE[5][1:])
    @given(_PLACES, _PLACES)
    def check(first: list[Place], second: list[Place]) -> None:
        assume(_read(first) != _read(second))
        assert _key(mediator, first) != _key(mediator, second)

    try:
        check()
    finally:
        mediator.close()


# --- the values the step reads, bucketed and value by value -----------------------------------------------------------


def _reading(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Each reading of the step's values (``Engine.given_back_many``): each value as read (its text, replacements and
    whether a record gave it back, its field, whether it is a number's place), and what it was read with before."""
    reads: list[Any] = []
    real = Engine.given_back_many

    def noted(self: Engine, texts: Any, *args: Any, **kwargs: Any) -> Any:
        values = [(result.text, result.replacements, result.recalled, field, number) for result, field, number in texts]
        reads.append((values, kwargs.get("chosen"), kwargs.get("read")))
        return real(self, texts, *args, **kwargs)

    monkeypatch.setattr(Engine, "given_back_many", noted)
    return reads


def test_the_step_reads_the_same_values_bucketed(monkeypatch):
    """The step on the 1.1 MB result of ``test_the_step_on_a_megabyte_stays_under_its_ceiling`` (20,000 values, most of
    them numbers a rule wrote whole), cold and then with what it kept: the values it reads, in their order, what it
    writes in each, and what it keeps and by which key are those 0.19.0's filter and key value by value give
    (``READ_WHOLE``)."""
    mediator, result = _megabyte()
    asked: list[tuple[Any, ...]] = []  # each reading of the result's values: what the step was given
    real = Mediator._step_values

    def noted(self: Mediator, values: Any, *args: Any, **kwargs: Any) -> Any:
        asked.append((values, args, kwargs))
        return real(self, values, *args, **kwargs)

    session = mediator.engine.session("bucketed")
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(Mediator, "_step_values", noted)
            mediator._mask_new(result, SlotKind.TOOL_RESULT, session, MaskReport(), False, None, "prices", True, False,
                               (), numbers_back=True)  # fmt: skip
        reads = _reading(monkeypatch)

        def stepped(whole: bool) -> tuple[list[Any], list[Any], list[Any]]:
            # The same values given to the step again, cold and then with what it kept.
            mediator._stepped_values.discard_if()
            reads.clear()
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(pipeline, "READ_WHOLE", whole)
                done = [real(mediator, values, *args, **kwargs) for values, args, kwargs in asked for _ in range(2)]
            kept = mediator._stepped_values.values()
            return done, list(reads), list(zip(mediator._stepped_values.drop_if(), kept, strict=True))

        whole = stepped(True)
        bucketed = stepped(False)
    finally:
        mediator.close()
    assert asked and sum(len(values) for values, _, _ in whole[1]) > 5_000  # the values read: most are not
    assert bucketed == whole


def _marked(gate: str) -> Mediator:
    """A mediator whose vault marks a phone, a card and a code: its step's gate shut (a project without strict data
    mode) or open (strict data mode: every kind read)."""
    if gate == "shut":
        return _gate_shut()[0]
    mediator = _mediator()
    engine = mediator.engine
    learnt = [
        _learn(engine, "DATA", EntityClass.STRUCT, CODE, CODE_FAKE),
        _learn(engine, "PHONE", EntityClass.PII, PHONE, "+39 348 8641092"),
        _learn(engine, "CREDIT_CARD", EntityClass.PII, CARD, CARD_FAKE),
    ]
    engine.vault.mark([entity.id for entity in learnt])
    assert engine.step_open(engine.session("open"))
    return mediator


@pytest.mark.parametrize("gate", ["shut", "open"])
def test_a_documents_values_are_read_the_same_bucketed(monkeypatch, gate):
    """Over random documents of a phone's, a card's and a code's forms, escapes, short numbers and words, numbers
    written as integers or with an exponent: a model's call and a client's tool results whose numbers the one test of
    both sides reads, new and then kept, the step's gate shut (a phone's or a card's digits alone read, where a value
    may hold them) and open (a rule's numbers written whole, which it never reads). The texts that leave and the values
    the step reads are those 0.19.0's filter and key value by value give (``READ_WHOLE``)."""
    reads = _reading(monkeypatch)
    numbers_read: list[bool] = []  # of each example, whether the step read a number's place

    @settings(max_examples=40, deadline=None, derandomize=True, database=None,
              suppress_health_check=[HealthCheck.too_slow])  # fmt: skip
    @given(st.lists(st.sampled_from(_PIECES), max_size=8), _TOKENS, _TOKENS)
    def check(pieces: list[str], a: str, b: str) -> None:
        text = json.dumps("".join(pieces))
        slots: list[tuple[str, SlotKind, dict[str, Any]]] = [
            (f'{{"to": {text}, "n": {a}, "page": {b}}}', SlotKind.TOOL_INPUT, CALL_OPTIONS),
            (f'{{"rows": [{{"note": {text}, "id": {a}, "total": {b}}}]}}', SlotKind.TOOL_RESULT, RESULT_OPTIONS),
            (f'{{"output": {json.dumps(f"[{a}, {b}]")}}}', SlotKind.TOOL_RESULT, RESULT_OPTIONS),
        ]
        mediator = _marked(gate)

        def masked(name: str, whole: bool) -> tuple[list[str], list[Any]]:
            reads.clear()
            session = mediator.engine.session(name)
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(pipeline, "READ_WHOLE", whole)
                texts = [
                    mediator.mask_value(value, kind, session, MaskReport(), **options).text
                    for _ in range(2)  # new, then kept
                    for value, kind, options in slots
                ]
            return texts, list(reads)

        try:
            masked("warm", False)  # what the detectors learn from the texts, learnt before either reading
            whole = masked("whole", True)
            bucketed = masked("bucketed", False)
        finally:
            mediator.close()
        assert bucketed == whole
        numbers_read.append(any(number for values, _, _ in whole[1] for *_, number in values))

    check()
    assert any(numbers_read)
