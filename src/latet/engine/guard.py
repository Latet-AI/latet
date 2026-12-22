"""The guard: the places of a restored text where a fake of the vault may still be (design §2).

``leftovers`` reads a text as the restorer gave it back (``rehydrate.Restored``), outside the values it put back, and
reports each place by its type, class, position and one reason (``Reason``), never its text, so that a token that may
only unmask learns as little as it can from the list. Without a scope (the fakes of the masked text the model was
shown) only the checks that hold for a whole vault run, `ambiguous` and `name-part`; the others would fire on any city
or any four digits of a large vault. ``conversation_leftovers`` reads a block of a conversation's answer so, with the
conversation's fakes for its scope and rules sized for it (design section 6, revision items 11 and 15).
"""

from __future__ import annotations

import bisect
import decimal
import functools
import re
import threading
import unicodedata
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, overload

from latet.engine import json_numbers
from latet.engine.loose import (
    CONVERSATION_DIGITS,
    DATA_NUMBER_DIGITS,
    LOOSE_TYPES,
    PART_SHORTEST,
    WINDOW_SHORTEST,
    loose_key,
    may_be_key,
    national_key,
    number_digits,
    number_runs,
    number_value,
    passed,
    shifted,
    squeezed,
)
from latet.engine.rehydrate import Refusal, Restored
from latet.engine.surrogates.data.exonyms import EXONYMS
from latet.engine.surrogates.data.names import ordinary
from latet.engine.vault import Entity, Vault, data_code, data_number, fake_parts, fake_reading, restored_whole

# Why a place is reported, one code a place and no more (why a loose key was refused is not said): in the order the
# checks are made, the first that claims a place keeping it; `not-checked` (a text the lookups could not cover) is
# given by the caller (``Engine.unmask_checked``).
Reason = Literal["ambiguous", "name-part", "digits", "number", "accents", "translated", "not-checked"]

DIGITS_SHORTEST = 4  # the digits of a run read as a fake's last ones (`card ending in 4821`), at least
# The types whose fake a conversation's answer may name by its last DIGITS_SHORTEST digits alone, reported so for a fake
# of the request's own (``conversation_leftovers``, Ruling P2-23): a card, an IBAN, a phone. Any other's last digits
# need ``loose.CONVERSATION_DIGITS``, as for a fake of an earlier request.
LAST_DIGITS_TYPES = frozenset({"CREDIT_CARD", "IBAN", "PHONE"})
# What says a run of digits is a fake's last ones (Ruling P2-24), before which alone the four digits of a fake of the
# request are reported: these words, read casefolded and without accents, a few words before the run (``_cued``)...
LAST_DIGITS_CUES = (
    *("ending", "ends in", "ending in", "last 4", "last four"),
    *("termina", "terminante", "finisce", "che finisce", "ultime 4", "ultime quattro"),
    *("endet", "endend auf", "letzte 4", "letzten 4", "letzten vier"),
    *("se termine", "se terminant", "finissant par", "derniers 4", "quatre derniers"),
    *("termina en", "terminada en", "terminado en", "últimos 4", "últimos cuatro"),
)
CUE_WORDS_BETWEEN = 3  # words a cue may stand before the run, at most (`ending in the digits 1234`)
CUE_REACH = 64  # characters before a run read for its cue
# ... or a mask right before it: two characters or more of these (`**** 1234`, `xxxx-1234`), separators between.
_MASKED = re.compile("[*xX\u2022\u00b7#]{2,}[ \t\u00a0./-]*$")
# The most characters between two letters or digits of a loose key found in a text squeezed (``_in_text``), past the
# tags, character references and percent escapes it passes over: a line break and some blanks, never a stretch of
# blanks that parts two numbers.
SQUEEZED_GAP = 40

# The combining marks a word holds where it is written apart (`o` and U+0300 for `ò`): the blocks of diacritics.
_MARKS = "".join(
    f"{chr(first)}-{chr(last)}"
    for first, last in ((0x0300, 0x036F), (0x1AB0, 0x1AFF), (0x1DC0, 0x1DFF), (0x20D0, 0x20FF), (0xFE20, 0xFE2F))
)
# A word: a letter, then letters and combining marks. Digits and an underscore end it (`marco` of `user_marco42`).
_WORD = re.compile(rf"[^\W\d_](?:[^\W\d_]|[{_MARKS}])*")
_DIGIT_RUN = re.compile(rf"(?<![0-9])[0-9]{{{DIGITS_SHORTEST},}}(?![0-9])")  # a whole number, ASCII digits
# A character no word holds (``words_after``): no letter and no combining mark of ``_MARKS``; and the last one before a
# place, found by one search from a floor (``.*`` takes all, then gives back to the last).
_BREAK = re.compile(rf"[^\w{_MARKS}]|[\d_]")
_LAST_BREAK = re.compile(rf"(?s).*(?:{_BREAK.pattern})")


@dataclass(frozen=True, slots=True)
class Place:
    """A place of a text where a fake may still be: the type and class of the entity it may be ("" where none is
    known), where it is (``start`` to ``end``, in code points of the restored text), and why (``reason``). Never the
    text there, a value's or a fake's."""

    type: str
    eclass: str
    start: int
    end: int
    reason: Reason

    def as_json(self) -> dict[str, object]:
        return {"type": self.type, "class": self.eclass, "start": self.start, "end": self.end, "reason": self.reason}


@dataclass(frozen=True, slots=True)
class Unmasked:
    """A text unmasked and checked (``Engine.unmask_checked``): the text restored, how many values were put back in it
    (``restored``), how many of them by a loose match (``loose``), how many times a part of a person's fake was put back
    alone (``restored_parts``: `Rizzo`, `L. Rizzo` of `Luca Rizzo`, each match), the places where a fake may still be
    (``unrestored``, ``leftovers``), and whether the text holds a fake that the masked text given with it does not
    (``shown_mismatch``)."""

    text: str
    restored: int
    loose: int
    restored_parts: int
    unrestored: list[Place]
    shown_mismatch: bool


class _Taken:
    """The places of a text taken, none over another: the values restored, then each place reported."""

    __slots__ = ("_spans",)

    def __init__(self, spans: Iterable[tuple[int, int]]) -> None:
        self._spans = sorted((start, end) for start, end in spans if start < end)

    def free(self, start: int, end: int) -> bool:
        at = bisect.bisect_left(self._spans, (start, end))
        before = at == 0 or self._spans[at - 1][1] <= start
        return before and (at == len(self._spans) or end <= self._spans[at][0])

    def take(self, start: int, end: int) -> None:
        bisect.insort(self._spans, (start, end))

    def __bool__(self) -> bool:
        return bool(self._spans)


def _letters(word: str) -> int:
    return sum(not unicodedata.combining(c) for c in word)


def name_words(text: str) -> tuple[tuple[int, int, str], ...]:
    """The words of ``text`` of ``loose.PART_SHORTEST`` letters or more, each with where it is: those a part of a
    person's fake may be. A check reads each text's once a call (``Vault.text_words``, which keeps them). A word of
    ASCII letters alone has as many letters as characters, counted without reading each (plan 2's Task 3b)."""
    return tuple(
        (m.start(), m.end(), word)
        for m in _WORD.finditer(text)
        if len(word := m.group()) >= PART_SHORTEST and (word.isascii() or _letters(word) >= PART_SHORTEST)
    )


def words_after(
    before: str,
    read: Sequence[tuple[int, int, str]],
    after: str,
    spans: Sequence[tuple[int, int]],
    sources: Sequence[tuple[int, int]],
) -> tuple[tuple[int, int, str], ...]:
    """``name_words(after)``, where ``after`` is ``before`` with each run ``sources[k]`` replaced by what stands at
    ``spans[k]`` (a restore: ``rehydrate.Restored``) and the same everywhere else, and ``read`` is
    ``name_words(before)``: the words between the two characters around each replacement that no word holds (one that
    is no letter and no mark, ``_BREAK``) read again from ``after``, the others moved with the text. No word holds such
    a character, and a word begins at a letter, so that what lies between two of them is read alike in either text. A
    text restored is read again only around its replacements (plan 2's Task 3b): the sources in order, each stretch
    found by one search each way from the end of the one before, a source within a stretch widening that stretch, so
    that a text of no such character for long (minified JSON, Chinese) is read once, not once a replacement."""
    if not sources:
        return tuple(read)
    blanks: list[tuple[int, int]] = []
    for low, high in sources:
        if blanks and low <= blanks[-1][1]:  # within the stretch before (or at its edge): that one widened
            low, reached = blanks.pop()
            high = max(high, reached)
        else:
            floor = blanks[-1][1] if blanks else 0
            last = _LAST_BREAK.match(before, floor, low)
            low = last.end() if last is not None else floor
        after_it = _BREAK.search(before, high)
        blanks.append((low, after_it.start() if after_it is not None else len(before)))
    move = shifted(sources, spans)
    found: list[tuple[int, int, str]] = []
    left = iter(read)
    word = next(left, None)
    for low, high in blanks:
        while word is not None and word[0] < low:
            found.append((move(word[0]), move(word[1]), word[2]))
            word = next(left, None)
        while word is not None and word[0] < high:
            word = next(left, None)
        offset = move(low)
        end = move(high) if high < len(before) else len(after)
        found.extend((offset + start, offset + stop, text) for start, stop, text in name_words(after[offset:end]))
    while word is not None:
        found.append((move(word[0]), move(word[1]), word[2]))
        word = next(left, None)
    return tuple(found)


def _bare(word: str) -> str:
    """``word`` casefolded, its marks taken out (``unicodedata.normalize("NFKD")``, the combining marks dropped)."""
    return "".join(c for c in unicodedata.normalize("NFKD", word.casefold()) if not unicodedata.combining(c))


def _read(word: str) -> str:
    """``word`` as a list's word is written (NFC: `ò`, not `o` and U+0300), casefolded (ASCII: lowered, the same)."""
    return word.lower() if word.isascii() else unicodedata.normalize("NFC", word).casefold()


def clear_words(
    text: str, fakes: Iterable[tuple[int, int]], words: Iterable[tuple[int, int, str]] | None = None
) -> frozenset[str]:
    """The words of ``text`` of ``loose.PART_SHORTEST`` letters or more outside the places ``fakes`` (where the fakes
    found in it are, none over another), as ``leftovers`` reads a word (``_read``: NFC, casefolded): what a masked text
    holds in clear, ``leftovers``'s ``shown_clear``. A word that touches a fake's place is not in clear. ``words``:
    ``text``'s, as ``name_words`` reads them, where the caller holds them already (``Vault.text_words``)."""
    taken = _Taken(fakes)
    read = name_words(text) if words is None else words
    if not taken:  # no fake's place: every word
        return frozenset(_read(word) for _, _, word in read)
    return frozenset(_read(word) for start, end, word in read if taken.free(start, end))


def _fake(entity: Entity) -> str:
    """``entity``'s fake as it reads (``vault.fake_reading``), as a model writes it."""
    return fake_reading(entity) or entity.surrogate


def _scope_keys(scope: Iterable[Entity], regions: Sequence[str]) -> list[tuple[list[str], Entity]]:
    """The loose keys of each fake of ``scope`` of ``loose.LOOSE_TYPES`` (its own, and a phone's national number read
    in ``regions``), and of each `DATA` code (``vault.data_code``, plan 2's Task 6), with its entity: what ``_tails``
    and ``_in_text`` look for."""
    keyed: list[tuple[list[str], Entity]] = []
    for entity in scope:
        if entity.etype not in LOOSE_TYPES:
            if (code := data_code(entity)) is not None:
                keyed.append(([code], entity))
            continue
        fake = _fake(entity)
        national = national_key(fake, regions) if entity.etype == "PHONE" else None
        keyed.append((list(dict.fromkeys(key for key in (loose_key(fake), national) if key)), entity))
    return keyed


def _tails(text: str, scope: Sequence[Entity], vault: Vault) -> list[tuple[str, Entity]]:
    """The loose keys of the fakes of ``scope`` of ``loose.LOOSE_TYPES`` (a phone's national number too) and of its
    `DATA` codes (``_scope_keys``: a code ending in `2024` makes every `2024` of the text a `digits` place), each with
    its entity, leaving out a fake that ``text`` holds whole by one of its keys, in a run of letters and digits as a
    loose match reads one (``Vault.loose_windows``: bounded on a server's, where a fake past them counts as not held
    whole): its last digits there are part of it, and a restore or a refusal speaks for it."""
    keyed = _scope_keys(scope, vault.phone_regions)
    if not keyed:
        return []
    # The longest window from each start (they come shortest first), one apart from the next.
    written = "\n".join({window.start: window.key for window in vault.loose_windows(text)}.values())
    return [(key, entity) for keys, entity in keyed if not any(key in written for key in keys) for key in keys]


# A letter or a digit of any script (`\w` without the underscore): one in what stands between two letters or digits of
# a loose key found in a text squeezed, past what ``loose.squeezed`` passed over, parts them (prose, in any language).
_LETTER_OR_DIGIT = re.compile(r"[^\W_]")


def _joins(gap: str, tags: bool) -> bool:
    """Whether ``gap``, the text between two letters or digits of a loose key found in a text squeezed (``tags``: its
    tags passed over, ``loose.squeezed``), may stand inside one fake as written: once what was passed over is taken out
    (``loose.passed``), ``SQUEEZED_GAP`` characters at most and no letter or digit of any script (prose parts two
    numbers; for a key of digits, the text's letters are none of it)."""
    if not gap:
        return True
    rest = passed(gap, tags=tags)
    return len(rest) <= SQUEEZED_GAP and _LETTER_OR_DIGIT.search(rest) is None


# Past this many keys of one kind (of digits, or of letters and digits) in scope, ``_occurrences`` finds them all in
# one pass of one compiled search shaped as a trie of the keys, an automaton run in C, where below it one
# ``str.find`` a key costs less. Measured over 500 log lines of the benchmark (plan 2's Task 5 report, fix round 1),
# the search compiled anew (as for each item of an applications call with its own ``shown``) and cached (the same
# keys again): at 64 keys, 1.2 ms one find a key, 1.3 ms compiled anew, 0.27 ms cached; at 1,000 keys, 17.7 ms,
# 14.0 ms and 0.4 ms.
ONE_PASS_KEYS = 64
# The longest key the one search holds (``_one_pass``): a longer one is looked up alone (``str.find``, ``in``). The
# search is nested a level for each key that ends inside a longer one, and its making recurses a level for each
# character, so that a `DATA` number of strict data mode with hundreds of decimals, whose rounded and cut forms each
# begin the next, went past what Python's `re` reads (a RecursionError from 350 decimals, where the request was
# prepared: each request of its conversation failed). No key a model regroups is this long (an IBAN has 34 characters
# at most); a number's forms past it are a few, looked up alone.
ONE_PASS_LONGEST = 64
_NOT_DIGITS = re.compile(r"[^0-9]+")
_NOT_KEY = re.compile(r"[^A-Za-z0-9]+")


@functools.lru_cache(maxsize=64)
def _one_pass(keys: tuple[str, ...]) -> re.Pattern[str]:
    """One search for ``keys`` (sorted, none longer than ``ONE_PASS_LONGEST``), shaped as their trie (a key's characters
    once for every key they begin), in a lookahead so that it stops at each place where one of them begins, overlapping
    ones too."""
    trie: dict[str, dict] = {}
    for key in keys:
        node = trie
        for c in key:
            node = node.setdefault(c, {})
        node[""] = {}

    def shaped(node: dict[str, dict]) -> str:
        branches = [re.escape(c) + shaped(child) for c, child in sorted(node.items()) if c]
        if not branches:
            return ""
        body = branches[0] if len(branches) == 1 else "(?:" + "|".join(branches) + ")"
        return f"(?:{body})?" if "" in node else body

    return re.compile(f"(?=(?:{shaped(trie)}))")


def _occurrences(squeeze: str, keys: Collection[str]) -> Iterator[tuple[int, str]]:
    """Where each of ``keys`` (distinct, ``WINDOW_SHORTEST`` long or more) begins in ``squeeze``, overlapping ones too,
    with the key: one ``str.find`` a key up to ``ONE_PASS_KEYS`` keys; past them, in a text so short that it has fewer
    runs than there are keys (a tool input's number, read one at a time: final review, agent I2), each run of it
    looked up; else one pass of ``_one_pass`` for them all, but those longer than ``ONE_PASS_LONGEST``, found alone."""
    if len(keys) <= ONE_PASS_KEYS:
        for key in keys:
            at = squeeze.find(key)
            while at >= 0:
                yield at, key
                at = squeeze.find(key, at + 1)
        return
    if len(squeeze) * (len(squeeze) + 1) // 2 <= len(keys):
        for at in range(len(squeeze) - WINDOW_SHORTEST + 1):
            for end in range(at + WINDOW_SHORTEST, len(squeeze) + 1):
                if squeeze[at:end] in keys:
                    yield at, squeeze[at:end]
        return
    known = keys
    searched = tuple(sorted(key for key in keys if len(key) <= ONE_PASS_LONGEST))
    for key in keys:
        if len(key) > ONE_PASS_LONGEST:
            at = squeeze.find(key)
            while at >= 0:
                yield at, key
                at = squeeze.find(key, at + 1)
    if not searched:
        return
    lengths = sorted({len(key) for key in searched})
    for found in _one_pass(searched).finditer(squeeze):
        at = found.start()
        for length in lengths:
            if squeeze[at : at + length] in known:
                yield at, squeeze[at : at + length]


def _in_text(text: str, scope: Sequence[Entity], vault: Vault) -> list[tuple[int, int, Entity]]:
    """Where ``text`` holds a loose key of a fake of ``scope`` of ``loose.LOOSE_TYPES`` (a phone's national number too)
    of ``loose.WINDOW_SHORTEST`` letters and digits or more, read in the text squeezed (``loose.squeezed``: its letters
    and digits, or its digits alone for a key of digits), whatever stands before and after it: a `00` or a trunk `0`, a
    word glued to it (`IBANIT60...`), a line break or markup inside it (design revision item 6). Each found run from
    its first letter or digit to its last, with its entity, where what stands between two of them may (``_joins``); the
    longest first. A text that holds a `<` is read twice, its tags passed over and read as text, the runs of both
    kept: a fake split by markup (`347<br>5551234`), and one inside a tag (`<a href="tel:0039...">`, an autolink
    `<tel:0039...>`) or in text that only looks like one (`if a<b ... c>d`). One pass of the text squeezed a kind of
    key and a reading (``_occurrences``), and no store asked. Each reading of a text is squeezed first in substitutions
    (what it passes over taken out, then all but its letters and digits), its places read only where a key is in it:
    the text with no leftover, the common one, costs no more."""
    return _in_text_keyed(text, _text_keys(scope, vault.phone_regions))


def _text_keys(scope: Iterable[Entity], regions: Sequence[str]) -> dict[bool, dict[str, list[Entity]]]:
    """What ``_in_text`` looks for: the loose keys of the fakes of ``scope`` (``_scope_keys``) of
    ``loose.WINDOW_SHORTEST`` letters and digits or more, those of digits alone apart (True), each with its entities."""
    keyed: dict[bool, dict[str, list[Entity]]] = {False: {}, True: {}}
    for keys, entity in _scope_keys(scope, regions):
        for key in keys:
            if len(key) >= WINDOW_SHORTEST and may_be_key(key):
                keyed[key.isdigit()].setdefault(key, []).append(entity)
    return keyed


def _in_text_keyed(text: str, keyed: Mapping[bool, Mapping[str, Sequence[Entity]]]) -> list[tuple[int, int, Entity]]:
    """``_in_text``, the keys looked for given (``_text_keys``)."""
    found: dict[tuple[int, int, str], tuple[int, int, Entity]] = {}  # each run of an entity once
    # Each reading's text without what it passes over (``loose.passed``): its escapes (a `&` or a `%` that begins none
    # is text, as in `50%`), and with tags its tags. Without a tag, both readings are one.
    unescaped = passed(text, tags=False) if "&" in text or "%" in text else text
    untagged = passed(text, tags=True) if "<" in text else unescaped
    readings = {True: untagged, False: unescaped} if untagged != unescaped else {True: untagged}
    for digits_only, entities in keyed.items():
        if not entities:
            continue
        for tags, plain in readings.items():
            # Squeezed first in one substitution (what it passes over holds none of the letters and digits a scan of
            # it keeps, nor do they begin one: ``loose.squeezed``), each one's place read only where a key is in it.
            squeeze = (_NOT_DIGITS if digits_only else _NOT_KEY).sub("", plain)
            hits = list(_occurrences(squeeze if digits_only else squeeze.lower(), entities))
            if not hits:
                continue
            places = squeezed(text, digits_only, tags=tags)[1]  # the same letters and digits
            for at, key in hits:
                last = at + len(key) - 1
                if all(_joins(text[places[k] + 1 : places[k + 1]], tags) for k in range(at, last)):
                    for entity in entities[key]:
                        found[places[at], places[last] + 1, entity.id] = (places[at], places[last] + 1, entity)
    return [found[at] for at in sorted(found, key=lambda run: (run[0] - run[1], run[0]))]


def _shorter(key: str) -> frozenset[str]:
    """The numbers ``key`` (a ``loose.number_key``) is, rounded or cut, at each precision shorter than its own: of one
    decimal fewer down to none (`9974.8`, `9974.7`, `9975`, `9974` for `9974.76`), each as ``loose.number_value``
    gives it; never itself. Rounded with as many digits as the key has and more (a number of strict data mode may have
    more than the default context's 28, where ``quantize`` would raise)."""
    whole, _, decimals = key.partition(".")
    found: set[str] = set()
    with decimal.localcontext() as context:
        context.prec = len(key) + 2
        for kept in range(len(decimals)):
            found.add(number_value(f"{whole}.{decimals[:kept]}" if kept else whole))
            rounded = decimal.Decimal(key).quantize(decimal.Decimal(1).scaleb(-kept), rounding=decimal.ROUND_HALF_UP)
            found.add(number_value(format(rounded, "f")))
    found.discard(number_value(key))
    return frozenset(found)


# The most decimals of a `DATA` number whose rounded and cut forms are made (``_shorter``): two at each shorter
# precision, the square of its decimals in characters. A number of more has none made, a number of a text checked
# against its key instead (``_is_shorter``). Every form made, a number of 3,000 decimals in what an agent read took
# 250 ms and 19 MB to table under strict data mode, one of 16,000 (``VALUE_LONGEST`` lets one have about 16,370) 7 s
# and 500 MB; a block of 16 KiB of digits took 25 times as long to check beside the first, an unmask with it in
# ``shown`` 230 ms (0.19.2). An amount has a few decimals: its forms are made, a number of a text looked up once. Read
# where it is used, never kept (a test sets it past any number, to have every form made).
LONG_NUMBER_DECIMALS = 64
_NOT_ZERO = re.compile("[1-9]")


def _long(key: str) -> bool:
    """Whether the number ``key`` (a ``loose.number_key``) has more than ``LONG_NUMBER_DECIMALS`` decimals."""
    point = key.find(".")
    return point >= 0 and len(key) - point - 1 > LONG_NUMBER_DECIMALS


def _plus_one(whole: str) -> str:
    """The whole number of digits ``whole`` plus one, as digits: read as text, since a whole part may have more digits
    than ``int`` reads (``sys.get_int_max_str_digits``)."""
    kept = whole.rstrip("9")
    nines = len(whole) - len(kept)
    return (kept[:-1] + chr(ord(kept[-1]) + 1) if kept else "1") + "0" * nines


def _is_shorter(key: str, value: str) -> bool:
    """Whether ``value`` (a ``loose.number_value``) is ``key`` (a ``loose.number_key``) cut or rounded half up at a
    precision shorter than its own, never ``key`` itself: ``value in _shorter(key)``, read against the key alone, no
    form made (a number of more than ``LONG_NUMBER_DECIMALS`` decimals). With W the key's whole part and D its d
    decimals, a value of whole part Wv and m decimals Dv (none ending in 0) is one where m < d and it is the key

    - cut at m decimals (or rounded down): Wv is W and D begins with Dv, other than the key's own value (the rest of D
      all zeros);
    - rounded up at m decimals, m of 1 or more: Wv is W, D[m] is 5 or more, D[m-1] is no 9, and Dv is D[:m-1] then
      D[m-1] plus one;
    - rounded up at none: m is 0, D[0] is 5 or more, and Wv is W plus one.

    Rounding half up at k decimals reads D[k] alone, and a carry goes through 9s alone: rounded up at k with a carry,
    the key is as rounded up at m, the decimals before the 9s the carry went through (D[m] is a 9, so 5 or more; D[m-1]
    is no 9), or at none where every decimal before D[k] is a 9; ``number_value`` drops the zeros the carry leaves. Each
    test reads the key where it stands, no copy of its decimals made."""
    point = key.find(".")
    places = len(key) - point - 1 if point >= 0 else 0
    whole, _, decimals = value.partition(".")
    kept = len(decimals)
    if kept >= places:
        return False
    first = point + 1  # where the key's decimals begin
    if not kept and key[first] >= "5" and len(whole) - point in (0, 1) and whole == _plus_one(key[:point]):
        return True  # rounded up at none
    if len(whole) != point or not key.startswith(whole):
        return False
    if key.startswith(decimals, first):  # cut, unless all that is cut is zeros
        return _NOT_ZERO.search(key, first + kept) is not None
    last = key[first + kept - 1]
    return (
        key[first + kept] >= "5"
        and last != "9"
        and decimals[-1] == chr(ord(last) + 1)
        and key.startswith(decimals[:-1], first)
    )


def _first_forms(whole: str, decimals: str) -> set[str]:
    """The forms of the number ``whole``.``decimals`` (``_shorter``'s, and its own value where one of them is it) cut
    and rounded at no more decimals than make ``loose.CONVERSATION_DIGITS`` digits with the whole part, made from its
    first decimals alone (rounded at k decimals, a number reads the next one alone): each of its forms of that many
    digits or fewer is one of them, whatever its decimals past them."""
    found: set[str] = set()
    with decimal.localcontext() as context:
        context.prec = len(whole) + CONVERSATION_DIGITS + 2
        for kept in range(min(len(decimals), max(0, CONVERSATION_DIGITS - len(whole)) + 1)):
            found.add(number_value(f"{whole}.{decimals[:kept]}" if kept else whole))
            near = decimal.Decimal(f"{whole}.{decimals[: kept + 1]}")
            rounded = near.quantize(decimal.Decimal(1).scaleb(-kept), rounding=decimal.ROUND_HALF_UP)
            found.add(number_value(format(rounded, "f")))
    return found


def _numbers(text: str, scope: Sequence[Entity]) -> Iterator[tuple[int, int, Entity, Reason]]:
    """The numbers of ``text`` (``loose.number_runs``) of ``loose.DATA_NUMBER_DIGITS`` digits or more where a `DATA`
    number of ``scope`` (``vault.data_number``) may still be, each with that entity and why (plan 2's Task 6): its very
    number in a layout read two ways (`9,974` for `9974`), `ambiguous`; that number rounded or cut at a shorter
    precision (`9,975`, `9974.8`, `9974` for `9974.76`), whichever way it reads, `number`: its forms made
    (``_shorter``), or for a number of more than ``LONG_NUMBER_DECIMALS`` decimals checked against it
    (``_is_shorter``). A sign is not read."""
    numbers = [
        (number_value(key), key, None if _long(key) else _shorter(key), entity)
        for entity in scope
        if (key := data_number(entity))
    ]
    if not numbers:
        return

    def shorter(key: str, forms: frozenset[str] | None, values: set[str]) -> bool:
        return bool(values & forms) if forms is not None else any(_is_shorter(key, value) for value in values)

    for start, end, readings in number_runs(text):
        if sum(c.isdecimal() for c in text[start:end]) < DATA_NUMBER_DIGITS:
            continue
        values = {number_value(reading) for reading in readings}
        held = next((entity for value, _, _, entity in numbers if value in values), None)
        if held is not None:
            yield start, end, held, "ambiguous"
            continue
        cut = next((entity for _, key, forms, entity in numbers if shorter(key, forms, values)), None)
        if cut is not None:
            yield start, end, cut, "number"


def _local_words(scope: Sequence[Entity]) -> dict[str, Entity]:
    """The words of the local parts of the fake e-mail addresses of ``scope`` (`nicola` and `zorzi` of
    `nicola.zorzi84@contoso.example`) of ``loose.PART_SHORTEST`` letters or more, as ``leftovers`` reads a word
    (``_read``), each with its entity: names a model may write alone (`Dear Nicola,`, architect's change 6)."""
    words: dict[str, Entity] = {}
    for entity in scope:
        if entity.etype == "EMAIL" and "@" in (fake := _fake(entity)):
            for _, _, word in name_words(fake.rpartition("@")[0]):
                words.setdefault(_read(word), entity)
    return words


def leftovers(
    restored: Restored,
    *,
    vault: Vault,
    scope: Sequence[Entity],
    shown_clear: frozenset[str] | None,
    entities: Mapping[str, Entity],
) -> list[Place]:
    """The places of ``restored.text`` where a fake of ``vault`` may still be, outside the values put back in it
    (``restored.spans``), sorted by where they start. One place a span: the first reason of these claims it.

    - `ambiguous`: each match the restorer left as written (``restored.refused``: a pattern two entities claim, a loose
      run refused or glued to a longer one), with the type and class of its entity in ``entities``, by its id ("" for
      both where it is not there); and with ``scope``, each run where the text holds a loose key of one of its fakes
      that no window reads (``_in_text``: a `00` or a trunk `0` before it, glued to a word, URL-encoded, split across
      a line or markup), with that fake's type and class (design revision item 6), a `DATA` code's too
      (``vault.data_code``: `AFT-8659-3438`, plan 2's Task 6).
    - `name-part`: a word of ``loose.PART_SHORTEST`` letters or more that is a word of a person's fake of the vault
      (``Vault.fake_part``), other than one of ``shown_clear`` (the words the masked text holds in clear): type
      `PERSON`, class `NER`, the fake's own being unknown here. A word all in small letters, or an ordinary word
      (``names.ORDINARY_WORDS``: `Gentile`, `Green`), only where it is a word of the fake of a person of ``scope``: out
      of scope, `gentile` and `Green` are what they read (design revision items 5 and 13).
    - With ``scope`` (the fakes of the masked text the model was shown), for its fakes alone:
      `digits`, a whole number of ``DIGITS_SHORTEST`` digits or more that ends the loose key of a fake of
      ``loose.LOOSE_TYPES`` (a phone's national number too) or of a `DATA` code that the text does not hold whole
      (``_tails``);
      `number`, a number of ``loose.DATA_NUMBER_DIGITS`` digits or more that is a `DATA` number's fake
      (``vault.data_number``: `9974.76`) rounded or cut at a shorter precision (`9,975`, `9974.8`, `9974`), and
      `ambiguous` that very number in a layout read two ways (`9,974` for `9974`), a sign not read (``_numbers``,
      design revision item 7);
      `accents`, a word that is a word of a fake of words (``vault.restored_whole``) once both are casefolded and their
      marks taken out (``unicodedata.normalize("NFKD")``), but not with their own marks (`Nicolo` for `Nicolò`; `Via`
      for the `via` of a street is the same word);
      `translated`, a name of a city's fake in another language (``exonyms.EXONYMS``: `Lucques` for `Lucca`);
      `name-part`, a word of the local part of a fake e-mail address (``_local_words``: `Dear Nicola,` for
      `nicola.zorzi@...`), other than one of ``shown_clear``, with the address's type and class (design revision
      item 10). A word before a part restored alone (a title: `Mr.`, `Sig.`, `Herr`; a first name in another
      language: `Luke`) is never reported: no part of a fake (fellow's I3).

    Entities are told apart by their ids alone: ``entities`` and ``scope`` may hold an older copy of one entry."""
    text = restored.text
    taken = _Taken(restored.spans)
    places: list[Place] = []

    def add(place: Place) -> None:
        if taken.free(place.start, place.end):
            taken.take(place.start, place.end)
            places.append(place)

    for refusal in restored.refused:
        # Every one, never dropped: the restorer's matches overlap neither each other nor a value it put back.
        entity = entities.get(refusal.entity_id)
        etype, eclass = (entity.etype, entity.eclass.name) if entity is not None else ("", "")
        taken.take(refusal.start, refusal.end)
        places.append(Place(etype, eclass, refusal.start, refusal.end, "ambiguous"))
    for start, end, entity in _in_text(text, scope, vault) if scope else ():
        add(Place(entity.etype, entity.eclass.name, start, end, "ambiguous"))

    words = vault.text_words(text)  # once a call: a text nothing was restored in, as the check's loose read read it
    clear = frozenset(word.casefold() for word in shown_clear or ())
    scoped = {_read(part) for entity in scope if entity.etype == "PERSON" for part in fake_parts(entity)}
    parts: dict[str, bool] = {}  # what the vault answered for each word read, casefolded
    for start, end, word in words:
        read = _read(word)
        if read in clear or not taken.free(start, end):
            continue
        if read not in scoped and (word.islower() or ordinary(word)):
            continue  # in small letters, or an ordinary word: a part only of a person in scope
        part = parts.get(read)
        if part is None:
            part = parts[read] = vault.fake_part(read)
        if part:
            add(Place("PERSON", "NER", start, end, "name-part"))

    if not scope:
        return sorted(places, key=lambda place: place.start)

    tails = _tails(text, scope, vault)
    for match in _DIGIT_RUN.finditer(text) if tails else ():
        run = match.group()
        found = next((entity for key, entity in tails if key.endswith(run)), None)
        if found is not None:
            add(Place(found.etype, found.eclass.name, match.start(), match.end(), "digits"))
    for start, end, entity, reason in _numbers(text, scope):
        add(Place(entity.etype, entity.eclass.name, start, end, reason))

    local = _local_words(scope)
    for start, end, word in words if local else ():
        read = _read(word)
        found = None if read in clear else local.get(read)
        if found is not None:
            add(Place(found.etype, found.eclass.name, start, end, "name-part"))
    marked: dict[str, list[tuple[str, Entity]]] = {}  # the words of the fakes of words, by their bare form
    named: dict[str, Entity] = {}  # the names of the cities' fakes in other languages
    for entity in scope:
        fake = _fake(entity)
        if restored_whole(entity.etype, entity.eclass):
            for _, _, word in name_words(fake):
                marked.setdefault(_bare(word), []).append((word.casefold(), entity))
        if entity.etype == "CITY":
            for _, _, word in name_words(fake):
                for name in EXONYMS.get(_read(word), ()):
                    named.setdefault(name, entity)
    for start, end, word in words if marked else ():
        folded = word.casefold()
        found = next((entity for written, entity in marked.get(_bare(word), ()) if written != folded), None)
        if found is not None:
            add(Place(found.etype, found.eclass.name, start, end, "accents"))
    for start, end, word in words if named else ():
        found = named.get(_read(word))
        if found is not None:
            add(Place(found.etype, found.eclass.name, start, end, "translated"))
    return sorted(places, key=lambda place: place.start)


# --- in a conversation (plan 2's Task 10a; design section 6, revision items 11, 15 and 16) ---------------------------


@dataclass(frozen=True, slots=True)
class _Word:
    """What a word of an answer may be (``_Tables.words``, by the word as ``_read`` reads it): a part of the fake of
    these persons (``people``) or a word of the local part of these fake addresses (``local``, ``_local_words``),
    an ordinary word or not (``ordinary``: ``names.ORDINARY_WORDS``); the bare form (``_bare``) of a word of these fakes
    of words written with marks (``accented``: all an ASCII word may be written otherwise from); a name of this city's
    fake in another language (``named``)."""

    people: tuple[Entity, ...] = ()
    local: tuple[Entity, ...] = ()
    ordinary: bool = False
    accented: tuple[Entity, ...] = ()
    named: Entity | None = None


@dataclass(frozen=True, slots=True)
class _Tables:
    """What ``conversation_leftovers`` looks for in a conversation's answers, made of its entities once
    (``ConversationScope``): no lookup of a text walks every entity, and a word is looked up once."""

    by_id: dict[str, Entity]  # each entity by its id: a refusal's type and class
    words: dict[str, _Word]  # what a word may be, by the word (``_read``; for an ASCII one, in small letters)
    tails: dict[str, tuple[tuple[str, Entity], ...]]  # the loose keys ending in digits, by their last DIGITS_SHORTEST
    keys: dict[bool, dict[str, list[Entity]]]  # what ``_in_text`` looks for (``_text_keys``)
    # Each `DATA` number's value (``loose.number_value``) with its entities (``numbers``), and each of it rounded or
    # cut (``_shorter``, ``cut``), of ``loose.DATA_NUMBER_DIGITS`` digits or more; the digits of every value and of
    # every cut one of ``loose.CONVERSATION_DIGITS`` or more (``always``, and ``always_search`` where they are many,
    # with ``always_long``, those too long for it:
    # ``_one_pass``), and of the shorter cut ones by their entities' ids (``short``): what a text's numbers are read
    # for at all (``_digits_held``). A number of more than ``LONG_NUMBER_DECIMALS`` decimals has no form in ``cut``:
    # its key is with its entity in ``long``, by its whole part, and by its whole part plus one where it rounds up to
    # it, each number of a text with that whole part checked against it (``_is_shorter``); ``always`` holds the first
    # ``loose.CONVERSATION_DIGITS`` digits of its value and of each of its forms, and ``short`` its forms of fewer,
    # made of its first decimals alone (``_first_forms``). Where each `DATA` number stands in the scope (``rank``):
    # the entities of a value found in both are read in the scope's order, as in ``cut``.
    numbers: dict[str, tuple[Entity, ...]]
    cut: dict[str, tuple[Entity, ...]]
    long: dict[str, tuple[tuple[str, Entity], ...]]
    rank: dict[Entity, int]
    always: tuple[str, ...]
    always_search: re.Pattern[str] | None
    always_long: tuple[str, ...]
    short: dict[str, tuple[str, ...]]
    # The words of the fakes of words, by their bare form (``_bare``), each as written (casefolded): what a word that is
    # not ASCII may be written otherwise from.
    marked: dict[str, list[tuple[str, Entity]]]


def _digits_held(digits: str, keys: Sequence[str], search: re.Pattern[str] | None, long: Sequence[str] = ()) -> bool:
    """Whether one of ``keys`` stands in ``digits`` (``loose.number_digits``): ``search`` where it is given (``_held``),
    with ``long``, those of ``keys`` too long for it."""
    if search is not None:
        return search.search(digits) is not None or any(key in digits for key in long)
    return any(key in digits for key in keys)


def _held(keys: tuple[str, ...]) -> re.Pattern[str] | None:
    """The one search for ``keys`` (``_one_pass``) up to ``ONE_PASS_LONGEST`` characters, where they are more than
    ``ONE_PASS_KEYS``; None else (``_digits_held`` then looks each up)."""
    searched = tuple(key for key in keys if len(key) <= ONE_PASS_LONGEST)
    return _one_pass(searched) if len(searched) > ONE_PASS_KEYS else None


def _tables(scope: Iterable[Entity], regions: Sequence[str]) -> _Tables:
    """``_Tables`` of the entities ``scope``, phones read in ``regions``."""
    entities = list(scope)
    parts: dict[str, list[Entity]] = {}
    local: dict[str, list[Entity]] = {}
    tails: dict[str, list[tuple[str, Entity]]] = {}
    numbers: dict[str, list[Entity]] = {}
    cut: dict[str, list[Entity]] = {}
    long: dict[str, list[tuple[str, Entity]]] = {}
    rank: dict[Entity, int] = {}
    always: set[str] = set()
    short: dict[str, set[str]] = {}
    marked: dict[str, list[tuple[str, Entity]]] = {}
    named: dict[str, Entity] = {}
    for entity in entities:
        fake = _fake(entity)
        words = name_words(fake)
        if entity.etype == "PERSON":
            for word in dict.fromkeys(_read(word) for _, _, word in words):
                parts.setdefault(word, []).append(entity)
        elif entity.etype == "EMAIL" and "@" in fake:
            for word in dict.fromkeys(_read(word) for _, _, word in name_words(fake.rpartition("@")[0])):
                local.setdefault(word, []).append(entity)
        if (key := data_number(entity)) is not None:
            value = number_value(key)
            numbers.setdefault(value, []).append(entity)  # of DATA_NUMBER_DIGITS digits or more (``data_number``)
            rank.setdefault(entity, len(rank))
            if _long(key):  # its forms not made: each number of a text with its whole part checked against it
                whole, _, decimals = key.partition(".")
                long.setdefault(whole, []).append((key, entity))
                if decimals[0] >= "5":  # rounded up at no decimal: its whole part plus one
                    long.setdefault(_plus_one(whole), []).append((key, entity))
                # What a text's digits hold wherever it holds the number or a form of it (``number_digits``): its
                # value's first CONVERSATION_DIGITS digits, which each form of more digits begins with (cut, it is
                # its value's first digits; rounded up at a decimal, the one digit it changes is past them), unless it
                # is one of ``_first_forms`` (its whole part plus one); and of those, each one's first digits, or the
                # form whole where it has fewer (in ``short``, read for a fake of the request's own).
                always.add(value[: CONVERSATION_DIGITS + 1].replace(".", "")[:CONVERSATION_DIGITS])
                for shorter in _first_forms(whole, decimals) - {value}:
                    digits = shorter.replace(".", "")
                    if len(digits) >= CONVERSATION_DIGITS:
                        always.add(digits[:CONVERSATION_DIGITS])
                    elif len(digits) >= DATA_NUMBER_DIGITS:
                        short.setdefault(entity.id, set()).add(digits)
            else:
                always.add(value.replace(".", ""))
                for shorter in _shorter(key):
                    digits = shorter.replace(".", "")
                    if len(digits) >= DATA_NUMBER_DIGITS:
                        cut.setdefault(shorter, []).append(entity)
                        if len(digits) >= CONVERSATION_DIGITS:
                            always.add(digits)
                        else:
                            short.setdefault(entity.id, set()).add(digits)
        if restored_whole(entity.etype, entity.eclass):
            for _, _, word in words:
                marked.setdefault(_bare(word), []).append((word.casefold(), entity))
        if entity.etype == "CITY":
            for _, _, word in words:
                for name in EXONYMS.get(_read(word), ()):
                    named.setdefault(name, entity)
    for keys, entity in _scope_keys(entities, regions):
        for key in keys:
            if len(key) >= DIGITS_SHORTEST and key[-DIGITS_SHORTEST:].isdigit():
                tails.setdefault(key[-DIGITS_SHORTEST:], []).append((key, entity))
    accented = {bare: [e for folded, e in written if folded != bare] for bare, written in marked.items()}
    words = {
        word: _Word(
            people=tuple(parts.get(word, ())),
            local=tuple(local.get(word, ())),
            ordinary=ordinary(word),
            accented=tuple(accented.get(word, ())),
            named=named.get(word),
        )
        for word in (*parts, *local, *(bare for bare, found in accented.items() if found), *named)
    }
    held = tuple(sorted(always))
    return _Tables(
        by_id={entity.id: entity for entity in entities},
        words=words,
        tails={tail: tuple(found) for tail, found in tails.items()},
        keys=_text_keys(entities, regions),
        numbers={value: tuple(found) for value, found in numbers.items()},
        cut={value: tuple(found) for value, found in cut.items()},
        long={whole: tuple(found) for whole, found in long.items()},
        rank=rank,
        always=held,
        always_search=_held(held),
        always_long=tuple(key for key in held if len(key) > ONE_PASS_LONGEST),
        short={entity_id: tuple(sorted(found)) for entity_id, found in short.items()},
        marked=marked,
    )


# What the tables of a conversation's guard may be made of on the event loop, where a block of its answer is met there
# before they are made (its entities changed since its request, or no request of it made them: ``Engine.ready_guard``;
# ``rewrite.Guard``): TABLED_ON_LOOP entities at most, weighing TABLED_ON_LOOP_CHARS at most in all (``_weight``): the
# characters of their fakes and values, and for a `DATA` number (``vault.data_number``) its rounded and cut forms
# (``_shorter``, two at each precision shorter than its own), TABLED_FORM each and one more for each TABLED_FORM_CHARS
# characters of them, the one search compiled of them past ONE_PASS_KEYS counted in (a form costs some 6 us; refused
# whole before 0.18.1, 32 numbers of 30 decimals took 8 to 26 ms, of 100 decimals 73 ms, one of 3,000 decimals 284 ms).
# Measured at the bound for each type (32 entities of 64 characters, one of 2,048, four of 512; `DATA` numbers of 4, 12
# and 30 whole digits, 1 to 32 of them, each of the most decimals the bound lets them have, and mixed with phones), the
# making holds the loop some 6 ms of work, 10 ms with a garbage collection in it: phone numbers are the costliest (two
# readings of each by ``phonenumbers``), 32 of them 1.9 to 5.7 ms, written in escapes the most; `DATA` numbers 1.3 to
# 3.6 ms, mixed with phones 2.3 ms at most; every other type (a person, a city, an organisation, an email, an IBAN, a
# card, a VAT number, an ID, a `DATA` code or text, a custom value, a secret) 1.5 ms at most, most under 0.6 ms. The
# loop waits as long at most for the engine's thread making the same tables (one making at a time:
# ``ConversationScope.tables``). A conversation over them has its tables made on the engine's thread, as before. A block
# sent to that thread for so little work waits for the thread to be given the interpreter while other identities'
# answers are restored on the loop, a step of theirs after another (some 10 ms each for 256 tiny events): 0.2 ms of work
# held a small answer 20 to 140 ms.
TABLED_ON_LOOP = 32
TABLED_ON_LOOP_CHARS = 2048
TABLED_FORM = 4
TABLED_FORM_CHARS = 64


def _weight(entity: Entity) -> int:
    """What making the tables of ``entity`` weighs, in characters (``TABLED_ON_LOOP_CHARS``): those of its fake and
    value, and for a `DATA` number (``data_number``) its rounded and cut forms (``_shorter``), counted by its whole
    digits and its decimals before any is made: two at each shorter precision at most, ``TABLED_FORM`` each, and one
    more for each ``TABLED_FORM_CHARS`` characters they have in all. A number of more than ``LONG_NUMBER_DECIMALS``
    decimals has none of them made, its first digits alone (``_tables``): it weighs its key's characters, once."""
    weight = len(entity.surrogate) + len(entity.original)
    if weight > TABLED_ON_LOOP_CHARS:  # over the budget already: not read as a number (a long one costs its parse)
        return weight
    key = data_number(entity)
    if key is None:
        return weight
    if _long(key):
        return weight + len(key)
    whole, _, decimals = key.partition(".")
    forms = 2 * len(decimals)
    # Kept `k` decimals of `d`, a form is the whole digits, a point and `k` decimals, cut and rounded (one more digit).
    chars = forms * (len(whole) + 2) + len(decimals) * (len(decimals) - 1)
    return weight + TABLED_FORM * forms + chars // TABLED_FORM_CHARS


def light(entities: Sequence[Entity]) -> bool:
    """Whether the tables of ``entities`` may be made on the event loop: ``TABLED_ON_LOOP`` entities at most, weighing
    ``TABLED_ON_LOOP_CHARS`` at most in all (``_weight``: a `DATA` number by its digits and decimals too)."""
    if len(entities) > TABLED_ON_LOOP:
        return False
    weight = 0
    for entity in entities:
        weight += _weight(entity)
        if weight > TABLED_ON_LOOP_CHARS:
            return False
    return True


class ConversationScope(Sequence[Entity]):
    """A conversation's entities as its guard reads them (``conversation_leftovers``), with the tables it looks for
    made of them once, at their first use, for the regions of phones they were made for: kept with the conversation
    while its entities do not change (``Engine.guard_scope``), so that each block of each answer reads them as they
    are. Where their making failed, the regions it failed for (``failed``): the event loop does not try again. And the
    numbers their fakes are (``numbers``), which a JSON number of a call of its answers is read by, made once too."""

    __slots__ = ("_entities", "_failed", "_light", "_lock", "_made", "_numbers", "_shared")

    def __init__(self, entities: Iterable[Entity]) -> None:
        self._entities = tuple(entities)
        self._made: tuple[tuple[str, ...], _Tables] | None = None
        self._failed: tuple[str, ...] | None = None
        self._light: bool | None = None
        self._numbers: dict[str, str] | None = None
        self._shared: frozenset[str] | None = None
        self._lock = threading.Lock()

    @overload
    def __getitem__(self, index: int) -> Entity: ...

    @overload
    def __getitem__(self, index: slice) -> Sequence[Entity]: ...

    def __getitem__(self, index: int | slice) -> Entity | Sequence[Entity]:
        return self._entities[index]

    def __len__(self) -> int:
        return len(self._entities)

    def tabled(self, regions: Sequence[str]) -> bool:
        """Whether its tables for ``regions`` are made: reading a text then costs no making (``rewrite.Guard``, which
        makes them off the event loop, but for a ``light`` scope)."""
        made = self._made
        return made is not None and made[0] == tuple(regions)

    def light(self) -> bool:
        """Whether its tables may be made on the event loop (``light``), read once."""
        found = self._light
        if found is None:
            found = self._light = light(self._entities)
        return found

    def holds(self, entities: Sequence[Entity]) -> bool:
        """Whether it is made of ``entities``, each the same (an entity is never changed in place: one kept anew is
        another), in the same order: its tables are theirs."""
        mine = self._entities
        return len(mine) == len(entities) and all(a is b or a == b for a, b in zip(mine, entities, strict=True))

    def numbers(self) -> dict[str, str]:
        """The numbers its fakes are, each with the id of the first fake that is it (``json_numbers.fake_numbers``):
        what a JSON number of a call of its answers is read by (``rewrite.NumbersBack``: condition 7 of design section
        6, and a number no restore matched that reads as a fake by its value). Made at the first ask (where its request
        is prepared, off the event loop, once numbers are put back: ``Engine.ready_guard``), then kept with it: every
        answer of the conversation reads the same, never changed once made. Two asks at once may both make it, the same
        numbers: no lock, so that an answer on the event loop never waits on a making of the tables. Made with
        ``shared_numbers``, in one pass (``json_numbers.number_tables``)."""
        found = self._numbers
        if found is None:
            found, self._shared = json_numbers.number_tables(self._entities)
            self._numbers = found
        return found

    def shared_numbers(self) -> frozenset[str]:
        """The numbers of ``numbers`` that two of its fakes or more read as (``json_numbers.shared_numbers``): what a
        number of a tool call written again without the zeros that end its decimals (the plugin's hook, JavaScript's
        ``String(value)``; a call the gateway is given as an object, Python's float) cannot be read by, since it may be
        either (``rewrite.NumbersBack.as_written``). Made at the first ask (beside ``numbers``, where its request is
        prepared: ``Engine.ready_guard``), then kept, as ``numbers``, made with them."""
        found = self._shared
        if found is None:
            self._numbers, found = json_numbers.number_tables(self._entities)
            self._shared = found
        return found

    def failed(self, regions: Sequence[str]) -> bool:
        """Whether the making of its tables for ``regions`` failed: the event loop then leaves it to the engine's
        thread, which tries again (a block checked meanwhile is `not-checked`)."""
        return self._failed == tuple(regions)

    def tables(self, regions: Sequence[str]) -> _Tables:
        """The tables of its entities, phones read in ``regions``: made at the first ask, and again where the regions
        changed since."""
        regions = tuple(regions)
        made = self._made
        if made is None or made[0] != regions:
            with self._lock:  # one making at a time: two blocks checked at once share the tables made
                made = self._made
                if made is None or made[0] != regions:
                    try:
                        made = self._made = (regions, _tables(self._entities, regions))
                    except Exception:
                        self._failed = regions
                        raise
                    self._failed = None
        return made[1]


# The cues as ``_bare`` reads them, each a whole word or phrase, its words one blank or more apart, the longest first.
_CUE_FORMS = sorted({re.escape(_bare(cue)).replace(r"\ ", r"\s+") for cue in LAST_DIGITS_CUES}, key=len, reverse=True)
_CUES = re.compile(r"(?<!\w)(?:" + "|".join(_CUE_FORMS) + r")(?!\w)")
_A_WORD = re.compile(r"\w+")


def _cued(text: str, start: int) -> bool:
    """Whether the run of digits at ``start`` of ``text`` is said to be a fake's last digits (Ruling P2-24): a mask
    right before it (``_MASKED``), or a cue of ``LAST_DIGITS_CUES`` no more than ``CUE_WORDS_BETWEEN`` words before it,
    read in the ``CUE_REACH`` characters before it, casefolded and without accents (``_bare``); the last cue there."""
    before = text[max(0, start - CUE_REACH) : start]
    if _MASKED.search(before):
        return True
    read = _bare(before)
    ends = [found.end() for found in _CUES.finditer(read)]
    return bool(ends) and len(_A_WORD.findall(read, ends[-1])) <= CUE_WORDS_BETWEEN


def _chosen(found: Sequence[Entity], current: frozenset[str], plain: bool) -> Entity | None:
    """Which of ``found`` (the entities a word or a run may be a fake of) a place is reported for: one of the request's
    own (``current``) first; where the word is an ordinary one or the run short (not ``plain``), only such a one."""
    mine = next((entity for entity in found if entity.id in current), None)
    return mine if mine is not None or not plain else found[0]


def conversation_leftovers(
    text: str,
    *,
    scope: Sequence[Entity],
    current: frozenset[str],
    vault: Vault,
    refused: Sequence[Refusal],
    spans: Sequence[tuple[int, int]] = (),
) -> list[Place]:
    """The places of ``text``, a block of a conversation's answer as the conversation's restores gave it back (a text,
    a tool call's arguments), where a fake of the conversation (``scope``) may still be, outside the values put back in
    it (``spans``, where the restorer gives them), sorted by where they start, one a span: the first reason of these
    claims it (design section 6, revision items 11, 15 and 16). ``current``: the ids of the entities masked for the
    first time in the request the answer is to (``Prepared.current``). Nothing from outside the conversation, nothing
    asked of a store: on the event loop too.

    - `ambiguous`: each match the restorer left as written (``refused``: a pattern two entities claim, as a first name
      two people share, a loose run refused or glued to a longer one, a match outside a tool call's strings); and each
      run where the text holds a loose key of a fake of the conversation that nothing restored (``_in_text``: one whose
      loose form was not found safe, or written with a `00`, glued to a word, split across a line or markup).
    - `name-part`: a word that is a word of the fake of a person of the conversation, or of the local part of a fake
      address of it, not restored (in another case than the forms a conversation restores alone, or inside a longer
      word); an ordinary word (``names.ORDINARY_WORDS``: `Gentile`, `Green`) only where its person is one of
      ``current``, which a place prefers wherever the word is a part of several.
    - `digits`: a whole number that ends the loose key of a fake of ``loose.LOOSE_TYPES`` (a phone's national number
      too) or of a `DATA` code, of ``loose.CONVERSATION_DIGITS`` digits or more; of ``DIGITS_SHORTEST`` or more for a
      fake of ``current`` of a type whose last digits people name alone (``LAST_DIGITS_TYPES``, Ruling P2-23), where
      the run is said to be its last digits (``_cued``: `card ending in 4821`, `**** 4821`, Ruling P2-24). Four digits
      of a log or a diff end one of a conversation's hundreds of fakes by chance.
    - `number`: a number that is a `DATA` number's fake (``vault.data_number``, of ``loose.DATA_NUMBER_DIGITS`` digits
      or more) written with other separators or grouping, whatever the request (in prose a `DATA` number is never put
      back by its value, in a tool call only for a fake of ``current``); or that number rounded or cut at a shorter
      precision, the value cut (its decimals' last zeros not read) of ``loose.CONVERSATION_DIGITS`` digits or more, or
      of ``loose.DATA_NUMBER_DIGITS`` or more for a fake of ``current`` (design revision item 16, Ruling P2-22).
    - `accents` and `translated`, as ``leftovers`` finds them in scope.

    ``scope`` given as a ``ConversationScope`` reads the tables it keeps; any other is read anew."""
    regions = vault.phone_regions
    tables = scope.tables(regions) if isinstance(scope, ConversationScope) else _tables(scope, regions)
    taken = _Taken(spans)
    places: list[Place] = []

    def add(entity: Entity, start: int, end: int, reason: Reason) -> None:
        if taken.free(start, end):
            taken.take(start, end)
            places.append(Place(entity.etype, entity.eclass.name, start, end, reason))

    for refusal in refused:  # every one, never dropped: they overlap neither each other nor a value put back
        entity = tables.by_id.get(refusal.entity_id)
        etype, eclass = (entity.etype, entity.eclass.name) if entity is not None else ("", "")
        taken.take(refusal.start, refusal.end)
        places.append(Place(etype, eclass, refusal.start, refusal.end, "ambiguous"))
    for start, end, entity in _in_text_keyed(text, tables.keys):
        add(entity, start, end, "ambiguous")

    for match in _WORD.finditer(text) if tables.words or tables.marked else ():
        # A word (``name_words``), looked up once: a part of a person's fake, else one of a fake written with other
        # marks, else a city's name in another language. No word is over a run of digits: the order of the checks
        # holds across them.
        word = match.group()
        plain = word.isascii()
        if len(word) < PART_SHORTEST or not (plain or _letters(word) >= PART_SHORTEST):
            continue
        found = tables.words.get(word.lower() if plain else _read(word))
        if found is None and plain:
            continue
        start, end = match.span()
        people = (found.people or found.local) if found is not None else ()
        entity = _chosen(people, current, not found.ordinary) if found is not None and people else None
        if entity is not None:
            add(entity, start, end, "name-part")
            continue
        if plain:  # its bare form is itself in small letters: only a fake's word with marks is another writing
            entity = found.accented[0] if found is not None and found.accented else None
        else:
            folded = word.casefold()
            entity = next((e for written, e in tables.marked.get(_bare(word), ()) if written != folded), None)
        if entity is not None:
            add(entity, start, end, "accents")
        elif found is not None and found.named is not None:
            add(found.named, start, end, "translated")
    for match in _DIGIT_RUN.finditer(text) if tables.tails else ():
        run = match.group()
        ends = [entity for key, entity in tables.tails.get(run[-DIGITS_SHORTEST:], ()) if key.endswith(run)]
        if len(run) < CONVERSATION_DIGITS:  # a short run: said to be the last digits of a card, an IBAN, a phone
            cued = bool(ends) and _cued(text, match.start())
            ends = [entity for entity in ends if cued and entity.etype in LAST_DIGITS_TYPES]
        entity = _chosen(ends, current, len(run) >= CONVERSATION_DIGITS) if ends else None
        if entity is not None:
            add(entity, match.start(), match.end(), "digits")
    if tables.numbers:
        # The numbers are read only where the digits of one that may be reported stand in the text (most texts: none).
        digits = number_digits(text)
        mine = [key for entity_id in current for key in tables.short.get(entity_id, ())]
        always = _digits_held(digits, tables.always, tables.always_search, tables.always_long)
        if always or _digits_held(digits, mine, None):
            for start, end, readings in number_runs(text):
                for value in dict.fromkeys(number_value(reading) for reading in readings):
                    held = tables.numbers.get(value)  # the very number, written otherwise: whatever the request
                    entity = _chosen(held, current, True) if held else None
                    if entity is None and (cut := _cut(tables, value)):
                        entity = _chosen(cut, current, len(value) - ("." in value) >= CONVERSATION_DIGITS)
                    if entity is not None:
                        add(entity, start, end, "number")
                        break
    return sorted(places, key=lambda place: place.start)


def _cut(tables: _Tables, value: str) -> Sequence[Entity]:
    """The `DATA` numbers ``value`` (a ``loose.number_value`` of a text) is one of rounded or cut, of
    ``loose.DATA_NUMBER_DIGITS`` digits or more, in the scope's order: those whose forms are made (``tables.cut``),
    and those of more than ``LONG_NUMBER_DECIMALS`` decimals filed under its whole part, each checked against it
    (``_is_shorter``)."""
    cut = tables.cut.get(value, ())
    if not tables.long or len(value) - ("." in value) < DATA_NUMBER_DIGITS:
        return cut
    found = [entity for key, entity in tables.long.get(value.partition(".")[0], ()) if _is_shorter(key, value)]
    if not found:
        return cut
    return sorted((*cut, *found), key=tables.rank.__getitem__) if cut else found
