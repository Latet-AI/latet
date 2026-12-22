"""The guard and a `DATA` number of strict data mode with more decimals than ``guard.LONG_NUMBER_DECIMALS`` (L5 of
0.19.2): its rounded and cut forms are known by its key alone (``guard._is_shorter``), none of them made. ``_shorter``
makes two a decimal, the square of the decimals in characters: one number of 3,000 decimals in what an agent read
took 250 ms and 19 MB to table under strict data mode, one of 16,000 took 7 s and 500 MB, a block of 16 KiB of digits
checked beside the first took 25 times as long, and an unmask with it in ``shown`` 230 ms. The places found are the
same, in the same order, as where every form is made."""

from __future__ import annotations

import json
import statistics
import time
import tracemalloc
from collections.abc import Callable

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from latet.engine import guard as guard_module
from latet.engine.guard import ConversationScope, Place, _shorter, conversation_leftovers, leftovers
from latet.engine.loose import number_value
from latet.engine.rehydrate import restore_checked
from latet.engine.types import EntityClass
from latet.engine.vault import Entity, Vault, data_number

from ..conftest import ROOT_KEY
from .test_unmask_checked import _data, _strict, _tool_output

VAULT = Vault(ROOT_KEY)


# --- the forms of a number known by its key ----------------------------------------------------------------------------

# Whole parts: of 9s (a carry out of the decimals adds a digit), 0, and any.
_WHOLES = st.one_of(
    st.sampled_from(["0", "1", "9", "19", "99", "999", "4500", "9974", "9999", "99999", "999999"]),
    st.integers(min_value=1, max_value=10**12).map(str),
)
# Decimals in runs: of 9s (a carry goes through them), of 0s, of 5s (half up), and of any digit.
_RUN = st.sampled_from(["0123456789", "9", "0", "5", "95", "05", "49", "59", "90"]).flatmap(
    lambda digits: st.text(alphabet=digits, max_size=16)
)


@st.composite
def _keys(draw: st.DrawFn) -> str:
    """A ``loose.number_key``: a whole part, then decimals in runs, some ending in zeros."""
    whole = draw(_WHOLES)
    decimals = "".join(draw(st.lists(_RUN, max_size=4))) + draw(st.sampled_from(["", "", "0", "000"]))
    return f"{whole}.{decimals}" if decimals else whole


def _candidates(key: str) -> set[str]:
    """Every form of ``key`` (``_shorter``) and its own value, and each of them with its last digit one up and one
    down, with one decimal more and one fewer: as ``loose.number_value`` gives each."""
    near = set(_shorter(key)) | {number_value(key)}
    found = set(near)
    for form in near:
        whole, _, decimals = form.partition(".")
        if decimals:
            last = int(decimals[-1])
            found.update(number_value(f"{whole}.{decimals[:-1]}{d}") for d in (last - 1, last + 1) if 0 <= d <= 9)
            found.add(number_value(f"{whole}.{decimals[:-1]}"))
        else:
            found.update(str(int(whole) + step) for step in (-1, 1) if int(whole) + step >= 0)
        found.update(number_value(f"{whole}.{decimals}{digit}") for digit in "159")
    return found


@settings(max_examples=2000, deadline=None, derandomize=True, suppress_health_check=[HealthCheck.too_slow])
@given(_keys())
@example("9999.95")
@example("9.9999")
@example("99.995")
@example("0.5")
@example("0.05")
@example("0.0000")
@example("4500")
@example("4500.0")
@example("4500.00")
@example("1.0005")
@example("99999.99999")
@example("9974." + "7" * 70)
@example("9999." + "9" * 80 + "5")
def test_a_shorter_form_is_known_by_the_key_alone_as_by_making_every_form(key: str) -> None:
    """``guard._is_shorter`` against ``guard._shorter``, its oracle: a number is a key rounded half up or cut at a
    shorter precision, never the key's own value, read from the key alone as from every form made. Keys built for the
    edges: runs of 9 (a carry through them, out into the whole part: `9999.95` and `10000`), of 0 and of 5, whole parts
    of 9s and `0`, decimals ending in zeros (the key's own value written shorter); each checked against every form, its
    own value, and each of them a digit off, longer and shorter."""
    forms = _shorter(key)
    for value in _candidates(key):
        assert guard_module._is_shorter(key, value) == (value in forms), (key, value)


# --- the same places as with every form made ---------------------------------------------------------------------------


def _decimals(pattern: str, count: int) -> str:
    return (pattern * (count // len(pattern) + 1))[:count]


def _number(name: str, fake: str, eclass: EntityClass = EntityClass.STRUCT) -> Entity:
    """A `DATA` number whose fake is ``fake``, its value of the same shape, its digits 1."""
    original = "".join("1" if c.isdigit() else c for c in fake)
    return Entity(name, "DATA", eclass, original, fake, 0, 0.0, "test", False)


# Numbers of 2, 30, 64 (forms made), 65, 70, 80, 100 and 300 decimals (known by their keys), the long ones first where
# they share forms with a short one (`9975`, `9974.8`, `100000`), and of two classes (what a recognizer of the type
# `DATA` finds is `CUSTOM`): a place's type and class are those of the first of them in scope, or of the request's. Their
# decimals hold runs of 9 a carry goes through (into the whole part too: `100000`, `1`), zeros after the first (`4321.5`
# cut at 1 to 13 decimals, then `4321.50000000000001`), and zeros at their end; whole parts of 9s, of 0, and of 7
# digits (no form of fewer than its own).
_SCOPE = [
    _number("n65", "9974." + "775" + "99999" + "3" + _decimals("05", 54) + "00", EntityClass.CUSTOM),
    _number("n2", "9974.77"),
    _number("n30", "9974." + "77" + "4999995" + _decimals("0123456789", 20) + "5"),
    _number("n300", "0." + "9995" + "4" + "9" * 20 + "5" + _decimals("1234567890", 270) + "0000"),
    _number("n64", "99999." + "99995" + "0" * 10 + _decimals("123456789", 49)),
    _number("n100", "99999." + "99999" + "5" + _decimals("4999", 94), EntityClass.CUSTOM),
    _number("n70", "1234567." + "5" + _decimals("0491", 69)),
    _number("n80", "4321." + "5" + "0" * 12 + _decimals("123", 67)),
]
_CURRENTS = [frozenset(), frozenset({"n65", "n100"}), frozenset({"n2", "n64"}), frozenset(e.id for e in _SCOPE)]


def _grouped(whole: str, separator: str) -> str:
    head = len(whole) % 3 or 3
    return separator.join([whole[:head], *(whole[at : at + 3] for at in range(head, len(whole), 3))])


def _layouts(form: str) -> list[str]:
    """``form`` as people write it: as it is, grouped with `,` and with `.`, with a decimal comma, grouped by blanks."""
    whole, _, decimals = form.partition(".")

    def tail(point: str) -> str:
        return point + decimals if decimals else ""

    written = [form, _grouped(whole, ",") + tail("."), _grouped(whole, ".") + tail(","), whole + tail(",")]
    return list(dict.fromkeys([*written, _grouped(whole, " ") + tail(",")]))


def _off_by_one(form: str) -> list[str]:
    """``form`` with its last digit one down and one up, as ``loose.number_value`` gives each."""
    whole, _, decimals = form.partition(".")
    last = int((decimals or whole)[-1])
    return [
        number_value(f"{whole}.{decimals[:-1]}{digit}" if decimals else f"{whole[:-1]}{digit}")
        for digit in (last - 1, last + 1)
        if 0 <= digit <= 9
    ]


def _scopes(monkeypatch: pytest.MonkeyPatch) -> tuple[ConversationScope, ConversationScope]:
    """The scope's tables as they are made, and as with every form made (``LONG_NUMBER_DECIMALS`` past any number)."""
    assert [len((data_number(e) or "").partition(".")[2]) for e in _SCOPE] == [65, 2, 30, 300, 64, 100, 70, 80]
    regions = VAULT.phone_regions
    known = ConversationScope(_SCOPE)
    wholes = {"9974", "9975", "0", "1", "99999", "100000", "1234567", "1234568", "4321", "4322"}
    assert set(known.tables(regions).long) == wholes
    with monkeypatch.context() as patch:
        patch.setattr(guard_module, "LONG_NUMBER_DECIMALS", 10**9)
        made = ConversationScope(_SCOPE)
        assert not made.tables(regions).long
    return known, made


def test_a_long_numbers_places_are_the_ones_every_form_gave(monkeypatch):
    """Every form of every number of the scope (rounded and cut at each shorter precision) and its own value, each
    alone in a text as it is and in another layout (grouped with `,` and with `.`, a decimal comma, grouped by blanks,
    in turn), and among other numbers; each a digit off in its last place, alone: ``conversation_leftovers`` gives the
    places that it gives with every form made, in the same order, the same type and class, for each request's own
    entities. Alone, since what decides whether a text's numbers are read at all is looser for a long number, never
    tighter. And ``leftovers``, with the numbers in scope as ``shown`` puts them there, on all the forms of a number
    in one text, in each layout."""
    known, made = _scopes(monkeypatch)
    texts = reported = 0
    for entity in _SCOPE:
        key = data_number(entity)
        assert key is not None
        forms = sorted(_shorter(key) | {number_value(key)})
        written = []
        for n, form in enumerate(forms):
            layouts = _layouts(form)
            other = layouts[1 + n % (len(layouts) - 1)] if len(layouts) > 1 else form
            written += [f"Total {form} EUR.", f"Total {other} EUR.", f"Order 2024 of 1234567.89, {form} in all."]
            written += [f"Total {near} EUR." for near in _off_by_one(form)]
        for text in written:
            for current in _CURRENTS:
                places = conversation_leftovers(text, scope=known, current=current, vault=VAULT, refused=[])
                every = conversation_leftovers(text, scope=made, current=current, vault=VAULT, refused=[])
                assert places == every, (entity.id, text, current)
                texts, reported = texts + 1, reported + bool(places)
        for layout in range(5):
            text = " ; ".join(_layouts(form)[layout % len(_layouts(form))] for form in forms) + " ; 1234567.89"
            places = _leftovers(text)
            with monkeypatch.context() as patch:
                patch.setattr(guard_module, "LONG_NUMBER_DECIMALS", 10**9)
                assert places == _leftovers(text), (entity.id, layout)
            assert places
    assert reported > texts // 2, (reported, texts)  # the forms are found, not passed over alike


def _leftovers(text: str) -> list[Place]:
    return leftovers(restore_checked(text, []), vault=VAULT, scope=_SCOPE, shown_clear=frozenset(), entities={})


def test_a_long_number_is_weighed_by_its_characters_not_its_forms():
    """``guard.light``: a number of more decimals than ``LONG_NUMBER_DECIMALS`` has none of its forms made, its key read
    once (``_weight``), so that one of 300 decimals is tabled on the event loop; three of 64, whose forms are made, are
    not."""
    long = _number("n300", "9974." + "7" * 300)
    key = data_number(long)
    assert key is not None
    assert guard_module._weight(long) == len(long.surrogate) + len(long.original) + len(key)
    assert guard_module.light([long])
    assert not guard_module.light([_number(f"n64-{n}", f"{9974 + n}." + "7" * 64) for n in range(3)])


# --- what it costs -----------------------------------------------------------------------------------------------------


def _took(work: Callable[[], object]) -> float:
    started = time.perf_counter()
    work()
    return time.perf_counter() - started


@pytest.mark.timing
def test_a_number_of_sixteen_thousand_decimals_is_tabled_in_kilobytes():
    """A number of 16,000 decimals (``VALUE_LONGEST`` lets one have about 16,370) tabled within 50 ms, the median of
    three makings, and holding less than 1 MB at its peak: it took 7.1 s and 500 MB, every form made."""
    entity = _number("n16000", "9974." + "7" * 16_000)
    regions = VAULT.phone_regions
    took = statistics.median(_took(lambda: guard_module._tables([entity], regions)) for _ in range(3))
    tracemalloc.start()
    try:
        tables = guard_module._tables([entity], regions)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert took < 0.05 and peak < 2**20, f"{took * 1000:.1f} ms, {peak / 2**20:.2f} MiB at its peak"
    assert tables.long


@pytest.mark.timing
def test_a_block_checked_beside_a_long_number_costs_about_an_ordinary_one():
    """A block of 16 KiB of digits (`1234567.89, ` over and over) checked beside a number of 3,000 decimals within 3
    times the same block checked beside an ordinary number alone, the median of five each, in turn: 25 times as long
    (19 ms against 0.74), every form of the long number looked for in the block's digits."""
    block = ("1234567.89, " * 1_400)[: 16 * 1024]
    ordinary = _number("ordinary", "9975.76")
    beside = ConversationScope([ordinary, _number("n3000", "9974." + "7" * 3_000)])
    alone = ConversationScope([ordinary])
    for scope in (beside, alone):
        scope.tables(VAULT.phone_regions)

    def check(scope: ConversationScope) -> Callable[[], object]:
        return lambda: conversation_leftovers(block, scope=scope, current=frozenset(), vault=VAULT, refused=[])

    took, plain = [], []
    for _ in range(5):
        plain.append(_took(check(alone)))
        took.append(_took(check(beside)))
    took_median, plain_median = statistics.median(took), statistics.median(plain)
    assert took_median <= 3 * plain_median, f"{took_median * 1000:.2f} ms against {plain_median * 1000:.2f} ms"


@pytest.mark.timing
def test_unmask_checked_beside_a_long_number_stays_fast():
    """``Engine.unmask_checked`` (the applications API's unmask) with a number of 3,000 decimals in ``shown``, its fake
    written rounded in the text: reported `number`, within 20 ms, the median of three: 230 ms, every form made again
    at each call."""
    engine = _strict()
    value, fake = "4500." + "1" * 3_000, "9974." + "7" * 3_000
    _data(engine, value, fake)
    shown = _tool_output(engine, {"customer": "ACME", "amount": value})
    assert json.loads(shown)["amount"] == fake
    text = "The total is 9,974.78 EUR."
    assert [place.reason for place in engine.unmask_checked(text, shown).unrestored] == ["number"]
    took = statistics.median(_took(lambda: engine.unmask_checked(text, shown)) for _ in range(3))
    assert took < 0.02, f"{took * 1000:.1f} ms"
