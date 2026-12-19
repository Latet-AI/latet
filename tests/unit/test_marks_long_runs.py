"""A long line of numbers read for the marks (0.19.0's security review, Important 1): a run of digits is digits joined by
at most two characters that are not letters or a line's end, so a line of figures joined by blanks or commas is one
run (`4500 4500 ...`, `[4500.12, 4501.13, ...]`, a CSV row). Each of its windows that names a marked value used to list
the whole run's pieces and walk every number of it again: a 40 KB line held the engine's thread 99 s. Now each run's
pieces and numbers are listed once, and an entry's numbers read once in a run: the time grows with the text, and what is
found is what was found before."""

from __future__ import annotations

import threading
import time

import pytest

from latet.engine import marks as marks_module
from latet.engine.marks import (
    _FOUND_FOR,
    _KINDS,
    _PIECE,
    _READ_ALL,
    Marked,
    Marks,
    Wanted,
    _code_at,
    _each,
    _lookups,
    _numbers,
    _read,
    marked,
)
from latet.engine.types import EntityClass
from latet.engine.vault import Entity

from ..collected import as_a_server_is

MODEL = Wanted(frozenset({"code", "phrase", "amount", "integer", "digits"}), None)  # a model's text, the vault's
PERSON = Wanted(frozenset({"code", "phrase"}), None)  # a person's text
TOOL = Wanted(frozenset({"code", "phrase", "digits", "amount"}), None)  # a tool's result, its history unread
KINDS = {"model": MODEL, "person": PERSON, "tool": TOOL}


def _one_line_within(marks: Marks, line: str, lines: str, wanted: Wanted) -> tuple[int, int]:
    """``line`` (one line) read within ten times the time of ``lines`` (the same numbers, one a line) and half a second,
    what the process held before set aside (``as_a_server_is``): the bound follows the computer that runs it. The hits
    of each, counted."""
    with as_a_server_is():
        began = time.perf_counter()
        each = marks.find(lines, wanted)
        bound = 10 * (time.perf_counter() - began) + 0.5
        found: list[int] = []
        # On a thread of its own, so that a reading that does not end in time fails the test instead of holding it.
        reading = threading.Thread(target=lambda: found.append(len(marks.find(line, wanted))), daemon=True)
        reading.start()
        reading.join(bound)
    assert found, f"one line not read within {bound:.2f} s, ten times one number a line and half a second"
    return found[0], len(each)


@pytest.mark.timing
@pytest.mark.parametrize("asked", list(KINDS))
@pytest.mark.parametrize(
    ("count", "joined"), [(8_000, " "), (20_000, " "), (8_000, ", ")], ids=["40KB", "20000", "commas"]
)
def test_one_marked_amount_repeated_on_one_line_is_read_in_linear_time(asked, count, joined):
    """`4500` repeated on one line (8,000 times: 40 KB; 20,000 times), `4500.00` marked and a code beside it, read for
    a model's, a person's and a tool's kinds: within ten times the same numbers one a line, the same hits."""
    marks = Marks().plus(
        [
            Marked("e-amount", "amount", "2145.1", ("4500",)),
            Marked("e-code", "code", "KRW-2291-7406", ("AFT-8659-3438",)),
        ]
    )
    tokens = ["4500"] * count
    hits, each = _one_line_within(marks, joined.join(tokens), "\n".join(tokens), KINDS[asked])
    assert hits == each == (count if asked == "model" else 0)


@pytest.mark.timing
def test_distinct_marked_amounts_on_one_line_are_read_in_linear_time():
    """4,000 amounts on one line (`[4500.12, 4501.13, ...]`), every one marked: within ten times one a line."""
    values = [f"{4500 + k}.{(k * 7) % 100:02d}" for k in range(4_000)]
    marks = Marks().plus(
        Marked(f"e{k}", "amount", f"{9100 + k}.{(k * 3) % 100:02d}", (value.rstrip("0").rstrip("."),))
        for k, value in enumerate(values)
    )
    hits, each = _one_line_within(marks, "[" + ", ".join(values) + "]", "\n".join(values), MODEL)
    assert hits == each == 4_000


# --- what is found is what was found before --------------------------------------------------------------------------


def _by_digits_before(self: Marks, view: str, folded: str, wanted: Wanted) -> list[tuple[int, int, str, str]]:
    """``Marks._by_digits`` as 0.19.0's Task 16 left it (quadratic in a run's windows): the reference."""
    candidates = self._candidates(view)
    if not candidates:
        return []
    asked = wanted.kinds
    skip = (
        set()
        if _READ_ALL
        else {
            letter
            for letter, kind in _KINDS.items()
            if kind != "code" and asked.isdisjoint(found for found, of in _FOUND_FOR.items() if kind in of)
        }
    )
    hits: list[tuple[int, int, str, str]] = []
    numbers: dict[int, list[tuple[int, int, frozenset[str], str]]] = {}
    records = self._records.lookup
    for start, end, a, b, digits, cut, ids in candidates:
        key = digits.decode()
        places = [m.span() for m in _PIECE.finditer(view, start, end)]
        first = places[a][0]
        for entity_id in _each(ids):
            record = records(entity_id)
            if record is None:
                continue
            if skip and chr(record[0]) in skip:
                continue
            found = _read(entity_id, record)
            if found.kind != "code" and key not in _lookups(found)[0]:
                continue
            if found.kind == "digits":
                if not cut:
                    hits.append((first, places[b][1], entity_id, "digits"))
            elif found.kind == "code":
                piece = view[first : places[a][1]]
                hits += [(s, e, entity_id, "code") for s, e in _code_at(view, folded, first, piece, key, found)]
            else:
                if start not in numbers:
                    numbers[start] = _numbers(view, start, end)
                values = set(found.keys)
                hits += [(s, e, entity_id, kind) for s, e, read, kind in numbers[start] if read & values]
    return hits


_VALUES = (
    "4500.00", "4500", "4,500.05", "1.234", "7319", "45.00", "4500.5", "04500", "12345", "AFT-8659-3438",
    "INV-4500-0012", "00123", "+39 338 914 0233", "4111 1111 1111 1111",
)  # fmt: skip
_TOKENS = (
    "4500", "4500.00", "4,500.00", "4.500,00", "4 500", "4500.0", "4500.000", "04500", "1.234", "1,234", "1234",
    "7319", "7319.00", "45.00", "4500.5", "4500.50", "12345", "12 345", "AFT-8659-3438", "INV-4500-0012", "00123",
    "3389140233", "338 914 0233", "4111111111111111", "2024-03-15", "8659", "0", "17",
)  # fmt: skip
_JOINERS = (" ", ", ", "; ", "-", "/", " | ", "\n")


def _entry(value: str) -> Entity:
    etype, eclass = (
        ("PHONE", EntityClass.PII)
        if value.startswith("+39")
        else ("CREDIT_CARD", EntityClass.PII)
        if value.startswith("4111")
        else ("DATA", EntityClass.STRUCT)
    )
    return Entity(f"id:{etype}:{value}", etype, eclass, value, f"fake-{value}", 0, 0.0)


def test_a_long_run_finds_what_the_reading_before_found(monkeypatch):
    """Over random lines of numbers and codes joined as one run, random marks and kinds asked, ``find`` gives what the
    reading before gave (``_by_digits_before``), place by place and in order."""
    from hypothesis import HealthCheck, given, settings
    from hypothesis import strategies as st

    @settings(max_examples=500, deadline=None, derandomize=True, database=None,
              suppress_health_check=[HealthCheck.function_scoped_fixture])  # fmt: skip
    @given(
        st.lists(st.sampled_from(_VALUES), unique=True, min_size=1, max_size=8),
        st.lists(st.tuples(st.sampled_from(_TOKENS), st.sampled_from(_JOINERS)), min_size=1, max_size=40),
        st.frozensets(st.sampled_from(["code", "phrase", "amount", "integer", "digits"]), min_size=1),
    )
    def check(values, tokens, kinds):
        readings = [found for value in values if (found := marked(_entry(value))) is not None]
        marks = Marks().plus(readings).compiled()
        text = "".join(token + joiner for token, joiner in tokens)
        wanted = Wanted(kinds, None)
        now = marks.find(text, wanted)
        with monkeypatch.context() as before:
            before.setattr(Marks, "_by_digits", _by_digits_before)
            assert marks.find(text, wanted) == now

    check()


def test_an_entry_named_by_many_windows_of_a_run_is_read_there_once(monkeypatch):
    """An amount named by each of a run's windows that holds its digits reads the run's numbers once, not once a
    window: its places counted as the reading lists them."""
    marks = Marks().plus([Marked("e-amount", "amount", "2145.1", ("4500",))])
    listed: list[int] = []
    real = marks_module._of_values

    def counted(*args):
        found = real(*args)
        listed.append(len(found))
        return found

    monkeypatch.setattr(marks_module, "_of_values", counted)
    text = " ".join(["4500"] * 500)
    assert len(marks.find(text, MODEL)) == 500
    assert listed == [500]
