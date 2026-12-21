"""A conversation's rest read in the time of its text (0.19.0's security review, Minor 7): the rest (a word, a short
number, a date given back) is looked for among a conversation's ids alone, each value over the whole text one after
another, so that 4,000 of them over a model's text of 536 KB took 1.06 s. Past ``REST_ONE_BY_ONE`` values the text's
places where one may begin are read once and each looked up: the time follows the text, and what is found is what
looking for each value found."""

from __future__ import annotations

import gc
import statistics
import time

import pytest

from latet.engine import marks as marks_module
from latet.engine.detectors.terms import VALUE_LONGEST
from latet.engine.loose import number_readings
from latet.engine.marks import (
    _ALNUM,
    _OTHER,
    REST_MAKING,
    REST_ONE_BY_ONE,
    Marked,
    Marks,
    Wanted,
    _alone,
    _first_atom,
    _folded,
    _number_goes_on,
    _read,
    _rest_found,
    _rest_places,
)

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
    one by one and at the text's places alike, there read as 0.19.0 read them, by tries or by the automaton, made at
    a first word's first place, after a few places or never."""
    from hypothesis import HealthCheck, given, settings
    from hypothesis import strategies as st

    @settings(max_examples=800, deadline=None, derandomize=True, database=None,
              suppress_health_check=[HealthCheck.function_scoped_fixture])  # fmt: skip
    @given(
        st.lists(st.sampled_from(_VALUES), unique=True, min_size=1, max_size=12),
        st.lists(st.sampled_from(_TOKENS), max_size=30),
        # One by one; at the places as 0.19.0 read them; by tries, by the automaton, at once or after a few places.
        st.sampled_from([None, (4_096, 2, 10**9), (4_096, 2, 0), (4_096, 2, 2), (0, 0, 0), (0, 0, 1)]),
    )
    def check(values, tokens, bounds):
        marks, ids = _rest(values)
        text = "".join(tokens)
        wanted = Wanted(frozenset({"other"}), ids)
        with monkeypatch.context() as patch:
            patch.setattr(marks_module, "REST_ONE_BY_ONE", 1_000 if bounds is None else 0)
            if bounds is not None:
                patch.setattr(marks_module, "REST_TRIE_MOST", bounds[0])
                patch.setattr(marks_module, "REST_TRIE_STEPS", bounds[1])
                patch.setattr(marks_module, "REST_MAKING", bounds[2])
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


# --- the places of the rest in the time of the text, whatever its values share (0.19.0's final review, M7 / N3) ------

_WORDS = ("acme", "a", "ab", "b", "1", "12", "é", "straße", "σοφ", "жук", "İ", "x")
_SIGNS = (" ", "-", "_", ".", "/", "\N{COMBINING ACUTE ACCENT}", "\n")


def _may_begin(folded: str, start: int, term: str) -> bool:
    """Whether ``term`` may begin at ``start`` as ``_rest_places`` reads a text: where its first word (``_first_atom``)
    is a whole run of the text's letters and digits, or wherever, when it begins with neither."""
    atom = _first_atom(term)
    if _ALNUM.match(atom) is None:
        return True
    run = _ALNUM.match(folded, start)
    return run is not None and run[0] == atom and (start == 0 or _ALNUM.match(folded, start - 1, start) is None)


def test_rest_places_finds_what_rest_found(monkeypatch):
    """Over random values made of a few words and signs (sharing first words and what follows them, one inside or at
    the start of another, non-ASCII letters, a combining accent, a letter whose lower case is two) and texts made of
    them, their beginnings and their pieces (values repeated, overlapping, next to each other, cut short), read as
    0.19.0 read them, by tries, by the automaton or by both, each reader made at a first word's first place, after a
    few of them or never: ``_rest_places`` gives the places looking for each value over the text gives (``_rest_found``)
    where a value may begin, each once, and among them every place where one stands alone."""
    from hypothesis import HealthCheck, example, given, settings
    from hypothesis import strategies as st

    @st.composite
    def crafted(draw: st.DrawFn) -> tuple[list[str], str]:
        # A few words and signs for each example: its values share first words and what follows, nest and overlap.
        words = draw(st.lists(st.sampled_from(_WORDS), min_size=1, max_size=3, unique=True))
        signs = draw(st.lists(st.sampled_from(_SIGNS), min_size=1, max_size=2, unique=True))
        piece = st.sampled_from(words + signs)
        values = draw(st.lists(st.lists(piece, min_size=1, max_size=8).map("".join), min_size=1, max_size=10))
        value = st.sampled_from(values)
        begun = st.tuples(value, st.integers(1, 30)).map(lambda cut: cut[0][: cut[1]])
        text = draw(st.lists(st.one_of(value, begun, piece), max_size=40).map("".join))
        return list(dict.fromkeys(map(_folded, values))), _folded(text)

    # The bounds of a trie: the ordinary ones, a trie one edge deep at most, every trie, none (the automaton only).
    bounds = st.sampled_from([(4_096, 2), (4_096, 1), (10**9, 10**9), (0, 0)])
    # What reading a first word's terms as 0.19.0 read them may cost, in characters compared, as a multiple of their
    # summed lengths (``REST_MAKING``): nothing (a reader made at its first place), a few times them (made after some
    # places: read both ways in one text), a thousand times, no end (never made).
    spending = st.sampled_from([0, 1, 2, 3, 1_000, 10**9])

    @settings(max_examples=1_500, deadline=5_000, derandomize=True, database=None,
              suppress_health_check=[HealthCheck.function_scoped_fixture])  # fmt: skip
    @given(crafted(), bounds, spending)
    # Read by the automaton, the next place of `a` crowding the first: `a` at 4 begins the word `ab`; `a-ba` read from 5
    # would begin inside the word `ba`, where the automaton falls back after the first `a-ba`.
    @example((["a", "a-b"], "a-a-ab"), (0, 0), 0)
    @example((["a-ba"], "a-a-ba-ba"), (0, 0), 0)
    def check(made, bound, spent):
        terms, text = made
        with monkeypatch.context() as patch:
            patch.setattr(marks_module, "REST_TRIE_MOST", bound[0])
            patch.setattr(marks_module, "REST_TRIE_STEPS", bound[1])
            patch.setattr(marks_module, "REST_MAKING", spent)
            places = _rest_places(text, dict.fromkeys(terms))
        found = _rest_found(text, terms)
        assert sorted(places) == sorted(place for place in found if _may_begin(text, *place))
        assert {place for place in found if _alone(text, place[0], place[0] + len(place[1]))} <= set(places)

    check()


_FIRST = "acme"
_SHARING = ["-".join([_FIRST] * k) + "-end" for k in range(1, 201)]  # 200 values sharing a first word: 101,100 chars
_NESTED = _SHARING[:39]  # 39 of them: 4,017 characters, under ``REST_TRIE_MOST``, a trie 39 edges deep
_OTHERS = [f"zq{k}x" for k in range(REST_ONE_BY_ONE)]  # values the text does not hold, so that 39 are read at places


# Each crafted text below is read against an ordinary text as long, of a model's lines (``_LINE``), with the same
# values: the bound is a multiple of that reading, which a CI runner slower than the developer's computer slows as
# much (a bound of a second on linear work once failed there at 1.07 s), and a backstop whatever the ordinary text
# costs.
_BACKSTOP = 5.0


def _against_ordinary(values: list[str], text: str) -> tuple[float, float, set[int]]:
    """The median times of three ``find``s of ``values`` (marked as the rest) in ``text`` and in an ordinary text as
    long (``_LINE`` repeated), read in turn so that a load that comes and goes weighs on both, and the hits each
    reading of ``text`` found."""
    ordinary = (_LINE * (len(text) // len(_LINE) + 1))[: len(text)]
    crafted, plain = [], []
    for _ in range(3):
        plain.append(_timed(values, ordinary)[0])
        crafted.append(_timed(values, text))
    return statistics.median(took for took, _ in crafted), statistics.median(plain), {hits for _, hits in crafted}


@pytest.mark.timing
@pytest.mark.parametrize("values", [_SHARING, _NESTED + _OTHERS], ids=["200-sharing", "39-nested"])
def test_a_crafted_text_of_two_megabytes_reads_within_a_few_times_an_ordinary_one(values):
    """Values that share their first word, over 2 MB that begins every one of them at each of its words (`acme-acme-`,
    their end only at the text's end): each is found once, the median of three readings within 8 times that of an
    ordinary text as long. Comparing each value's length at each place took 150 to 180 times as long for the 200 (23
    to 26 s) and 17 times for 39 nested under 4,096 characters (2.5 s); 3.6 to 3.7 times now for the 200 and 2.6 for
    the 39, on the developer's computer (the 200's first 3,000 places, read as 0.19.0 read them before their reader is
    made, ``REST_MAKING``, cost 0.2 s of their 0.53 s)."""
    text = f"{_FIRST}-" * 399_999 + "end"
    took, ordinary, hits = _against_ordinary(values, text)
    assert hits == {sum(value.startswith(_FIRST) for value in values)}
    assert took <= 8 * ordinary and took < _BACKSTOP, (
        f"{len(values)} values over 2 MB took {took:.2f} s, over an ordinary text {ordinary:.2f} s"
    )


@pytest.mark.timing
def test_a_long_term_repeated_by_its_prefix_reads_within_a_few_times_an_ordinary_text():
    """One value of 1,000 characters over 2 MB that repeats its first 999 (its last character the one the text holds
    999 characters after each place, so that comparing them reads up to where the repeats meet), then holds it once:
    found once, the median of three readings within 5 times that of an ordinary text as long (1.5 times now, 2.2 as
    0.19.0 read it: one length, one comparison a place; past its first 3,000 places what it begins with is compared at
    once): a trie walked one character a step reads about 500 of them at each of its 400,000 places, 226 times as
    long (34 s)."""
    term = f"{_FIRST}-" * 199 + _FIRST + "a"
    text = term[:999] * 2_002 + " " + term
    took, ordinary, hits = _against_ordinary([term, *_OTHERS], text)
    assert hits == {1}
    assert took <= 5 * ordinary and took < _BACKSTOP, (
        f"a value of 1,000 characters over 2 MB took {took:.2f} s, over an ordinary text {ordinary:.2f} s"
    )


# `a` 10,000 times as a word, each beginning `a-ba`: values `a-ba`, `a-ba-ba`, ... of as many lengths as values, read
# there as 0.19.0 read them, compare their summed lengths at each place, past what making their reader may cost
# (``REST_MAKING`` times them), so that it is made.
_SPENDING = "a-ba " * 10_000


def _nested(count: int) -> list[str]:
    """`a-ba`, `a-ba-ba`, ...: `a`, then `-ba` from once to ``count`` times."""
    return ["a" + "-ba" * k for k in range(1, count + 1)]


@pytest.mark.timing
@pytest.mark.parametrize("nested", [2, 39, 200], ids=["2-trie", "39-automaton-deep", "200-automaton-long"])
def test_values_nested_by_a_repeated_word_read_within_a_few_times_an_ordinary_text(nested):
    """`a-ba`, `a-ba-ba`, ... over 2 MB: 10,000 places of `a` that spend what reading them as 0.19.0 did may spend, so
    that their trie (2 values) or their automaton (39, deeper than two edges; 200, past 4,096 characters) is made, then
    `a` and `-ba` repeated to the end, where every `a` but the first stands inside the word `ba`: each found where it
    stands, the median of three readings within 5 times that of an ordinary text as long (1.5, 1.7 and 2.4 times now;
    1.5, 1.8 and 4.6 as 0.19.0 read them). The automaton that kept every term ending at a character and dropped those
    beginning inside a word took 3.9 s for the 39 and 17 s for the 200, about 20 and 93 times as long."""
    text = _SPENDING + "a" + "-ba" * ((2_000_000 - len(_SPENDING)) // 3)
    took, ordinary, hits = _against_ordinary(_nested(nested) + _OTHERS, text)
    assert hits == {10_000 + nested}
    assert took <= 5 * ordinary and took < _BACKSTOP, (
        f"{nested} nested values over 2 MB took {took:.2f} s, over an ordinary text {ordinary:.2f} s"
    )


_DATES = [f"2024-{month:02d}-{day:02d}" for month in range(1, 13) for day in range(1, 29)]
_TICKETS = [f"PROJ-{k}" for k in range(1_000, 1_500)]
_LOG = "".join(f"{_DATES[k % 336]} 12:00:01 order {k} shipped\n" for k in range(5_000))
# 9,280 addresses of a private network, the rest's (``_kind_of``): one first word, `10`, in five lengths.
_IPS = [f"10.{a}.{b}.{c}" for a in range(0, 256, 13) for b in range(0, 256, 9) for c in range(0, 256, 17)]
_IP_LOG = "".join(f"2024-12-20 12:00:01 connect from {_IPS[k * 7 % len(_IPS)]} port 443 ok\n" for k in range(2_000))
# `a-ba` 10,000 times, each farther from the next than the longest of 39 nested values reaches.
_SPARSE = ("a-ba" + " " * 116) * 10_000


@pytest.mark.parametrize(
    ("values", "text", "made"),
    [
        (_DATES + _OTHERS, "On 2024-03-14 the order 345 shipped to Lyon, status pending.\n", []),
        (_TICKETS, "Closed PROJ-1234 after the review; the build is green.\n", []),
        ([f"PROJ-{k}" for k in range(1, 2_001)], "Closed PROJ-1234 after the review; the build is green.\n", []),
        (_nested(39) + _OTHERS, "Read a-ba-ba, then a-ba.\n", []),
        (_DATES + _OTHERS, _LOG, []),
        (_IPS + _OTHERS, _IP_LOG, []),
        (_nested(2) + _OTHERS, _SPENDING + "a" + "-ba" * 50, ["trie"]),
        (_nested(39) + _OTHERS, _SPENDING + "a" + "-ba" * 50, ["no trie", "automaton"]),
        (_nested(39) + _OTHERS, _SPARSE, ["no trie"]),
    ],
    ids=[
        "336-dates",
        "500-tickets",
        "2000-tickets-of-4-lengths",
        "39-nested",
        "336-dates-in-a-log",
        "9280-ips-in-a-log",
        "2-nested-past-budget",
        "39-nested-past-budget",
        "39-nested-past-budget-sparse",
    ],
)
def test_a_reader_is_made_only_where_reading_as_before_cost_as_much(monkeypatch, values, text, made):
    """A short text that holds one of 336 dates of one year, of 500 ticket ids, of 2,000 of four lengths or of 39 values
    nested is read as 0.19.0 read it: no trie, no automaton made (making them for each text cost `find` 23 to 40
    percent there). So are 5,000 dates and 2,000 lines naming 9,280 addresses: what comparing their lengths there costs
    is less than what making their reader would (making it took 0.19.0's reading twice over for the addresses, the
    review of fix round 1, N1). A first word whose places have cost that gets its reader once: a trie, or, deeper than
    two edges, the automaton, made only where its places crowd. Each finds what looking for each value finds."""
    calls: list[str] = []
    trie, automaton = marks_module._rest_trie, marks_module._rest_automaton

    def counted_trie(*args):
        found = trie(*args)
        calls.append("no trie" if found is None else "trie")
        return found

    def counted_automaton(*args):
        calls.append("automaton")
        return automaton(*args)

    marks, ids = _rest(values)
    wanted = Wanted(frozenset({"other"}), ids)
    with monkeypatch.context() as patch:
        patch.setattr(marks_module, "REST_ONE_BY_ONE", 10**6)
        looked = marks.find(text, wanted)
    monkeypatch.setattr(marks_module, "_rest_trie", counted_trie)
    monkeypatch.setattr(marks_module, "_rest_automaton", counted_automaton)
    assert marks.find(text, wanted) == looked
    assert calls == made
    assert looked


def test_a_reader_is_made_from_its_first_words_terms_alone(monkeypatch):
    """100,000 values of other first words, then `a-b` and `a-b-c`, over 10,000 places of `a-b`: each value's first
    word is read once, and the trie of `a` is made from its 2 values alone, where gathering every value by its first
    word again to make it cost half of 0.19.0's reading over (the review of fix round 1, N1)."""
    terms = dict.fromkeys([*(f"w{k:06d}q" for k in range(100_000)), "a-b", "a-b-c"])
    read: list[str] = []
    made: list[int] = []
    first, trie = marks_module._first_atom, marks_module._rest_trie

    def counted_first(term):
        read.append(term)
        return first(term)

    def counted_trie(atom, group):
        made.append(len(group))
        return trie(atom, group)

    monkeypatch.setattr(marks_module, "_first_atom", counted_first)
    monkeypatch.setattr(marks_module, "_rest_trie", counted_trie)
    places = _rest_places("a-b " * 10_000, terms)
    assert len(read) == len(terms)
    assert made == [2]
    assert sorted(places) == [(at, "a-b") for at in range(0, 40_000, 4)]


@pytest.mark.timing
def test_a_long_value_beginning_with_a_sign_over_that_sign_reads_within_a_few_times_an_ordinary_text():
    """One value as long as a value may be (``VALUE_LONGEST``, 16,384 characters: 16,383 dashes and `x`), over 2 MB of
    dashes that ends with it, each character a place of its first atom, the dash: found once, the median of three
    readings within 5 times that of an ordinary text as long (1.6 times now), where comparing its length at each
    place, as 0.19.0 did and as fix round 1 did for values of one length, hashes 16,384 characters at each of 2,000,000
    places: 24 times as long, about 9 s (the review of fix round 1, N2)."""
    value = "-" * (VALUE_LONGEST - 1) + "x"
    text = "-" * (2_000_000 - len(value)) + value
    took, ordinary, hits = _against_ordinary([value, *_OTHERS], text)
    assert hits == {1}
    assert took <= 5 * ordinary and took < _BACKSTOP, (
        f"a value of {len(value):,} characters over 2 MB of its first sign took {took:.2f} s,"
        f" over an ordinary text {ordinary:.2f} s"
    )


@pytest.mark.timing
@pytest.mark.parametrize(
    "value",
    ["-" * (VALUE_LONGEST - 2) + "x-", "-" * (VALUE_LONGEST // 2 - 1) + "x" + "-" * (VALUE_LONGEST // 2)],
    ids=["x-before-its-last", "x-in-its-middle"],
)
def test_a_long_value_parting_late_from_a_text_of_its_sign_reads_within_a_few_times_an_ordinary_one(value):
    """One value of 16,384 dashes but one `x`, before its last character or in its middle, over 2 MB of dashes that
    ends with it: found once, the median of three readings within 3 times that of an ordinary text as long (1.6 times
    now). What all the values of a first word begin with is compared at each place before the automaton reads it:
    compared whole, it matched the text up to the `x` at each place and parted there, so that no place waited for the
    automaton and each cost most of the value again, about 8 and 4 to 5 times as long (1.6 s, and 0.9 to 1.2 s; the
    review of fix round 2, H)."""
    text = "-" * (2_000_000 - len(value)) + value
    took, ordinary, hits = _against_ordinary([value, *_OTHERS], text)
    assert hits == {1}
    assert took <= 3 * ordinary and took < _BACKSTOP, (
        f"a value parting from its sign at {value.index('x'):,} over 2 MB took {took:.2f} s,"
        f" over an ordinary text {ordinary:.2f} s"
    )


@pytest.mark.parametrize("making", [REST_MAKING, 0], ids=["as-0.19.0", "by-readers"])
def test_reading_the_rest_at_its_places_leaves_nothing_to_the_collector(monkeypatch, making):
    """Read as 0.19.0 read them, by a trie (`b-c`, `b-c-d`) or by the automaton (39 nested values), a text's places
    leave no cycle for the collector to free: a reader that called itself kept each text's groups and places until a
    collection ran, 276 of them in 1,000 readings of a short text, 4 percent of their time."""
    monkeypatch.setattr(marks_module, "REST_MAKING", making)
    terms = dict.fromkeys([*_nested(39), "b-c", "b-c-d", *_OTHERS])
    text = "a-ba a-ba-ba-ba b-c-d, b-c. " * 50
    gc.collect()
    gc.disable()
    try:
        places = _rest_places(text, terms)
        left = gc.collect()
    finally:
        gc.enable()
    assert sorted(places) == sorted(place for place in _rest_found(text, terms) if _may_begin(text, *place))
    assert left == 0


@pytest.mark.parametrize(
    ("terms", "made"),
    [
        (["a-b", "a-b-c"], True),  # two edges deep
        (["a-b", "a-b-c", "a-b-c-d"], False),  # three
        (["a-bc", "a-bd", "a-b"], True),  # `-b`, then `c` or `d`: the edge split where they part
        (["a-xyz-1", "a-xyz-2", "a-x"], False),  # `a-x` splits `-xyz-` above the two below it: three deep
        (["a", "a" + "-b" * 2_048], False),  # past 4,096 characters
    ],
)
def test_a_trie_past_its_bounds_is_not_made(terms, made):
    """A first atom's trie is made while it is ``REST_TRIE_STEPS`` edges deep at most, a split edge deepening what lies
    below it, and its terms sum to ``REST_TRIE_MOST`` characters at most; else none is (the automaton reads them)."""
    assert (marks_module._rest_trie("a", terms) is not None) is made
