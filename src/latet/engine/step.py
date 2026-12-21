"""The last step of masking (0.19.0's Task 7; design section 4, "Reading the marks"): what a text is read for, by where
it sits, and how a marked value's fake is written in its place. ``Engine.given_back`` reads a text for the vault's marks
(``Marks.find``) and leaves out what it never reads; this module says which kinds are read where, which of several
entries of one place is written, and how its fake is laid out.

Where (section 4's table, for the kinds 0.19.0's Task 7 owns):

- a model's text, and its calls' strings and keys: the vault's codes, phrases and amounts, the conversation's integers
  of 4 digits, and the rest (words, dates, short codes, numbers under 4 digits) the conversation's where no record of
  the model's exact bytes answered; a phone's or a card's digits, the vault's, in every project;
- a model's call, a JSON number (``number``): the vault's amounts and the conversation's integers; a phone's or a card's
  digits, the vault's, in every project, where they are the number's whole integer (``whole_integer``: its point is
  its own, never a separator); never a code, a phrase or the rest;
- a person's text, the system prompt, a tool's result, any other text a client wrote: the vault's codes and phrases;
  a code of digits alone (`00123`), and a tool's numbers (its amounts and integers, the conversation's, a phone's or a
  card's digits, the vault's), only where its request's calls put numbers back and its fake, written as a JSON number,
  would be put back (the one test of both sides, design section 4's (*), P7); a person's amounts stay (an amount the
  person types is theirs), but in a known line, by the same test;
- a tool's definition: nothing.

What is written: a code's fake in the layout of the place (its case, its separators where the place regroups it), a
phrase's in the place's case, an amount's or an integer's fake in its exact text, whatever the layout it replaces; in
the place of a JSON number, its plain number (`6344.76`, never `6,344.76`), or nothing where its fake reads two ways;
a phone's or a card's digits in the place's layout. Of several entries at one place, the one the text was read with
before (``chosen``), else the one marked first."""

from __future__ import annotations

import re
import threading
import unicodedata
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from itertools import accumulate

from latet.engine.detectors.base import DetectContext
from latet.engine.detectors.terms import KnownValuesDetector, Term, _TermSet, forms
from latet.engine.escapes import read_escaped, uncached
from latet.engine.loose import (
    loose_key,
    minus_before,
    national_key,
    number_core,
    number_key,
    number_readings,
    number_value,
)
from latet.engine.marks import Hit, Marked, MarkKind
from latet.engine.types import EntityClass, Replacement, SlotKind, Span

# A place of a text the step read and the entry whose fake it wrote there: what a text once read keeps
# (``Mediator._stepped``), so that a later reading writes the same entry there.
Choice = tuple[int, int, str]

NUMBERS: frozenset[MarkKind] = frozenset({"amount", "integer"})
# The kinds read for a conversation's entries alone, never the vault's (``kinds_read``).
OF_A_CONVERSATION: frozenset[MarkKind] = frozenset({"integer", "other"})
_NONE: frozenset[MarkKind] = frozenset()


def kinds_read(
    kind: SlotKind,
    *,
    from_model: bool,
    number: bool,
    gated: bool,
    digits: bool,
    recalled: bool,
    both: bool = False,
    unread: bool = False,
) -> tuple[frozenset[MarkKind], frozenset[MarkKind]]:
    """The kinds a text is read for, the vault's and the conversation's (section 4's table): ``gated``, whether the
    step's gate is open (``Engine.step_open``: every kind but a phone's or a card's digits); ``digits``, whether those
    are read (every project where the step reads at all); ``recalled``, a model's text whose exact bytes a record gave
    back (the rest is read where no record answers).

    What a person or a tool wrote: the vault's codes and phrases (none in a JSON number); and, where its request's calls
    put numbers back (``both``: ``Engine.hides_numbers``, the (*) rule's side of the step), a tool's result's numbers
    too, each hidden by the one test of both sides alone (``by_both_sides``): a phone's or a card's digits, the vault's;
    its amounts, the conversation's, the vault's where its history holds texts Latet has not read (``unread``:
    ``Session.history_unread``); its integers of 4 digits, the conversation's. A person's numbers stay, but in a known
    line (``in_known_line``)."""
    if kind == SlotKind.TOOL_DESCRIPTION:
        return _NONE, _NONE
    if not from_model:
        client: set[MarkKind] = {"code", "phrase"} if gated and not number else set()
        theirs: set[MarkKind] = set()
        if both and kind == SlotKind.TOOL_RESULT:
            if digits:
                client.add("digits")
            if gated:
                (client if unread else theirs).add("amount")
                theirs.add("integer")
        return frozenset(client), frozenset(theirs)
    vault: set[MarkKind] = {"digits"} if digits else set()
    conversation: set[MarkKind] = set()
    if gated:
        vault.add("amount")
        conversation.add("integer")
        if not number:
            vault.update(("code", "phrase"))
            if not recalled:
                conversation.add("other")
    return frozenset(vault), frozenset(conversation)


def digits_alone(found: Marked) -> bool:
    """Whether a code is of digits alone (`00123`, `001-234`): what a person or a tool wrote of it is hidden by the one
    test of both sides alone (``by_both_sides``, P7)."""
    return found.kind == "code" and not any(c.isalpha() for c in found.keys[0])


def by_both_sides(found: Marked, hit: Hit) -> bool:
    """Whether ``hit``, of ``found``'s entry, is hidden in what a person or a tool wrote only where its fake, written as
    a JSON number in that conversation, would be put back (design section 4's (*) rule, ``json_numbers.puts_back``): a
    number (an amount or an integer by its token, a phone's or a card's digits), or a code of digits alone; else it
    stays, a tool never acting on a fake because Latet hid what a person or a tool wrote."""
    return hit.kind in _BY_BOTH or found.kind == "digits" or digits_alone(found)


_BY_BOTH: frozenset[MarkKind] = frozenset({"amount", "integer", "digits"})


def places(hits: Sequence[Hit]) -> list[tuple[int, int, list[Hit]]]:
    """The hits by place (``text[start:end]``), each place's entries in the order ``Marks.find`` gives them (the order
    they were marked), in the order of the text; of places that overlap (a phrase around a code), the one that starts
    first, the longer where two start together."""
    grouped: dict[tuple[int, int], list[Hit]] = {}
    for hit in hits:
        grouped.setdefault((hit.start, hit.end), []).append(hit)
    out: list[tuple[int, int, list[Hit]]] = []
    reach = -1
    for (start, end), entries in sorted(grouped.items(), key=lambda item: (item[0][0], -item[0][1])):
        if start < reach:
            continue
        out.append((start, end, entries))
        reach = end
    return out


def chosen_entry(entries: Sequence[Hit], before: dict[tuple[int, int], str]) -> Hit:
    """The entry written at a place: the one the text was read with before, where it is still there, else the one
    marked first."""
    if before:
        was = before.get((entries[0].start, entries[0].end))
        if was is not None:
            for hit in entries:
                if hit.entity_id == was:
                    return hit
    return entries[0]


# A JSON number as the step reads one in its place (``protocols.base.plain_number``'s, or a rule's field as written):
# its sign, its whole part, and its decimals.
_NUMBER_PLACE = re.compile(r"-?([0-9]+)(?:\.([0-9]+))?")


def whole_integer(text: str, start: int, end: int) -> bool:
    """Whether ``text[start:end]``, a phone's or a card's digits found in a JSON number's place (``text``, the number
    as the step reads it there), is that number's whole integer part, and its value that integer: no point among its
    digits, nothing after its point but zeros (an integral float, `393389140233.0`, is its digits: design section 6),
    no exponent. A point in a number's place is the number's own, never a separator of a phone's groups: a tool's
    `33891402.33`, `0.3389140233` or `3389140233.5` holds no phone (Task 12's review), where prose's `338.914.0233`
    does."""
    found = _NUMBER_PLACE.fullmatch(text)
    if found is None:
        return False
    decimals = found.group(2)
    return (start, end) == found.span(1) and not (decimals and decimals.strip("0"))


def number_values(text: str) -> set[str]:
    """The numbers ``text`` may be, without the zeros that end their decimals (``loose.number_value``)."""
    return {number_value(reading) for reading in number_readings(text)}


# A model's text is asked of the vault for a fake that holds a place (``Engine._adopted``): from a word's edge to a
# word's edge of the place's run, at most ``_STRETCH_EDGES`` edges and ``_STRETCH_REACH`` characters on each side.
_STRETCH_EDGES = 8
_STRETCH_REACH = 64


def stretches(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """Where a fake as written that holds ``text[start:end]`` may stand around it (``Engine._adopted``): the place
    itself first, then from a word's edge to a word's edge (where a letter or a digit meets another character) of the
    run of characters with no blank that holds it, at most ``_STRETCH_EDGES`` edges and ``_STRETCH_REACH`` characters
    away on each side; a fake drawn in its value's shape (`inv_QTP-9921-0047_v2` for `inv_BKR-4410-2981_v2`) holds a
    code there."""
    low, high = start, end
    while low > 0 and start - low < _STRETCH_REACH and not text[low - 1].isspace():
        low -= 1
    while high < len(text) and high - end < _STRETCH_REACH and not text[high].isspace():
        high += 1
    lefts = [start]
    for at in range(start - 1, low - 1, -1):
        if len(lefts) > _STRETCH_EDGES:
            break
        if at == low or text[at - 1].isalnum() != text[at].isalnum():
            lefts.append(at)
    rights = [end]
    for at in range(end + 1, high + 1):
        if len(rights) > _STRETCH_EDGES:
            break
        if at == high or text[at - 1].isalnum() != text[at].isalnum():
            rights.append(at)
    return [(left, right) for left in lefts for right in rights]


def read_as(written: str) -> str | None:
    """How ``written`` reads where it holds an escape (``escapes.uncached``), else None."""
    if not _ESCAPE_SIGNS.search(written):
        return None
    found = uncached(written)
    return found.text if found is not None else None


_GROUPINGS = ("", ",", ".", " ", "'", "\u00a0", "\u202f", "\u2009")  # none, or a sign between groups of three


def number_layouts(value: str) -> list[str]:
    """How the fake of a `DATA` number (``vault.data_number``: drawn in its value's layout) whose number is ``value``
    (``loose.number_value``'s: `2145.1`) may be written, as the vault is asked for one where a model writes it in
    another layout (``Engine._adopted``): its decimals as they are or ended with zeros up to two (`2145.1`,
    `2145.10`), a point or a comma before them, its whole part as it is or grouped by threes (`2,145.10`, `2.145,10`,
    `2 145,10`)."""
    whole, _, decimals = value.partition(".")
    tails = [decimals.ljust(size, "0") for size in range(len(decimals), max(len(decimals), 2) + 1)]
    out: list[str] = []
    for sign in _GROUPINGS if len(whole) > 3 else ("",):
        grouped = whole
        if sign:
            head = len(whole) % 3 or 3
            grouped = sign.join([whole[:head], *(whole[at : at + 3] for at in range(head, len(whole), 3))])
        for tail in tails:
            if not tail:
                out.append(grouped)
                continue
            out.extend(f"{grouped}{point}{tail}" for point in (".", ",") if point != sign)
    return out


def written(found: Marked, hit: Hit, *, number: bool, regions: Sequence[str]) -> str | None:
    """What is written in ``hit``'s place for ``found``, its entry: the fake laid out as the place is (module
    docstring); None where nothing may be (a JSON number whose fake reads two ways)."""
    fake = found.fake
    if found.kind == "digits":
        return _digits_laid(found, hit.written, regions, plain=number)
    if number:
        return number_key(fake)
    if found.kind in NUMBERS:
        # The place is the number the text holds, from its first digit to its last: its sign and its currency stand
        # around it, and stay (`-4500.05` is written `-2145.10`, never `--2145.10`).
        return number_core(fake)
    if hit.kind in NUMBERS:
        return fake
    return laid_out(fake, hit.written, found.keys[0])


def signed(text: str, start: int, token: str, hit: Hit) -> str:
    """``token``, the fake an amount's or an integer's place at ``start`` in ``text`` would be written as in a JSON
    number (``written``, which leaves the place's sign outside it), with that sign: what the one test of both sides
    asks of (design section 4's (*) rule, condition 3: the token's sign is the fake's). A refund a tool repeats
    (`Paid -4500.05 today.`) is asked of as `-2145.10`; a phone or a card has no sign."""
    return "-" + token if hit.kind in NUMBERS and minus_before(text, start) else token


def laid_out(fake: str, place: str, value: str) -> str:
    """A code's or a phrase's ``fake`` written as ``place`` writes ``value``: as it is where the place is the value, in
    the place's case where it is the value in another case, and where the place regroups the value's letters and digits
    (`aft 8659 3438`), the fake's letters and digits laid on the place's own separators and case (`ees 1878 6009`); the
    fake as it is where the two keys do not line up."""
    if place == value:
        return fake
    if place.lower() == value.lower():
        return _cased(fake, place)
    key = loose_key(fake)
    letters = [c for c in place if c.isascii() and c.isalnum()]
    if len(letters) != len(key) or loose_key(place) != loose_key(value):
        return _cased(fake, place)
    out: list[str] = []
    at = 0
    for c in place:
        if c.isascii() and c.isalnum():
            drawn = key[at]
            at += 1
            out.append(drawn.lower() if c.islower() else drawn.upper())
        else:
            out.append(c)
    return "".join(out)


def _cased(fake: str, place: str) -> str:
    if place.islower():
        return fake.lower()
    if place.isupper():
        return fake.upper()
    return fake


def _digits_laid(found: Marked, place: str, regions: Sequence[str], *, plain: bool) -> str | None:
    """A phone's or a card's fake digits written as ``place`` writes its value's: the whole number's or the national
    number's, the one the place holds, laid on the place's own separators (`313 697 6854` for `338 914 0233`); in a
    JSON number's place, the digits alone."""
    digits = "".join(c for c in place if c.isdigit())
    fake_digits = "".join(c for c in found.fake if c.isdigit())
    if len(found.keys) > 1 and digits == found.keys[1]:
        national = national_key(found.fake, regions)
        fake_digits = national if national is not None and national.isdigit() else fake_digits
    if plain or len(fake_digits) != len(digits):
        return fake_digits if plain or len(fake_digits) == len(digits) else _spread(fake_digits, place)
    out: list[str] = []
    at = 0
    for c in place:
        if c.isdigit():
            out.append(fake_digits[at])
            at += 1
        else:
            out.append(c)
    return "".join(out)


def _spread(digits: str, place: str) -> str:
    """Digits of another count than the place's: the place's leading sign or `+` kept, the digits after it."""
    lead = place[: len(place) - len(place.lstrip("+ "))]
    return f"{lead}{digits}"


class Regions:
    """Places of a text, merged and in order, asked whether a place meets one of them in logarithmic time: a text of a
    thousand values masked and a hundred hits is read in a thousand steps, not a hundred thousand."""

    __slots__ = ("_ends", "_starts")

    def __init__(self, spans: Iterable[tuple[int, int]]) -> None:
        merged: list[list[int]] = []
        for start, end in sorted(spans):
            if merged and start <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        self._starts = [start for start, _ in merged]
        self._ends = [end for _, end in merged]

    def meets(self, start: int, end: int) -> bool:
        """Whether ``[start, end)`` meets one of the places (an empty place meets the one it stands in)."""
        at = bisect_right(self._starts, max(start, end - 1)) - 1
        return at >= 0 and self._ends[at] > start


def masked_places(replacements: Sequence[Replacement]) -> list[tuple[int, int]]:
    """Where each of ``replacements`` (in the original text's places, none over another) stands in the masked text."""
    out: list[tuple[int, int]] = []
    delta = 0
    for found in sorted(replacements, key=lambda r: r.start):
        start = found.start + delta
        out.append((start, start + len(found.replacement)))
        delta += len(found.replacement) - (found.end - found.start)
    return out


def masked_lines(
    replacements: Sequence[Replacement], lines: Sequence[tuple[int, int, frozenset[str]]]
) -> list[tuple[int, int, frozenset[str]]]:
    """``lines`` (known lines of the original text, each with its entries: ``Engine.known_lines``) where they stand in
    the masked text (``replacements``: in the original text's places, none over another): a replacement that begins
    inside a line takes it to its end."""
    ordered = sorted(replacements, key=lambda r: r.start)
    starts = [found.start for found in ordered]
    gained = list(accumulate(len(found.replacement) - (found.end - found.start) for found in ordered))

    def at(place: int) -> int:  # what the masked text gained before ``place``, by the replacements begun before it
        index = bisect_left(starts, place)
        return place + (gained[index - 1] if index else 0)

    return [(at(start), at(end), ids) for start, end, ids in lines]


def in_known_line(hit: Hit, lines: Sequence[tuple[int, int, frozenset[str]]], *, numbers: bool = False) -> bool:
    """Whether ``hit`` is of a known line's own (``masked_lines``), inside it: a word or a date of one of the line's
    entries; and, ``numbers`` (``Engine.hides_numbers``: its request's calls put numbers back), an amount or an integer
    of one of them, which the one test of both sides then decides (``by_both_sides``). A number of the rest stays
    (design section 4: "numbers: stay")."""
    if not lines:
        return False
    if hit.kind == "other":
        if number_readings(hit.written):
            return False
    elif not (numbers and hit.kind in NUMBERS):
        return False
    return any(start <= hit.start and hit.end <= end and hit.entity_id in ids for start, end, ids in lines)


class OriginalPlaces:
    """A masked text's places as the original text has them, for a place outside every replacement (``replacements``,
    in the original text's places, none over another): the last step's replacements join the others so."""

    __slots__ = ("_deltas", "_starts")

    def __init__(self, replacements: Sequence[Replacement]) -> None:
        self._starts: list[int] = []  # where each replacement starts in the masked text
        self._deltas: list[int] = []  # what the masked text gained up to the end of each
        delta = 0
        for found in sorted(replacements, key=lambda r: r.start):
            self._starts.append(found.start + delta)
            delta += len(found.replacement) - (found.end - found.start)
            self._deltas.append(delta)

    def original(self, at: int) -> int:
        """Where ``at``, a place of the masked text outside every replacement, stands in the original text."""
        index = bisect_right(self._starts, at) - 1
        return at - (self._deltas[index] if index >= 0 else 0)


class Within:
    """Places a place may lie wholly inside (a fake of the conversation where it stands), none merged: two fakes side
    by side hold no place across them."""

    __slots__ = ("_reach", "_starts")

    def __init__(self, spans: Iterable[tuple[int, int]]) -> None:
        ordered = sorted(spans)
        self._starts = [start for start, _ in ordered]
        self._reach = list(accumulate((end for _, end in ordered), max))  # the farthest end of those up to each

    def holds(self, start: int, end: int) -> bool:
        """Whether ``[start, end)`` lies wholly inside one of the places."""
        at = bisect_right(self._starts, start) - 1
        return at >= 0 and self._reach[at] >= end


# Around a place, a fake that may hold it is looked for as far as it reaches, ``ESCAPED_MOST`` times as far where an
# escape may write it (a character as `\u00e8`, a byte of it as `\xc3` or `%C3`, `&#232;`).
ESCAPED_MOST = 16
_ESCAPE_SIGNS = re.compile(r"[\\%&]")
_JOINT = "\x00"  # between two fakes in ``Fakes._joined``: no fake and no place holds one

Fake = tuple[str, str, EntityClass]  # a fake (or how a fake written in escapes reads), its type and class


class _FakesLog:
    """The fakes of a conversation, as ``Fakes`` reads them, appended to and never changed in place: each fake once
    (``_fakes``, each one's index in ``_index``), each of its forms (composed and decomposed apart) a piece of the text
    the places' texts are looked for in at once (``_chunks``, joined by ``_JOINT``), with where it begins there
    (``_begins``) and its fake's index (``_of``). A view of it (``Fakes``) reads what it holds below its length, which
    nothing appended after changes; it is appended to by its newest view alone, one thread at a time (``_lock``). The
    joined text of the fakes below a length and its UTF-8, the last made (``_joined``)."""

    __slots__ = ("_begins", "_chunks", "_fakes", "_index", "_joined", "_lock", "_of")

    def __init__(self) -> None:
        self._fakes: list[Fake] = []
        self._index: dict[Fake, int] = {}
        self._begins: list[int] = []
        self._of: list[int] = []
        self._chunks: list[str] = []
        self._joined: tuple[int, str, bytes, int] | None = None
        self._lock = threading.Lock()

    def _add(self, fakes: Iterable[Fake]) -> None:
        """``fakes`` appended, each not held yet (a fake's text empty, or holding ``_JOINT``, never): under ``_lock``,
        or before any view of it is made. Each fake's index set, then its forms, then the fake itself, so that a view
        made before reads none of it."""
        begins = self._begins[-1] + len(self._chunks[-1]) + len(_JOINT) if self._chunks else 0
        for fake in fakes:
            if not fake[0] or _JOINT in fake[0] or fake in self._index:
                continue
            at = len(self._fakes)
            self._index[fake] = at
            for form in forms(fake[0]):
                self._begins.append(begins)
                self._of.append(at)
                self._chunks.append(form)
                begins += len(form) + len(_JOINT)
            self._fakes.append(fake)

    def _below(self, length: int) -> _FakesLog:
        """A log of its own holding what this one holds below ``length``: what a view that is not the newest grows
        from, as each copy grew before 0.19.1."""
        out = _FakesLog()
        parts = bisect_left(self._of, length)
        out._fakes = self._fakes[:length]
        out._index = {fake: at for at, fake in enumerate(out._fakes)}
        out._begins, out._of, out._chunks = self._begins[:parts], self._of[:parts], self._chunks[:parts]
        return out


class Fakes:
    """The fakes of a conversation (``Fake``: each as ``known._Part`` reads it, and how one written in escapes reads),
    ``whole`` those found only where they stand as whole words (``vault.short_fake``'s), which ``within`` reads as
    ``Masker.surrogates_in`` reads the vault's: but first those that may hold a place at all, those whose text holds
    the place's, so that a conversation of twenty thousand values is read for none of them in a text where none holds
    one (read for every fake of it, a megabyte full of numbers cost seconds).

    A view of its conversation's fakes (``_FakesLog``): those its log holds below its length, read so whatever is added
    after. Immutable: ``plus`` answers one with more, appended to the same log where this view is its newest (0.19.1's
    Task 1: a copy of the whole conversation at each new value cost a quadratic time over a long history), else to a
    copy. The text its fakes are looked for in is joined at its first reading (most views are never read), and kept
    with the log by its length."""

    __slots__ = ("_length", "_log", "_text", "whole")

    def __init__(self, fakes: Iterable[Fake] = (), whole: Iterable[str] = ()) -> None:
        log = _FakesLog()
        log._add(fakes)
        self._log = log
        self._length = len(log._fakes)
        self._text: tuple[str, bytes, int] | None = None
        self.whole = frozenset(whole)

    @classmethod
    def _view(cls, log: _FakesLog, length: int, whole: frozenset[str]) -> Fakes:
        out = cls.__new__(cls)
        out._log, out._length, out._text, out.whole = log, length, None, whole
        return out

    @property
    def _fakes(self) -> list[Fake]:
        """Its fakes, in their order (a copy)."""
        return self._log._fakes[: self._length]

    @property
    def bytes(self) -> int:
        """What it takes, roughly: the joined text of its fakes (in a string and its UTF-8), and each fake."""
        log = self._log
        parts = bisect_left(log._of, self._length)
        joined = log._begins[parts - 1] + len(log._chunks[parts - 1]) if parts else 0
        return 3 * joined + self._length * _VALUE_BYTES

    def _joined(self) -> tuple[str, bytes, int]:
        """The text its fakes' forms are looked for in, each fake composed and decomposed too, ``_JOINT`` between two;
        its UTF-8; and how many forms it holds. Joined at the first reading of a view, kept with the log (the last
        joined: a view of the same length reads it too) and with the view."""
        text = self._text
        if text is None:
            log, length = self._log, self._length
            kept = log._joined
            if kept is not None and kept[0] == length:
                text = kept[1:]
            else:
                parts = bisect_left(log._of, length)
                joined = _JOINT.join(log._chunks[:parts])
                text = (joined, joined.encode("utf-8", "surrogatepass"), parts)
                log._joined = (length, *text)
            self._text = text
        return text

    def plus(self, fakes: Iterable[Fake], whole: Iterable[str] = ()) -> Fakes:
        """These fakes and ``fakes``: appended to their log where this view is its newest, else to a copy of what it
        holds below this view's length (another view of it grew meanwhile, another request of the conversation's)."""
        log, length = self._log, self._length
        index = log._index
        more = [fake for fake in dict.fromkeys(fakes) if index.get(fake, length) >= length]
        added = set(whole)
        whole = self.whole if added <= self.whole else self.whole | added
        if not more and whole is self.whole:
            return self
        with log._lock:
            if len(log._fakes) != length:
                log = log._below(length)
            log._add(more)
            return Fakes._view(log, len(log._fakes), whole)

    def holding(self, readings: Collection[str]) -> dict[str, list[int]]:
        """The fakes whose text holds each of ``readings`` (as written, composed or decomposed), by their index: one
        reading of the fakes for all of them."""
        wanted = [Term(reading, "PLACE", case_sensitive=True, whole_word=False) for reading in readings if reading]
        if not wanted or not self._length:
            return {}
        out: dict[str, list[int]] = {}
        joined, data, parts = self._joined()
        begins, of = self._log._begins, self._log._of
        # Each place's text composed and decomposed too (``_TermSet``'s), named as it was given. RE2's ordinary memory,
        # for this reading alone: in proportion to the places' texts, the fakes of 19,500 values were read in 31 ms
        # for 600 places, 3 ms so.
        matcher = _TermSet(wanted, parted=True, every=True)
        for start, _, term in matcher.finditer(joined, data):
            index = of[bisect_right(begins, start, 0, parts) - 1]
            held = out.setdefault(term[0], [])
            if not held or held[-1] != index:
                held.append(index)
        return out

    def holding_each(self, groups: Sequence[Collection[str]]) -> list[Mapping[str, list[int]]]:
        """What ``holding`` answers for each of ``groups`` (the readings of the places of the texts of one call of the
        step), those of ASCII characters alone read in one reading of the fakes for all of them. A reading so is one
        term, written one way only, in one part of the alternations (``_TermSet``'s ``every``: every term at every
        place, in the order they stand), so that its fakes are found the same, in the same order, whatever else is
        looked for with it. A group with another reading is read alone, as before: its composed and decomposed forms
        may stand in two parts of the alternations, or be another reading's, which the reading of others with it would
        change."""
        plain = [all(reading.isascii() for reading in group) for group in groups]
        shared = {reading for group, simple in zip(groups, plain, strict=True) if simple for reading in group}
        found = self.holding(shared) if sum(plain) > 1 else None
        return [
            {reading: found[reading] for reading in group if reading in found}
            if found is not None and simple
            else self.holding(group)
            for group, simple in zip(groups, plain, strict=True)
        ]

    def within(
        self,
        text: str,
        places: Sequence[tuple[int, int, str]],
        value_wins: Callable[[set[str]], bool],
        held: Mapping[str, list[int]] | None = None,
    ) -> Within:
        """Where the fakes stand in ``text`` that may hold one of ``places`` (each as it stands and how it reads there),
        read around those places alone, as far as one of them reaches: as ``Masker.surrogates_in`` finds a fake (as
        written, composed and decomposed, where escapes write it, a short one inside a word too, as a conversation's
        restore puts it back there), but where its reading is a value the vault knows (``value_wins``: the value
        wins). ``held``: what ``holding`` answers for the places' readings, when it was asked already
        (``holding_each``)."""
        every = self._log._fakes  # read below this view's length alone: ``holding``'s indexes are
        chosen: dict[int, None] = {}
        near: list[tuple[int, int, int]] = []  # each place a fake may hold, and how far the longest of them reaches
        found = self.holding({reading for _, _, reading in places}) if held is None else held
        for start, end, reading in places:
            if found.get(reading):
                chosen.update(dict.fromkeys(found[reading]))
                near.append((start, end, max(len(every[at][0]) for at in found[reading])))
        if not near:
            return Within(())
        fakes = [every[at] for at in chosen]
        # ``KnownValuesDetector`` reads fakes as ``known._Part``'s echo detectors do: a short one inside a word apart.
        echo = KnownValuesDetector(fakes, rule="echo", whole=self.whole)
        shorts = [fake for fake in fakes if fake[0] in self.whole]
        inside = KnownValuesDetector(shorts, rule="echo") if shorts else None
        ctx = DetectContext()

        def read(window: str) -> list[Span]:
            spans = list(echo.detect(window, ctx))
            if inside is not None:
                spans = sorted([*spans, *inside.detect(window, ctx)], key=lambda span: (span.start, -span.end))
            return spans

        windows: list[list[int]] = []
        for start, end, longest in sorted(near):
            reach = longest * ESCAPED_MOST
            if not _ESCAPE_SIGNS.search(text, max(0, start - reach), min(len(text), end + reach)):
                reach = longest
            a, b = max(0, start - reach), min(len(text), end + reach)
            if windows and a <= windows[-1][1]:
                windows[-1][1] = max(windows[-1][1], b)
            else:
                windows.append([a, b])
        spans: list[tuple[int, int]] = []
        for a, b in windows:
            window = text[a:b]
            for span in read_escaped(window, read):
                if not value_wins(_composed_or_not(window[span.start : span.end], span.value)):
                    spans.append((span.start + a, span.end + a))
        return Within(spans)


_VALUE_BYTES = 160  # a fake kept in a tuple, a list and a set, and its place in two lists, beside its characters


def _composed_or_not(found: str, reads: str | None) -> set[str]:
    """How a text found as a fake is written and how it reads, each composed and decomposed too (``Masker``'s)."""
    forms = {found} if reads is None else {found, reads}
    return forms | {unicodedata.normalize(how, form) for form in forms if not form.isascii() for how in ("NFC", "NFD")}
