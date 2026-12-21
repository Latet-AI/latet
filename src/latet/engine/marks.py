"""The marks' readings: what each marked entry (``Vault.mark``: its value given back to an agent) is found by in a text
the model is about to read again, so that the last step of a masking (Task 7) puts its fake back in its place.

Five kinds of marked value (design section 4), read from the value as it reads (``vault.as_read``): a phrase (3 words
with a letter or more, or 16 characters or more with a blank: words with a number among them are words), a code (5
letters and digits or more, 4 of them digits, holding a letter, a separator or a zero at its start: `AFT-8659-3438`,
`00123`), an amount (a number of 4 digits or more but a plain integer of 4), an integer of 4 digits (`4500`), the rest
(`active`, `200`, a date); and a phone's or a card's digits, in every project. What reads as a number is neither a code
nor a phrase, nor is a date or an address. Only a value of a structure is marked so (strict data mode's, a field
rule's: ``STRUCT``), and a phone or a card of any class; never a secret.

How a text is read (the step's method, section 8's measures): its runs of digits, joined by at most two characters
that are not letters, digits or a line's end, each run and its pieces joined (six at most) looked up in one dictionary
of the marks' digits (a code's, an amount's without the zeros that end its decimals, a phone's two numbers); the
phrases, and a code with no four digits in a row, by RE2 automata in parts over the folded text (``known.py``'s parts,
each with the budget of a server's detectors: ``_Part``). Each hit is then read by its kind's rules at its place alone:
a code or a phrase as written whatever its case, never inside a longer word of letters and digits (`_` ends one), a
code also by its loose key over ``loose.py``'s windows where ``DRAWN_IN_SCOPE`` of its characters were drawn; a number
by its value in any layout (``number_runs``, both readings of `4,500`), never inside a date, an integer or an amount by
its token in the text; a phone or a card by its digits. Codes first, then numbers outside them. The rest only for a
conversation's ids, as whole words. A text with an escape is read again where its escapes' letters are blanked, and
where they read as what they stand for (``known_in``'s forms).

``Marks`` is immutable: a vault replaces it whole under its lock (``Vault.marks``), so that the engine's thread reads
one while the marks' thread makes the next. Each entry is held as one bytes object (its kind, its fake, its keys), never
the entry: a server's vault lets the entry go after reading it. A phrase found before its part is compiled
(``Marks.compiled``, ``Vault.compile_marks``: on the marks' thread after the answer goes on, at a Forget's end) is
found by ``str.find``: never missed."""

from __future__ import annotations

import ipaddress
import itertools
import re
import time
import unicodedata
from bisect import bisect_right
from collections import deque
from collections.abc import Callable, Collection, ItemsView, Iterable, Iterator, KeysView
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from os.path import commonprefix
from typing import TYPE_CHECKING, Any, Literal

from latet.engine.detectors.terms import SCALED_PER_BYTE, Room, Term, _Alternation
from latet.engine.escapes import Decoded, blanked, decoded, escapes
from latet.engine.known import FRESH_CHARS, FRESH_VALUES, LET_GO, PART_CHARS, PART_VALUES
from latet.engine.loose import (
    DATA_NUMBER_DIGITS,
    DRAWN_IN_SCOPE,
    WINDOW_LONGEST,
    WINDOW_SHORTEST,
    drawn,
    is_separator,
    loose_key,
    may_be_key,
    national_key,
    number_readings,
    number_runs,
    number_value,
)
from latet.engine.surrogates.generators import _ISO_DATE, _SCHEME, GENERATORS
from latet.engine.types import EntityClass

if TYPE_CHECKING:
    from latet.engine.vault import Entity

MarkKind = Literal["code", "phrase", "amount", "integer", "other", "digits"]
_KINDS: dict[str, MarkKind] = {
    "c": "code",
    "p": "phrase",
    "a": "amount",
    "i": "integer",
    "o": "other",
    "d": "digits",
}
_LETTER = {kind: letter for letter, kind in _KINDS.items()}
_OTHER = ord(_LETTER["other"])  # a record's first byte, where the rest's
_LOOSE = "C"  # a code's letter where its loose key is its value's (``loose_key``): read again, not held (``_record``)

CODE_CHARS = 5  # letters and digits a code holds, at least
CODE_DIGITS = 4  # of them digits
PHRASE_WORDS = 3  # words with a letter a phrase holds, at least
PHRASE_CHARS = 16  # or characters, with a blank
# Digits a phrase's loose key holds, at least, for the phrase to be found by it too (a phrase that reads as a code:
# `Pier 7 Dock 448219`, given back regrouped as `PIER7DOCK448219`; 0.19.0's security review, carried 119): looked up by
# its run of digits as a code is, few enough to cost nothing where no text holds them.
PHRASE_LOOSE_DIGITS = 6
DIGITS_TYPES = frozenset({"PHONE", "CREDIT_CARD"})  # marked by their digits, whatever their class but a secret's
DIGITS_SHORTEST = 10  # digits a phone's or a card's key holds, at least: ten match nothing by chance
PIECES_MOST = 6  # pieces of a run of digits joined and looked up, at most (a run of more is also looked up whole)
PENDING_MOST = 16  # terms a reading of another instance's marks leaves to ``str.find``, at most: past it, compiled
_JOINERS_MOST = 2
# A line's end, as ``str.splitlines`` reads one: no run of digits goes past it.
_LINE_ENDS = "\n\r\x0b\x0c\x1c\x1d\x1e" + chr(0x85) + chr(0x2028) + chr(0x2029)
_JOINER = "(?:[^\\w" + re.escape(_LINE_ENDS) + "]|_)"  # neither a letter, a digit nor a line's end
_LINE_END = re.compile("[" + re.escape(_LINE_ENDS) + "]")
# A run of digits that holds 4 of them or more (one of fewer holds no key): the look ahead is read at a run's first
# digit, where it passes for every such run, so that no run is read from its middle.
_RUN = re.compile(rf"\d(?=(?:{_JOINER}{{0,{_JOINERS_MOST}}}\d){{3}})\d*(?:{_JOINER}{{1,{_JOINERS_MOST}}}\d+)*")
_ANY_RUN = re.compile(rf"\d+(?:{_JOINER}{{1,{_JOINERS_MOST}}}\d+)*")  # of any length (a value's)
_PIECE = re.compile(r"\d+")
_ALNUM = re.compile(r"[^\W_]+")  # a run of letters and digits (``str.isalnum``): what a word of the rest begins with
# The rest's values a text is looked for one by one (``str.find`` over the whole text) at most: past them, they are
# looked up at the places of the text where one may begin (``_rest_places``), in the time of the text whatever their
# count (0.19.0's security review, Minor 7: 4,000 values over 536 KB took 1.06 s one by one).
REST_ONE_BY_ONE = 128
# At those places the values that begin with one first word (``_first_atom``) are read as 0.19.0 read them, each of
# their lengths compared there, until the characters compared there in one text reach what making their reader costs,
# ``REST_MAKING`` times their summed lengths; then by that reader, made once from those values alone. The measures:
# making costs up to 630 ns a character of the values (the automaton of one value of 16,384 characters; 520 to 590 for
# values that share nothing), comparing as little as 0.21 ns a character compared (a slice of 16,384 and its hash), so
# that the most a making needed was 2,950 times its values' summed lengths (other shapes 7 to 490), rounded up: the
# reading before has then cost about as much as the making.
# The reader, at a place where what the values all begin with stands: a trie of what they hold after the word
# (``_rest_trie``) while their lengths sum to ``REST_TRIE_MOST`` characters at most and the trie is
# ``REST_TRIE_STEPS`` edges deep at most, a place then costing a lookup and a comparison for each edge; past either, a
# place whose next lies as far as their longest reaches or farther is still read as 0.19.0 read it (its comparisons
# cost a character of that gap each, for each of their lengths), and where places crowd an automaton
# (``_rest_automaton``, Aho-Corasick, made at the first such place) reads each character once at most and keeps only
# what begins where a value may, a character then costing the values found there and a few steps. What the values
# all begin with is compared there up to ``REST_HEAD`` characters (the trie's route compares it whole, no longer than
# ``REST_TRIE_MOST``): compared whole, a value of 16,384 characters that parts from a crafted text near its end cost
# most of its length at each place, and no place waited for the automaton (the review of fix round 2, H); so bounded,
# a place costs that many characters at most, and one that matches that much waits for the automaton, which reads past
# the places that follow while what it read may go on. A text costs 0.19.0's reading of it until then, and past it
# the making and what each reader costs. Each value's length compared at each place took 23 s for 200 values sharing
# a first word over a crafted text of 2 MB, 2.6 s for 39 of them nested under 4,096 characters, 9 s for one value of
# 16,384 characters beginning with a sign over 2 MB of that sign (0.19.0's final review, M7 / N3; the review of its
# first fix, N2).
REST_MAKING = 3_000
REST_TRIE_MOST = 4_096
REST_TRIE_STEPS = 2
REST_HEAD = 64
# The same runs over an ASCII text's bytes, each character as its class: a digit itself, a letter or a line's end a
# blank, any other a joiner `.`; their pieces split at the joiners (the measures: a third of the time of ``_RUN`` and
# its pieces over a megabyte of numbers).
_ASCII_CLASSES = (
    bytes(
        b if chr(b).isdigit() else ord(" ") if chr(b).isalpha() or chr(b) in _LINE_ENDS else ord(".")
        for b in range(128)
    )
    + b" " * 128
)
_ASCII_RUN = re.compile(rb"[0-9](?=(?:\.{0,2}[0-9]){3})[0-9]*(?:\.{1,2}[0-9]+)*")
# A date, which holds no amount: ISO's, and the shape the phone detector leaves out (``pii._NOT_PHONE``).
_DATE = re.compile(r"(?<!\d)(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4})(?!\d)")
# What an address (``ipaddress``) may hold before its scope: hex digits, dots and colons; past a `%`, anything.
_ADDRESS_LIKE = re.compile(r"[0-9A-Fa-f.:]+(?:%.*)?", re.DOTALL)
_FOUR = re.compile(r"\d{4}")
_NUMBER_SEPARATORS = frozenset(" '.," + chr(0xA0) + chr(0x2009) + chr(0x202F) + chr(0x2019) + chr(0xFF0C) + chr(0xFF0E))
# How far a loose match of a code reaches back from its first digit: a window's letters, digits and separators.
_SPAN = WINDOW_LONGEST + _JOINERS_MOST * (WINDOW_LONGEST - 1)
# Between two parts of a record (``_record``): a byte no UTF-8 text holds.
_BETWEEN = b"\xff"
# A key of the dictionary of digits: the hash of its digits in 30 bits, an int of 28 bytes where the digits' own bytes
# take 43. Two digits whose keys meet hold the ids of both, each read past by its entry's reading (``_by_digits``).
_KEY_MASK = (1 << 30) - 1
# The kinds of entry whose hits are of each kind a reading asks for (``Wanted.kinds``): an amount's and an integer's by
# the token the text holds them as (`4500` of an amount `4500.00` is an integer), each other kind by its entry's.
_FOUND_FOR: dict[MarkKind, tuple[MarkKind, ...]] = {
    "code": ("code",),
    "phrase": ("phrase",),
    "amount": ("amount", "integer"),
    "integer": ("amount", "integer"),
    "digits": ("digits",),
    "other": ("other",),
}
_TERMED: frozenset[MarkKind] = frozenset({"code", "phrase"})  # the kinds the automata find (and a code by its digits)
_BY_PLACE: frozenset[MarkKind] = frozenset({"code", "phrase", "digits"})  # read at a window's place, not as numbers
_DIGITS_ALONE: frozenset[MarkKind] = frozenset({"digits"})
_INSIDE_CODES: frozenset[MarkKind] = frozenset({"amount", "integer", "digits"})  # left out inside a code (``_settled``)
# Read everything whatever is asked (the tests' reference: what ``find`` gives must be what reading every kind and
# keeping those asked for gives, ``_settled``).
_READ_ALL = False
# What a mark weighs in memory past its record's bytes (``Marks.bytes``), measured with 100,000 marks (the task's
# report: 17.9 MB of Python's for 40,000 codes, 40,000 amounts, 10,000 integers and 10,000 phrases, weighed 18.7): its
# record's own and its slot in the table of entries; a key of digits, its int and its slot; a term past its characters,
# its slots and its record in the alternation's table. A part's automaton weighs about 40 bytes a character of its
# pattern, as a vault's parts do (``spaces._PER_CHAR``), within the ordinary budget (``Marks.extra``, past it).
_RECORD_BYTES = 80
_KEY_BYTES = 60
_TERM_BYTES = 180
_PATTERN_BYTES = 40


@dataclass(frozen=True, slots=True)
class Marked:
    """What the step needs of a marked entry, never the entry: its id, its kind, its fake as it reads, and what it is
    found by. ``keys``: a code's value (and its loose key where it is found loosely), a phrase's or the rest's value,
    a number's values (``number_value``, each of 4 digits or more: two for `1.234`), a phone's or a card's digits (and
    a phone's national number's). Its fake and its keys are never in its repr, as a span's value is not (never in a log
    line)."""

    entity_id: str
    kind: MarkKind
    fake: str = field(repr=False)
    keys: tuple[str, ...] = field(repr=False)


@dataclass(frozen=True, slots=True)
class Wanted:
    """What a reading looks for: the kinds of hit (an integer or an amount by its token), and whose: None, the vault's;
    a set, those ids alone (a conversation's). The rest (``other``) is looked for among a set's ids alone."""

    kinds: frozenset[MarkKind]
    ids: AbstractSet[str] | None


@dataclass(frozen=True, slots=True)
class Hit:
    """A marked value in a text: where (``text[start:end]``), whose, of what kind (an integer or an amount by its token
    in the text), and what the place reads as (``written``): what the text holds there, or what its escapes read as
    where it is written in them (`4500.00` for `&#52;500.00`). What it reads as is never in its repr (never in a log
    line)."""

    start: int
    end: int
    entity_id: str
    kind: MarkKind
    written: str = field(repr=False)


# --- kinds -----------------------------------------------------------------------------------------------------------


def mark_kind(entity: Entity) -> MarkKind | None:
    """The kind of mark ``entity`` takes, None where it is never marked: a secret, and an entry neither of a structure
    (``STRUCT``: strict data mode's, a field rule's) nor a phone or a card."""
    found = marked(entity)
    return found.kind if found is not None else None


def marked(entity: Entity) -> Marked | None:
    """``entity``'s reading: its kind, its fake and what it is found by, read from its value as it reads (``as_read``:
    `333 1234567` for `333%201234567`). None where it is never marked (``mark_kind``)."""
    from latet.engine.vault import as_read  # engine/vault.py imports this module

    if entity.eclass == EntityClass.SECRET:
        return None
    fake, value = as_read(entity)
    if entity.etype in DIGITS_TYPES and (keys := _digit_keys(entity.etype, value)):
        return Marked(entity.id, "digits", fake, keys)
    if entity.eclass != EntityClass.STRUCT:
        return None
    kind, keys = _kind_of(value)
    if kind == "code":
        loose = _loose_key(entity, value)
    else:  # a phrase that reads as a code is found by its loose key too
        loose = _phrase_loose_key(entity, value) if kind == "phrase" else None
    if loose is not None:
        keys = (*keys, loose)
    return Marked(entity.id, kind, fake, keys)


def _phrase_loose_key(entity: Entity, value: str) -> str | None:
    """A phrase's loose key (``_loose_key``) where the phrase reads as a code too and the key holds
    ``PHRASE_LOOSE_DIGITS`` digits or more: found by it as a code is, its run of digits looked up first (``_code_key``:
    a phrase with no run of four is not). A loose key holds 8 letters and digits at least (``WINDOW_SHORTEST``), so
    that such a phrase holds a code's (``CODE_CHARS``, ``CODE_DIGITS``) and its blank: it reads as a code."""
    loose = _loose_key(entity, value)
    if loose is None or sum(map(str.isdigit, loose)) < PHRASE_LOOSE_DIGITS or _code_key(value) is None:
        return None
    return loose


def _digit_keys(etype: str, value: str) -> tuple[str, ...]:
    """A phone's or a card's digits, and a phone's national number's (``national_key``), each of ``DIGITS_SHORTEST``
    digits or more."""
    keys = [_ascii_digits("".join(_PIECE.findall(value)))]
    if etype == "PHONE" and (national := national_key(value, ())) is not None:
        keys.append(national)
    return tuple(key for key in dict.fromkeys(keys) if len(key) >= DIGITS_SHORTEST and key.isdigit())


def _kind_of(value: str) -> tuple[MarkKind, tuple[str, ...]]:
    readings = number_readings(value)
    if readings:
        numbers = tuple(dict.fromkeys(v for r in readings if _digits_of(v := number_value(r)) >= DATA_NUMBER_DIGITS))
        if not numbers:
            return "other", (value,)
        plain = value.strip()
        return ("integer" if len(plain) == 4 and plain.isdecimal() else "amount"), numbers
    if _is_date(value) or _is_address(value):
        return "other", (value,)
    # A phrase first: words with a number among them (`north bay 1204`) are words, found as written as a code is.
    words = value.split()
    if len(words) >= PHRASE_WORDS and sum(any(map(str.isalpha, word)) for word in words) >= PHRASE_WORDS:
        return "phrase", (value,)
    if len(value) >= PHRASE_CHARS and any(map(str.isspace, value)):
        return "phrase", (value,)
    alnum = sum(map(str.isalnum, value))  # each read once for each value marked: on the answer's path (Task 4)
    digits = sum(map(str.isdecimal, value))
    if (
        alnum >= CODE_CHARS
        and digits >= CODE_DIGITS
        and (any(c.isalpha() or not c.isalnum() for c in value) or value[:1] == "0")
    ):
        return "code", (value,)
    return "other", (value,)


def _is_date(value: str) -> bool:
    return _ISO_DATE.match(value) is not None or _DATE.fullmatch(value.strip()) is not None


def _is_address(value: str) -> bool:
    if _ADDRESS_LIKE.fullmatch(value.strip()) is None:
        return False  # a character no address holds before its scope (`%eth0`): not read by ``ipaddress``
    try:
        ipaddress.ip_address(value.strip())
    except ValueError:
        return False
    return True


def _loose_key(entity: Entity, value: str) -> str | None:
    """A code's loose key, where its fake has ``DRAWN_IN_SCOPE`` characters drawn at random: a fake the model regrouped
    comes back regrouped (`AFT86593438`). A value of a structure's fake is drawn in its shape, each letter and digit
    (``gen_data``, a link's scheme kept); one of a type with a generator of its own counts as that one draws
    (``loose.drawn``)."""
    from latet.engine.vault import written_in_escapes  # engine/vault.py imports this module

    key = loose_key(value)
    if not may_be_key(key) or not WINDOW_SHORTEST <= len(key) <= WINDOW_LONGEST:
        return None
    if written_in_escapes(entity) is not None:
        return None  # its fake is drawn from what it reads, its loose key no model writes (``loose.drawn``)
    if entity.etype in GENERATORS or drawn(entity):
        count = drawn(entity)
    else:
        scheme = _SCHEME.match(value)
        count = len(key) - (len(loose_key(scheme.group())) if scheme else 0)
    return key if count >= DRAWN_IN_SCOPE else None


def _digits_of(number: str) -> int:
    return sum(c.isdigit() for c in number)


def _ascii_digits(digits: str) -> str:
    """``digits`` of any script as ASCII digits."""
    return digits if digits.isascii() else "".join(str(unicodedata.decimal(c)) for c in digits)


def _code_key(value: str) -> str | None:
    """The digits a code is looked up by: those of the first of its runs (``_ANY_RUN``) with the most digits, 4 at
    least, the window of its pieces that holds the most of a text's (``_candidates``: up to ``PIECES_MOST`` pieces, or
    the run whole). None for a code with no four digits in a row (`A1B2C3D4E5`): its automaton finds it."""
    best = ""
    for run in _ANY_RUN.findall(value):
        digits = _ascii_digits("".join(_PIECE.findall(run)))
        if len(digits) > len(best):
            best = digits
    return best if len(best) >= CODE_DIGITS else None


def _number_key(number: str) -> str:
    """A number's digits as the dictionary keys them: its value without its point (`45005` for `4500.5`)."""
    return number.replace(".", "")


# --- the marks -------------------------------------------------------------------------------------------------------


def _record(found: Marked) -> bytes:
    """``found`` as one bytes object, the smallest Python holds (the task's report): its kind's letter, then its fake
    and each key in UTF-8 (a lone surrogate as it is), ``_BETWEEN`` between two. A code's loose key is left out where
    it is its value's (``_LOOSE``)."""
    letter, parts = _LETTER[found.kind], (found.fake, *found.keys)
    if found.kind == "code" and len(found.keys) == 2 and found.keys[1] == loose_key(found.keys[0]):
        letter, parts = _LOOSE, parts[:2]
    return letter.encode() + _BETWEEN.join(part.encode("utf-8", "surrogatepass") for part in parts)


def _read(entity_id: str, record: bytes) -> Marked:
    fake, *keys = (part.decode("utf-8", "surrogatepass") for part in record[1:].split(_BETWEEN))
    letter = chr(record[0])
    if letter == _LOOSE:
        return Marked(entity_id, "code", fake, (keys[0], loose_key(keys[0])))
    return Marked(entity_id, _KINDS[letter], fake, tuple(keys))


def _key(digits: str) -> int:
    """``digits``' key in the dictionary of digits (``_KEY_MASK``), as ``_candidates`` reads a window's."""
    return hash(digits.encode()) & _KEY_MASK


def _lookups(found: Marked) -> tuple[list[str], list[str]]:
    """What ``found`` is looked up by: its keys in the dictionary of digits, and its terms (folded) for the automata."""
    if found.kind == "digits":
        return list(found.keys), []
    if found.kind in ("amount", "integer"):
        return [_number_key(number) for number in found.keys], []
    if found.kind == "code":
        key = _code_key(found.keys[0])
        return ([key], []) if key is not None else ([], [_folded(found.keys[0])])
    if found.kind == "phrase":  # and by its digits, where it has a loose key (``_phrase_loose_key``)
        key = _code_key(found.keys[0]) if found.keys[1:] else None
        return ([key] if key is not None else []), [_folded(found.keys[0])]
    return [], []


def _with(held: str | tuple[str, ...] | None, entity_id: str) -> str | tuple[str, ...]:
    if held is None:
        return entity_id
    if isinstance(held, str):
        return held if held == entity_id else (held, entity_id)
    return held if entity_id in held else (*held, entity_id)


def _thinned[K: (int, str)](
    table: dict[K, str | tuple[str, ...]], key: K, gone: set[str], records: dict[str, bytes]
) -> int:
    """The ids of ``key`` in ``table`` (the dictionary of digits, keyed by ``_key``, or of terms) without those of
    ``gone`` and of entries no longer held (``records``), the key gone with its last: how many ids it lost."""
    held = table.get(key)
    if held is None:
        return 0
    ids = _each(held)
    kept = tuple(entity_id for entity_id in ids if entity_id not in gone and entity_id in records)
    if not kept:
        del table[key]
    elif len(kept) < len(ids):
        table[key] = kept[0] if len(kept) == 1 else kept
    return len(ids) - len(kept)


def _each(held: str | tuple[str, ...]) -> tuple[str, ...]:
    return (held,) if isinstance(held, str) else held


def _folded(text: str) -> str:
    """``text`` in one case, each character where it stands (`İ`, whose lower case is two, kept as it is)."""
    low = text.lower()
    if len(low) == len(text):
        return low
    return "".join(c if len(c.lower()) != 1 else c.lower() for c in text)


class _Part:
    """Terms (folded) of the automata, compiled in one RE2 alternation under a budget sized to it (``bounded``). Every
    text the step reads is read for them, whatever its words, as a server's detectors are: each byte of their pattern
    may take ``SCALED_PER_BYTE`` (``extra``, what that adds), from ``room`` where one is given (the measures: 10,000
    phrases of a few common words read a megabyte in 730 ms within the ordinary budget, in 9 ms within that one)."""

    __slots__ = ("_alternation", "chars", "extra", "pattern_bytes", "terms")

    def __init__(self, terms: Iterable[str], room: Room | None) -> None:
        found = [Term(term, "MARK", case_sensitive=True, whole_word=False) for term in dict.fromkeys(terms)]
        self._alternation = _Alternation(
            found, True, False, bounded=True, every=True, per_byte=SCALED_PER_BYTE, room=room
        )
        self.terms: KeysView[str] = self._alternation._lookup.keys()  # its terms, in the alternation's own table
        self.chars = sum(len(term) for term in self.terms)
        self.pattern_bytes = self._alternation.pattern_bytes
        self.extra = self._alternation.extra

    def finditer(self, folded: str, data: bytes) -> Iterator[tuple[int, int, str]]:
        for start, end, term in self._alternation.finditer(folded, data):
            yield start, end, term[0]


def _parted(terms: list[str], last: _Part | None, room: Room | None) -> list[_Part]:
    """``terms`` in parts of at most ``PART_VALUES`` terms and ``PART_CHARS`` characters, the first with ``last``'s
    terms where they fit together; a longer term in a part of its own."""
    parts: list[_Part] = []
    now: list[str] = list(last.terms) if last is not None else []
    chars = sum(len(term) for term in now)
    for term in terms:
        if now and (len(now) >= PART_VALUES or chars + len(term) > PART_CHARS):
            parts.append(_Part(now, room))
            now, chars = [], 0
        now.append(term)
        chars += len(term)
    if now:
        parts.append(_Part(now, room))
    return parts


# The keys a table of ``Marks`` holds beside its base (``_Layered.more``) past which ``plus`` makes it whole again: a
# plus copies what came since its base alone, and ``compiled`` (off the answer's path) makes every table whole.
_OVERLAY_MOST = 4096
_ABSENT: Any = object()
# What names a ``Marks``' entries (``Marks.entries``): a number drawn anew wherever its table of entries is made anew
# (``plus``, ``minus``, a new one), so that two ``Marks`` of this process that hold other entries never share one.
_ENTRIES = itertools.count()


class _Layered[K, V]:
    """A table of ``Marks`` (its entries' records, its dictionary of digits, its terms), read as one: its ``base``,
    shared by every ``Marks`` made from it, and what came since (``more``: keys added, or given another value), which
    ``plus`` copies alone, so that marking a few values beside a hundred thousand costs what they add (0.19.0's Task
    16C). A key is never taken out of it (``minus`` makes it whole first). In the order its keys came: the base's, each
    where it stands whatever its value now, then those added since, as one dict updated in place holds them. Never
    changed once made."""

    __slots__ = ("_size", "base", "more")

    def __init__(self, base: dict[K, V], more: dict[K, V] | None = None) -> None:
        self.base = base
        self.more: dict[K, V] = more if more else {}
        self._size = len(base) + sum(1 for key in self.more if key not in base)

    def get(self, key: K, default: V | None = None) -> V | None:
        if self.more:
            found = self.more.get(key, _ABSENT)
            if found is not _ABSENT:
                return found
        return self.base.get(key, default)

    @property
    def lookup(self) -> Callable[[K], V | None]:
        """``get`` of one key, for the loops that read it most: the base's own where nothing came since, else what came
        since first. No value of a table of ``Marks`` reads as false (a record's bytes, an id, a tuple of ids)."""
        if not self.more:
            return self.base.get
        more, base = self.more.get, self.base.get
        return lambda key: more(key) or base(key)

    def __getitem__(self, key: K) -> V:
        if self.more and key in self.more:
            return self.more[key]
        return self.base[key]

    def __contains__(self, key: object) -> bool:
        return key in self.more or key in self.base

    def __len__(self) -> int:
        return self._size

    def __iter__(self) -> Iterator[K]:
        yield from self.base
        if self.more:
            yield from (key for key in self.more if key not in self.base)

    def keys(self) -> KeysView[K] | set[K]:
        return self.base.keys() | self.more.keys() if self.more else self.base.keys()

    def items(self) -> ItemsView[K, V]:
        return self.whole().items() if self.more else self.base.items()

    def whole(self) -> dict[K, V]:
        """It as one dict of its own, in its order."""
        out = dict(self.base)
        out.update(self.more)
        return out

    def plain(self) -> _Layered[K, V]:
        """It with nothing beside its base: itself where nothing came since; what came since where its base is empty
        (a vault's marks read at its start), neither ever changed."""
        if not self.more:
            return self
        return _Layered(self.more if not self.base else self.whole())


def _bounded[K, V](table: _Layered[K, V]) -> _Layered[K, V]:
    """``table``, made whole where more than ``_OVERLAY_MOST`` keys came since its base."""
    return table.plain() if len(table.more) > _OVERLAY_MOST else table


class Marks:
    """A vault's marked entries, each as its reading (``Marked``), and how a text is read for them (``find``).
    Immutable: ``plus``, ``minus`` and ``compiled`` answer a new one, which shares what did not change. A key or a term
    whose entry is gone stays in its table until the table is made again (``plus``, past a quarter of the entries), and
    is read past: each hit is read by its entry's reading as it is now."""

    __slots__ = (
        "_dead", "_digits", "_entries", "_fresh", "_kinds", "_lined", "_parts", "_pending", "_records", "_stale",
        "_words", "bytes",
    )  # fmt: skip

    def __init__(self) -> None:
        # Whether a term of its tables may hold a line's end (a value of many lines): ``find`` then reads the escapes
        # of a text whole, not line by line. Set as such a term comes, worked out again as the tables are made again.
        self._lined = False
        # Each entry's reading as one bytes (``_record``), in the order marked; digits' keys (``_key``) to the ids they
        # are looked up for; a folded term of the automata to its ids: each a base and what came since (``_Layered``).
        self._records: _Layered[str, bytes] = _Layered({})
        self._entries = next(_ENTRIES)  # what names its entries' records: drawn anew with each new table of them
        self._kinds: dict[MarkKind, int] = {}  # how many of its entries are of each kind
        self._digits: _Layered[int, str | tuple[str, ...]] = _Layered({})
        self._words: _Layered[str, str | tuple[str, ...]] = _Layered({})
        self._parts: tuple[_Part, ...] = ()  # the compiled automata, full ones
        self._fresh: _Part | None = None  # the last, compiled again as terms come
        self._pending: tuple[str, ...] = ()  # terms of no part yet: found by ``str.find`` until compiled
        self._stale = 0  # keys and terms left in the tables by entries gone or read anew
        self._dead = 0  # terms of its automata that may be found for no entry any more (``compiled``)
        self.bytes = 0  # what it weighs in memory, roughly (``spaces.space_size``)

    def _copy(self) -> Marks:
        new = Marks.__new__(Marks)
        for name in Marks.__slots__:
            setattr(new, name, getattr(self, name))
        return new

    def __len__(self) -> int:
        return len(self._records)

    def __contains__(self, entity_id: object) -> bool:
        return entity_id in self._records

    def __iter__(self) -> Iterator[str]:
        return iter(self._records)

    def get(self, entity_id: str) -> Marked | None:
        """The reading of ``entity_id``'s entry, None where it holds none."""
        record = self._records.get(entity_id)
        return _read(entity_id, record) if record is not None else None

    def kind(self, entity_id: str) -> MarkKind | None:
        """The kind of ``entity_id``'s entry as ``get`` reads it, the rest unread; None where it holds none."""
        record = self._records.get(entity_id)
        return None if record is None else _kind(record)

    @property
    def entries(self) -> int:
        """What names its entries: the same number for two ``Marks`` of the same entries' records (a compile, which
        makes their table whole, keeps it), another once one is marked, read anew or gone. A number, so that what keeps
        it (``Engine.step_conversation``'s name of a conversation's marked entries) holds none of the marks' tables."""
        return self._entries

    def held_of(self, ids: Iterable[str]) -> int:
        """How many of ``ids`` it holds an entry of: those ``kind`` reads a kind of (every record reads one)."""
        records = self._records
        return sum(map(records.base.__contains__ if not records.more else records.__contains__, ids))

    def held_in(self, ids: Iterable[str]) -> list[str]:
        """Those of ``ids`` it holds an entry of (``held_of``)."""
        records = self._records
        return list(filter(records.base.__contains__ if not records.more else records.__contains__, ids))

    def holds(self, kinds: Iterable[MarkKind]) -> bool:
        """Whether it holds an entry a hit of one of ``kinds`` may be found for (``_FOUND_FOR``): where it holds none,
        ``find`` finds none of them in any text."""
        if _READ_ALL:
            return True
        counted = self._kinds
        return any(counted.get(of, 0) > 0 for kind in kinds for of in _FOUND_FOR[kind])

    @property
    def pending(self) -> int:
        """Terms not compiled yet (``compiled``)."""
        return len(self._pending)

    def plus(self, marked: Iterable[Marked]) -> Marks:
        """With ``marked`` too: an entry it holds already is read anew (its fake or its value changed under its id).
        Each table copies what came since its base alone (``_Layered``), made whole past ``_OVERLAY_MOST`` keys."""
        new = self._copy()
        base = self._records.base
        records = dict(self._records.more)
        kinds = dict(self._kinds)
        digits: dict[int, str | tuple[str, ...]] | None = None
        words: dict[str, str | tuple[str, ...]] | None = None
        pending = list(self._pending)
        waiting = set(pending)
        for found in marked:
            record = _record(found)
            old = records.get(found.entity_id)
            if old is None:
                old = base.get(found.entity_id)
            if old == record:
                continue
            if old is not None:
                keys, terms = _lookups(_read(found.entity_id, old))
                new._stale += len(keys) + len(terms)
                new._dead += len(terms)
                new.bytes -= _RECORD_BYTES + len(old)
                kinds[_kind(old)] -= 1
            records[found.entity_id] = record
            kinds[found.kind] = kinds.get(found.kind, 0) + 1
            new.bytes += _RECORD_BYTES + len(record)
            keys, terms = _lookups(found)
            for key in map(_key, keys):
                digits = dict(self._digits.more) if digits is None else digits
                held = digits[key] if key in digits else self._digits.base.get(key)
                digits[key] = _with(held, found.entity_id)
                new.bytes += _KEY_BYTES if held is None else 8
            for term in terms:
                words = dict(self._words.more) if words is None else words
                held = words[term] if term in words else self._words.base.get(term)
                words[term] = _with(held, found.entity_id)
                new.bytes += _TERM_BYTES + len(term) if held is None else 8
                new._lined = new._lined or _LINE_END.search(term) is not None
                if held is None and term not in waiting and not self._compiled(term):
                    pending.append(term)
                    waiting.add(term)
                    new.bytes += len(term)
        new._records, new._entries = _Layered(base, records), next(_ENTRIES)
        new._kinds = kinds
        new._digits = _Layered(self._digits.base, digits) if digits is not None else self._digits
        new._words = _Layered(self._words.base, words) if words is not None else self._words
        new._pending = tuple(pending)
        if new._stale > max(1024, len(new._records) // 4):
            new._made_again()
        new._records, new._digits, new._words = _bounded(new._records), _bounded(new._digits), _bounded(new._words)
        return new

    def minus(self, ids: Iterable[str]) -> Marks:
        """Without the entries of ``ids``, nor their keys and terms that no entry left is looked up by: after a Forget
        nothing of the value is kept in the tables, nor among the terms waiting for a part. A part of the automata that
        holds one of its terms is compiled again without it at the next ``compiled`` (``_dead``), which a Forget runs at
        its end (``Vault.forgetting``); meanwhile a hit of it is read past (``_by_terms`` reads it by the term's
        entries)."""
        gone = [entity_id for entity_id in dict.fromkeys(ids) if entity_id in self._records]
        if not gone:
            return self
        new = self._copy()
        records = self._records.whole()
        kinds = dict(self._kinds)
        lookups: list[tuple[list[str], list[str]]] = []
        for entity_id in gone:
            record = records.pop(entity_id)
            new.bytes -= _RECORD_BYTES + len(record)
            kinds[_kind(record)] -= 1
            lookups.append(_lookups(_read(entity_id, record)))
        left = set(gone)
        digits = self._digits.whole() if any(keys for keys, _ in lookups) else None
        words = self._words.whole() if any(terms for _, terms in lookups) else None
        dropped: set[str] = set()
        for keys, terms in lookups:  # weighed off as ``plus`` weighed them: the first id with its key, 8 bytes another
            for key in map(_key, keys):
                if digits is not None and (lost := _thinned(digits, key, left, records)):
                    new.bytes -= 8 * lost + (_KEY_BYTES - 8 if key not in digits else 0)
            for term in terms:
                if words is not None and (lost := _thinned(words, term, left, records)):
                    new.bytes -= 8 * lost + (_TERM_BYTES + len(term) - 8 if term not in words else 0)
                    if term not in words:
                        dropped.add(term)
        waiting = dropped & set(self._pending)
        if waiting:
            new.bytes -= sum(len(term) for term in waiting)
            new._pending = tuple(term for term in self._pending if term not in waiting)
        new._dead += len(dropped - waiting)  # in a part: compiled again without them
        new._records, new._entries, new._kinds = _Layered(records), next(_ENTRIES), kinds
        new._digits = _Layered(digits) if digits is not None else self._digits
        new._words = _Layered(words) if words is not None else self._words
        return new

    def compiled(self, extra_most: int | None = None) -> Marks:
        """With every term in a compiled part (off the answer's path, ``Vault.compile_marks``: on the marks' thread
        after the answer goes on, at a Forget's end, a vault's start), and each part that holds a term no entry has any
        more compiled again without it. The terms new since go to the fresh part, at most ``FRESH_VALUES`` terms and
        ``FRESH_CHARS`` characters; past that, into the last full part where they fit, else parts of their own
        (``known.py``'s scheme). A pause between two compiles of many (``LET_GO``): RE2 holds the GIL while it
        compiles. ``extra_most``: what its automata may take past the ordinary budget, all of them (``extra``; a
        server's vault, ``StoredVault.detectors_extra_most``); None, no bound."""
        dead = self._dead_terms()
        layered = bool(self._records.more or self._digits.more or self._words.more)
        if not self._pending and not dead:
            if not self._dead and not layered:
                return self  # nothing to do: nothing read (Task 4 asks after each answer's mark)
            new = self._copy()
            new._dead = 0  # terms counted dead and none is (a reading made anew with the same ones): read once
            new._made_whole()
            return new
        new = self._copy()
        new._made_whole()
        parts: list[_Part] = []
        compiles = 0
        room = None
        if extra_most is not None:
            room = Room(extra_most - sum(part.extra for part in self._parts if not part.terms & dead))
        for part in self._parts:
            if part.terms & dead:
                live = [term for term in part.terms if term not in dead]
                compiles += 1
                if live:
                    parts.extend(_parted(live, None, room))
                continue
            parts.append(part)
        fresh = [term for term in (self._fresh.terms if self._fresh is not None else ()) if term not in dead]
        fresh += [term for term in self._pending if term not in dead]
        chars = sum(len(term) for term in fresh)
        new._fresh = None
        if len(fresh) >= FRESH_VALUES or chars >= FRESH_CHARS:
            last = parts[-1] if parts and len(parts[-1].terms) + len(fresh) <= PART_VALUES else None
            if last is not None and last.chars + chars <= PART_CHARS:
                parts.pop()
            else:
                last = None
            for part in _parted(fresh, last, room):
                if compiles:
                    time.sleep(LET_GO)
                parts.append(part)
                compiles += 1
        elif fresh:
            new._fresh = _Part(fresh, room)
        new._parts = tuple(parts)
        new._pending = ()
        new._dead = 0
        new.bytes = (
            self.bytes
            - sum(len(term) for term in self._pending)
            + _PATTERN_BYTES
            * (
                sum(part.pattern_bytes for part in new._automata())
                - sum(part.pattern_bytes for part in self._automata())
            )
        )
        if dead & self._words.keys():
            words = {term: ids for term, ids in self._words.items() if term not in dead}
            new.bytes -= sum(_TERM_BYTES + len(term) for term in dead if term in self._words)
            new._stale = max(0, new._stale - (len(self._words) - len(words)))
            new._words = _Layered(words)
        return new

    @property
    def extra(self) -> int:
        """What its automata were granted past RE2's ordinary budget (``_Part``): weighed with a server's space as its
        detectors' is (``StoredVault.detectors_bytes``), never in ``bytes``."""
        return sum(part.extra for part in self._automata())

    def _made_whole(self) -> None:
        """Its tables each one dict again (``_Layered.plain``), off the answer's path: the next ``plus`` copies what it
        adds alone. Of a copy: the tables it shares are never changed. Its entries are the same (``entries``)."""
        self._records, self._digits, self._words = self._records.plain(), self._digits.plain(), self._words.plain()

    def _automata(self) -> list[_Part]:
        return [*self._parts, *([self._fresh] if self._fresh is not None else [])]

    def _compiled(self, term: str) -> bool:
        return any(term in part.terms for part in self._automata())

    def _dead_terms(self) -> frozenset[str]:
        """The terms of its automata, and those waiting for one, that no entry is found by any more."""
        if not self._dead:
            return frozenset()
        records = self._records

        def live(term: str) -> bool:
            held = self._words.get(term)
            return held is not None and any(
                entity_id in records and term in _lookups(_read(entity_id, records[entity_id]))[1]
                for entity_id in _each(held)
            )

        terms = {term for part in self._automata() for term in part.terms} | set(self._pending)
        return frozenset(term for term in terms if not live(term))

    def _made_again(self) -> None:
        """Its tables of digits and terms made again from its entries, in the order they were marked (those of entries
        gone left out); its automata keep their terms until ``compiled``."""
        digits: dict[int, str | tuple[str, ...]] = {}
        words: dict[str, str | tuple[str, ...]] = {}
        for entity_id, record in self._records.items():
            keys, terms = _lookups(_read(entity_id, record))
            for key in map(_key, keys):
                digits[key] = _with(digits.get(key), entity_id)
            for term in terms:
                words[term] = _with(words.get(term), entity_id)
        self.bytes -= _KEY_BYTES * len(self._digits.keys() - digits.keys())
        self.bytes -= sum(_TERM_BYTES + len(term) for term in self._words.keys() - words.keys())
        self._digits, self._words = _Layered(digits), _Layered(words)
        self._lined = any(_LINE_END.search(term) is not None for term in words)
        self._stale = 0

    # --- finding ---------------------------------------------------------------------------------------------------

    def find(self, text: str, wanted: Wanted) -> list[Hit]:
        """Where ``text`` holds the marked values ``wanted`` asks for: read as written, where its escapes' letters are
        blanked (a value after a `\\n`), and where they read as what they stand for, each place once, in the order of
        the text; at one place, its entries in the order they were marked; a hit inside another of its own entry
        (a phone's national number inside its whole number) left out. Codes are read first, whatever ``wanted`` asks
        for: a number inside one is no amount."""
        if not self._records or not text or not self.holds(wanted.kinds):
            return []  # no entry a hit of what it asks for may be found for: none in any text
        if wanted.kinds <= _DIGITS_ALONE and not may_hold_digits(text):
            return []  # asked for a phone's or a card's digits alone, where none can be
        # The text as written, then the escapes' readings, of the lines that hold one alone, where no value of the marks
        # holds a line's end (no escape runs across one, nor a run of digits): a megabyte with a few escapes in it is
        # read once, not three times (0.19.0's Task 7 measure). Of the whole text where one may.
        views: list[tuple[str, str, Decoded | None, int]] = [(text, text, None, 0)]
        rest = wanted.ids if "other" in wanted.kinds and wanted.ids is not None else ()
        lined = self._lined or any(self._lined_rest(entity_id) for entity_id in rest)
        for start, end in [(0, len(text))] if lined else _escaped_lines(text):
            line = text[start:end]
            places = escapes(line)
            if places:
                views.append((blanked(line, places), line, None, start))
            reading = decoded(line)
            if reading is not None:
                views.append((reading.text, line, reading, start))
        # Asked for no code nor phrase, the automata are read only where a number is found that a code may hold
        # (``_settled`` leaves such a number out): the hits of what it asks for are those of reading every kind.
        termed = _READ_ALL or not wanted.kinds.isdisjoint(_TERMED)
        read = [self._found(view, of, reading, wanted, terms=termed) for view, of, reading, _ in views]
        if not termed and any(hit[3] in wanted.kinds and hit[3] in _INSIDE_CODES for found in read for hit in found):
            read = [self._found(view, of, reading, wanted, terms=True) for view, of, reading, _ in views]
        found = [hit for (_, _, _, by), hits in zip(views, read, strict=True) for hit in _shifted(hits, by)]
        return _settled(found, wanted)

    def _found(
        self, view: str, text: str, reading: Decoded | None, wanted: Wanted, *, terms: bool = True
    ) -> list[tuple[int, int, str, str, str]]:
        """What ``view`` (``text`` itself, blanked, or as its escapes read: ``reading``, a ``Decoded``) holds, each hit
        as where it stands in ``text``, its id, its kind and what it reads as there; the automata read where ``terms``
        says. The numbers and digits of an entry of a kind ``wanted`` finds none for (``_FOUND_FOR``) are not read: a
        code is, which a number inside is left out by."""
        folded = _folded(view)
        raw: list[tuple[int, int, str, str]] = []
        if self._digits:
            raw += self._by_digits(view, folded, wanted)
        if self._words and terms:
            raw += self._by_terms(view, folded)
        if wanted.ids is not None and "other" in wanted.kinds:
            raw += self._the_rest(view, folded, wanted.ids)
        out = []
        for start, end, entity_id, kind in raw:
            written = view[start:end]
            if reading is not None:
                start, end = reading.written(start, end)
            out.append((start, end, entity_id, kind, written))
        return out

    def _by_digits(self, view: str, folded: str, wanted: Wanted) -> list[tuple[int, int, str, str]]:
        """The hits of the dictionary of digits: each run's windows looked up (``_candidates``, over the runs that
        hold 4 digits or more), each candidate read by its kind at its place alone; but a number's or a digits' entry
        whose hits ``wanted`` asks for none of (a code's always: a number inside one is left out, ``_settled``). Each
        run's pieces and numbers are listed once, and an entry's numbers read once in a run (those of its values, by
        the run's numbers by value), whatever the candidates of the run name it: a line of thousands of numbers joined
        by blanks (one run) is read in linear time (0.19.0's security review, Important 1)."""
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
        pieces: dict[int, list[tuple[int, int]]] = {}  # each run's pieces, by its start
        numbers: dict[int, tuple[list[tuple[int, int, str]], dict[str, list[int]]]] = {}  # and its numbers, by value
        read: set[tuple[int, str]] = set()  # the runs an entry's numbers were read in
        records = self._records.lookup
        for start, end, a, b, digits, cut, ids in candidates:
            key = ""
            places: list[tuple[int, int]] | None = None
            for entity_id in _each(ids):
                record = records(entity_id)
                if record is None:
                    continue  # gone: its key is read past
                if skip and chr(record[0]) in skip:
                    continue  # of a kind none of whose hits is asked for
                key = key or digits.decode()
                found = _read(entity_id, record)
                if found.kind not in _TERMED and key not in _lookups(found)[0]:
                    continue  # read anew, under another key (a code is read as written, whatever window found it)
                if found.kind not in _BY_PLACE:
                    # Every number of the run that reads as one of its values, whichever window named it: read once.
                    if (start, entity_id) not in read:
                        read.add((start, entity_id))
                        if start not in numbers:
                            numbers[start] = _by_value(_numbers(view, start, end))
                        hits += _of_values(numbers[start], found.keys, entity_id)
                    continue
                if places is None:
                    places = pieces.get(start)
                    if places is None:
                        places = pieces[start] = [m.span() for m in _PIECE.finditer(view, start, end)]
                first = places[a][0]
                if found.kind == "digits":
                    if not cut:
                        hits.append((first, places[b][1], entity_id, "digits"))
                else:  # a code, or a phrase that reads as one: as written (the automata's place too), else loosely
                    piece = view[first : places[a][1]]
                    of = found.kind
                    hits += [(s, e, entity_id, of) for s, e in _code_at(view, folded, first, piece, key, found)]
        return hits

    def _candidates(self, view: str) -> list[tuple[int, int, int, int, bytes, bool, str | tuple[str, ...]]]:
        """Each window of ``view``'s runs that the dictionary holds: its run, its first and last piece, its digits
        (ASCII; the dictionary keys their hash, ``_key``), whether those are the window's without the zeros that end its
        last piece (a number's decimals), and the ids they name. An ASCII text is read over its bytes (``_ASCII_RUN``).
        Each run's place is where it is first written from the end of the last: what is written before it holds no run
        of four digits, so neither the run nor a run that holds it."""
        get = self._digits.lookup
        mask, shortest, most = _KEY_MASK, CODE_DIGITS, PIECES_MOST
        found: list[tuple[int, int, int, int, bytes, bool, str | tuple[str, ...]]] = []
        add = found.append
        ascii_text = view.isascii()
        # The text's bytes as their classes, or the text itself, and its runs, each of the type of what it was read in:
        # read alike in one loop, so typed as either.
        read: Any = view.encode("ascii").translate(_ASCII_CLASSES) if ascii_text else view
        runs: list[Any] = _ASCII_RUN.findall(read) if ascii_text else _RUN.findall(view)
        at = 0
        for run in runs:
            start = read.find(run, at)
            at = end = start + len(run)
            # Two joiners in a row leave an empty piece: see below.
            pieces: list[bytes] = (
                run.split(b".") if ascii_text else [_ascii_digits(p).encode() for p in _PIECE.findall(run)]
            )
            count = len(pieces)
            if count == 1:
                if ids := get(hash(run) & mask if ascii_text else hash(pieces[0]) & mask):
                    add((start, end, 0, 0, pieces[0], False, ids))
                continue
            if count == 2:  # most runs of a text that are not one number (`4500.00`, `8659-3438`): the loop's windows
                head, last = pieces
                joined = head + last
                if len(head) >= shortest and (ids := get(hash(head) & mask)):
                    add((start, end, 0, 0, head, False, ids))
                if ids := get(hash(joined) & mask):
                    add((start, end, 0, 1, joined, False, ids))
                if (
                    last[-1] == 48
                    and len(cut := head + last.rstrip(b"0")) >= shortest
                    and (ids := get(hash(cut) & mask))
                ):
                    add((start, end, 0, 1, cut, True, ids))
                if len(last) >= shortest and (ids := get(hash(last) & mask)):
                    add((start, end, 1, 1, last, False, ids))
                continue
            if b"" in pieces:
                pieces = [piece for piece in pieces if piece]
                count = len(pieces)
            for a in range(count):
                joined = b""
                for b in range(a, min(count, a + most)):
                    last = pieces[b]
                    joined += last
                    if len(joined) < shortest:
                        continue
                    if ids := get(hash(joined) & mask):
                        add((start, end, a, b, joined, False, ids))
                    if b > a and last[-1] == 48:
                        cut = joined[: len(joined) - len(last)] + last.rstrip(b"0")
                        if len(cut) >= shortest and (ids := get(hash(cut) & mask)):
                            add((start, end, a, b, cut, True, ids))
            if count > most:
                whole = b"".join(pieces)
                if ids := get(hash(whole) & mask):
                    add((start, end, 0, count - 1, whole, False, ids))
                cut = whole[: len(whole) - len(pieces[-1])] + pieces[-1].rstrip(b"0")
                if cut != whole and len(cut) >= shortest and (ids := get(hash(cut) & mask)):
                    add((start, end, 0, count - 1, cut, True, ids))
        return found

    def _by_terms(self, view: str, folded: str) -> list[tuple[int, int, str, str]]:
        """The hits of the automata, and of the terms not compiled yet (``str.find``): each as written whatever its
        case, never inside a longer word."""
        places: list[tuple[int, int, str]] = []
        automata = self._automata()
        if automata:
            data = folded.encode()
            for part in automata:
                places += part.finditer(folded, data)
        for term in self._pending:
            at = folded.find(term)
            while at >= 0:
                places.append((at, at + len(term), term))
                at = folded.find(term, at + 1)
        hits = []
        words, records = self._words.lookup, self._records.lookup
        for start, end, term in places:
            held = words(term)
            if held is None or not _alone(view, start, end):
                continue
            for entity_id in _each(held):
                record = records(entity_id)
                if record is not None and term in _lookups(found := _read(entity_id, record))[1]:
                    hits.append((start, end, entity_id, found.kind))
        return hits

    def _lined_rest(self, entity_id: str) -> bool:
        """Whether ``entity_id`` is of the rest and its value holds a line's end."""
        record = self._records.get(entity_id)
        return (
            record is not None
            and record[0] == _OTHER
            and _LINE_END.search(_read(entity_id, record).keys[0]) is not None
        )

    def _the_rest(self, view: str, folded: str, ids: AbstractSet[str]) -> list[tuple[int, int, str, str]]:
        """The rest among ``ids``: each as a whole word; one that reads as a number, as a number of its own (no digit
        one separator away: `1 200` holds no `200`). Up to ``REST_ONE_BY_ONE`` values are each looked for over the
        text (``str.find``); more are looked up at the places of the text where one may begin (``_rest_places``), so
        that a conversation's thousands of values cost what its text does (0.19.0's security review, Minor 7)."""
        terms: dict[str, list[tuple[str, str]]] = {}  # each value folded, with its entries and their values
        for entity_id in ids:
            record = self._records.get(entity_id)
            if record is None or record[0] != _OTHER:
                continue
            value = _read(entity_id, record).keys[0]
            term = _folded(value)
            if term:
                terms.setdefault(term, []).append((entity_id, value))
        if not terms:
            return []
        places = _rest_found(folded, terms) if len(terms) <= REST_ONE_BY_ONE else _rest_places(folded, terms)
        numbers: dict[str, bool] = {}
        hits = []
        for at, term in places:
            end = at + len(term)
            if not _alone(view, at, end):
                continue
            for entity_id, value in terms[term]:
                number = numbers.get(value)
                if number is None:
                    number = numbers[value] = bool(number_readings(value))
                if not (number and _number_goes_on(view, at, end)):
                    hits.append((at, end, entity_id, "other"))
        return hits


def _rest_found(folded: str, terms: Iterable[str]) -> list[tuple[int, str]]:
    """Every place of each of ``terms`` in ``folded``, each looked for over the whole text, one after another."""
    places = []
    for term in terms:
        at = folded.find(term)
        while at >= 0:
            places.append((at, term))
            at = folded.find(term, at + 1)
    return places


def _first_atom(term: str) -> str:
    """What ``term`` begins with as ``_rest_places`` reads a text: its first run of letters and digits (``_ALNUM``),
    else its first character."""
    found = _ALNUM.match(term)
    return found.group() if found is not None else term[0]


class _Group:
    """The terms that begin with one first atom (``_rest_places``) and how its places read them. As 0.19.0 read them,
    each of their lengths compared there, while ``left`` places remain of what that may cost before their reader is
    made; then, at a place where what they all begin with stands (``head``), by their trie (``trie``), or, where it
    would be too long or too deep, on the automaton's route (``reach``, the longest of them): there ``pending``, the
    place last met, is read once the next is known, as 0.19.0 read it where the next lies as far as that or farther,
    else by their automaton (``automaton``, made at the first such place), which has read the text up to ``at``. On
    that route what they all begin with is compared up to ``REST_HEAD`` characters: a place that matches that much
    waits for the automaton, which reads past the places that follow while what it read may go on, and one that parts
    sooner has cost that many at most."""

    __slots__ = ("at", "automaton", "counted", "head", "left", "pending", "reach", "sizes", "terms", "trie")

    def __init__(self, terms: list[str]) -> None:
        self.terms = terms
        self.sizes = tuple(set(map(len, terms)))
        # A place compares the summed lengths ``sizes``, no more than the terms' summed lengths: what making their
        # reader costs is ``REST_MAKING`` places at least, the rest counted once those are read (``counted``).
        self.left = REST_MAKING
        self.counted = False
        self.trie: list[Any] | None = None
        self.head = ""
        self.reach = 0
        self.automaton: tuple[Any, ...] | None = None
        self.at = 0
        self.pending = -1


def _rest_places(folded: str, terms: Collection[str]) -> list[tuple[int, str]]:
    """Every place of each of ``terms`` in ``folded`` where it may stand alone (``_alone``), in the time of the text:
    there a term begins where a run of letters and digits begins (``_ALNUM``), the whole run its first, or at a
    character that is neither, its first; such characters are read a run of one of them at once, so that an automaton
    that read past its places skips them however many. The terms that begin so are read there as 0.19.0 read them
    until the characters compared reach what making their reader costs (``REST_MAKING``), then by the reader made from
    them alone (``_Group``): a text whose places have not cost that is read as 0.19.0 read it, a crafted one so as far
    as that, then one making, and past it a lookup and a comparison an edge at a place of a trie, 0.19.0's reading at
    a place of the automaton's route that no other of its places follows within its reach, and a few steps a place
    and a character where they crowd. Folding keeps whether a character is a letter or a digit (and a word's,
    ``_word``): every place of a term that stands alone, which looking for it over the text finds (``_rest_found``),
    is found."""
    readers: dict[str, Any] = {}  # each first atom's terms (a ``list``) until its first place, then its ``_Group``
    for term in terms:
        readers.setdefault(_first_atom(term), []).append(term)
    places: list[tuple[int, str]] = []
    append = places.append
    routed: list[_Group] = []  # the groups on the automaton's route, whose last place may be waiting

    def read(start: int, atom: str, group: Any) -> int:
        """Reads the terms that begin with ``atom`` at ``start``, a place of it, and gives the next place to read."""
        if group.__class__ is list:  # its first place
            group = readers[atom] = _Group(group)
        # Round again only where its places have spent what they may. A loop, not a call of itself: that would be a
        # cycle that only the collector frees, which kept each text's groups and places until it ran (276 collections
        # in 1,000 readings of a short text, 4 percent of their time).
        while True:
            if group.left:  # as 0.19.0 read it
                group.left -= 1
                at = start
                break
            if group.reach:  # the automaton's route
                if start < group.at:  # its automaton read past it
                    return group.at
                if not folded.startswith(group.head, start):  # what all the terms begin with: most places stop there
                    return start + 1
                at, group.pending = group.pending, start
                if at < 0:
                    return start + 1
                if start < at + group.reach:  # what begins at the last place may reach this one: the automaton reads
                    if group.automaton is None:
                        group.automaton = _rest_automaton(atom, group.terms)
                    group.at = _rest_scan(folded, group.automaton, at, append)
                    if start < group.at:
                        group.pending = -1
                        return group.at
                    return start + 1
                break  # nothing from the last place reaches this one: it is read as 0.19.0 read it
            if group.trie is not None:  # its trie, walked: each edge's characters compared at once
                if not folded.startswith(group.head, start):
                    return start + 1
                at, node = start + len(atom), group.trie
                while True:
                    term, edges, _ = node
                    if term is not None:
                        append((start, term))
                    edge = edges.get(folded[at : at + 1]) if edges else None
                    if edge is None or not folded.startswith(edge[0], at):
                        return start + 1
                    at += len(edge[0])
                    node = edge[1]
            # Its places have compared the summed lengths ``REST_MAKING`` times: how many more may, else its reader.
            if not group.counted:
                group.counted = True
                group.left = -(-REST_MAKING * sum(map(len, group.terms)) // sum(group.sizes)) - REST_MAKING
            if not group.left:
                group.head = commonprefix(group.terms)
                group.trie = _rest_trie(atom, group.terms)
                if group.trie is None:
                    group.head = group.head[:REST_HEAD]
                    group.reach = max(group.sizes)
                    routed.append(group)
        for size in group.sizes:
            term = folded[at : at + size]
            if len(term) == size and term in terms:
                append((at, term))
        return start + 1

    get = readers.get
    for run in _ALNUM.finditer(folded):  # each run once, its few steps in C but one lookup (the measures)
        if (group := get(run[0])) is not None:
            read(run.start(), run[0], group)
    signs = sorted(atom for atom in readers if _ALNUM.match(atom) is None)
    if signs:  # a run of one of them at once, each of its places read but those an automaton read past
        for run in re.finditer("|".join(re.escape(sign) + "+" for sign in signs), folded):
            at, stop = run.span()
            atom = folded[at]
            while at < stop:
                at = read(at, atom, readers[atom])
    for group in routed:  # the last place of each, read as 0.19.0 read it
        if (at := group.pending) >= 0:
            for size in group.sizes:
                term = folded[at : at + size]
                if len(term) == size and term in terms:
                    append((at, term))
    return places


def _rest_trie(atom: str, terms: list[str]) -> list[Any] | None:
    """The trie of what ``terms`` hold after their first atom ``atom`` (``_rest_places``): a node is the term that ends
    there (or None), its edges by their first character and how many edges deep it goes below; an edge is the
    characters it reads and the node it leads to, so that a walk compares an edge at once (``str.startswith``). None
    where the terms' lengths sum to more than ``REST_TRIE_MOST``, or as soon as the trie grows deeper than
    ``REST_TRIE_STEPS`` edges (a term splitting an edge deepens what lies below it): a place it is walked from then
    costs a lookup and a comparison for each of those edges at most, the comparisons reading the longest term at
    most."""
    if sum(map(len, terms)) > REST_TRIE_MOST:
        return None
    root: list[Any] = [None, {}, 0]
    for term in terms:
        node, rest, path = root, term[len(atom) :], [root]
        while rest:
            edges = node[1]
            edge = edges.get(rest[0])
            if edge is None:
                node = [None, {}, 0]
                edges[rest[0]] = [rest, node]
                path.append(node)
                break
            label, below = edge
            same, most = 1, min(len(label), len(rest))
            while same < most and label[same] == rest[same]:
                same += 1
            if same < len(label):  # they part inside the edge: a node where they do, one edge above what was there
                below = [None, {label[same]: [label[same:], below]}, below[2] + 1]
                edge[0], edge[1] = label[:same], below
            node, rest = below, rest[same:]
            path.append(node)
        node[0] = term
        # How deep each node goes, from the term's up (a split one went deeper already): a few nodes, the trie's depth.
        for upper, lower in zip(path[-2::-1], path[:0:-1], strict=True):
            upper[2] = max(upper[2], lower[2] + 1)
        if root[2] > REST_TRIE_STEPS:
            return None
    return root


def _rest_automaton(atom: str, terms: list[str]) -> tuple[Any, ...]:
    """The Aho-Corasick automaton of ``terms``, which begin with ``atom`` (``_rest_places``), keeping only what begins
    where a term may begin: at a character that is not a letter or a digit, or at one that is, after one that is not
    (``str.isalnum``, what ``_ALNUM`` reads). A state falls back only to such an end of what it read (``back``), and a
    character read begins a term only so (``after``, whether a state's last character is a letter or a digit): every
    term found then begins where its first atom is a whole run or a sign, but for the term that is the atom alone, of
    letters and digits (``alone``), whose run must end where it does. Made from those terms alone, at the first place
    of theirs that ``_rest_scan`` reads, in steps of a few for each character of theirs."""
    edges: list[dict[str, int]] = [{}]
    ends = [""]  # the term that ends at each state, "" where none does
    after = [False]
    for term in terms:
        state = 0
        for c in term:
            then = edges[state].get(c)
            if then is None:
                then = edges[state][c] = len(edges)
                edges.append({})
                ends.append("")
                after.append(c.isalnum())
            state = then
        ends[state] = term
    back = [0] * len(edges)  # where a state falls back to: the longest end of what it read that begins where one may
    told = [0] * len(edges)  # the nearest state that way (the state itself first) where a term ends, else 0
    queue = deque(edges[0].values())
    for state in queue:
        told[state] = state if ends[state] else 0
    while queue:
        state = queue.popleft()
        for c, then in edges[state].items():
            fall = back[state]
            while fall and c not in edges[fall]:
                fall = back[fall]
            if fall or not (after[state] and c.isalnum()):  # else c alone would begin inside a run: none
                back[then] = edges[fall].get(c, 0)
            told[then] = then if ends[then] else told[back[then]]
            queue.append(then)
    entry = 0  # the state of the atom read whole
    for c in atom:
        entry = edges[entry][c]
    alone = entry if ends[entry] and _ALNUM.match(atom) is not None else -1
    return edges, ends, back, told, after, entry, alone, len(atom)


def _rest_scan(folded: str, automaton: tuple[Any, ...], start: int, append: Callable[[tuple[int, str]], None]) -> int:
    """Reads ``folded`` by ``automaton`` (``_rest_automaton``) from ``start``, a place of its first atom, until nothing
    it holds may have begun at a place it read; appends each term found where it may stand alone, and gives where it
    stopped: no place of the atom lies before that that it did not read. Each character costs the terms found there
    and a few steps."""
    edges, ends, back, told, after, state, alone, at = automaton
    at += start
    size = len(folded)
    while True:
        seen = told[state]
        while seen:
            term = ends[seen]
            if seen != alone or at == size or not folded[at].isalnum():
                append((at - len(term), term))
            seen = told[back[seen]]
        if at == size:
            return at
        c = folded[at]
        at += 1
        then = edges[state].get(c)
        if then is None:
            inside = after[state] and c.isalnum()  # c alone would begin inside a run
            state = back[state]
            while state and (then := edges[state].get(c)) is None:
                state = back[state]
            if then is None:
                then = None if inside else edges[0].get(c)
                if then is None:
                    return at  # nothing it holds begins here
        state = then


def _kind(record: bytes) -> MarkKind:
    """The kind of the entry ``record`` reads (``_record``)."""
    letter = chr(record[0])
    return "code" if letter == _LOOSE else _KINDS[letter]


def _numbers(view: str, start: int, end: int) -> list[tuple[int, int, frozenset[str], str]]:
    """The numbers of the run ``view[start:end]`` (``number_runs``, read with a character of each side: what a number
    begins and ends by), each with its values and its kind by its token, those inside a date left out."""
    left = max(0, start - 1)
    piece = view[left : end + 1]
    dates = [(s + left, e + left) for s, e in (m.span() for m in _DATE.finditer(piece))]
    found = []
    for s, e, readings in number_runs(piece):
        s, e = s + left, e + left
        if any(s < de and ds < e for ds, de in dates):
            continue
        token = view[s:e]
        kind = "integer" if len(token) == 4 and _FOUR.fullmatch(token) else "amount"
        found.append((s, e, frozenset(number_value(r) for r in readings), kind))
    return found


def _by_value(
    found: list[tuple[int, int, frozenset[str], str]],
) -> tuple[list[tuple[int, int, str]], dict[str, list[int]]]:
    """The numbers of a run (``_numbers``), each with where it is and its kind, and for each value the numbers that read
    as it, in their order."""
    places = [(s, e, kind) for s, e, _, kind in found]
    by_value: dict[str, list[int]] = {}
    for at, (_, _, values, _) in enumerate(found):
        for value in values:
            by_value.setdefault(value, []).append(at)
    return places, by_value


def _of_values(
    numbers: tuple[list[tuple[int, int, str]], dict[str, list[int]]], values: tuple[str, ...], entity_id: str
) -> list[tuple[int, int, str, str]]:
    """The hits of ``entity_id`` among a run's numbers (``_by_value``): each number that reads as one of ``values``,
    once, in their order."""
    places, by_value = numbers
    if len(values) == 1:
        at = by_value.get(values[0], ())
    else:
        at = sorted({k for value in values for k in by_value.get(value, ())})
    return [(places[k][0], places[k][1], entity_id, places[k][2]) for k in at]


def _code_at(view: str, folded: str, first: int, piece: str, key: str, found: Marked) -> list[tuple[int, int]]:
    """Where the code ``found`` is (or the phrase that reads as one, ``_phrase_loose_key``), the digits ``key`` of a
    window of its found from ``first`` on (``piece``, that window's first piece as the text writes it): as written,
    whatever its case, where its value holds that piece after no digit; else by its loose key (``found.keys[1]``,
    where it has one) around them. Never inside a longer word."""
    target = _folded(found.keys[0])
    hits = []
    at = target.find(piece)
    while at >= 0:
        start = first - at
        if (
            (at == 0 or not target[at - 1].isdecimal())
            and start >= 0
            and folded.startswith(target, start)
            and _alone(view, start, start + len(target))
        ):
            hits.append((start, start + len(target)))
        at = target.find(piece, at + 1)
    if hits or len(found.keys) < 2:
        return hits
    loose = found.keys[1]
    before = loose.find(key)
    while before >= 0:
        if (span := _loosely_at(view, first, loose, before)) is not None:
            hits.append(span)
        before = loose.find(key, before + 1)
    return hits


def _key_character(c: str) -> bool:
    return c.isascii() and c.isalnum()


def _loosely_at(view: str, first: int, key: str, before: int) -> tuple[int, int] | None:
    """Where the code of loose key ``key`` stands regrouped (`AFT86593438`, `aft 8659 3438`), the letters and digits
    of its key from ``before`` on standing from ``first`` on: as a window of ``loose.windows`` reads it (ASCII letters
    and digits, one or two separators between two), never inside a longer word. Read back from ``first``, then on."""
    at, need = first, before
    while need:
        at -= 1
        gap = 0
        while at >= 0 and not _key_character(view[at]):
            if gap == _JOINERS_MOST or not is_separator(view[at]):
                return None
            gap += 1
            at -= 1
        if at < 0 or view[at].lower() != key[need - 1]:
            return None
        need -= 1
    start, at, read = at, first, before
    while read < len(key):
        gap = 0
        while at < len(view) and not _key_character(view[at]):
            if gap == _JOINERS_MOST or not is_separator(view[at]):
                return None
            gap += 1
            at += 1
        if at >= len(view) or view[at].lower() != key[read]:
            return None
        read += 1
        at += 1
    return (start, at) if first - start <= _SPAN and _alone(view, start, at) else None


def _word(c: str) -> bool:
    """A letter or a digit of any script, or a mark on one: what a word is made of (`_` is none: it ends one)."""
    return c.isalnum() or unicodedata.category(c).startswith("M")


def _alone(text: str, start: int, end: int) -> bool:
    """Whether ``text[start:end]`` is no part of a longer word: no letter or digit runs on into an edge of it that is
    one."""
    if start > 0 and _word(text[start]) and _word(text[start - 1]):
        return False
    return not (end < len(text) and _word(text[end - 1]) and _word(text[end]))


def _number_goes_on(text: str, start: int, end: int) -> bool:
    """Whether a digit stands one separator of a number's away from ``text[start:end]`` (`1 200`, `200.5`)."""
    before = start >= 2 and text[start - 1] in _NUMBER_SEPARATORS and text[start - 2].isdecimal()
    after = end + 1 < len(text) and text[end] in _NUMBER_SEPARATORS and text[end + 1].isdecimal()
    return before or after


# What begins every escape ``escapes`` finds and ``decoded`` reads (a `+` too: a form's space, `name=Anna+Neri`).
_ESCAPE_SIGN = re.compile(r"[\\%&+]")


_DECIMAL = re.compile(r"\d")  # a digit as ``_RUN`` reads one


def may_hold_digits(text: str) -> bool:
    """Whether ``find`` may find a phone's or a card's digits in ``text``: it holds ``DIGITS_SHORTEST`` digits at least
    (every key of theirs holds as many, ``_digit_keys``), or what may begin an escape, whose reading may hold more (an
    entity `&#1633;` is an Arabic-Indic digit). A text that holds neither is read for them by no reading: not as
    written, not blanked, not decoded (``find``'s views)."""
    if _READ_ALL or _ESCAPE_SIGN.search(text) is not None:
        return True
    return next(itertools.islice(_DECIMAL.finditer(text), DIGITS_SHORTEST - 1, None), None) is not None


def _escaped_lines(text: str) -> list[tuple[int, int]]:
    """The lines of ``text`` (between its line ends) that hold what may begin an escape, those next to each other as
    one: the only ones its escapes' readings differ in."""
    lines: list[tuple[int, int]] = []
    at = 0
    while (sign := _ESCAPE_SIGN.search(text, at)) is not None:
        start = text.rfind("\n", 0, sign.start()) + 1
        end = text.find("\n", sign.end())
        end = len(text) if end < 0 else end
        if lines and start <= lines[-1][1] + 1:
            lines[-1] = (lines[-1][0], end)
        else:
            lines.append((start, end))
        at = end
    return lines


def _shifted(found: list[tuple[int, int, str, str, str]], by: int) -> list[tuple[int, int, str, str, str]]:
    """``found`` in a line, where it stands in the text the line begins ``by`` characters into."""
    if not by:
        return found
    return [(start + by, end + by, entity_id, kind, written) for start, end, entity_id, kind, written in found]


def _settled(found: list[tuple[int, int, str, str, str]], wanted: Wanted) -> list[Hit]:
    """The hits of every reading as one: a number inside a code left out, then those ``wanted`` asks for, each place of
    an entry once, none inside another of its own entry, in the order of the text."""
    codes = sorted((start, end) for start, end, _, kind, _ in found if kind == "code")
    starts = [start for start, _ in codes]
    reach = []  # the furthest end of the codes that start up to each one
    furthest = -1
    for _, end in codes:
        furthest = max(furthest, end)
        reach.append(furthest)

    def inside_a_code(start: int, end: int) -> bool:
        at = bisect_right(starts, end - 1) - 1
        return at >= 0 and reach[at] > start

    seen: dict[tuple[int, int, str], tuple[int, int, str, str, str]] = {}
    for hit in found:
        start, end, entity_id, kind, _ = hit
        if kind in ("amount", "integer", "digits") and inside_a_code(start, end):
            continue
        if kind not in wanted.kinds or (wanted.ids is not None and entity_id not in wanted.ids):
            continue
        seen.setdefault((start, end, entity_id), hit)
    kept = list(seen.values())
    spans: dict[str, list[tuple[int, int]]] = {}
    for start, end, entity_id, _, _ in kept:
        spans.setdefault(entity_id, []).append((start, end))
    # Inside another place of its entry: read from the left, the longer first where two start together, a place is
    # inside one before it that reaches its end (each place of an entry is there once). One sort an entry, not a
    # comparison of each place with every other: a text that repeats one value thousands of times reads in linear time.
    inside: set[tuple[int, int, str]] = set()
    for entity_id, places in spans.items():
        furthest = -1
        for start, end in sorted(places, key=lambda place: (place[0], -place[1])):
            if furthest >= end:
                inside.add((start, end, entity_id))
            furthest = max(furthest, end)
    hits = [
        Hit(start, end, entity_id, kind, written)  # type: ignore[arg-type]
        for start, end, entity_id, kind, written in kept
        if (start, end, entity_id) not in inside
    ]
    hits.sort(key=lambda hit: (hit.start, hit.end))
    return hits
