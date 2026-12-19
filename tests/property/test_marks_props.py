"""The marks' readings (``engine.marks``) find what a slow reading finds: on random marks and random texts that hold
their values as written, in another case, regrouped and in other layouts, between random characters, ``Marks.find``
answers what each value searched by ``str.find`` on the folded text, then read by its kind's rules, answers (codes and
phrases as written and never inside a longer word, a code by its loose key over every window of the text, a number by
every number of the text, a phone's digits by every run of digits joined by at most two other characters)."""

import re

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from latet.engine.loose import loose_key, number_runs, number_value, windows
from latet.engine.marks import Hit, Marked, Marks, Wanted, _alone, _folded, marked
from latet.engine.types import EntityClass
from latet.engine.vault import Entity

EVERY = Wanted(frozenset({"code", "phrase", "amount", "integer", "digits"}), None)
_DATE = re.compile(r"(?<!\d)(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4})(?!\d)")
_WORDS = ("north", "warehouse", "bay", "refused", "the", "treatment", "positive", "Nord", "östlich", "Straße")

_digits = st.text("0123456789", min_size=1, max_size=1)
_code = st.builds(
    lambda letters, a, b: f"{letters}-{a}-{b}",
    st.text("ABCXYZ", min_size=1, max_size=3),
    st.integers(1000, 9999),
    st.integers(100, 99999),
)
_amount = st.one_of(
    st.builds(lambda w, d: f"{w}.{d:02d}", st.integers(1000, 999_999), st.integers(0, 99)),
    st.builds(str, st.integers(1000, 99_999)),
)
_phrase = st.lists(st.sampled_from(_WORDS), min_size=3, max_size=4).map(" ".join)
_phone = st.builds(
    lambda a, b, c: f"+39 3{a:02d} {b:03d} {c:04d}", st.integers(0, 99), st.integers(0, 999), st.integers(0, 9999)
)
_values = st.lists(
    st.one_of(
        st.tuples(st.just("DATA"), _code),
        st.tuples(st.just("DATA"), _amount),
        st.tuples(st.just("DATA"), _phrase),
        st.tuples(st.just("PHONE"), _phone),
    ),
    min_size=1,
    max_size=6,
    unique_by=lambda pair: pair[1],
)
_filler = st.text(" .,-_/:;'\nabXY0123456789é", max_size=6)


def _layouts(etype: str, value: str, draw) -> str:
    """``value`` as a text may write it: as written, in another case, regrouped, in another layout of its number."""
    if etype == "PHONE":
        digits = "".join(c for c in value if c.isdigit())
        return draw(
            st.sampled_from([value, digits, digits[2:], value.replace(" ", "-"), f"({digits[2:5]}) {digits[5:]}"])
        )
    if any(c.isalpha() for c in value) and any(c.isdigit() for c in value):  # a code
        key = loose_key(value)
        return draw(st.sampled_from([value, value.lower(), key.upper(), f"{key[:4]} {key[4:8]} {key[8:]}".strip()]))
    if value.replace(".", "").isdigit():  # a number
        whole, _, decimals = value.partition(".")
        grouped = f"{int(whole):,}"
        forms = [
            value,
            grouped + (f".{decimals}" if decimals else ""),
            grouped.replace(",", ".") + f",{decimals or '00'}",
        ]
        return draw(st.sampled_from(forms))
    return draw(st.sampled_from([value, value.upper(), value.title()]))


@st.composite
def _cases(draw) -> tuple[list[Marked], str]:
    values = draw(_values)
    entries = [
        Entity(f"m{n}", etype, EntityClass.PII if etype == "PHONE" else EntityClass.STRUCT, value, f"fake{n}", 0, 0.0)
        for n, (etype, value) in enumerate(values)
    ]
    readings = [found for entry in entries if (found := marked(entry)) is not None]
    pieces = []
    for _ in range(draw(st.integers(1, 8))):
        pieces.append(draw(_filler))
        if draw(st.booleans()):
            etype, value = draw(st.sampled_from(values))
            pieces.append(_layouts(etype, value, draw))
    joints = draw(
        st.lists(st.sampled_from(["", " ", ", ", "\n", "-", "_", "x"]), min_size=len(pieces), max_size=len(pieces))
    )
    return readings, "".join(joint + piece for joint, piece in zip(joints, pieces, strict=True))


def _occurrences(folded: str, term: str) -> list[int]:
    found, at = [], folded.find(term)
    while at >= 0:
        found.append(at)
        at = folded.find(term, at + 1)
    return found


def _runs(text: str) -> list[list[tuple[int, int]]]:
    """Each run of digits (any script) of ``text`` as its pieces: digits joined by at most two characters that are no
    letter, no digit and no line's end, read one character at a time."""
    runs: list[list[tuple[int, int]]] = []
    pieces: list[tuple[int, int]] = []
    at = 0
    while at < len(text):
        if not text[at].isdecimal():
            at += 1
            continue
        end = at
        while end < len(text) and text[end].isdecimal():
            end += 1
        gap = 0
        while end + gap < len(text) and not (
            text[end + gap].isalnum() or text[end + gap] in "\n\r\x0b\x0c\x1c\x1d\x1e"
        ):
            gap += 1
        pieces.append((at, end))
        if not (1 <= gap <= 2 and end + gap < len(text) and text[end + gap].isdecimal()):
            runs.append(pieces)
            pieces = []
        at = end + gap if gap else end
    return runs


def _reference(readings: list[Marked], text: str) -> list[Hit]:
    folded = _folded(text)
    dates = [m.span() for m in _DATE.finditer(text)]
    numbers = [
        (s, e, {number_value(r) for r in readings_})
        for s, e, readings_ in number_runs(text)
        if not any(s < de and ds < e for ds, de in dates)
    ]
    found: list[tuple[int, int, str, str]] = []
    for reading in readings:
        if reading.kind in ("code", "phrase"):
            term = _folded(reading.keys[0])
            found += [(at, at + len(term), reading.entity_id, reading.kind) for at in _occurrences(folded, term)]
            if reading.kind == "code" and len(reading.keys) > 1:
                found += [
                    (w.start, w.end, reading.entity_id, "code") for w in windows(text) if w.key == reading.keys[1]
                ]
        elif reading.kind in ("amount", "integer"):
            for s, e, values in numbers:
                if values & set(reading.keys):
                    token = text[s:e]
                    kind = "integer" if len(token) == 4 and token.isdecimal() else "amount"
                    found.append((s, e, reading.entity_id, kind))
        elif reading.kind == "digits":
            for pieces in _runs(text):
                for a in range(len(pieces)):
                    for b in range(a, len(pieces)):
                        if b - a >= 6 and not (a == 0 and b == len(pieces) - 1):
                            continue
                        digits = "".join(text[s:e] for s, e in pieces[a : b + 1])
                        if digits in reading.keys:
                            found.append((pieces[a][0], pieces[b][1], reading.entity_id, "digits"))
    found = [hit for hit in found if hit[3] not in ("code", "phrase") or _alone(text, hit[0], hit[1])]
    codes = [(s, e) for s, e, _, kind in found if kind == "code"]
    found = [
        hit
        for hit in found
        if hit[3] not in ("amount", "integer", "digits") or not any(s < hit[1] and hit[0] < e for s, e in codes)
    ]
    found = list(dict.fromkeys(found))
    kept = [
        hit
        for hit in found
        if not any(o[2] == hit[2] and o[0] <= hit[0] and hit[1] <= o[1] and o[:2] != hit[:2] for o in found)
    ]
    return sorted(
        (Hit(s, e, entity_id, kind, text[s:e]) for s, e, entity_id, kind in kept),  # type: ignore[arg-type]
        key=lambda hit: (hit.start, hit.end, hit.entity_id),
    )


@settings(deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(_cases())
def test_find_is_the_slow_reading(case):
    readings, text = case
    marks = Marks().plus(readings)
    expected = _reference(readings, text)
    for made in (marks, marks.compiled()):  # a phrase before its compile and after
        found = sorted(made.find(text, EVERY), key=lambda hit: (hit.start, hit.end, hit.entity_id))
        assert found == expected
