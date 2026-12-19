"""A conversation's rest read in the time of its text (0.19.0's security review, Minor 7): the rest (a word, a short
number, a date given back) is looked for among a conversation's ids alone, each value over the whole text one after
another, so that 4,000 of them over a model's text of 536 KB took 1.06 s. Past ``REST_ONE_BY_ONE`` values the text's
places where one may begin are read once and each looked up: the time follows the text, and what is found is what
looking for each value found."""

from __future__ import annotations

import time

import pytest

from latet.engine import marks as marks_module
from latet.engine.loose import number_readings
from latet.engine.marks import _OTHER, Marked, Marks, Wanted, _alone, _folded, _number_goes_on, _read

from ..collected import as_a_server_is


def _the_rest_before(self: Marks, view: str, folded: str, ids: frozenset[str]) -> list[tuple[int, int, str, str]]:
    """``Marks._the_rest`` as 0.19.0's Task 16 left it (each value over the whole text): the reference."""
    hits = []
    for entity_id in ids:
        record = self._records.get(entity_id)
        if record is None or record[0] != _OTHER:
            continue
        value = _read(entity_id, record).keys[0]
        term = _folded(value)
        number = bool(number_readings(value))
        at = folded.find(term) if term else -1
        while at >= 0:
            end = at + len(term)
            if _alone(view, at, end) and not (number and _number_goes_on(view, at, end)):
                hits.append((at, end, entity_id, "other"))
            at = folded.find(term, at + 1)
    return hits


def _rest(values: list[str]) -> tuple[Marks, frozenset[str]]:
    found = [Marked(f"r{k}", "other", f"fake{k}", (value,)) for k, value in enumerate(values)]
    return Marks().plus(found), frozenset(f.entity_id for f in found)


_LINE = "Step 1 of 12: the order 345 shipped on 2024-03-14 to Lyon, 7 boxes, 12 kg, status pending.\n"


def _timed(values: list[str], text: str) -> tuple[float, int]:
    marks, ids = _rest(values)
    with as_a_server_is():
        began = time.perf_counter()
        hits = marks.find(text, Wanted(frozenset({"other"}), ids))
        return time.perf_counter() - began, len(hits)


@pytest.mark.timing
def test_many_values_of_the_rest_are_read_in_the_time_of_the_text():
    """20,000 values of a conversation's rest over a model's text of 2 MB within three times 2,000 of them over the same
    text and a quarter of a second, the hits of the values the text holds the same."""
    text = _LINE * 23_000  # about 2 MB
    held = ["pending", "Lyon", "345", "2024-03-14"]
    few, found_few = _timed(held + [f"zq{k}x" for k in range(2_000)], text)
    many, found_many = _timed(held + [f"zq{k}x" for k in range(20_000)], text)
    assert found_few == found_many == 4 * 23_000
    assert many <= 3 * few + 0.25, f"20,000 values took {many:.2f} s, 2,000 {few:.2f} s"


_VALUES = (
    "pending", "Pending", "PENDING", "on hold", "200", "1", "12", "7", "2024-03-14", "14-03-2024", "192.168.1.10",
    "a_b", "-x", "#ops", "(a)", "x-1", "café", "cafe\N{COMBINING ACUTE ACCENT}", "straße", "İstanbul", "ΣΟΦΙΑ",
    "lyon", "-", ".5", "1 200", "ok", "o", "_", "x", "über-ich", "line\nend",
)  # fmt: skip
_TOKENS = (
    *_VALUES, "pendings", "xpending", "1200", "1,200", "200.5", "2024-03-140", "Lyon's", "a_bc", "--x", "##ops",
    "CAFÉ", "Istanbul", "σοφια", "σοφιας", " ", ", ", "\n", "-", "_", ".", "(", ")", "é",
)  # fmt: skip


def test_the_rest_read_at_its_places_finds_what_looking_for_each_value_found(monkeypatch):
    """Over random texts and values of the rest (words in any case, a value in another case, numbers inside longer
    ones, dates, an address, values that begin or end with a sign, an underscore, combining accents, a value whose
    letters fold to more than one), ``find`` gives what looking for each value over the text gave (``_the_rest_before``),
    one by one and at the text's places alike."""
    from hypothesis import HealthCheck, given, settings
    from hypothesis import strategies as st

    @settings(max_examples=800, deadline=None, derandomize=True, database=None,
              suppress_health_check=[HealthCheck.function_scoped_fixture])  # fmt: skip
    @given(
        st.lists(st.sampled_from(_VALUES), unique=True, min_size=1, max_size=12),
        st.lists(st.sampled_from(_TOKENS), max_size=30),
        st.booleans(),
    )
    def check(values, tokens, by_places):
        marks, ids = _rest(values)
        text = "".join(tokens)
        wanted = Wanted(frozenset({"other"}), ids)
        with monkeypatch.context() as patch:
            patch.setattr(marks_module, "REST_ONE_BY_ONE", 0 if by_places else 1_000)
            now = marks.find(text, wanted)
            patch.setattr(Marks, "_the_rest", _the_rest_before)
            assert marks.find(text, wanted) == now

    check()


def test_past_the_bound_the_values_are_not_looked_for_one_by_one(monkeypatch):
    """Past ``REST_ONE_BY_ONE`` values no value is looked for over the whole text; up to it, each is."""
    looked: list[int] = []
    real = marks_module._rest_found

    def counted(folded, terms):
        looked.append(len(terms))
        return real(folded, terms)

    monkeypatch.setattr(marks_module, "_rest_found", counted)
    for count in (marks_module.REST_ONE_BY_ONE, marks_module.REST_ONE_BY_ONE + 1):
        marks, ids = _rest([f"w{k}" for k in range(count)])
        assert [hit.entity_id for hit in marks.find("w0 and w1", Wanted(frozenset({"other"}), ids))] == ["r0", "r1"]
    assert looked == [marks_module.REST_ONE_BY_ONE]
