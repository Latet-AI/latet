"""The engine facade used by the gateway and the plugin bridge: cached, session-scoped masking."""

from __future__ import annotations

import bisect
import contextlib
import functools
import hashlib
import hmac
import itertools
import logging
import string
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Collection, Container, Iterable, Iterator, Mapping, Sequence
from collections.abc import Set as AbstractSet
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Literal, Protocol, cast

from latet import observe
from latet.engine import document, json_numbers, step
from latet.engine.detectors.terms import long_enough
from latet.engine.guard import ConversationScope, Place, Unmasked, clear_words, leftovers
from latet.engine.loose import (
    DATA_NUMBER_DIGITS,
    DRAWN_IN_SCOPE,
    DRAWN_OUT_OF_SCOPE,
    NO_CLAIMS,
    KeyKind,
    LooseClaims,
    drawn,
    is_separator,
    loose_key,
    number_key,
    number_runs,
    number_value,
)
from latet.engine.marks import Hit, MarkKind, Marks, Wanted, mark_kind
from latet.engine.masker import ExtraValue, Masker, MaskReport
from latet.engine.rehydrate import (
    Annotator,
    Restore,
    Restored,
    Tries,
    holds,
    merged,
    restore_checked,
    restore_text,
    restores_for,
)
from latet.engine.response_guard import safe_text
from latet.engine.step import Choice
from latet.engine.stored import on_a_loop
from latet.engine.types import EntityClass, Policy, Replacement, SlotKind, Span
from latet.engine.vault import (
    Entity,
    Vault,
    as_read,
    data_code,
    data_number,
    data_number_like,
    fake_reading,
    loose_keys,
    loose_patterns,
    loose_value,
    short_fake,
)
from latet.vision.policy import ALLOW, ImagePolicy

if TYPE_CHECKING:
    from latet.config import LiveReview, LlmReview
    from latet.state.protocols import Conversations

log = logging.getLogger(__name__)

# What the dump guard counts: values about people (e-mail, phone, IBAN, ID numbers, names).
PERSONAL = frozenset({EntityClass.PII, EntityClass.NER})
# The start of the text a tool output withheld by the dump guard is replaced with.
WITHHELD_DUMP = "[withheld by Latet: this tool output holds"
# An identity's space on a Latet server is one of many in its process's memory: its engine keeps at most this much of
# the blocks it masked, and none larger than this (masked again when it comes back); and at most this much of its
# conversations' restores, and no conversation's heavier than this (made again, whole, at each use).
SPACE_CACHE_BYTES = 32 * 1024 * 1024
SPACE_BLOCK_BYTES = 1024 * 1024
SPACE_RESTORES_BYTES = 16 * 1024 * 1024
SPACE_RESTORE_LARGEST = 8 * 1024 * 1024
# And at most this much of the records of its conversations' loose fakes (``Engine._loose_of``, plan 2's Task 9a).
SPACE_LOOSE_BYTES = 4 * 1024 * 1024
# And at most this much of its conversations' entities as their guard reads them, with its tables
# (``Engine.guard_scope``, plan 2's Task 10a), none heavier than this (made again at each use).
SPACE_GUARD_BYTES = 8 * 1024 * 1024
SPACE_GUARD_LARGEST = 4 * 1024 * 1024
# What a conversation's entity weighs in the guard's tables, roughly (its places in them, and the keys and words of its
# fake), and in the numbers its fake is (``ConversationScope.numbers``), beside the texts it holds (``_guard_weight``):
# some 520 to 680 bytes and 75 bytes measured, for 10,000 and 1,000 entities of amounts, phones, cards and codes.
_GUARD_ENTITY_BYTES = 768
# And at most this much of the tries of its conversations' restores (``Engine.ready_restores``, plan 2's Task 10d), none
# heavier than this (made with the answer's restore instead, as before).
SPACE_TRIES_BYTES = 8 * 1024 * 1024
# And at most this much of what the last step of masking reads of its conversations (``Engine._conversation_reads``:
# their fakes' matchers among it) and of its person's texts (``Engine.typed_in``), none of a conversation heavier than
# this (read again at each use).
SPACE_STEP_BYTES = 8 * 1024 * 1024
SPACE_STEP_LARGEST = 4 * 1024 * 1024
SPACE_TRIES_LARGEST = 4 * 1024 * 1024
# How many tries of conversations' restores an engine keeps, each mode apart, the least recently used going first: those
# of the answers on their way, made where their requests were prepared (``Engine.ready_restores``). A trie is several
# times its restores' weight: kept for the conversations answered now, not for every conversation kept.
TRIES_KEPT = 16
# What a character of a pattern weighs in its trie, roughly: a node of a dict for each, but where patterns share their
# start (``_tries_weight``). About 110 bytes in a conversation of 1,000 entities (plan 2's Task 10d); rounded up.
_TRIE_CHAR_BYTES = 128
# And at most this much of its conversations' `DATA` entities as a tool call's numbers are put back by, with the tables
# made of them (``Engine.number_scope``, 0.19.1's Task 5), none heavier than this (read again at each use); kept for
# so many conversations, the least recently used going first: those of the answers on their way, as the tries.
SPACE_NUMBERS_BYTES = 8 * 1024 * 1024
SPACE_NUMBERS_LARGEST = 4 * 1024 * 1024
NUMBER_SCOPES_KEPT = TRIES_KEPT
# What a conversation's `DATA` entity weighs in its number scope, its tables made or not (``_NumbersShown.weight``): its
# slot, and its share of the tables (``_NumberTables``: its fake's number with the tuple that holds it, its fake's forms
# as written and its value's number, each in a set). About 250 bytes measured for 1,000 amounts, 280 for 10,000;
# rounded up.
_NUMBER_ENTITY_BYTES = 320
# Where the engine keeps the restores of every fake of its vault (``Engine.unmask``), beside each conversation's: a
# conversation's key is a string, so none is this.
_WHOLE_VAULT: tuple[None, bool] = (None, False)
# For tests alone: True skips every reading 0.19.1 keeps across requests and every partial reading it adds, and reads
# whole as 0.19.0 did, so that a test compares the bytes that leave either way. It switches a conversation's reads and
# its marked entries, of its set of ids (``Engine._conversation_reads``, ``Engine.step_counted``,
# ``Engine.found_since``), the count of its strict values (``Engine.show``), its number scope and its tables
# (``Engine.number_scope``, ``Engine.ready_restores``, ``_number_tables``), and the mediator's kept parts of a text's
# key (``Mediator._kept_key``), its readings kept without the conversation's name (``mediate._named``,
# ``Mediator._stands``) and its reading of a document's values by buckets (``Mediator._step_values``). It does not
# switch what keeps nothing across requests and changes only how a text is read, not what leaves: the strings of a
# call's arguments found once for each answer (``rewrite._Strings``), the readers of the rest (``marks._rest_places``)
# and the reading ahead's limits (``Mediator.read_next``); nor ``_number_restores``, which both sides run as 0.19.1
# wrote it.
READ_WHOLE: bool = False


def _field_tag(field: str | None) -> str:
    """A field's name in the key of the cache of masked texts: its digest, of a fixed length, made once for every value
    of a document (``document.once``). The name itself made each value's key cost the length of a long JSON key."""
    if not field:
        return ""
    return document.once(
        ("field-tag", field),
        lambda: hashlib.blake2b(field.encode("utf-8", "surrogatepass"), digest_size=16).hexdigest(),
    )


def shows_known(masker: Masker, text: str, masked: str, replacements: Sequence[Replacement]) -> bool:
    """Whether ``masked``, ``text`` as it was masked (``replacements``, by their places in ``text``), leaves in clear,
    whole or in part, a value the vault knows now: one ``text`` holds outside every value masked in it
    (``Masker.known_outside``), a value learnt since around a value masked there too, which ``masked`` never shows
    whole (0.10.2). One reading of ``text`` in place of one of ``masked``: each value masked in it is one more that the
    vault's detector confirms there. The model's own bytes, given back in place of the text restored from them (no
    replacement, and not ``text``: ``remember_model_output``), are read as they are."""
    if not replacements and masked != text:
        return bool(masker.known_in(masked))
    return masker.known_outside(text, replacements)


def classes_shown(
    masker: Masker, text: str, masked: str, replacements: Sequence[Replacement]
) -> frozenset[EntityClass]:
    """The classes of every value ``shows_known`` finds, in its one reading (``Masker.classes_outside``): none when it
    finds none."""
    if not replacements and masked != text:
        return frozenset(span.eclass for span in masker.known_in(masked))
    return masker.classes_outside(text, replacements)


def personal_values(replacements: Iterable[Replacement]) -> int:
    """How many different values about people the replacements stand for."""
    return len({r.entity_id or r.original for r in replacements if r.eclass in PERSONAL})


def dump_notice(count: int, limit: int) -> str:
    """The text a tool output is replaced with when it holds more personal values than allowed."""
    return (
        f"{WITHHELD_DUMP} {count} personal values (names, e-mail addresses, phone numbers and the like), "
        f"more than the {limit} allowed in one output. Ask for fewer rows, or for counts and aggregates "
        "instead of the records.]"
    )


WITHHELD_UNREAD = "[withheld by Latet: the local name model could not read"


def unread_notice(count: int, seconds: float) -> str:
    """The text a tool output is replaced with when the local name model could not read its texts in the time it has
    for one output: what it would have found there never leaves in clear."""
    return (
        f"{WITHHELD_UNREAD} the {count} texts of this tool output within {seconds:g} seconds. Ask for fewer rows or "
        "fields, or for counts and aggregates instead of the records.]"
    )


# How long the ids of entries forgotten in this process are remembered, and how many at most (``ForgottenLately``): an
# answer that restored a value before its Forget and ends after it, its text then remembered, is done within that.
FORGOTTEN_LATELY_SECONDS = 3600.0
FORGOTTEN_LATELY = 10_000


class ForgottenLately:
    """The ids of the entries forgotten in this process lately, each ``FORGOTTEN_LATELY_SECONDS`` after its Forget and
    ``FORGOTTEN_LATELY`` at most (past it the oldest go): a record of what the model wrote that names one is not kept
    (``Engine.remember_model_output``, a server's writer), as an answer in flight at the Forget would keep it after the
    Forget took what was kept before (the owner's decision 10.3; 0.19.0's final review, I1). Ids alone, never a value.
    Added to by a Forget's thread and read on the event loop, under a lock of its own.

    It fails closed past the number: once an id had to go before its hour was up (a Forget of more than
    ``FORGOTTEN_LATELY`` entries at once, ``forget_all`` or a server's ``forget_entities``, or that many within the
    hour), every record that names any entry is refused until that id's hour would have been up, as no one can tell
    any longer whether it names the id let go (0.19.0's final re-review, N-1). What that costs: for up to an hour after
    so large a Forget, no record of what the model wrote that names an entry is kept here, its text, its ids nor its
    lines (by this process, or by this server instance's writer, whose own set refuses the same): those texts are masked
    anew when sent back, as 0.18 reads them. A record that names none is kept. Memory stays bounded: one number more."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._lock = threading.Lock()
        self._at: OrderedDict[str, float] = OrderedDict()  # by when each was forgotten, the oldest first
        # Until when every record that names an entry is refused (an id let go before its hour: past the number), or
        # None. Ids let go are older than those kept, so it ends before the last of those goes.
        self._refusing_until: float | None = None
        self._clock = clock

    def add(self, entity_ids: Iterable[str]) -> None:
        """``entity_ids`` forgotten now."""
        now = self._clock()
        with self._lock:
            for entity_id in entity_ids:
                self._at.pop(entity_id, None)
                self._at[entity_id] = now
            self._pruned(now)

    def meets(self, entity_ids: Iterable[str]) -> bool:
        """Whether one of ``entity_ids`` was forgotten lately, or any is given while every one is refused (an id let go
        before its hour). Its caller holds the lock its ``add`` is made under where a Forget must fall wholly before or
        after what it does (``unless_named``, a writer's own lock)."""
        if not self._at and self._refusing_until is None:  # read with no lock: nothing forgotten lately, the usual case
            return False
        with self._lock:
            self._pruned(self._clock())
            refusing = self._refusing_until is not None  # an id let go before its hour: any id may be it
            return any(refusing or entity_id in self._at for entity_id in entity_ids)

    def unless_named(self, entity_ids: Collection[str], keep: Callable[[], None]) -> bool:
        """``keep`` run unless one of ``entity_ids`` was forgotten lately, or any is given while every one is refused
        (an id let go before its hour), under the lock ``add`` takes: a Forget falls wholly before it (and is met here)
        or wholly after it (and takes what it kept). Whether it ran."""
        with self._lock:
            if entity_ids and (self._at or self._refusing_until is not None):
                self._pruned(self._clock())
                if self._refusing_until is not None:  # an id let go before its hour: any id may be it
                    return False
                if any(entity_id in self._at for entity_id in entity_ids):
                    return False
            keep()
            return True

    def _pruned(self, now: float) -> None:
        """Under the lock: those forgotten too long ago gone; and past the number the oldest, each of which, let go
        before its hour, has every record that names an entry refused until that hour would have been up."""
        at, since = self._at, now - FORGOTTEN_LATELY_SECONDS
        while at and next(iter(at.values())) <= since:
            at.popitem(last=False)
        while len(at) > FORGOTTEN_LATELY:
            _, forgotten_at = at.popitem(last=False)
            until = forgotten_at + FORGOTTEN_LATELY_SECONDS
            self._refusing_until = until if self._refusing_until is None else max(self._refusing_until, until)
        if self._refusing_until is not None and now >= self._refusing_until:
            self._refusing_until = None


class LRU[K, V]:
    def __init__(self, capacity: int) -> None:
        self.capacity = capacity
        self._data: OrderedDict[K, V] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: K) -> V | None:
        with self._lock:
            value = self._data.get(key)
            if value is not None:
                self._data.move_to_end(key)
            return value

    def put(self, key: K, value: V) -> None:
        with self._lock:
            self._data[key] = value
            self._data.move_to_end(key)
            while len(self._data) > self.capacity:
                self._data.popitem(last=False)

    def values(self) -> list[V]:
        """What it holds, the least recently used first: a copy, taken under its lock."""
        with self._lock:
            return list(self._data.values())

    def discard_if(self, gone: Callable[[V], bool] | None = None) -> int:
        """What ``gone`` says of dropped, under its lock; every value when None. How many went."""
        return len(self.drop_if(gone))

    def drop_if(self, gone: Callable[[V], bool] | None = None) -> list[K]:
        """What ``gone`` says of dropped, under its lock; every value when None. The keys of those that went."""
        with self._lock:
            keys = [key for key, value in self._data.items() if gone is None or gone(value)]
            for key in keys:
                self._discard(key)
            return keys

    def discard(self, key: K) -> None:
        """What ``key`` holds dropped, under its lock."""
        with self._lock:
            self._discard(key)

    def _discard(self, key: K) -> None:
        self._data.pop(key, None)

    def __len__(self) -> int:
        return len(self._data)


class WeighedLRU[K, V](LRU[K, V]):
    """An ``LRU`` that weighs what it keeps (``weigh``: bytes, roughly), and may be bounded by that too: past ``budget``
    the least recently used go, and a value heavier than ``largest`` is not kept (asked for again, it is made again).
    None: bounded by the count alone."""

    def __init__(
        self, capacity: int, weigh: Callable[[V], int], budget: int | None = None, largest: int | None = None
    ) -> None:
        super().__init__(capacity)
        self._weigh = weigh
        self.budget, self.largest = budget, largest
        self.weight = 0  # what the values kept weigh
        self._weights: dict[K, int] = {}

    def put(self, key: K, value: V) -> None:
        weight = self._weigh(value)
        with self._lock:
            self._drop(key)
            if self.largest is not None and weight > self.largest:
                return  # not kept, and what was kept under its key before is gone too: this replaced it
            self._data[key] = value
            self._weights[key] = weight
            self.weight += weight
            self._trim()

    def bound(self, budget: int | None, largest: int | None) -> None:
        """New bounds, which what is kept already meets at once."""
        with self._lock:
            self.budget, self.largest = budget, largest
            if largest is not None:
                for key in [k for k, weight in self._weights.items() if weight > largest]:
                    self._drop(key)
            self._trim()

    def _drop(self, key: K) -> None:
        self._data.pop(key, None)
        self.weight -= self._weights.pop(key, 0)

    def _discard(self, key: K) -> None:
        self._drop(key)

    def _trim(self) -> None:
        while len(self._data) > self.capacity or (self.budget is not None and self.weight > self.budget):
            oldest, _ = self._data.popitem(last=False)
            self.weight -= self._weights.pop(oldest)


def _block_weight(block: tuple[str, tuple[Replacement, ...], int]) -> int:
    """What a masked block the engine keeps takes in memory, roughly: its text, and each replacement with its value
    and its fake."""
    text, replacements, _ = block
    return sys.getsizeof(text) + sum(
        sys.getsizeof(r) + sys.getsizeof(r.original) + sys.getsizeof(r.replacement) for r in replacements
    )


def _restores_weight(kept: tuple[int, int, int, list[Restore]]) -> int:
    """What a conversation's restores the engine keeps take in memory, roughly: the list, and each restore with its
    two texts (counted even where it shares one with the vault's entity)."""
    restores = kept[3]
    return sys.getsizeof(restores) + sum(
        sys.getsizeof(r) + sys.getsizeof(r.pattern) + sys.getsizeof(r.replacement) for r in restores
    )


def _tries_weight(tries: Tries) -> int:
    """What the tries of a conversation's restores the engine keeps take in memory, roughly (``_TRIE_CHAR_BYTES`` for
    each character of each pattern, a loose one's key as long as its pattern at most): their restores are weighed with
    the restores kept."""
    return sys.getsizeof(tries) + _TRIE_CHAR_BYTES * sum(len(r.pattern) for r in tries.restores)


def _loose_weight(record: _LooseOf) -> int:
    """What a record of a conversation's loose fake the engine keeps takes in memory, roughly: the record, its entity's
    value and fake, and its patterns' texts."""
    entity = record.entity
    return (
        sys.getsizeof(record)
        + sys.getsizeof(entity.original)
        + sys.getsizeof(entity.surrogate)
        + sum(sys.getsizeof(key) + sys.getsizeof(value) for key, value, _ in record.patterns)
    )


def _place(hit: Hit) -> tuple[int, int]:
    return hit.start, hit.end


class _FakeNumbers(Container[str]):
    """The numbers condition 7 of ``json_numbers.comes_back`` reads, where the step asks the one test of both sides
    (``Engine._by_both_sides``), one for each call of the step (a document's values, a person's text): those of the
    fakes of every entry the call may write (``mine``), and the conversation's (``made``: ``ConversationScope.numbers``,
    which its guard keeps). The conversation after the call is the one before, and the entries it writes: so each value
    is read as the answer side reads it once they are all shown, whatever the order the call reads them in, and neither
    is made again for each value it hides. Each made once, where a number first reaches condition 7."""

    __slots__ = ("_made", "_mine", "_ours", "_theirs")

    def __init__(self, mine: Callable[[], Mapping[str, str]], made: Callable[[], Mapping[str, str]]) -> None:
        self._mine = mine
        self._made = made
        self._ours: Mapping[str, str] | None = None
        self._theirs: Mapping[str, str] | None = None

    def __contains__(self, number: object) -> bool:
        if self._ours is None:
            self._ours = self._mine()
        if number in self._ours:
            return True
        if self._theirs is None:
            self._theirs = self._made()
        return number in self._theirs


@dataclass(frozen=True, slots=True)
class _Placed:
    """A text's places the last step of masking may write (``Engine._step_places``), read past all but a fake of the
    conversation that may hold one (``_step_rest``): each place with its entry, each place's entries the step reads
    (``candidates``), the readings of their entries (by id), what it was read with before (by place), whether one of
    them is decided by the one test of both sides, and the places' readings, which a fake may hold."""

    places: list[tuple[int, int, Hit]]
    candidates: dict[tuple[int, int], list[Hit]]
    readings: dict[str, Any]
    chosen: dict[tuple[int, int], str]
    tested: bool

    @property
    def written(self) -> frozenset[str]:
        return frozenset(hit.written for _, _, hit in self.places)


class _Log:
    """Keys appended, each once, never changed in place nor taken out (``keys``, each one's index in ``at``), each with
    a value where it maps them (``values``): what a view of it (``_Below``, ``_ReadOf``) holds below its length, which
    nothing appended after changes. Appended to by its views' newest alone, one thread at a time (``lock``: two
    requests of one conversation at once)."""

    __slots__ = ("at", "keys", "lock", "values")

    def __init__(self, keys: list[str], values: list[Any] | None) -> None:
        self.keys = keys
        self.values = values
        self.at = {key: n for n, key in enumerate(keys)}
        self.lock = threading.Lock()

    def grown(self, length: int, keys: Iterable[str], values: Iterable[Any] = ()) -> tuple[_Log, int]:
        """What it holds below ``length`` with ``keys`` too (each with its value of ``values`` where it maps them),
        those it holds there left out: appended to it where ``length`` is all it holds, else to a copy of what it holds
        below ``length`` (a view of it grew meanwhile). The log, and its length after. Each key's index is set first,
        its key appended last: a view made before reads none of it."""
        with self.lock:
            log = self
            if length != len(self.keys):
                log = _Log(self.keys[:length], None if self.values is None else self.values[:length])
            held, at, mapped = log.keys, log.at, log.values
            for key, value in zip(keys, values, strict=True) if mapped is not None else ((k, None) for k in keys):
                if key not in at:
                    at[key] = len(held)
                    if mapped is not None:
                        mapped.append(value)
                    held.append(key)
            return log, len(held)


class _Below(AbstractSet[str]):
    """The keys a ``_Log`` holds below a length: a set, as the last step of masking read it (a conversation's entries
    marked as the rest, the numbers of its fakes), read so whatever is appended after. What a set's operators make of
    it is a frozenset."""

    __slots__ = ("_length", "_log")

    def __init__(self, log: _Log, length: int) -> None:
        self._log = log
        self._length = length

    @staticmethod
    def of(keys: Iterable[str]) -> _Below:
        return _Below(*_Log([], None).grown(0, keys))

    def plus(self, keys: Iterable[str]) -> _Below:
        """These and ``keys``: itself where none is new."""
        more = [key for key in keys if key not in self]
        return _Below(*self._log.grown(self._length, more)) if more else self

    def __contains__(self, key: object) -> bool:
        return self._log.at.get(key, self._length) < self._length  # type: ignore[call-overload]

    def __len__(self) -> int:
        return self._length

    def __iter__(self) -> Iterator[str]:
        return itertools.islice(self._log.keys, self._length)

    @classmethod
    def _from_iterable(cls, it: Iterable[Any]) -> frozenset[Any]:
        return frozenset(it)


class _ReadOf(Mapping[str, Entity]):
    """The entities a ``_Log`` maps below a length, by id: a conversation's, as the last step of masking read them."""

    __slots__ = ("_length", "_log")

    def __init__(self, log: _Log, length: int) -> None:
        self._log = log
        self._length = length

    @staticmethod
    def of(found: Mapping[str, Entity]) -> _ReadOf:
        return _ReadOf(*_Log([], []).grown(0, found.keys(), found.values()))

    def plus(self, found: Mapping[str, Entity]) -> _ReadOf:
        """These and ``found`` (none of them held already): itself where it is empty."""
        return _ReadOf(*self._log.grown(self._length, found.keys(), found.values())) if found else self

    def __getitem__(self, key: str) -> Entity:
        at = self._log.at.get(key, self._length)
        if at >= self._length or self._log.values is None:
            raise KeyError(key)
        return self._log.values[at]

    def __contains__(self, key: object) -> bool:
        return self._log.at.get(key, self._length) < self._length  # type: ignore[call-overload]

    def __len__(self) -> int:
        return self._length

    def __iter__(self) -> Iterator[str]:
        return itertools.islice(self._log.keys, self._length)


class _Shown(AbstractSet[str]):
    """A conversation's ids as the last step of masking read them: those whose entities it read (``of``) and those the
    vault did not answer for (``missing``)."""

    __slots__ = ("_missing", "_of")

    def __init__(self, of: _ReadOf, missing: frozenset[str]) -> None:
        self._of = of
        self._missing = missing

    def __contains__(self, key: object) -> bool:
        return key in self._of or key in self._missing

    def __len__(self) -> int:
        return len(self._of) + len(self._missing)

    def __iter__(self) -> Iterator[str]:
        return itertools.chain(self._of, self._missing)

    @classmethod
    def _from_iterable(cls, it: Iterable[Any]) -> frozenset[Any]:
        return frozenset(it)


# What the last step of masking reads of a conversation (``Engine._conversation_reads``): its ids, its entries marked as
# the rest, the numbers of its fakes and its fakes.
_Reads = tuple[AbstractSet[str], AbstractSet[str], AbstractSet[str], step.Fakes]


@dataclass(frozen=True, slots=True)
class _StepReads:
    """What the last step of masking reads of a conversation (``Engine._conversation_reads``): the epoch of its ids and
    the length of its log it read (``Session.ids_epoch``, ``Session.entity_log``), the entities read of them (by id)
    and its ids the vault did not answer for, the vault's version and the marks' count they were read at, its entries
    marked as the rest (words, dates, short codes), the numbers of its fakes (none of which is read as another value's)
    and its fakes; the vault's ``swaps`` when each entity of ``of`` was found to be the one memory held, read before
    (None: one was not, or it was not asked). Each a view of what the conversation's readings appended to (0.19.1's Task
    1): what was read then, whatever is read after."""

    epoch: int
    size: int
    of: _ReadOf
    missing: frozenset[str]
    version: int
    marks_count: int
    rest: _Below
    numbers: _Below
    fakes: step.Fakes
    swaps: int | None = None

    @property
    def ids(self) -> _Shown:
        """The ids of its values: those of ``of`` and ``missing``."""
        return _Shown(self.of, self.missing)

    def weight(self) -> int:
        """What it takes, roughly: itself, its ids and numbers, and its fakes with their matchers."""
        held = len(self.of) + len(self.missing)
        return _IDS_BYTES * (2 + held + len(self.of) + len(self.rest) + len(self.numbers)) + self.fakes.bytes


_IDS_BYTES = 96  # an id (or a number) held in a set, roughly: its string and the set's slot


@dataclass(frozen=True, slots=True)
class _Counted:
    """A conversation's marked entries (``Engine.step_counted``): how many, a digest of their ids (``_ids_digest``) and
    the name made of both (``name``: the same for the same entries, whatever object holds the conversation), with the
    conversation's key (``key``: a reading kept with another conversation's count is never this one's,
    ``Engine.found_since``), the length of its log and the epoch of its ids (``Session.entity_log``,
    ``Session.ids_epoch``), the marks' count and the rules' version it was counted at, and what named the marks' entries
    then (``Marks.entries``, a number: none of the marks' tables, which it would keep alive unweighed)."""

    key: str
    size: int
    epoch: int
    count: int
    rules: int
    found: int
    digest: int
    name: str
    entries: int

    def weight(self) -> int:
        return _IDS_BYTES


@dataclass(frozen=True, slots=True)
class _NumbersShown:
    """A conversation's `DATA` entities as the `DATA` numbers of a tool call are put back by (``Engine.number_scope``),
    with the tables made of them once asked for (``_NumberScope.tables``), whether one of them is a number
    (``vault.data_number``), and what they were read at (``made_at``): the epoch of its ids and the length of its log
    (``Session.ids_epoch``, ``Session.entity_log``), the vault's version, the marks' count, the rules' version and the
    vault's ``swaps`` (an entity memory held replaced or let go of)."""

    made_at: tuple[int, int, int, int, int, int]
    scope: _NumberScope
    numbered: bool

    def weight(self) -> int:
        """What it takes, roughly: its entities' slots and their share of the tables, made or not."""
        return sys.getsizeof(self.scope) + _NUMBER_ENTITY_BYTES * len(self.scope)


def _ids_digest(ids: Iterable[str]) -> int:
    """A digest of ``ids``, a set: each id's own (128 bits of BLAKE2b) taken together by XOR, so that the digest of a
    set grown by others is the digest before XOR theirs. Two sets of ids have the same digest only where they are the
    same set, but for a chance of one in 2**128."""
    digest = 0
    for entity_id in ids:
        digest ^= int.from_bytes(hashlib.blake2b(entity_id.encode(), digest_size=16).digest(), "little")
    return digest


# The epochs of conversations' ids (``Session.ids_epoch``): one counter for the process, so that a conversation's
# object made anew never meets an epoch an object before it had.
_ids_epochs = itertools.count(1)


# The last step of masking reads a JSON document's values at once, each on a line of its own: no value of the marks
# reaches across a line's end (a run of digits, a code, a phrase, a word alone), nor holds a NUL.
_JOINT = "\n\x00\n"


def _strict(entity: Entity) -> bool:
    """Whether ``entity`` is a strict value as the gate of the last step of masking counts one: marked, when given
    back, by a kind the gate answers for (``GATED_KINDS``)."""
    return mark_kind(entity) in GATED_KINDS


def _guard_weight(kept: tuple[int, int, ConversationScope]) -> int:
    """What a conversation's entities as its guard reads them take in memory, roughly, its tables made or not: each
    entity, its fake, and its share of the tables (``_GUARD_ENTITY_BYTES``)."""
    scope = kept[2]
    return sys.getsizeof(scope) + sum(_GUARD_ENTITY_BYTES + 2 * sys.getsizeof(e.surrogate) for e in scope)


@dataclass(slots=True)
class Session:
    """The entities a conversation has been shown: only these may be restored in its responses."""

    key: str
    entity_ids: set[str] = field(default_factory=set)
    # Moved whenever entries leave ``entity_ids`` (``drop``), and drawn anew for each object (``_ids_epochs``, never
    # given: its log, built where the object is made, is the object's own): within an epoch its entries only grow, so
    # that their count names them (``Engine.step_conversation``). Never kept.
    ids_epoch: int = field(default_factory=lambda: next(_ids_epochs), init=False)
    project_id: str | None = None  # the project of its working directory, once known
    cwd: str | None = None
    approved: set[str] = field(default_factory=set)  # keyed hashes of the texts you approved in it (Live Reviewer)
    # The folder a client of the conversation reported to this process (``ScopeSource.attach``). On a Latet server the
    # project and folder may come from another instance, through Valkey: what that project lowers applies here only once
    # a client has reported its folder here (``Projects.scope_for``). Never kept with the conversation.
    reported: str | None = None
    # Whether what it is shown and its project are kept with the conversation (``Conversations.update``), for every
    # process that serves it. False: a call that is no conversation (an application's, on the applications API), whose
    # session lives as long as the call and holds what it was shown in its own memory alone.
    kept: bool = True
    launch_required: bool = False
    local_plugin_project: str | None = None
    # When the plugin's bridge last bound it to ``local_plugin_project`` (``local_launch.plugin_clock``): the binding
    # lives ``PLUGIN_IDLE_SECONDS`` past that, refreshed by the bridge alone (R-85, R-88).
    local_plugin_seen: float = 0.0
    # Whether the loose form of each of its fakes is safe (plan 2's Task 9a, design section 6), by entity id: decided
    # off the event loop at each request (``Engine.judge_loose``), read by its restores on the loop
    # (``Engine.restores``); this process's alone, never kept with the conversation (another instance judges it at its
    # next request). Replaced whole, never changed in place, and ``loose_epoch`` moved after it whenever a verdict
    # changes: it is part of the key its restores are kept under, so that a verdict that changes, with neither its
    # values nor the vault moving (a value another instance kept since, with a fake's digits), makes them again. Each
    # epoch is drawn from the engine's one counter, never this object's own: a conversation whose object is made again
    # (let go from memory, too heavy to keep) never meets the restores kept under an epoch of the object before.
    loose_safe: dict[str, bool] = field(default_factory=dict)
    loose_epoch: int = 0
    # Whether its last judgment could not get a whole answer from the vault (on the event loop, a store that does not
    # answer or whose loose keys are not all made): every verdict False then, as when they are unsafe, and this tells
    # the two apart, so that what reports on the conversation says its leftovers were not checked (Ruling P2-16).
    loose_undecided: bool = False
    # The addresses it was shown whose domain could not be looked up (``Engine.show``: the vault's store did not
    # answer), each looked up again at its next showing; while one is left, its answers are `not-checked` (a domain's
    # fake may be there that it does not restore, Ruling P2-37). This process's alone, replaced whole.
    domains_unread: frozenset[str] = frozenset()
    # How many strict values it was shown (marked as given back by their kind: a code, a phrase, an amount, an integer,
    # the rest; ``GATED_KINDS``), counted where ``Engine.show`` adds them, one the vault's store did not answer for
    # counted too, and only until the first showing that holds any (0.19.1's Task 3: read only as more than none); on a
    # Latet server kept with the conversation, where Valkey holds the count an instance wrote last (a plain field write,
    # never 0) and each instance keeps the larger of its own and Valkey's (``ValkeyConversations._merge``).
    # What opens the last step of masking in a project that masks no structure (``Engine.step_open``).
    strict_shown: int = 0
    # Whether its history holds texts Latet has not read as they were written (design section 4): a request that
    # continues a response Latet cannot name, or that carries a tool's result whose call it does not; a resumed session
    # of the plugin, as its hook says (``Bridge.scope``). Never lowered once raised; kept with the conversation.
    history_unread: bool = False
    # The ids of the values the person typed in clear in it (the last step of masking leaves them: 0.19.0's Task 7).
    # Replaced whole, never changed in place; kept with the conversation.
    typed: frozenset[str] = frozenset()
    # The ids of ``entity_ids`` in the order each was first added (``add``), built from them where the object is made,
    # made again where entries leave (``drop``): within an epoch it only grows, so that a reading of the conversation
    # names what it read by its length, and the next reads what was added since alone (``Engine._conversation_reads``,
    # ``Engine.step_conversation``; 0.19.1's Task 1). Read with its epoch at once (``log_read``); never kept.
    entity_log: list[str] = field(init=False, repr=False, compare=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        self.entity_log = list(self.entity_ids)

    def add(self, ids: Iterable[str]) -> None:
        """``ids`` to what it was shown, those new to it appended to its log, under its lock (another request of the
        conversation may be reading it, or adding)."""
        with self._lock:
            held, log = self.entity_ids, self.entity_log
            for entity_id in ids:
                if entity_id not in held:
                    held.add(entity_id)
                    log.append(entity_id)

    def drop(self, ids: Iterable[str]) -> None:
        """``ids`` out of what it was shown (a Forget, ``ValkeyConversations.forgotten``), its ids' epoch moved: the one
        way entries leave ``entity_ids``. Its log made anew of those left, where one left: a view of the log before
        reads it as it was, and the epoch tells it is not the conversation's any more."""
        with self._lock:
            held = self.entity_ids
            before = len(held)
            held.difference_update(ids)
            if len(held) != before:
                self.entity_log = [entity_id for entity_id in self.entity_log if entity_id in held]
            self.ids_epoch = next(_ids_epochs)

    def log_read(self) -> tuple[int, list[str], int]:
        """Its ids' epoch, its log and the log's length, read at once: what it held is ``log[:length]``, which nothing
        changes after (an add appends, a drop makes another log). A log that does not hold as many ids as
        ``entity_ids`` (a set changed in place, by a test, never through ``add`` and ``drop``) is made again of them,
        its epoch moved: read whole, never as it was."""
        with self._lock:
            if len(self.entity_log) != len(self.entity_ids):
                self.entity_log = list(self.entity_ids)
                self.ids_epoch = next(_ids_epochs)
            return self.ids_epoch, self.entity_log, len(self.entity_log)

    def leftovers_unchecked(self) -> bool:
        """Whether its answers' blocks are `not-checked` whatever the guard finds in them: its last judgment could not
        decide (``loose_undecided``), or the domain of an address it was shown could not be looked up
        (``domains_unread``)."""
        return self.loose_undecided or bool(self.domains_unread)


@dataclass(slots=True)
class Scope:
    """The rules of one project: a masker of its own, or Latet turned off there."""

    key: str  # changes whenever the rules do (this process's own: it counts the settings it applied)
    tag: str  # the rules alone, the same on every instance of a Latet server (``Mediator._given_key``)
    masker: Masker
    enabled: bool = True
    images: ImagePolicy = ALLOW  # whether requests that carry images and documents are sent
    dump_guard: int | None = None  # at most this many personal values in one tool output (0: no limit)
    review: LlmReview | None = None  # the local reviewer here (None: as the global settings say)
    live: LiveReview | None = None  # the Live Reviewer here (None: as the global settings say)
    ocr: bool = True  # the text in images is read here, when the models are installed
    # How a request member no request profile declares is read here: the stricter of the global settings' way and the
    # project's (its rules are the global ones raised by it: a project may only tighten, to `ask` or `refuse`).
    unknown_members: Literal["check", "ask", "refuse"] = "check"
    # What an agent's tool call where a fake may be left gets here (``Config.leftovers``, the rule "hold"): the global
    # settings' value with the project's own laid over it (a repository's latet.yaml may only set `hold`).
    leftovers: Literal["report", "hold"] = "report"


@dataclass(slots=True)
class RequestScope:
    session: Session | None = None
    scope: Scope | None = None
    # The one freshness check of the launch authority that decided it (``launch_authority.LaunchChoice.current``),
    # awaited where it is sent, and what its launch was decided as (``LAUNCH_CATEGORIES``).
    protected_current: Callable[[], Awaitable[bool]] | None = None
    # The project whose rules this request is decided by, and how it came (RC-REC-7, D7): ``trusted``, from a binding
    # Latet made (a verified launch key, the plugin's bridge); ``claimed``, from what the request says (a header, a
    # folder in its text), whose rules only add protection. None: no project.
    project: str | None = None
    binding: Literal["trusted", "claimed"] | None = None
    launch: str | None = None
    # A trusted project's id as projects are compared (R-105, ``Projects.compared_id`` of its root): what a project
    # exception's folder is compared with (``request_policy.trusted_folders``). None for any other request.
    compared: str | None = None


request_scope: ContextVar[RequestScope | None] = ContextVar("request_scope", default=None)

# The conversation whose request is masked on this thread and whose state held none of its entities while the request
# carried a history (``Engine.resuming``): what a restart, which empties a conversation, looks like (P13).
_resumed: ContextVar[str | None] = ContextVar("step_resumed", default=None)

# Whether the last step of masking reads a text ahead on this thread (``Engine.reading_ahead``): a reading that would
# show its conversation anything is stopped there (``ShowsAhead``), before the conversation changes.
_ahead: ContextVar[bool] = ContextVar("step_ahead", default=False)


class ShowsAhead(Exception):
    """A reading ahead (``Engine.reading_ahead``) would show its conversation a value, or change what it holds unread:
    stopped before it does, and nothing of it kept."""


# A line of a model's text this long or longer, that holds a given value, is recorded by its keyed hash with the ids
# restored in it (``Engine.remember_model_output``): a known line in another text has the last step of masking look for
# its values there (design section 5). A shorter one is too common a line to tell anything.
KNOWN_LINE_CHARS = 16
# The known lines a computer keeps (``LocalConversations``), and the lines of one text of the model recorded at most:
# past them a line is read for the marks as any other text's (the vault's codes and phrases everywhere).
KNOWN_LINES = 50_000
LINES_OF_A_TEXT = 256
# The texts a known line is read in by its record, besides a model's (design section 4's row "a known line"): a
# person's text and the system prompt.
_KNOWN_LINES_READ: frozenset[SlotKind] = frozenset({SlotKind.USER_TEXT, SlotKind.SYSTEM})

# The kinds of mark the last step of masking reads a text for only where its gate is open (``Engine.step_open``):
# every kind but a phone's or a card's digits, which are looked for in every project (design section 4).
GATED_KINDS: frozenset[MarkKind] = frozenset({"code", "phrase", "amount", "integer", "other"})
_REST: frozenset[MarkKind] = frozenset({"other"})


@dataclass(slots=True)
class _LinesRead:
    """The known lines of the texts masked together on this thread (``Engine.reading_lines``): the texts, whose lines
    are asked of the conversations at once the first time one of them is read where the step's gate is open
    (``known_lines``), less those a record answered by then (``mask_text``: they leave as the model wrote them); each
    text's lines of ``KNOWN_LINE_CHARS`` or more cut and hashed once (by the text), and what the conversations answered
    for each line's key (``Conversations.recall_lines``: the ids kept for it, None for no known line)."""

    texts: list[str]
    answered: set[str] = field(default_factory=set)
    asked: bool = False
    lines: dict[str, list[tuple[int, int, bytes]]] = field(default_factory=dict)
    answers: dict[bytes, tuple[str, ...] | None] = field(default_factory=dict)


_lines_read: ContextVar[_LinesRead | None] = ContextVar("lines_read", default=None)


def long_lines(text: str) -> list[tuple[int, int, int, str]]:
    """The lines of ``text`` of ``KNOWN_LINE_CHARS`` characters or more once the spaces around them are cut, each with
    its index among the text's lines, its place in ``text`` (without those spaces) and its text so."""
    out: list[tuple[int, int, int, str]] = []
    at = 0
    for index, line in enumerate(text.split("\n")):
        if len(line) >= KNOWN_LINE_CHARS:
            cut = line.strip()
            if len(cut) >= KNOWN_LINE_CHARS:
                start = at + len(line) - len(line.lstrip())
                out.append((index, start, start + len(cut), cut))
        at += len(line) + 1
    return out


def _line_starts(text: str) -> list[int]:
    """Where each line of ``text`` starts, in order."""
    starts: list[int] = []
    at = 0
    for line in text.split("\n"):
        starts.append(at)
        at += len(line) + 1
    return starts


def _placed(
    restored: str, found: list[tuple[int, int, int, str]], ids: Sequence[str], places: Sequence[tuple[int, int]]
) -> list[tuple[str, tuple[str, ...]]]:
    """Each line of ``found`` (``long_lines`` of ``restored``) a value was put back in, in the text's order, with the
    ids put back there: each of ``ids`` by its place in ``restored`` (``places``, one for each), in every line the place
    touches. The text read once, each place found by halves."""
    starts = _line_starts(restored)
    long = {index: line for index, _, _, line in found}
    named: dict[int, list[str]] = {}
    for entity_id, (start, end) in zip(ids, places, strict=True):
        first, last = bisect.bisect_right(starts, start) - 1, bisect.bisect_right(starts, max(start, end - 1)) - 1
        for index in range(first, last + 1):
            if index in long:
                named.setdefault(index, []).append(entity_id)
    return [(long[index], tuple(dict.fromkeys(named[index]))) for index in sorted(named)]


def placed_once(
    restored: str, ids: Sequence[str], places: Sequence[tuple[int, int]]
) -> tuple[tuple[str, ...], tuple[tuple[int, int], ...]]:
    """``ids`` and ``places`` (where a restore put each id in ``restored``, one for each) as a model's text waiting to
    be remembered holds them (``Engine.remember_model_output``): each id once for each run of lines one of its places
    touches, at its first place there, in their order. ``_placed`` reads from them the same lines with the same ids in
    the same order, and ``remember_model_output`` the same ids: a value put back again and again on a line is held
    there once, not once each time (a stream's event of megabytes that repeats one value held a place for each, past
    what a stream may hold). Where they are not one for each, or a place is outside ``restored``, none is read
    (``_lines_restored``): the ids once each, and no place. Read in one pass, each place's line counted from the one
    before it (by halves, once a place comes before the one before it)."""
    size = len(restored)
    if not places or len(places) != len(ids) or not all(0 <= start <= end <= size for start, end in places):
        return tuple(dict.fromkeys(ids)), ()
    seen: set[tuple[int, int, str]] = set()
    kept_ids: list[str] = []
    kept: list[tuple[int, int]] = []
    starts: list[int] | None = None  # each line's start, made once a place comes before the one before it
    line = at = 0  # the line of ``at``, the place before's start
    for entity_id, (start, end) in zip(ids, places, strict=True):
        if starts is None and start >= at:
            line += restored.count("\n", at, start)
            last = line + restored.count("\n", start, max(start, end - 1))
        else:
            if starts is None:
                starts = _line_starts(restored)
            line = bisect.bisect_right(starts, start) - 1
            last = bisect.bisect_right(starts, max(start, end - 1)) - 1
        at = start
        key = (line, last, entity_id)
        if key not in seen:
            seen.add(key)
            kept_ids.append(entity_id)
            kept.append((start, end))
    return tuple(kept_ids), tuple(kept)


def _found_in_lines(
    masked: str, restored: str, found: list[tuple[int, int, int, str]], entities: Mapping[str, Entity]
) -> list[tuple[str, tuple[str, ...]]]:
    """Each line of ``found`` (``long_lines`` of ``restored``, as the client got it; ``masked`` as the model wrote it)
    where something was restored, in the text's order, ``LINES_OF_A_TEXT`` at most, with the ids of ``entities``
    restored in it: its value as written or by its letters and digits in the line, its fake in the model's, in any
    case. Each line folded and keyed once, each entity once; an entity found in no line is named by none."""
    written, read = masked.split("\n"), restored.split("\n")
    # A restore writes no line's end: the lines pair, but for a value that holds one.
    paired = len(written) == len(read)
    unpaired = set() if paired else {line.strip() for line in written}
    wanted: list[tuple[str, str, str, str]] = []
    for entity_id, entity in entities.items():
        key = loose_key(entity.original)
        value, fake = entity.original.casefold(), entity.surrogate.casefold()
        wanted.append((entity_id, value, fake, key if len(key) >= 4 else ""))
    loosely = any(key for *_, key in wanted)
    out: list[tuple[str, tuple[str, ...]]] = []
    for index, _, _, line in found:
        if (written[index] == read[index]) if paired else line in unpaired:
            continue  # nothing restored in it
        if len(out) == LINES_OF_A_TEXT:
            break
        here, model = read[index].casefold(), written[index].casefold() if paired else ""
        keyed = loose_key(read[index]) if loosely else ""
        ids = tuple(
            entity_id
            for entity_id, value, fake, key in wanted
            if (value and value in here) or (model and fake and fake in model) or (key and key in keyed)
        )
        out.append((line, ids))
    return out


class ScopeSource(Protocol):
    def scope_for(self, session: Session) -> Scope | None: ...

    def attach(self, session: Session, cwd: Any) -> object: ...

    def any_strict(self) -> bool: ...


@dataclass(slots=True)
class SlotResult:
    text: str
    replacements: list[Replacement]
    cached: bool
    # A model's text whose exact bytes a record gave back (``Conversations.recall``): the last step reads the rest
    # (words, dates, short codes) only where no record answered (design section 4).
    recalled: bool = False
    # The places the last step of masking wrote a marked value's fake in, each with its entry (``step.Choice``), in
    # ``text`` as the step read it: what a text once read keeps (``Engine.given_back``'s ``chosen``).
    chosen: tuple[Choice, ...] = ()


@dataclass(slots=True)
class StepRead:
    """What one call of the last step of masking (``Engine.given_back_many``) read, told to its caller
    (``Engine.found_since``): whether it read the marks (``read``: not only the places a reading before wrote in), and
    at which marks' count (``count``, read before the marks); whether a place of its texts was one it may write in, or
    it was given what a reading before wrote in (``placed``: a place of an entry it reads there, past the entries it
    reads for the conversation alone that the conversation was not shown and the ids typed, before it read past
    Latet's own replacements and the conversation's fakes); the ids of the marked entries it found in its texts where
    it had no such place (``found``, each once); and whether it read the rest of the conversation's entries (``rest``).
    Where it returned before reading the marks: placed, never told more."""

    read: bool = True
    placed: bool = True
    count: int = -1
    found: tuple[str, ...] = ()
    rest: bool = True


# What one reading kept by its key without the conversation's name takes at most (``ReadBefore``, in
# ``Mediator._read_before``), its key and the memory's links with it: its record and the conversation's count it holds
# (``_Counted``: a conversation's log grows between its texts, each counted anew) with that count's name and numbers,
# measured with tracemalloc (CPython 3.13, 64-bit) at 620 bytes where the conversation's epoch, the rules' version and
# the marks' name are those other readings hold, at 716 where every number is its own past the small ones; and each id
# it found, its string and its slot in the tuple of them (the first with the tuple: 109 bytes).
_READ_BEFORE_BYTES, _READ_BEFORE_ID_BYTES = 768, 120


@dataclass(frozen=True, slots=True)
class ReadBefore:
    """A reading of the last step of masking that read the marks and had no place to write in (``StepRead``), as the
    mediator keeps it by its key without the conversation's name (``Mediator._read_before``) for ``Engine.found_since``:
    the marks' count it was keyed and read at (``count``), the conversation's count then (``since``, which carries the
    conversation's key: a reading of another conversation never stands for this one), the ids of the marked entries it
    found (``found``: the empty tuple shared by all that found none), and whether it read the rest of the
    conversation's entries (``rest``). Nothing else of the reading is kept."""

    count: int
    since: _Counted
    found: tuple[str, ...]
    rest: bool

    @staticmethod
    def of(count: int, since: _Counted, told: StepRead) -> ReadBefore | None:
        """What is kept of a reading keyed at the marks' count ``count`` while the conversation was counted ``since``,
        as it told (``told``); None where it did not read the marks, had a place to write in, or read them at another
        count: such a reading is never kept."""
        if not told.read or told.placed or told.count != count:
            return None
        return ReadBefore(count, since, told.found, told.rest)

    def weight(self) -> int:
        """What it keeps alive, at most (``_READ_BEFORE_BYTES``): the bytes ``Mediator._read_before`` weighs it at."""
        return _READ_BEFORE_BYTES + _READ_BEFORE_ID_BYTES * len(self.found)


class Engine:
    def __init__(
        self, vault: Vault, masker: Masker, cache_size: int = 50_000, conversations: Conversations | None = None
    ) -> None:
        self.vault = vault
        self.masker = masker
        self.rules_version = 0
        # How many applies of settings are under way (``Runtime.apply_config``, from its first change to its last move;
        # a count, as an apply refused on a server applies what ran before inside it): while one is, no request's
        # authority is valid (``LocalAuthority.valid``), so none leaves with the settings half applied (minors after
        # 0.11, item 23). Raised and lowered under the runtime's lock; read on the event loop.
        self.applying = 0
        # How many applies began, ever: a call that finds it moved over its answer was answered while settings changed
        # (the applications API's, ``bridge.apps``), whatever else moved the rules version meanwhile (a forget).
        self.applies = 0
        # Whether one more is held past every apply's own, because putting back what ran before settings that raised
        # midway raised too (``Runtime._put_back``): what runs is then a mix, and no request is prepared nor sent until
        # settings are applied whole, which lowers it (its fix rounds, I1 and R2).
        self.stranded = False
        # A digest of the rules in use, which ``Runtime.apply_config`` sets: the same on every instance of a Latet
        # server, where ``rules_version`` is this process's own count. It names the rules a text left under
        # (``Mediator._given_key``).
        self.rules_tag = ""
        # Each text as masked, and the vault version at which it held none of the vault's values in clear; weighed, and
        # in an identity's space on a server bounded by that too (``bound``).
        self._frozen: WeighedLRU[bytes, tuple[str, tuple[Replacement, ...], int]] = WeighedLRU(
            cache_size, _block_weight
        )
        if conversations is None:
            from latet.state.local import LocalConversations  # here: latet.state.local imports this module

            conversations = LocalConversations(reverse=cache_size)
        # What each conversation was shown, and what the model wrote: this process's memory on a computer, Valkey on a
        # Latet server (any instance restores what another masked).
        self.conversations: Conversations = conversations
        # Each conversation's restores in each mode, with the count of its values, the vault's version and its verdicts'
        # epoch (``Session.loose_epoch``) they were made at: the newer replaces the older (none is found again once one
        # moved). Weighed, and in an identity's space on a server bounded by that too (``bound``). The whole vault's,
        # which ``unmask`` reads, are kept with them, under a key no conversation has (``_WHOLE_VAULT``), epoch 0.
        self._restores: WeighedLRU[tuple[str | None, bool], tuple[int, int, int, list[Restore]]] = WeighedLRU(
            1_000, _restores_weight
        )
        # What ``judge_loose`` and ``restores`` read of each entity of a conversation (``_LooseOf``), by id: made once
        # in this process for the entity as it is, and whether its keys were asked of the whole vault here. Weighed,
        # and in an identity's space on a server bounded by that too (``bound``): one let go is made again, unjudged.
        self._loose_of: WeighedLRU[str, _LooseOf] = WeighedLRU(cache_size, _loose_weight)
        # Each conversation's entities as its guard reads them (``guard_scope``), with the count of its values and the
        # vault's version they were read at: made again once either moved. Weighed and bounded as the restores are.
        self._guard_scopes: WeighedLRU[str, tuple[int, int, ConversationScope]] = WeighedLRU(1_000, _guard_weight)
        # The tries of each conversation's restores in each mode (``rehydrate.Tries``), made with them where its request
        # is prepared (``ready_restores``), read by its answer's restore (``tries``) for the very list they were made of
        # alone. Weighed, few, and in an identity's space on a server bounded by that too (``bound``).
        self._tries: WeighedLRU[tuple[str | None, bool], Tries] = WeighedLRU(TRIES_KEPT, _tries_weight)
        # Each conversation's `DATA` entities as a tool call's numbers are put back by, with their tables
        # (``number_scope``, ``_NumbersShown``): made where its request is prepared (``ready_restores``), read by its
        # answer's calls. Weighed, few, and in an identity's space on a server bounded by that too (``bound``).
        self._number_scopes: WeighedLRU[str, _NumbersShown] = WeighedLRU(NUMBER_SCOPES_KEPT, _NumbersShown.weight)
        self._judging = threading.Lock()  # one judgment at a time: a later one never lands before an earlier one
        self._unread_lock = threading.Lock()  # a conversation's ``domains_unread`` read and replaced at once (``show``)
        # The epochs of every conversation's verdicts (``Session.loose_epoch``): one counter for the engine, whose
        # restores are kept by a conversation's key, so that no epoch is given twice, whatever object holds it.
        self._epochs = itertools.count(1)
        self.scopes: ScopeSource | None = None  # projects with rules of their own
        # What the last step of masking reads of each conversation (``given_back``), by its key (``_StepReads``).
        self._step_reads: WeighedLRU[str, _StepReads] = WeighedLRU(1_000, _StepReads.weight)
        # The marked amounts and integers each person's text holds (``typed_in``), by a keyed hash of the text, with the
        # marks' count they were read at: ids alone.
        self._typed_reads: WeighedLRU[bytes, tuple[int, frozenset[str], frozenset[str]]] = WeighedLRU(
            10_000, lambda kept: _IDS_BYTES * (2 + len(kept[1]) + len(kept[2]))
        )
        # Each conversation's marked entries (``step_conversation``), with the count of its entries and their epoch, the
        # marks' count and the rules' version they were counted at, the entries counted and the marks' (``_Counted``).
        self._step_conversations: WeighedLRU[str, _Counted] = WeighedLRU(1_000, _Counted.weight)
        # The entries forgotten in this process lately (``forgotten``): an answer's text that names one is not kept
        # (``remember_model_output``). The conversations' own where they keep one, which their Forget adds to too: an
        # engine made again over them (its settings saved) reads the Forgets made before.
        lately = getattr(self.conversations, "forgotten_lately", None)
        self.forgotten_lately = lately if isinstance(lately, ForgottenLately) else ForgottenLately()

    def _key(self, tag: str, text: str) -> bytes:
        return hmac.new(self.vault.cache_key, f"{tag}\x00{text}".encode(), hashlib.sha256).digest()

    def bound(self, budget: int, largest: int) -> None:
        """Keep at most ``budget`` bytes of the blocks masked, and none over ``largest`` (masked again when it comes
        back), and at most ``SPACE_RESTORES_BYTES`` of the conversations' restores, none over ``SPACE_RESTORE_LARGEST``
        (made again, whole, at each use), at most ``SPACE_LOOSE_BYTES`` of the records of conversations' loose fakes
        (``_loose_of``), at most ``SPACE_GUARD_BYTES`` of the conversations' entities as their guard reads them, none
        over ``SPACE_GUARD_LARGEST`` (``guard_scope``), at most ``SPACE_TRIES_BYTES`` of the tries of their
        restores, none over ``SPACE_TRIES_LARGEST`` (``ready_restores``), and at most ``SPACE_NUMBERS_BYTES`` of their
        number scopes with their tables, none over ``SPACE_NUMBERS_LARGEST`` (``number_scope``): an identity's space on
        a Latet server, one of many in its process's memory."""
        self._frozen.bound(budget, largest)
        self._restores.bound(SPACE_RESTORES_BYTES, SPACE_RESTORE_LARGEST)
        self._loose_of.bound(SPACE_LOOSE_BYTES, None)
        self._guard_scopes.bound(SPACE_GUARD_BYTES, SPACE_GUARD_LARGEST)
        self._tries.bound(SPACE_TRIES_BYTES, SPACE_TRIES_LARGEST)
        self._number_scopes.bound(SPACE_NUMBERS_BYTES, SPACE_NUMBERS_LARGEST)
        self._step_reads.bound(SPACE_STEP_BYTES, SPACE_STEP_LARGEST)
        self._typed_reads.bound(SPACE_STEP_BYTES, None)

    @property
    def cached_bytes(self) -> int:
        """What the masked blocks, the restores, the records of loose fakes, the guard's entities, the restores' tries,
        the number scopes with their tables and what the last step of masking read kept take, roughly (a server's
        budget of spaces counts it)."""
        held = self._frozen.weight + self._restores.weight + self._loose_of.weight + self._guard_scopes.weight
        stepped = self._step_reads.weight + self._typed_reads.weight + self._step_conversations.weight
        return held + self._tries.weight + self._number_scopes.weight + stepped

    def session(self, key: str) -> Session:
        return self.conversations.session(key)

    def sessions(self) -> list[Session]:
        return self.conversations.sessions()

    def attach(self, session: Session, cwd: Any) -> None:
        """Give a session its project, from the working directory a client reported (``scopes.attach``): a project
        it gets, or another one, is kept with the conversation (not for a session not ``kept``)."""
        if self.scopes is None:
            return
        before = (session.project_id, session.cwd)
        self.scopes.attach(session, cwd)
        if (session.project_id, session.cwd) != before and session.kept:
            self.conversations.update(session)

    def show(self, session: Session, ids: Iterable[str]) -> None:
        """Entities a conversation is shown: kept with it when they are new to it, so that every process serving it
        restores them. A session not ``kept`` holds them in its own memory alone.

        An e-mail address brings along the domain it taught the vault (``Vault.taught_domain``): the address's fake
        holds that domain's fake, which a model may write alone (`See margie-6e5a.example`), and the conversation's
        restores and its guard read only the entities it was shown (Task 13's defect D1). Looked for at each showing of
        the address, not only its first, so that a conversation kept before (the address alone) gets it too. An entity
        out of memory (an API key's vault: a resumed conversation's, a text found in the cache) is asked of the vault
        (``get``), as its domain is (``by_original``): off the event loop, where conversations are shown their values.
        Where the store does not answer, the address is kept in ``Session.domains_unread`` and looked up again at the
        conversation's next showing, and until then its answers are `not-checked` (fail closed, Ruling P2-37)."""
        shown = set(ids)
        asked = [*shown, *session.domains_unread]
        unread: set[str] = set()
        read = {i: e for i in asked if (e := self.vault.in_memory(i)) is not None}
        missing = [i for i in asked if i not in read]
        if missing:  # those out of memory asked of the vault in one call, not one each
            try:
                read.update(self.vault.get_many(missing))
            except Exception as error:  # the store did not answer: looked up again at the next showing
                self._unread(error)
                unread.update(missing)
        looked: set[str] = set()
        for entity_id in asked:
            if entity_id in unread:
                continue
            try:
                domain = self._taught_domain(read.get(entity_id))
            except Exception as error:
                self._unread(error)
                unread.add(entity_id)
                continue
            looked.add(entity_id)
            if domain is not None:
                shown.add(domain)
        # Read where it is written, under a lock: another showing of the conversation at once (another request of it,
        # in another thread) may have left an address unread meanwhile, which this one never asked about.
        with self._unread_lock:
            left = (session.domains_unread - looked) | unread
            if _ahead.get() and (left != session.domains_unread or not shown <= session.entity_ids):
                raise ShowsAhead  # a reading ahead changes no conversation (``reading_ahead``)
            if left != session.domains_unread:
                session.domains_unread = frozenset(left)
        new = shown - session.entity_ids
        if new:
            # The strict values among them (``Session.strict_shown``), each counted once, as it is new to the
            # conversation; one whose entry the store did not answer for counts as one: the step reads more, never less.
            # Counted until a showing holds one, so that none is read past it (0.19.1's Task 3; read whole
            # (``READ_WHOLE``), each is, as 0.19.0 did): what it decides asks only whether the count is above zero
            # (``_step_scope``, ``Mediator._kept_at``). On a server Valkey does not keep the larger count: it holds the
            # count an instance wrote last, by a plain field write (``ValkeyConversations.update``), and each instance
            # keeps the larger of its own and Valkey's (``ValkeyConversations._merge``). That is still safe, since an
            # instance writes the count only when it is above zero and nothing writes 0, so a conversation that was
            # shown a strict value never reads as shown none.
            strict = 0
            if READ_WHOLE or session.strict_shown <= 0:
                strict = sum(1 for i in new if i in unread or ((e := read.get(i)) is not None and _strict(e)))
            session.add(new)
            if strict:
                session.strict_shown += strict
            if session.kept:
                self.conversations.update(session, shown=new)

    def step_open(self, session: Session) -> bool:
        """Whether the last step of masking reads ``session``'s texts for the vault's marked codes, phrases, amounts,
        integers and the rest (``GATED_KINDS``; design section 4, "When it does nothing at all"). Closed where the vault
        holds no mark (or keeps none, ``Vault.marks_on``), for a session not ``kept`` (an application's, on the
        applications API, which holds both texts), and where Latet is off in its project. Open where its project's
        rules mask as strict data mode does (the mode on, a field rule, a file or an address a rule names:
        ``Masker.masks_as_strict``), where the conversation was shown a strict value (``Session.strict_shown``), and,
        for a session with no project (a sub-agent's, a summary's), where any project's rules do
        (``ScopeSource.any_strict``). Phones and cards given back as digits never wait on it: they are looked for in
        every project. Reads nothing of the vault's entries: asked of every text the step may read. The vault's marks as
        memory holds them: on a Latet server, asked after the request's ``StoredVault.refresh`` (``Mediator.prepare``,
        the bridge's calls), which reads another instance's marks by their count first."""
        reads = self._step_scope(session)
        return reads is not None and self._gate(session, reads[0], reads[1])

    def step_conversation(self, session: Session) -> str:
        """What names ``session``'s marked entries, whatever their kind (how many, and a digest of their ids:
        ``_Counted.name``): with the marks' count and the rules, what names the conversation where the mediator keeps
        what the step read of a model's text (``Mediator._step``). The step reads a conversation's integers and the
        rest for its entries alone (``step.OF_A_CONVERSATION``), and a hit is classed by its token, not by its entry: a
        plain token of 4 digits (`4500`, a JSON `4500.0`) is an integer that hits an entry marked an amount
        (`4500.00`). Every marked entry is named so, and a text kept as read before the conversation was shown one is
        read again once it is (Task 10's re-review). Named by their ids, not their count: a conversation that lost
        entries (let go from memory, a record Valkey lost, a Forget that took them out) and was shown others as many
        never meets what was read of it before (0.19.0's security review, carried 264). Counted again once the
        conversation holds more entries, its ids' epoch moved (``Session.ids_epoch``), or the marks or the rules did
        (``step_counted``)."""
        return self.step_counted(session).name

    def step_counted(self, session: Session) -> _Counted:
        """``session``'s marked entries as ``step_conversation`` names them, with what they were counted at
        (``_Counted``): its key, the length of its log and the epoch of its ids, the marks' count and the rules'
        version. Kept for each conversation, counted again once one of those moved."""
        epoch, log, size = session.log_read()  # at once: an epoch read before entries left is never kept with the rest
        count, rules = self.vault.marks_count, self.rules_version
        kept = self._step_conversations.get(session.key) if not READ_WHOLE else None
        if kept is not None and (kept.size, kept.epoch, kept.count, kept.rules) == (size, epoch, count, rules):
            return kept
        marks = self.vault.marks
        # Where the marks hold the entries they held at the last count, and the conversation all it held then (its
        # epoch the same: its log only grew), those it was shown since alone, each a lookup among a hundred thousand
        # marks (0.19.0's Task 16C), read of its log past the length counted then (0.19.1's Task 1: no copy of it).
        if kept is not None and kept.entries == marks.entries and kept.epoch == epoch and kept.size <= size:
            held = marks.held_in(log[kept.size : size])
            found, digest = kept.found + len(held), kept.digest ^ _ids_digest(held)
        else:
            held = marks.held_in(frozenset(session.entity_ids) if READ_WHOLE else itertools.islice(log, size))
            found, digest = len(held), _ids_digest(held)
        name = f"{found}:{digest:032x}"
        counted = _Counted(session.key, size, epoch, count, rules, found, digest, name, marks.entries)
        self._step_conversations.put(session.key, counted)
        return counted

    def found_since(self, session: Session, texts: Sequence[str], before: ReadBefore) -> bool:
        """Whether ``texts``, which a reading of the last step of masking wrote nothing in (``before``: read at the
        marks' count ``before.count``, while ``session`` held the marked entries ``before.since`` counts; kept only
        where it read the marks and had no place to write in, ``ReadBefore.of``), are to be read whole now that it
        holds others (0.19.1's Task 6, the survey's R1). They are not where the marks' count is that reading's,
        ``session`` is the conversation ``before.since`` counted (its key: a reading kept by another conversation is
        never this one's), in the same epoch of its ids, its log only grown since (``step_counted``), no entry the
        reading found is the conversation's now (shown since, it would be read for the conversation's alone), and none
        of the rest of the conversation's entries is found in ``texts`` (``Marks.find`` of those alone, each everywhere
        it stands, as the reading finds the rest: one found may be one it was shown since). Read whole then, the texts
        give the hits that reading found, none of them the conversation's then or now, and so no place to write in:
        they are left as that reading left them. Always True where ``READ_WHOLE``."""
        if READ_WHOLE:
            return True
        since = before.since
        now = self.step_counted(session)
        if since.key != session.key or since.size > now.size:
            return True
        if (since.epoch, since.count, since.rules, since.entries) != (now.epoch, now.count, now.rules, now.entries):
            return True
        if before.count != now.count:
            return True
        held = session.entity_ids
        if any(entity_id in held for entity_id in before.found):
            return True
        if before.rest:
            count, marks = self.vault.marks_count, self.vault.marks
            if count != before.count:
                return True
            rest = self._conversation_reads(session, marks, count)[1]
            if rest and marks.find(_JOINT.join(texts), Wanted(_REST, rest)):
                return True
        return False

    @contextlib.contextmanager
    def resuming(self, session: Session, history: bool) -> Iterator[None]:
        """While it is open (a request's texts masked, on this thread), ``session`` counts as resumed after a restart
        where its state holds none of its entities and its request carries a history (``history``: a model's turn), as
        a computer's conversation after a restart, or a server's whose record is gone: judged on the conversation's
        state before the request's texts are masked, the same on every instance of a Latet server. Only there does the
        last step of masking adopt a `DATA` number's fake by its number in another layout (``_fake_holding``)."""
        token = _resumed.set(session.key if history and not session.entity_ids else None)
        try:
            yield
        finally:
            _resumed.reset(token)

    @contextlib.contextmanager
    def reading_ahead(self) -> Iterator[None]:
        """While it is open, the last step of masking reads on this thread a text ahead of the request that will send
        it (``Mediator.read_next``): what it reads is what that request would read, kept where the request finds it,
        but it changes no conversation. A reading that would show its conversation a value, or change what it holds
        unread (``show``), raises ``ShowsAhead`` before it does: that text is left for its request to read."""
        token = _ahead.set(True)
        try:
            yield
        finally:
            _ahead.reset(token)

    def step_resumed(self, session: Session) -> bool:
        """Whether ``session`` counts as resumed after a restart in the request masked on this thread (``resuming``)."""
        return _resumed.get() == session.key

    @staticmethod
    def reads_lines(kind: SlotKind, *, from_model: bool) -> bool:
        """Whether the last step of masking reads a text of ``kind`` for its known lines (``known_lines``): a model's, a
        person's, a system prompt (design section 4's row "a known line")."""
        return from_model or kind in _KNOWN_LINES_READ

    @contextlib.contextmanager
    def reading_lines(self, texts: Iterable[str]) -> Iterator[None]:
        """While it is open (texts masked together on this thread: a request's, the reviewers' of one), the known lines
        of ``texts`` (``known_lines``) are asked of the conversations at once, in one call
        (``Conversations.recall_lines``: one round trip on a Latet server), the first time a text is read for them where
        the step's gate is open, and never where it stays shut; a text's lines are cut and hashed once; a line not asked
        then (a text not among ``texts``) is asked where it is read. Opened inside another (the Live Reviewer's preview
        inside its approval), it adds ``texts`` to that one's. What the store raises is raised: the text is refused,
        never sent with a known line read as none (fail closed)."""
        outer = _lines_read.get()
        if outer is not None:
            outer.texts.extend(text for text in texts if text)
            yield
            return
        token = _lines_read.set(_LinesRead([text for text in texts if text]))
        try:
            yield
        finally:
            _lines_read.reset(token)

    def _line_keys(self, text: str) -> list[tuple[int, int, bytes]]:
        """The lines of ``text`` a record may know (``long_lines``), each with its place and its keyed hash: within
        ``reading_lines`` made once for each text."""
        read = _lines_read.get()
        found = read.lines.get(text) if read is not None else None
        if found is None:
            found = [(start, end, self._key("L", line)) for _, start, end, line in long_lines(text)]
            if read is not None:
                read.lines[text] = found
        return found

    def _lines_answered(self, text: str, keys: list[bytes]) -> Mapping[bytes, tuple[str, ...] | None]:
        """What the conversations keep for each of ``keys`` (the known lines of ``text``): within ``reading_lines``,
        asked the first time with those of every text of it but the ones a record answered, then kept; those it did not
        ask asked when read, at once."""
        read = _lines_read.get()
        if read is None:
            return dict(zip(keys, self.conversations.recall_lines(keys), strict=True))
        if not read.asked:
            read.asked = True
            others = (t for t in read.texts if t != text and t not in read.answered)
            keys = [*keys, *(key for t in others for _, _, key in self._line_keys(t))]
        missing = [key for key in dict.fromkeys(keys) if key not in read.answers]
        if missing:
            read.answers.update(zip(missing, self.conversations.recall_lines(missing), strict=True))
        return read.answers

    def known_lines(
        self, original: str, session: Session, kind: SlotKind, *, from_model: bool, numbers: bool = False
    ) -> tuple[tuple[int, int, frozenset[str]], ...]:
        """The known lines of ``original`` (records by line, ``remember_model_output``), as the last step of masking
        reads them (design section 4's row "a known line"): in a person's text, a system prompt or a model's text (a
        line added, in another conversation), each with the ids of the rest (words, dates) restored in it that are
        still marked (an entry forgotten since answers nothing), in ``original``'s places. None where the step's gate
        is shut, and nothing hashed nor asked there. A line's codes and phrases are the vault's everywhere; its amounts
        and integers are its ids too where ``numbers`` (``hides_numbers``: a person's text or a system prompt whose
        request's calls put numbers back), each then hidden by the one test of both sides (``step.by_both_sides``)."""
        if not original or not self.reads_lines(kind, from_model=from_model):
            return ()
        where = self._step_scope(session)
        if where is None or not self._gate(session, where[0], where[1]):
            return ()
        lines = self._line_keys(original)
        if not lines:
            return ()
        answers = self._lines_answered(original, [key for _, _, key in lines])
        marks = self.vault.marks
        read = _REST | step.NUMBERS if numbers and not from_model else _REST
        out: list[tuple[int, int, frozenset[str]]] = []
        for start, end, key in lines:
            ids = answers.get(key)
            if ids and (rest := frozenset(i for i in ids if marks.kind(i) in read)):
                out.append((start, end, rest))
        return tuple(out)

    @staticmethod
    def hides_numbers(session: Session, numbers_back: bool) -> bool:
        """Whether the last step hides, in what a person or a tool wrote in ``session``, the numbers and the codes of
        digits alone the one test of both sides would put back (design section 4's (*) rule: ``step.by_both_sides``,
        ``json_numbers.puts_back``): only where its request's calls put numbers back (``numbers_back``), numbers are put
        back at all (``json_numbers.NUMBERS_PUT_BACK``) and the conversation is one Latet keeps; never else, so that no
        number is hidden that a call could not put back."""
        return numbers_back and json_numbers.NUMBERS_PUT_BACK and session.kept

    def step_reads(self, session: Session) -> bool:
        """Whether the last step of masking reads ``session``'s texts at all (``_step_scope``): phones and cards as
        digits at least."""
        return self._step_scope(session) is not None

    def _step_scope(self, session: Session) -> tuple[Scope | None, Masker] | None:
        """The project and the masker the last step of masking reads ``session``'s texts by; None where it reads
        nothing at all (no mark, a session not ``kept``, Latet off in its project)."""
        if not session.kept or not self.vault.marks_on or len(self.vault.marks) == 0:
            return None
        scope = self.scope(session)
        if scope is not None and not scope.enabled:
            return None
        return scope, scope.masker if scope is not None else self.masker

    def _gate(self, session: Session, scope: Scope | None, masker: Masker) -> bool:
        """``step_open``'s gate, once the step reads at all (``_step_scope``)."""
        if session.strict_shown > 0 or masker.masks_as_strict():
            return True
        return session.project_id is None and self.scopes is not None and self.scopes.any_strict()

    def given_back(
        self,
        result: SlotResult,
        kind: SlotKind,
        session: Session,
        *,
        from_model: bool,
        tool: str | None,
        path: str | None,
        field: str | None,
        number: bool,
        typed: frozenset[str],
        numbers_back: bool,
        chosen: Sequence[Choice] | None = None,
        read: bool = True,
        known: Sequence[tuple[int, int, frozenset[str]]] = (),
        told: StepRead | None = None,
    ) -> SlotResult:
        """The last step of masking (design section 4): ``result``, a text as masked (``mask_text``), with the fakes of
        the vault's marked values (``Vault.marks``: given back to an agent) written where it holds them in clear, read
        by where it sits (``step.kinds_read``: ``kind``, ``from_model``, ``number``, a JSON number's place). Never read:
        what Latet itself wrote in it (``result.replacements``), a place inside a fake of the conversation (found as
        ``Masker.surrogates_in`` finds one, among ``session.entity_ids``'s alone: ``step.Fakes``; an amount or an
        integer that is the number of one, `2145.10` for `2145.1`), in a model's text one inside a fake of the vault
        that the conversation adopts so (``_adopted``: a restart empties a conversation, P13),
        what you let through (the allow list, a type your policies let through, a field your rule keeps in clear:
        ``Masker.clear_fields``); a number the person typed in clear before this text (``typed``, their ids: it stays,
        design section 4, "An amount the person types stays"). Of several entries of one place, the one ``chosen``
        names there (what the text was read with before), else the one marked first. The entries written are shown to
        the conversation (``show``) and join the replacements, in the original text's places, so that the answer
        restores them and the dashboard shows them; ``chosen`` of the result names them, and ``read`` False writes those
        places alone, unread (the text read with the same marks before: the mediator's ``_stepped``). ``numbers_back``:
        whether the calls of its answer put numbers back, read by the numbers of design section 4's (*) (0.19.0's Task
        12). ``known``: the known lines of the original text (``known_lines``, in its places), each read for the rest
        of its own entries too (words and dates; its numbers stay), wherever the text sits and whatever conversation
        holds them, where the gate is open (but in a JSON number's place, or a model's text a record gave back). An
        empty addition returns ``result`` itself. The vault's marks as memory holds them (``step_open``). ``told``:
        told what the reading found (``StepRead``)."""
        return self.given_back_many(
            [(result, field, number)], kind, session, from_model=from_model, tool=tool, path=path, typed=typed,
            numbers_back=numbers_back, chosen={0: chosen} if chosen else None, read=read,
            known={0: known} if known else None, told=told,
        )[0]  # fmt: skip

    def marked_in(self, texts: Sequence[str], kinds: frozenset[MarkKind]) -> set[int]:
        """Which of ``texts`` hold a marked value of ``kinds``, the vault's whatever conversation, read at once joined
        as ``given_back_many`` joins them (``_JOINT``: no value reads across two): what it would find in each of them,
        those it reads for a conversation's values alone too. A tool's result's numbers, read by the one test of both
        sides, are asked so first, and those that hold none are not given to the step: most hold none (a price, a
        count), and each costs it as much as a string."""
        if not texts or not kinds:
            return set()
        starts = list(itertools.accumulate((len(text) + len(_JOINT) for text in texts[:-1]), initial=0))
        hits = self.vault.marks.find(_JOINT.join(texts), Wanted(kinds, None))
        return {bisect.bisect_right(starts, hit.start) - 1 for hit in hits}

    def given_back_many(
        self,
        texts: Sequence[tuple[SlotResult, str | None, bool]],
        kind: SlotKind,
        session: Session,
        *,
        from_model: bool,
        tool: str | None,
        path: str | None,
        typed: frozenset[str],
        numbers_back: bool,
        chosen: Mapping[int, Sequence[Choice]] | None = None,
        read: bool = True,
        known: Mapping[int, Sequence[tuple[int, int, frozenset[str]]]] | None = None,
        told: StepRead | None = None,
    ) -> list[SlotResult]:
        """``given_back`` on each of ``texts`` (a text as masked, its field, whether it is a JSON number's place), all
        of one slot (a JSON document's values and keys): the marks read once for all of them, joined each on a line of
        its own (``_JOINT``), a reading of the marks costing what the texts hold, not their count. ``chosen``: of each
        text by its index, what it was read with before; ``known``: its known lines; ``told``: told what the reading
        found (``StepRead``, of which ``ReadBefore`` keeps what ``found_since`` reads). Each text as ``given_back``
        returns it, in the same order."""
        out = [result for result, _, _ in texts]
        where = self._step_scope(session) if any(result.text for result in out) else None
        if where is None:
            return out
        scope, masker = where
        gated = self._gate(session, scope, masker)
        both = not from_model and self.hides_numbers(session, numbers_back)
        unread = session.history_unread
        by_flags: dict[tuple[bool, bool], tuple[frozenset[MarkKind], frozenset[MarkKind]]] = {}  # each made once

        def kinds_of(number: bool, recalled: bool) -> tuple[frozenset[MarkKind], frozenset[MarkKind]]:
            found = by_flags.get((number, recalled))
            if found is None:
                found = by_flags[number, recalled] = step.kinds_read(
                    kind, from_model=from_model, number=number, gated=gated, digits=True, recalled=recalled,
                    both=both, unread=unread,
                )  # fmt: skip
            return found

        kinds = [kinds_of(number, r.recalled) for r, _, number in texts]
        # Each text's known lines where it stands, as masked: read for their own rest (``known_lines``), and their own
        # amounts and integers where the one test of both sides reads them (``both``).
        lined: dict[int, list[tuple[int, int, frozenset[str]]]] = {}
        for index, places in (known or {}).items() if gated else ():
            result, _, number = texts[index]
            if places and result.text and not number and not result.recalled:
                lined[index] = step.masked_lines(result.replacements, places)
        read_at: list[int] = []  # the texts read, by their index
        starts: list[int] = []  # where each begins in the joined text
        parts: list[str] = []
        at = 0
        for index, (result, (of_vault, of_conversation)) in enumerate(zip(out, kinds, strict=True)):
            if not result.text or not (of_vault or of_conversation):
                continue
            if parts:
                parts.append(_JOINT)
                at += len(_JOINT)
            read_at.append(index)
            starts.append(at)
            parts.append(result.text)
            at += len(result.text)
        if not read_at:
            return out
        # The count first, then the marks it names (``Vault.marks_count``): the conversation's reads are kept by it.
        count, marks = self.vault.marks_count, self.vault.marks
        hits: list[Hit] = []
        reads: _Reads | None = None
        if read:
            joined = parts[0] if len(parts) == 1 else "".join(parts)
            asked = frozenset().union(*(v | c for v, c in kinds)) - {"other"}
            hits = marks.find(joined, Wanted(asked, None)) if asked else []
            if any("other" in c for _, c in kinds):
                reads = self._conversation_reads(session, marks, count)
                if reads[1]:
                    hits = sorted([*hits, *marks.find(joined, Wanted(frozenset({"other"}), reads[1]))], key=_place)
        found: dict[int, list[Hit]] = {}
        for hit in hits:
            k = bisect.bisect_right(starts, hit.start) - 1
            index = read_at[k]
            offset = starts[k]
            if hit.end > offset + len(out[index].text):
                continue  # across two texts: none of their values (the joint is a line of its own)
            found.setdefault(index, []).append(
                replace(hit, start=hit.start - offset, end=hit.end - offset) if offset else hit
            )
        for index, places in lined.items() if read else ():
            # The rest of a known line's own entries, where it stands: those the conversation's reading found already
            # are found once.
            ids = frozenset().union(*(found_ids for _, _, found_ids in places))
            seen = {(hit.start, hit.end, hit.entity_id) for hit in found.get(index, ())}
            more = [
                hit
                for hit in marks.find(out[index].text, Wanted(_REST | step.NUMBERS if both else _REST, ids))
                if step.in_known_line(hit, places, numbers=both) and (hit.start, hit.end, hit.entity_id) not in seen
            ]
            if more:
                found[index] = sorted([*found.get(index, ()), *more], key=_place)
        for index in chosen or ():
            found.setdefault(index, [])
        others: _FakeNumbers | None = None
        if both and any(found.values()):
            # Condition 7 of every value of the call, read alike: the numbers of the fakes of each entry it may write
            # (as ``_step_places`` keeps a place's entries), and the conversation's, each made once.
            if reads is None:
                reads = self._conversation_reads(session, marks, count)
            conversation = reads[0]
            ids = {
                hit.entity_id
                for index, hits in found.items()
                for hit in hits
                if hit.kind in kinds[index][0]
                or (hit.kind in kinds[index][1] and hit.entity_id in conversation)
                or step.in_known_line(hit, lined.get(index, ()), numbers=True)
            }
            others = self._fake_numbers(ids, session)
        placed: list[tuple[int, _Placed]] = []
        if told is not None:  # given what a reading before wrote in: as a place
            told.placed = chosen is not None and any(chosen.values())
        for index in sorted(found):
            result, field, number = texts[index]
            of_vault, of_conversation = kinds[index]
            if not (of_vault or of_conversation):
                continue
            if reads is None:
                reads = self._conversation_reads(session, marks, count)
            wanted = of_vault | of_conversation
            places = lined.get(index, ())
            done = self._step_places(
                result,
                [hit for hit in found[index] if hit.kind in wanted or step.in_known_line(hit, places, numbers=both)],
                of_vault, reads, masker, from_model=from_model, field=field, number=number, typed=typed,
                before=(chosen or {}).get(index) or (), known=places, both=both, told=told,
            )  # fmt: skip
            if done is not None:
                placed.append((index, done))
        if told is not None:
            told.read, told.count, told.rest = read, count, any("other" in c for _, c in kinds)
            if not told.placed:
                told.found = tuple(dict.fromkeys(hit.entity_id for hits in found.values() for hit in hits))
        if not placed or reads is None:
            return out
        # The fakes of the conversation that may hold a place, read once for every text (``Fakes.holding_each``): what
        # each text's own reading finds, as the texts read before it show their conversation nothing of the fakes the
        # call reads (``reads``, made once).
        fakes = reads[3]
        held = fakes.holding_each([done.written for _, done in placed])
        for (index, done), holding in zip(placed, held, strict=True):
            out[index] = self._step_rest(
                texts[index][0], done, fakes, holding, masker, session, from_model=from_model, number=texts[index][2],
                fresh=read, numbers_back=numbers_back, others=others,
            )  # fmt: skip
        return out

    def _fake_numbers(self, ids: Collection[str], session: Session) -> _FakeNumbers:
        """Condition 7's numbers for one call of the step that may write the entries ``ids`` in ``session``: theirs
        and the conversation's, each made where a number first reaches condition 7."""
        return _FakeNumbers(
            lambda: json_numbers.fake_numbers(self.vault.get_many(ids).values()),
            lambda: self.guard_scope(session).numbers(),
        )

    def _step_places(
        self,
        result: SlotResult,
        hits: list[Hit],
        of_vault: frozenset[str],
        reads: _Reads,
        masker: Masker,
        *,
        from_model: bool,
        field: str | None,
        number: bool,
        typed: frozenset[str],
        before: Sequence[Choice],
        known: Sequence[tuple[int, int, frozenset[str]]],
        both: bool,
        told: StepRead | None = None,
    ) -> _Placed | None:
        """The places of ``result`` where the step may write the fake of one of its ``hits`` (``given_back``), read
        past all but a fake of the conversation that may hold one (``_step_rest`` reads past those); None where it
        writes in none. ``of_vault``: the kinds read for the vault's (the others, for the conversation's alone, or a
        known line's: ``known``, where it stands in ``result``); ``reads``: the conversation's
        (``_conversation_reads``); ``before``: what it was read with before. In what a person or a tool wrote, a number
        or a code of digits alone (``step.by_both_sides``) is a place only where its request's calls put numbers back
        (``both``: ``hides_numbers``), decided by its fake (``_step_rest``): else it stays. ``told``: placed where a
        place keeps an entry, before Latet's own replacements and the conversation's fakes are read past."""
        text = result.text
        marks = self.vault.marks
        chosen = {(start, end): entity_id for start, end, entity_id in before}
        hits = self._kept_choices(text, hits, chosen, marks)
        if number:
            # In a JSON number's place a phone's or a card's digits are its whole integer, its point its own (Task 12's
            # review): `33891402.33` is no phone.
            hits = [hit for hit in hits if hit.kind != "digits" or step.whole_integer(text, hit.start, hit.end)]
        if not hits:
            return None
        conversation, _, fake_numbers, _ = reads
        readings: dict[str, Any] = {}

        def reading(entity_id: str) -> Any:
            found = readings.get(entity_id)
            if found is None:
                found = readings[entity_id] = marks.get(entity_id)
            return found

        candidates: dict[tuple[int, int], list[Hit]] = {}  # each place's entries the step reads
        tested = False  # whether one of them is decided by the one test of both sides
        for start, end, entries in step.places(hits):
            kept = []
            for hit in entries:
                if (
                    hit.kind not in of_vault
                    and hit.entity_id not in conversation
                    and not step.in_known_line(hit, known, numbers=both)
                ):
                    continue  # read for the conversation's alone (an integer, the rest), or a known line's
                found = reading(hit.entity_id)
                if found is None:
                    continue
                if not from_model and step.by_both_sides(found, hit):
                    if not both:
                        continue  # its request's calls put no number back: it stays
                    tested = True
                kept.append(hit)
            if not kept:
                continue
            if any(hit.kind in step.NUMBERS and hit.entity_id in typed for hit in kept):
                continue  # the person typed it in clear: it stays (and from there on)
            candidates[start, end] = kept
        places = [(start, end, step.chosen_entry(kept, chosen)) for (start, end), kept in candidates.items()]
        if places:
            if told is not None:
                told.placed = True
            places = self._read_past(result, places, fake_numbers, masker, field)
        return _Placed(places, candidates, readings, chosen, tested) if places else None

    def _step_rest(
        self,
        result: SlotResult,
        placed: _Placed,
        fakes: step.Fakes,
        held: Mapping[str, list[int]] | None,
        masker: Masker,
        session: Session,
        *,
        from_model: bool,
        number: bool,
        fresh: bool,
        numbers_back: bool,
        others: _FakeNumbers | None,
    ) -> SlotResult:
        """``result`` with the fakes written at ``placed``'s places (``_step_places``) but those a fake of the
        conversation holds (``fakes``, those that may hold each reading: ``held``, ``Fakes.holding_each``, None for
        ``Fakes.within`` to read them); a number or
        a code of digits alone decided by the one test of both sides (``_by_both_sides``, with condition 7's numbers for
        the whole call: ``others``); ``fresh``: read now (else its places are those it was read with before alone, each
        asked of the vault's fakes then: ``_adopted``)."""
        text = result.text
        readings = [(start, end, hit.written) for start, end, hit in placed.places]
        inside = fakes.within(text, readings, self.vault.a_value_over_a_reading, held)
        places = [(start, end, hit) for start, end, hit in placed.places if not inside.holds(start, end)]
        entities: dict[str, Entity] | None = None
        if places and placed.tested:
            if others is None:  # one text alone: its own call
                ids = {hit.entity_id for kept in placed.candidates.values() for hit in kept}
                others = self._fake_numbers(ids, session)
            places, entities = self._by_both_sides(
                text, places, placed.candidates, placed.readings, placed.chosen, session, numbers_back, others
            )
        if places and from_model and fresh:
            places = self._adopted(text, places, session)
        if not places:
            return result
        if entities is None:
            entities = self.vault.get_many(hit.entity_id for _, _, hit in places)
        return self._written(result, places, entities, placed.readings, number, session, masker)

    def _by_both_sides(
        self,
        text: str,
        places: list[tuple[int, int, Hit]],
        candidates: Mapping[tuple[int, int], list[Hit]],
        readings: Mapping[str, Any],
        chosen: dict[tuple[int, int], str],
        session: Session,
        numbers_back: bool,
        others: _FakeNumbers,
    ) -> tuple[list[tuple[int, int, Hit]], dict[str, Entity]]:
        """``places`` (in ``text``, what a person or a tool wrote, those the step reads past nothing: ``_read_past``),
        each with the entries of it the one test of both sides decides (``step.by_both_sides``) kept only where its
        fake, written as a JSON number in ``session``, would be put back by its answer's calls
        (``json_numbers.puts_back``): the number its place would be written as there (``step.written``'s in a JSON
        number's place: the fake's plain number, the sign ``text`` holds before an amount or an integer with it,
        ``step.signed``; a phone's or a card's digits as the place holds them), read with ``others``: the numbers the
        conversation's fakes are and those of every entry the step's call may write (condition 7: what the answer side
        reads, once they are shown; ``_FakeNumbers``). A place none of whose entries is left stays; of those left, the
        one read before, else the one marked first. With the entities of all of them, read once."""
        asked = [(start, end, candidates[start, end]) for start, end, _ in places]
        ids = {hit.entity_id for _, _, entries in asked for hit in entries}
        entities = self.vault.get_many(ids)
        regions = self.vault.phone_regions
        out: list[tuple[int, int, Hit]] = []
        for start, end, entries in asked:
            left = []
            for hit in entries:
                found = readings.get(hit.entity_id)
                entity = entities.get(hit.entity_id)
                if found is None or entity is None:
                    continue  # forgotten meanwhile
                if step.by_both_sides(found, hit):
                    token = step.written(found, hit, number=True, regions=regions)
                    if token is not None:
                        token = step.signed(text, start, token, hit)
                    if token is None or not json_numbers.puts_back(token, entity, session, others, numbers_back):
                        continue  # its fake would not come back as the value: it stays
                left.append(hit)
            if left:
                out.append((start, end, step.chosen_entry(left, chosen)))
        return out, entities

    def _kept_choices(self, text: str, hits: list[Hit], before: dict[tuple[int, int], str], marks: Marks) -> list[Hit]:
        """``hits``, with each place a reading before wrote an entry in (``before``) that this one did not find there
        (the conversation's values read since, the text being the same), while that entry is still marked: a text once
        read keeps its choice (design section 4)."""
        if not before:
            return hits
        found = {(hit.start, hit.end, hit.entity_id) for hit in hits}
        added = [
            Hit(start, end, entity_id, marked.kind, text[start:end])
            for (start, end), entity_id in before.items()
            if (start, end, entity_id) not in found and end <= len(text) and (marked := marks.get(entity_id))
        ]
        return sorted([*hits, *added], key=_place) if added else hits

    def _read_past(
        self,
        result: SlotResult,
        places: list[tuple[int, int, Hit]],
        fake_numbers: AbstractSet[str],
        masker: Masker,
        field: str | None,
    ) -> list[tuple[int, int, Hit]]:
        """``places`` but those the last step never reads (``given_back``): Latet's own replacements, a field your
        rule keeps in clear, the number of a fake of the conversation; a place inside a fake of the conversation is read
        past after (``_step_rest``), only where a place is left to ask about, a text with no marked value in it costing
        none of it. What you let through is asked by entry (``_written``)."""
        text = result.text
        own = step.Regions(step.masked_places(result.replacements))
        clear = step.Regions(masker.clear_fields(text, field))
        left = []
        for start, end, hit in places:
            if own.meets(start, end) or clear.meets(start, end):
                continue
            numbers = step.number_values(hit.written) if hit.kind in step.NUMBERS and fake_numbers else set()
            if any(number in fake_numbers for number in numbers):
                continue  # the number of a fake of the conversation (`2145.10` for `2145.1`): that fake's
            left.append((start, end, hit))
        return left

    def _adopted(self, text: str, places: list[tuple[int, int, Hit]], session: Session) -> list[tuple[int, int, Hit]]:
        """``places`` of a model's text but those a fake of the vault holds there (``_fake_holding``): the model wrote
        the fake, which its conversation was shown. Each found is shown to the conversation (adopted), so that a
        restart, which empties a conversation, leaves the step reading past it as before (P13), here and in the texts
        read after it. Asked of memory, a vault that keeps most of its values elsewhere bringing in the fakes the text
        holds out of memory first (``Vault.fakes_out_of_memory``), as a resumed conversation adopts them (``adopt``).
        Only what may hold a place is asked for: a text of a thousand places costs a few thousand lookups, never a
        reading of the vault's fakes."""
        self.vault.fakes_out_of_memory(text)
        resumed = self.step_resumed(session)
        found: dict[str, None] = {}
        left = []
        for start, end, hit in places:
            entity = self._fake_holding(text, start, end, hit, by_number=resumed)
            if entity is None:
                left.append((start, end, hit))
            else:
                found[entity.id] = None
        if found:
            self.show(session, found)
        return left

    def _fake_holding(self, text: str, start: int, end: int, hit: Hit, *, by_number: bool) -> Entity | None:
        """The entity of a fake of the vault that holds ``text[start:end]``, ``hit``'s place: a fake as written there,
        from a word's edge to a word's edge of the place's run (``step.stretches``), or as it reads where it is written
        in escapes; and, ``by_number`` (a conversation resumed after a restart: ``resuming``), at an amount or an
        integer, a `DATA` number's fake whose number is the place's in another layout (``step.number_layouts``:
        `2145.10` for `2145.1`, as an answer restores a `DATA` number by its value). Elsewhere a number's other layout
        is read past for the conversation's own fakes alone (``_read_past``): another conversation's fake never leaves
        a given-back amount in clear. None where none does."""
        vault = self.vault
        for left, right in step.stretches(text, start, end):
            written = text[left:right]
            for form in (written, step.read_as(written)):
                if form and (entity := vault.by_surrogate(form, as_read=False, memory_only=True)) is not None:
                    return entity
        if by_number and hit.kind in step.NUMBERS:
            for value in step.number_values(hit.written):
                for layout in step.number_layouts(value):
                    entity = vault.by_surrogate(layout, as_read=False, memory_only=True)
                    if entity is not None and (key := data_number(entity)) is not None and number_value(key) == value:
                        return entity
        return None

    def _written(
        self,
        result: SlotResult,
        places: list[tuple[int, int, Hit]],
        entities: dict[str, Entity],
        readings: dict[str, Any],
        number: bool,
        session: Session,
        masker: Masker,
    ) -> SlotResult:
        """``result`` with each of ``places`` written (``step.written``) and joined to its replacements in the original
        text's places; the entries written shown to the conversation."""
        text = result.text
        mapped = step.OriginalPlaces(result.replacements)
        pieces: list[str] = []
        added: list[Replacement] = []
        chosen: list[Choice] = []
        cursor = 0
        for start, end, hit in places:
            entity = entities.get(hit.entity_id)
            found = readings.get(hit.entity_id)
            if entity is None or found is None:
                continue  # forgotten meanwhile
            # What you let through, as the detectors ask it (a value of your exceptions, as written or as it reads; a
            # type your policies let through): never a company's term, which the entry's rule names.
            span = Span(start, end, entity.etype, entity.eclass, entity.rule or "")
            if masker.lets_type_through(span) or masker.lets_through(span, text[start:end], entity.original):
                continue
            fake = step.written(found, hit, number=number, regions=self.vault.phone_regions)
            if fake is None or fake == text[start:end]:
                continue
            pieces += (text[cursor:start], fake)
            cursor = end
            at = mapped.original(start)
            added.append(
                Replacement(
                    at, at + end - start, text[start:end], fake, entity.etype, entity.eclass, "marks", Policy.MASK,
                    entity.id,
                )
            )  # fmt: skip
            chosen.append((start, end, entity.id))
        if not added:
            return result
        pieces.append(text[cursor:])
        replacements = sorted([*result.replacements, *added], key=lambda r: r.start)
        self.show(session, [r.entity_id for r in added if r.entity_id])
        return SlotResult("".join(pieces), replacements, result.cached, result.recalled, tuple(chosen))

    def _conversation_reads(self, session: Session, marks: Marks, count: int) -> _Reads:
        """What the last step reads of ``session`` (``_step_reads``): its entities, those marked as the rest, the
        numbers of its fakes (``step.number_values``) and its fakes (``step.Fakes``). Read for the entities it was shown
        since it was last read, where each entity read then is still the one memory holds (an entity is never changed
        in place: one given another fake, forgotten, learnt anew or let go of is another, or none); else read again
        whole, as the guard's scope is (``guard_scope``). An entity out of memory is asked of the vault.

        Where each entity read then was found to be the one memory held, and the vault has replaced or let go of none
        since (``Vault.swaps``, read first: it moves once the entity left), each still is, unread (0.19.0's Task 16C:
        a conversation's reads went over all its entities at each new value). Kept by ``count``, the marks' count read
        before ``marks`` (``Vault.marks_count``): read after them, it could name marks newer than those read.

        The entities shown since are those of its log past the length read then, its ids' epoch the same (0.19.1's Task
        1: within an epoch the log only grows); what was read is appended to (``_ReadOf``, ``_Below``, ``step.Fakes``),
        each reading a view of it below its length, never a copy of the whole conversation. Another epoch (a Forget
        took entries out) is read whole."""
        epoch, log, size = session.log_read()  # at once: another thread may be adding to it
        swaps = self.vault.swaps
        version = self.vault.version
        kept = self._step_reads.get(session.key) if not READ_WHOLE else None
        if kept is not None and (kept.epoch != epoch or kept.size > size):
            kept = None  # entries left it since (a Forget), or another request of it read further meanwhile: whole
        if kept is not None and kept.size == size and kept.version == version and kept.marks_count == count:
            return kept.ids, kept.rest, kept.numbers, kept.fakes
        since: _StepReads | None = None
        held = False  # each entity of ``since.of`` found the one memory holds, with ``swaps`` read before
        if kept is not None:
            if kept.swaps is not None and kept.swaps == swaps:
                since, held = kept, True
            elif kept.version == version:
                since = kept
            elif all(self.vault.in_memory(i) is e for i, e in kept.of.items()):
                since, held = kept, True
        if READ_WHOLE:
            new: Collection[str] = frozenset(session.entity_ids)  # 0.19.0's whole read, of the set of ids
        elif since is not None:
            new = [*log[since.size : size], *since.missing]
        else:
            new = log[:size]
        found = self.vault.get_many(new)
        missing = frozenset(i for i in new if i not in found)
        if since is not None and not found and since.marks_count == count:
            # Nothing more to read, of the same marks: what it read then, as reading it again would make it (a version
            # moved by another conversation's values), the tables not copied.
            read = _StepReads(
                epoch, size, since.of, missing, version, count, since.rest, since.numbers, since.fakes,
                swaps if held else None,
            )  # fmt: skip
            self._step_reads.put(session.key, read)
            return read.ids, read.rest, read.numbers, read.fakes
        if since is not None and since.marks_count == count:
            rest = since.rest.plus(i for i in found if (mark := marks.get(i)) is not None and mark.kind == "other")
        else:
            every = new if since is None else itertools.islice(log, size)
            rest = _Below.of(i for i in every if (mark := marks.get(i)) is not None and mark.kind == "other")
        numbers: list[str] = []
        values: list[step.Fake] = []
        whole: list[str] = []
        for entity in found.values():
            # As ``known._Part`` reads its fakes: each, how one written in escapes reads, a short one as a whole word.
            reading = fake_reading(entity)
            values.append((entity.surrogate, entity.etype, entity.eclass))
            if reading is not None:
                values.append((reading, entity.etype, entity.eclass))
            if short_fake(entity):
                whole += [entity.surrogate] if reading is None else [entity.surrogate, reading]
            if entity.eclass == EntityClass.STRUCT and (fake := as_read(entity)[0]):
                numbers += step.number_values(fake)  # none where it holds no digit, or a letter (a code's fake)
        if since is not None:
            fakes, of, figures = since.fakes.plus(values, whole), since.of.plus(found), since.numbers.plus(numbers)
        else:
            fakes, of, figures = step.Fakes(values, whole), _ReadOf.of(found), _Below.of(numbers)
        held = (since is None or held) and all(self.vault.in_memory(i) is e for i, e in found.items())
        read = _StepReads(epoch, size, of, missing, version, count, rest, figures, fakes, swaps if held else None)
        self._step_reads.put(session.key, read)
        return read.ids, read.rest, read.numbers, fakes

    def forgotten(self, entity_ids: Collection[str]) -> None:
        """What the last step read of the conversations and the person's texts that held one of ``entity_ids`` dropped
        (``_step_reads``, which holds their entities; ``_typed_reads``), read again at their next step, and the number
        scopes that held one (``_number_scopes``), read again at their next use: nothing is kept after a Forget. And the
        ids remembered as forgotten lately (``forgotten_lately``), first: an answer in flight at the Forget keeps no
        record of the model's text that names one (``remember_model_output``)."""
        gone = set(entity_ids)
        self.forgotten_lately.add(gone)
        self._step_reads.discard_if(lambda read: not gone.isdisjoint(read.of))
        self._typed_reads.discard_if(lambda kept: not (gone.isdisjoint(kept[1]) and gone.isdisjoint(kept[2])))
        self._number_scopes.discard_if(lambda kept: any(entity.id in gone for entity in kept.scope))

    def typed_in(self, text: str, session: Session, numbers_back: bool = False) -> frozenset[str]:
        """The ids of the marked amounts, and of the conversation's marked integers, ``text`` holds in clear: a
        person's text, whose amounts stay, and stay from there on in the calls and the tools' results after it (design
        section 4, "And it stays from there on"). None where the step's gate is shut. Where its request's calls put
        numbers back (``numbers_back``, ``hides_numbers``), an amount or an integer of a known line's own that the step
        hides there (the one test of both sides: ``_by_both_sides``) is none the person typed in clear, but where the
        text holds it in clear elsewhere too: a compaction's summary is no amount the person typed."""
        reads = self._step_scope(session) if text else None
        if reads is None or not self._gate(session, reads[0], reads[1]):
            return frozenset()
        # A request sends its person's texts again each time: each is read once for the marks it was read with.
        key, count = self._key("T", text), self.vault.marks_count
        kept = self._typed_reads.get(key)
        if kept is None or kept[0] != count:
            hits = self.vault.marks.find(text, Wanted(step.NUMBERS, None))
            amounts = frozenset(hit.entity_id for hit in hits if hit.kind == "amount")
            kept = (count, amounts, frozenset(hit.entity_id for hit in hits if hit.kind == "integer"))
            self._typed_reads.put(key, kept)
        conversation = session.entity_ids
        typed = kept[1] | {entity_id for entity_id in kept[2] if entity_id in conversation}
        if not typed or not self.hides_numbers(session, numbers_back):
            return typed
        lines = self.known_lines(text, session, SlotKind.USER_TEXT, from_model=False, numbers=True)
        if not lines:
            return typed
        # A text with a known line holding one of them (a compaction's summary): each place of them read again, those
        # the step hides there none the person typed.
        marks = self.vault.marks
        readings = {i: found for i in typed if (found := marks.get(i)) is not None}
        inside: dict[tuple[int, int], list[Hit]] = {}
        clear: set[str] = set()  # held in clear at a place outside its lines
        for hit in marks.find(text, Wanted(step.NUMBERS, typed)):
            if step.in_known_line(hit, lines, numbers=True):
                inside.setdefault((hit.start, hit.end), []).append(hit)
            else:
                clear.add(hit.entity_id)
        if inside:
            places = [(start, end, hits[0]) for (start, end), hits in inside.items()]
            others = self._fake_numbers({hit.entity_id for hits in inside.values() for hit in hits}, session)
            hidden, _ = self._by_both_sides(text, places, inside, readings, {}, session, numbers_back, others)
            held = {(start, end) for start, end, _ in hidden}
            clear |= {hit.entity_id for place, hits in inside.items() if place not in held for hit in hits}
        return frozenset(i for i in typed if i in clear)

    def unread_history(self, session: Session) -> None:
        """``session``'s history holds texts Latet has not read as they were written (``Session.history_unread``): said
        once, and kept with the conversation for every process that serves it."""
        if session.history_unread:
            return
        session.history_unread = True
        if session.kept:
            self.conversations.update(session)

    @staticmethod
    def _unread(error: Exception) -> None:
        log.warning("the domain of an address shown to a conversation could not be read: %s", type(error).__name__)

    def _taught_domain(self, entity: Entity | None) -> str | None:
        """The id of the domain ``entity`` taught the vault, if it is an e-mail address that taught one
        (``Vault.taught_domain``), its type read before any lookup. Raises what the vault raises when its store does not
        answer."""
        if entity is None or entity.etype != "EMAIL":
            return None
        domain = self.vault.taught_domain(entity)
        return domain.id if domain is not None else None

    def hold(self, session: Session) -> object | None:
        """The entities ``session`` was shown, in memory and used now, and kept there until its answer is restored (on
        the event loop, which finds them in memory alone): a vault that keeps most of its values elsewhere brings those
        that left it back (``Vault.hold``), and lets them go at ``release``, given what this returns. In the thread
        that masks."""
        return self.vault.hold(tuple(session.entity_ids), session.key)  # tuple(): a copy at once, as ``restores``

    def renew(self, session: Session) -> bool:
        """``session``'s answer still awaited: what its vault holds for it kept a while more (``StoredVault.renew``: a
        lock and a time, on the event loop too). False once there is nothing to renew any more (its space closed)."""
        renew = getattr(self.vault, "renew", None)
        return renew is not None and bool(renew(session.key))

    def reacquire(self, session: Session, held: object | None) -> object | None:
        """``session``'s values held again for its answer after it waited (a Live Reviewer's decision): what to release
        at its end from then on (``held`` where it still holds). In the thread that masks."""
        again = getattr(self.vault, "reacquire", None)
        if again is None:
            return held
        return again(tuple(session.entity_ids), session.key, held)

    def release(self, session: Session, held: object | None) -> None:
        """``session``'s answer is restored: what ``hold`` kept for it (``held``, its answer) may leave memory again."""
        self.vault.release(session.key, held)

    def scope(self, session: Session) -> Scope | None:
        """The rules of the session's project, when they differ from the global ones."""
        selected = request_scope.get()
        if selected is not None and selected.session is session:
            return selected.scope
        if self.scopes is None or session.project_id is None:
            return None
        return self.scopes.scope_for(session)

    def json_numbers(self, session: Session, kind: SlotKind, tool: str | None, path: str | None = None) -> bool:
        """The numbers of a JSON document are masked too, in this session's project."""
        scope = self.scope(session)
        if scope is not None and not scope.enabled:
            return False
        return (scope.masker if scope is not None else self.masker).json_numbers(kind, tool, path)

    def use(self, masker: Masker) -> None:
        """Switch to a masker built from new rules, keeping sessions (what each may restore)."""
        self.masker = masker
        self.rules_changed()

    def rules_changed(self) -> None:
        """New rules apply to blocks masked from now on (old cache entries stop matching)."""
        self.rules_version += 1

    def find(self, text: str, kind: SlotKind, session: Session) -> list[Span]:
        """What masking ``text`` in ``session`` would replace (``Masker.findings``), by the rules ``mask_text`` would
        mask it by (its project's, when they differ from the global ones), without masking it: the vault learns nothing
        and the session is shown nothing. Nothing where Latet is off in its project, as ``mask_text`` replaces nothing
        there."""
        if not text:
            return []
        scope = self.scope(session)
        if scope is not None and not scope.enabled:
            return []
        return (scope.masker if scope is not None else self.masker).findings(text, kind)

    def mask_text(
        self,
        text: str,
        kind: SlotKind,
        session: Session,
        from_model: bool = False,
        path: str | None = None,
        report: MaskReport | None = None,
        keep_surrogates: bool = False,
        tool: str | None = None,
        field: str | None = None,
        extra: Sequence[ExtraValue] = (),
        again: bool = False,
        context: str = "",
    ) -> SlotResult:
        """Mask one text, the way it was masked before (the cache is keyed by its text), unless the vault
        has learnt since a value it left in clear, whole or in part (``shows_known``): then it is masked again, and
        kept that way. A conversation sends its own texts again as they left (``Mediator.mask_value``).

        ``extra`` are values the local reviewer or you (in the Live Reviewer) found in it: the block is
        masked again with them, and that becomes what it is sent as from now on. ``again`` masks it
        again with what the vault knows now, and that too becomes what it is sent as: a value of a
        JSON document, masked before a later value of the document taught the vault a value in it.
        ``context``: the text around it, which a fake drawn for a value in it must not hold (a key's, the other keys of
        its object).
        """
        if not text:
            return SlotResult(text, [], True)
        scope = self.scope(session)
        masker = scope.masker if scope is not None else self.masker
        if keep_surrogates:
            self.adopt(session, text, masker)
        if scope is not None and not scope.enabled:
            return SlotResult(text, [], True)  # Latet is off in this project: what is there is restored, nothing more
        if from_model:
            key = self._key("R", text)
            exact = self.conversations.recall(key)
            if exact is not None:
                # The bytes the model produced, restored earlier; the conversation shown the entities restored in them,
                # but for those forgotten since (another conversation's text: its fakes are restored in its answers).
                # Its lines are not read: it leaves as the model wrote it.
                self._show_recalled(session, key)
                if (read := _lines_read.get()) is not None:
                    read.answered.add(text)
                return SlotResult(exact, [], True, recalled=True)
        fkey = self._frozen_key(text, kind, scope, from_model, path, keep_surrogates, tool, field)
        # The values the text may hold, brought into memory where the vault keeps most of its values elsewhere (an API
        # key's: ``Vault.prefetch``), held there until it is masked: a value found once is masked for ever.
        with self.vault.holding():
            version = self.vault.version  # read before masking: a value learnt meanwhile has it checked next time
            hit = self._frozen.get(fkey) if not extra and not again else None
            if hit is not None and not self.vault.kept_since(hit[2]):
                hit = None  # it may hold a fake of a call that did not keep its values: masked again below
            if hit is not None and hit[2] != version:
                # The values the text may hold asked for first, by its words (``Vault.prefetch``, once a call), as its
                # masking asked for them: an API key's vault reads a check of the text by its words, and leaves unasked
                # those of the fakes it holds, which a masked text holds where its values were (``engine.stored``).
                self.vault.prefetch([text])
                if shows_known(masker, text, hit[0], hit[1]):
                    hit = None  # it left a value the vault learnt since in clear, whole or in part: masked again below
                else:
                    hit = (hit[0], hit[1], version)
                    self._frozen.put(fkey, hit)
            if hit is not None:
                masked, replacements, _ = hit
                self.show(session, (r.entity_id for r in replacements if r.entity_id))
                return SlotResult(masked, list(replacements), True)
            self.vault.prefetch([text])
            result = masker.mask(
                text,
                kind,
                path=path,
                from_model=from_model,
                report=report,
                keep_surrogates=keep_surrogates,
                tool=tool,
                field=field,
                extra=extra,
                context=context,
            )
        observe.masked(result.replacements)  # a server's metrics: the values of a text masked for the first time here
        self.show(session, (r.entity_id for r in result.replacements if r.entity_id))
        # Kept with the version its values were read at: a text of an applications call read joined was read with its
        # part, before it was masked, and a value another thread taught since is checked for next time (``settle``).
        if result.read_at is not None:
            version = min(version, result.read_at)
        self._frozen.put(fkey, (result.text, tuple(result.replacements), version))
        return SlotResult(result.text, result.replacements, False)

    def _frozen_key(
        self,
        text: str,
        kind: SlotKind,
        scope: Scope | None,
        from_model: bool,
        path: str | None,
        keep_surrogates: bool,
        tool: str | None,
        field: str | None,
    ) -> bytes:
        scope_key = scope.key if scope is not None else ""
        where = f"{path or ''}|{tool or ''}|{_field_tag(field)}"
        # An applications call reads a short fake of 0.10.0 inside a word as no fake, a conversation as one
        # (``Vault.whole_vault_call``): one engine serves both in a key's space, and neither gets the other's reading.
        flags = f"{int(from_model)}{int(keep_surrogates)}{int(self.vault.whole_vault_call())}"
        # The masker's stamp (``Masker.stamp``: this process's change of the terms a company syncs, which change in
        # place under the same masker), the masker ``mask_text`` and ``cached`` pick: a block masked before a sync is
        # masked again after it, and one masked across a change is never served when the same terms come back. Joined
        # only when not empty, so that a space that syncs nothing keeps its keys.
        tag = (scope.masker if scope is not None else self.masker).stamp
        rules = f"F{self.rules_version}.{tag}" if tag else f"F{self.rules_version}"  # as before while none is synced
        return self._key(f"{rules}|{scope_key}|{kind}|{flags}|{where}", text)

    def cached(
        self,
        text: str,
        kind: SlotKind,
        session: Session,
        from_model: bool = False,
        path: str | None = None,
        keep_surrogates: bool = False,
        tool: str | None = None,
        field: str | None = None,
    ) -> bool:
        """Whether ``mask_text`` gives ``text`` as it was masked before, its masker not run for it: one the cache keeps,
        in which the vault has learnt nothing since that it leaves in clear, whole or in part (``shows_known``); one
        recalled as the model's own bytes; any, where Latet is off in the session's project. Not one masked before
        values left the vault's memory: memory alone cannot say (``Vault.holds_since``); nor one masked before a call
        failed to keep its values (``kept_since``)."""
        if not text:
            return True
        scope = self.scope(session)
        if scope is not None and not scope.enabled:
            return True
        if from_model and self.conversations.recall(self._key("R", text)) is not None:
            return True
        hit = self._frozen.get(self._frozen_key(text, kind, scope, from_model, path, keep_surrogates, tool, field))
        if hit is None or not self.vault.kept_since(hit[2]):
            return False
        masker = scope.masker if scope is not None else self.masker
        return hit[2] == self.vault.version or (
            self.vault.holds_since(hit[2]) and not shows_known(masker, text, hit[0], hit[1])
        )

    def adopt(self, session: Session, text: str, masker: Masker) -> list[str]:
        """Surrogates already in ``text`` (a resumed conversation) belong to ``session`` too, those its vault keeps out
        of memory as well (``Vault.fakes_out_of_memory``). For a text its vault reads from memory alone
        (``Vault.memory_alone``: one that holds a live launch key, the minors after 0.11, item 11), memory's alone: its
        store is asked nothing about the text's fakes, not even by the keyed hash of each whole one (``by_surrogate``),
        as ``fakes_out_of_memory`` asks it nothing for that text."""
        alone = self.vault.memory_alone(text)
        found = [
            e.id for s in masker.surrogates_in(text) if (e := self.vault.by_surrogate(s.of(text), memory_only=alone))
        ]
        found += [e.id for e in self.vault.fakes_out_of_memory(text)]
        self.show(session, found)
        return found

    def _show_recalled(self, session: Session, key: bytes) -> None:
        """The entities restored in a text of the model whose record ``key`` answered (``remember_model_output``),
        shown to ``session``: those it was not shown already, and of those the entries the vault holds still (an entry
        forgotten since is never named again). What the store raises is raised, as ``recall`` raises it."""
        ids = self.conversations.recall_ids(key)
        new = [i for i in ids if i not in session.entity_ids]
        if new:
            held = self.vault.get_many(new)
            self.show(session, [i for i in new if i in held])

    def remember_model_output(
        self, masked: str, restored: str, ids: Sequence[str], places: Sequence[tuple[int, int]] = ()
    ) -> None:
        """When the client sends back ``restored`` as history, send the model's exact ``masked``; with the ids of the
        entities restored in it (``ids``, its restore's: ``Restored.ids``), which a conversation that sends it back is
        shown (``mask_text``), and, by its keyed hash, never its text, each of its lines of ``KNOWN_LINE_CHARS``
        characters or more that holds a given value (one that marks), with the ids restored in that line: a known line
        in another text has the last step look for them there (``known_lines``; design section 5). ``places``: where the
        restore put each of ``ids`` in ``restored`` (``Restored.spans``), which places each id in its line. A text with
        nothing restored in it keeps nothing: its record would speak for a given value of the same form once the real
        one is gone (the second review's C1). Nothing is kept where ``ids`` name an entry forgotten since its restore
        (an answer in flight at the Forget: ``forgotten_lately``), its records written under the lock the Forget's ids
        are added under, so that the Forget falls wholly before them or wholly after (the owner's decision 10.3;
        0.19.0's final review, I1). On the event loop too: nothing here reads a store (the entities as memory holds
        them), the text is read once, and the conversations write off the caller's thread."""
        if masked == restored or not safe_text(masked) or not safe_text(restored):
            return
        key = self._key("R", restored)
        held = tuple(dict.fromkeys(ids))
        lines = self._lines_restored(masked, restored, ids, places) if held else []
        conversations = self.conversations

        def keep() -> None:
            conversations.remember(key, masked)
            if held:
                conversations.remember_ids(key, held)
                if lines:
                    conversations.remember_lines(lines)

        self.forgotten_lately.unless_named(held, keep)

    def _lines_restored(
        self, masked: str, restored: str, ids: Sequence[str], places: Sequence[tuple[int, int]]
    ) -> list[tuple[bytes, tuple[str, ...]]]:
        """The lines of ``restored`` (a model's text as the client got it, ``masked`` as the model wrote it) to keep as
        known ones: each of ``KNOWN_LINE_CHARS`` characters or more where something was restored, with the ids of
        ``ids`` restored in it of which one at least marks, ``LINES_OF_A_TEXT`` at most, the first. Each id is placed by
        where the restore put it (``places``, one for each of ``ids``: ``_placed``); where they are not given so, each
        line is read for the entities memory holds (``_found_in_lines``). An entity out of memory, whose kind is not
        read here, counts as one that marks; one found in no line is named by none."""
        vault = self.vault
        if not vault.marks_on:
            return []
        held = tuple(dict.fromkeys(ids))
        entities = {i: e for i in held if (e := vault.in_memory(i)) is not None}
        given = {i for i in held if (e := entities.get(i)) is None or mark_kind(e) is not None}
        if not given:
            return []
        found = long_lines(restored)
        if not found:
            return []
        size = len(restored)
        if places and len(places) == len(ids) and all(0 <= start <= end <= size for start, end in places):
            named = _placed(restored, found, ids, places)
        else:
            named = _found_in_lines(masked, restored, found, entities)
        out: list[tuple[bytes, tuple[str, ...]]] = []
        for line, line_ids in named:
            if any(i in given for i in line_ids):
                out.append((self._key("L", line), line_ids))
                if len(out) == LINES_OF_A_TEXT:
                    break
        return out

    def restores(self, session: Session, json_mode: bool) -> list[Restore]:
        """What the conversation's fakes restore to, every one it was shown, and the loose patterns of those whose
        loose form was judged safe (``judge_loose``, ``_loose_restores``): kept while neither its values, nor the vault,
        nor its verdicts moved, one list for each conversation and mode, made where its request was prepared
        (``ready_restores``) or here. On the event loop: nothing here reads a store. Never changed once given."""
        count, version = len(session.entity_ids), self.vault.version
        epoch = session.loose_epoch  # read before its verdicts, which ``judge_loose`` replaces before it moves this
        renew = getattr(self.vault, "renew", None)  # a person's answer still restored keeps its values (Task 9's I1)
        if renew is not None:
            renew(session.key)
        return self._made(session, json_mode, count, version, epoch)

    def _made(self, session: Session, json_mode: bool, count: int, version: int, epoch: int) -> list[Restore]:
        """``restores``' list, the conversation's values counted ``count``, the vault at ``version`` and its verdicts at
        ``epoch``, read before: the one kept for them, else made (and kept). Its loose patterns are those of the other
        mode's list kept for them where there is one (a loose key holds no character JSON escapes: the same restores in
        either mode, made once)."""
        key = (session.key, json_mode)
        kept = self._restores.get(key)
        if kept is not None and kept[:3] == (count, version, epoch):
            return kept[3]
        # tuple(): a copy taken at once, while the engine thread may be adding to the set.
        entities = [e for i in tuple(session.entity_ids) if (e := self.vault.get(i)) is not None]
        found = restores_for(entities, json_mode=json_mode)
        other = self._restores.get((session.key, not json_mode))
        if other is not None and other[:3] == (count, version, epoch):
            loose, whole = [r for r in other[3] if r.loose], True  # kept whole, as this one is
        else:
            loose, whole = self._loose_restores(entities, session.loose_safe)
        if loose:
            found = [*found, *loose]  # in a trie of their own (``rehydrate._LooseTrie``): no exact pattern is one
        if whole:  # else made again at each use until the next judgment reads what this one could not
            self._restores.put(key, (count, version, epoch, found))
        return found

    def ready_restores(self, session: Session, modes: Sequence[bool] = (False, True)) -> None:
        """The restores of ``session``'s answer in each of ``modes`` made now, with their tries (``rehydrate.Tries``),
        off the event loop, where its request is prepared, once it is judged (``judge_loose``) and its guard's tables
        made (``ready_guard``): its answer's restore on the loop finds them made (``restores``, ``tries``). Made and
        kept as ``restores`` makes and keeps them, its values renewed by nothing here (its request holds them:
        ``hold``). A change before its answer (a value shown to it or kept in the vault, a verdict moved) has
        ``restores`` make its lists again there, as before; the tries made here are read for the lists made here alone,
        and those made since have theirs made with the restore that reads them. Tries are kept for a list kept alone.

        And the conversation's number scope with its tables (``number_scope``, ``_number_tables``; 0.19.1's Task 5),
        where one of its `DATA` entities is a number: its answer's tool calls find them made while nothing they are kept
        by moved. Made only for a scope kept (``_number_scopes``), as tries are for a list kept: one not kept (an id the
        vault does not find, heavier than a space keeps) is read again by each call, which makes its tables as 0.19.0
        did. A making that fails fails no request: they are made where a call asks, as before; its type logged."""
        count, version, epoch = len(session.entity_ids), self.vault.version, session.loose_epoch
        like: Tries | None = self._tries.get((session.key, not modes[0])) if modes else None  # the other mode's
        for json_mode in modes:
            made = self._made(session, json_mode, count, version, epoch)
            kept = self._restores.get((session.key, json_mode))
            if kept is None or kept[3] is not made:
                continue  # not kept (heavier than a space keeps, or made without a judgment): made again where read
            tries = self._tries.get((session.key, json_mode))
            if tries is None or not tries.of_list(made):
                tries = Tries.of(made, like)  # the other mode's loose trie, where its loose restores are these
                self._tries.put((session.key, json_mode), tries)
            like = tries
        if READ_WHOLE:
            return  # 0.19.0's: made by each call that asks
        try:
            scope, numbered = self._numbers_shown(session)
            shown = self._number_scopes.get(session.key)
            if numbered and shown is not None and shown.scope is scope:
                _number_tables(scope)  # kept: its answer's calls read them; one not kept is read again there, as tries
        except Exception as error:
            log.error("a conversation's number tables could not be made: %s", type(error).__name__)

    def tries(self, session: Session, json_mode: bool, restores: Sequence[Restore]) -> Tries | None:
        """The tries made ahead of ``restores`` (``ready_restores``), ``session``'s list in that mode, where they were
        made of that very list; None else, and they are made by the restore that reads it. Never made here: on the
        event loop too."""
        kept = self._tries.get((session.key, json_mode))
        return kept if kept is not None and kept.of_list(restores) else None

    def number_scope(self, session: Session, current: Collection[str]) -> tuple[Entity, ...]:
        """What the `DATA` numbers of a tool call's arguments are restored by, by value (``conversation_numbers``,
        design revision item 16): the conversation's `DATA` entities, where ``current`` (the entities masked for the
        first time in the request the answer is to) holds one whose fake is a number (``vault.data_number``); none
        else, there being no number to put back. Once ``json_numbers.NUMBERS_PUT_BACK`` is on, where any of them is
        such a number, whatever the request (design section 6, rule 8: of every value the conversation was shown, the
        turn after the one that showed it too). From memory, as ``restores``: on the event loop too.

        The conversation's `DATA` entities are those kept for it (``_numbers_shown``), one scope whose tables are made
        once (``_number_tables``), while nothing they are kept by moved; read whole (``READ_WHOLE``), read for each call
        as 0.19.0 read them."""
        if READ_WHOLE:
            return self._number_scope_whole(session, current)
        if json_numbers.NUMBERS_PUT_BACK:
            shown, numbered = self._numbers_shown(session)
            return shown if numbered else ()
        if not any((e := self.vault.get(i)) is not None and data_number(e) is not None for i in tuple(current)):
            return ()
        return self._numbers_shown(session)[0]

    def _number_scope_whole(self, session: Session, current: Collection[str]) -> tuple[Entity, ...]:
        """``number_scope`` as 0.19.0 read it: the conversation's entities, each asked of the vault."""
        if json_numbers.NUMBERS_PUT_BACK:
            shown = tuple(
                e for i in tuple(session.entity_ids) if (e := self.vault.get(i)) is not None and e.etype == "DATA"
            )
            return shown if any(data_number(e) is not None for e in shown) else ()
        if not any((e := self.vault.get(i)) is not None and data_number(e) is not None for i in tuple(current)):
            return ()
        return tuple(e for i in tuple(session.entity_ids) if (e := self.vault.get(i)) is not None and e.etype == "DATA")

    def _numbers_shown(self, session: Session) -> tuple[_NumberScope, bool]:
        """``session``'s `DATA` entities, in the order 0.19.0 read them (its set of ids'), as one scope whose tables are
        made once (``_NumberScope``), and whether one of them is a number (``vault.data_number``): those kept for it
        (``_number_scopes``) while the epoch of its ids, the length of its log, the vault's version, the marks' count,
        the rules' version and the vault's ``swaps`` are those they were read at (each read before them: one that moves
        while they are read is never kept with them), else read now. Kept only where they were read of exactly the ids
        its log held then, each found: an entity out of memory may join it without the version moving (a stored
        vault's lookup), and is read again."""
        vault = self.vault
        version, count, rules, swaps = vault.version, vault.marks_count, self.rules_version, vault.swaps
        epoch, _, size = session.log_read()  # at once: another thread may be adding to it
        made_at = (epoch, size, version, count, rules, swaps)
        kept = self._number_scopes.get(session.key)
        if kept is not None and kept.made_at == made_at:
            return kept.scope, kept.numbered
        ids = tuple(session.entity_ids)  # a copy taken at once, while the engine thread may be adding to the set
        found = [vault.get(i) for i in ids]
        scope = _NumberScope(e for e in found if e is not None and e.etype == "DATA")
        numbered = any(data_number(e) is not None for e in scope)
        if len(ids) == size and all(e is not None for e in found):
            self._number_scopes.put(session.key, _NumbersShown(made_at, scope, numbered))
        return scope, numbered

    def guard_scope(self, session: Session) -> ConversationScope:
        """The entities ``session`` was shown as the guard of its answers reads them (``guard.conversation_leftovers``,
        plan 2's Task 10a), with the tables it looks for made of them once: kept while its values do not change, as read
        again where the vault moved (another conversation's value kept, one learnt from another instance): the same
        entities keep their scope and its tables. From memory, as ``restores``: on the event loop too."""
        key, count, version = session.key, len(session.entity_ids), self.vault.version
        kept = self._guard_scopes.get(key)
        if kept is not None and kept[:2] == (count, version):
            return kept[2]
        # tuple(): a copy taken at once, while the engine thread may be adding to the set.
        entities = tuple(e for i in tuple(session.entity_ids) if (e := self.vault.get(i)) is not None)
        scope = kept[2] if kept is not None and kept[2].holds(entities) else ConversationScope(entities)
        self._guard_scopes.put(key, (count, version, scope))
        return scope

    def ready_guard(self, session: Session) -> None:
        """The tables of ``session``'s guard made now (``guard_scope``), off the event loop, where its request is
        prepared: its answer's blocks find them made, and the loop makes none but a small conversation's
        (``guard.light``). Once numbers are put back (``json_numbers.NUMBERS_PUT_BACK``), the numbers its fakes are
        too (``ConversationScope.numbers``), which every JSON number of its answers' calls is read by (Task 11's review,
        M5: some 14 ms for 1,000 entities, 140 ms for 10,000, made for each answer before, on the event loop for an
        answer of 64 KiB or less), and those two of its fakes or more are (``ConversationScope.shared_numbers``), which
        every number of a call given as an object is read by (``rewrite.NumbersBack.as_written``; Task 13's re-review
        1, Minor 1: some 3 ms for 1,000 entities, 30 ms for 10,000). A making that fails fails no request: its
        answer's blocks are checked on the engine's thread, which tries again, and are `not-checked` where it fails
        again (``rewrite.Guard``), and its numbers are made where its answer asks; its type logged alone."""
        try:
            scope = self.guard_scope(session)
            scope.tables(self.vault.phone_regions)
            if json_numbers.NUMBERS_PUT_BACK:
                scope.numbers()
                scope.shared_numbers()
        except Exception as error:
            log.error("a conversation's guard tables could not be made: %s", type(error).__name__)

    def _loose_restores(self, entities: Sequence[Entity], safe: dict[str, bool]) -> tuple[list[Restore], bool]:
        """The loose patterns of ``entities`` whose loose form ``safe`` says safe (a conversation's verdicts,
        ``judge_loose``), each put back as its value's letters and digits of its kind (``_LooseOf.patterns``), the same
        in either mode (a loose key holds no character JSON escapes); and whether they are all those ``safe`` names.
        None for an entity whose fake is not the one its verdict was made for (``_Verdicts.fakes``: met again with
        another fake since; a dict of verdicts that names none, none), nor one whose record no judgment of this process
        read (let go since): it waits for the next request's judgment, and what is made without it is not kept. A key
        two of them claim with other values is refused where the restore puts them in its trie (``_LooseTrie``, by
        ``merged``'s rule). Each carries the values of ``entities`` a run of it may hold as written (``_held_values``,
        ``Restore.known``): such a run is left as written (the fellow's I1)."""
        if not any(safe.values()):
            return [], True
        made_for: dict[str, str] = getattr(safe, "fakes", {})
        regions = tuple(self.vault.phone_regions)
        patterns: list[tuple[str, str, str]] = []
        letters: dict[str, str] = {}
        whole = True
        for entity in entities:
            record = self._loose_of.get(entity.id)
            if record is not None and not record.made_of(entity, regions):
                record = None
            letters[entity.id] = record.held_letters() if record is not None else _holdable(entity)
            if not safe.get(entity.id):
                continue
            if made_for.get(entity.id) != entity.surrogate or record is None or not record.judged:
                whole = False
                continue
            patterns.extend((key, value, entity.id) for key, value, _ in record.patterns)
        if not patterns:
            return [], whole
        known = _held_values(entities, letters, [key for key, _, _ in patterns])
        return [
            Restore(key, value, i, False, loose=True, known=known.get(key, ())) for key, value, i in patterns
        ], whole

    def judge_loose(self, session: Session) -> None:
        """Whether the loose form of each of ``session``'s fakes of ``LOOSE_TYPES`` and `DATA` codes is safe
        (plan 2's Task 9a; design section 6, revision item 11; the fellow's I1 and I2), kept in ``Session.loose_safe``
        with the fake each verdict was made for (``_Verdicts``) for its restores on the event loop (``restores``),
        ``Session.loose_epoch`` moved when one changes. At each request, off the event loop (the thread that masks,
        once its values are held: ``hold``): every such fake of the session that no judgment of this process read is
        judged against the whole vault (its keys' claims, and its fake whether it is retired as written:
        ``Vault.loose_judged``, a server's store through its prints), then every one is checked again (a value kept
        since may take a fake's key). One a judgment found unsafe is asked whole again at the next request
        (``_LooseOf.refused``), never checked again by what memory and the prints alone say: a refusal another
        instance's entry made, which this one's memory does not hold, stays one. A fake that can never be safe (not
        ``shaped``, or retired as written) is asked nothing. Phase 1's rules, none loosened:

        - its fake alone (``_LooseOf.shaped``): as many letters and digits in each key as its value's, and
          ``DRAWN_IN_SCOPE`` characters drawn at least (``_drawn_enough``; a `DATA` code has them by ``data_code``);
          the conversation is its scope;
        - each key claimed by its fake, of one value (another fake of the same value in another layout shares it), no
          value's key and no retired fake's (``_claimed_once``); a code's by no fake of ``LOOSE_TYPES``, no value's
          and no retired fake's, and by no other fake nor any value of the conversation (``_code_restore``);
        - its fake not retired as written (``Vault.retired_as_written``, Ruling R19).

        Where the vault cannot answer whole (on the event loop, a store that does not answer or whose loose keys are not
        all made), none is safe, and ``Session.loose_undecided`` says so: no loose restore rests on an answer that may
        be incomplete. A run that holds a value of the conversation is left as written by the restore itself
        (``Restore.known``). Its restores read nothing but this: nothing waits on a store on the loop."""
        if self.vault.reads_store and on_a_loop():
            # On the event loop a vault that reads a store judges nothing (nor waits for a judgment off it, which may
            # wait on the store): none of the conversation's fakes is safe until one is made off the loop.
            safe = session.loose_safe
            session.loose_undecided = True
            if any(safe.values()):
                session.loose_safe = _Verdicts(dict.fromkeys(safe, False), dict(getattr(safe, "fakes", {})))
                session.loose_epoch = next(self._epochs)
            return
        with self._judging:
            entities = [e for i in tuple(session.entity_ids) if (e := self.vault.get(i)) is not None]
            loose = [r for e in entities if (r := self._loose(e)).patterns]  # a record of each: ``_held_values``
            verdicts: dict[str, bool] = {}
            undecided = False
            # Those that may be safe; of them those asked whole (never judged here, or refused by the last answer).
            open_ = [r for r in loose if r.shaped and not r.retired]
            whole = [r for r in open_ if not r.judged or r.refused]
            if open_:
                keys = {key for r in open_ for key, _, _ in r.patterns}
                first = {key for r in whole for key, _, _ in r.patterns}
                fresh = [r.entity.surrogate for r in whole if not r.judged]
                answer = self.vault.loose_judged(keys, fresh, keys - first)
                if answer is None:
                    undecided = True
                else:
                    claims, retired = answer
                    verdicts = self._verdicts(open_, claims, entities, retired)
                    for r in open_:  # one found unsafe, whatever answered, is asked whole next time
                        r.refused = not verdicts[r.entity.id]
                    for r in whole:  # what the whole answer said, then judged: never read half made
                        r.retired = r.retired or r.entity.surrogate in retired
                        r.judged = True
            verdicts = {r.entity.id: verdicts.get(r.entity.id, False) for r in loose}
            fakes = {r.entity.id: r.entity.surrogate for r in loose}
            session.loose_undecided = undecided
            if verdicts != session.loose_safe or fakes != getattr(session.loose_safe, "fakes", {}):
                # In one step with the fakes they were made for, then the epoch: who reads the epoch finds them.
                session.loose_safe = _Verdicts(verdicts, fakes)
                session.loose_epoch = next(self._epochs)

    def _loose(self, entity: Entity) -> _LooseOf:
        """``entity``'s record (``_LooseOf``), made again where the one kept was made of another fake or value, or of
        other regions of phones."""
        regions = tuple(self.vault.phone_regions)
        found = self._loose_of.get(entity.id)
        if found is None or not found.made_of(entity, regions):
            found = _LooseOf.of(entity, regions)
            self._loose_of.put(entity.id, found)
        return found

    def _verdicts(
        self,
        loose: Sequence[_LooseOf],
        claims: dict[str, LooseClaims],
        entities: Sequence[Entity],
        retired: Collection[str] = frozenset(),
    ) -> dict[str, bool]:
        """``judge_loose``'s verdict on each of ``loose`` (records of ``entities``, a conversation's), each key's
        ``claims`` given over the whole vault, and ``retired`` the fakes the vault just said retired as written."""
        codes: dict[str, list[Entity]] = {}  # the conversation's `DATA` codes by their loose keys
        for r in loose:
            for key, _, kind in r.patterns:
                if kind == "code":
                    codes.setdefault(key, []).append(r.entity)
        fakes_of: dict[str, set[str]] = {}  # every loose key of the conversation's fakes, with whose
        values: set[str] = set()  # and of its values
        if codes:
            for entity in entities:
                fake_keys, value_keys = self._loose(entity).keys_read()
                for key in fake_keys:
                    fakes_of.setdefault(key, set()).add(entity.id)
                values |= value_keys
        verdicts: dict[str, bool] = {}
        for r in loose:
            entity = r.entity
            safe = r.shaped and not r.retired and entity.surrogate not in retired
            for key, _, kind in r.patterns if safe else ():
                claim = claims.get(key, NO_CLAIMS)
                if kind == "code":
                    coded = codes[key]
                    ids = {e.id for e in coded}
                    others = {key} if key in values or fakes_of.get(key, set()) - ids else set()
                    safe = not self._code_restore(key, claim, coded, others, True).refused
                else:
                    safe = any(e.id == entity.id for e, _ in claim.fakes) and _claimed_once(claim)
                if not safe:
                    break
            verdicts[entity.id] = safe
        return verdicts

    def unmask(self, text: str) -> tuple[str, int]:
        """``text`` with every fake of the vault in it restored, whatever conversation or call it was issued in, and
        how many different values were restored. A person's name is restored whole only: one of its parts alone
        (``Bianchi``, of ``Laura Bianchi``) may be an ordinary word, or another person's
        (``restores_for(parts=False)``); and so is a short secret's fake of 0.10.0 (``vault.short_fake``), which a text
        can hold by chance inside an id or a number, every fake of the vault being read for it
        (``restores_for(whole_vault=True)``)."""
        if not text:
            return text, 0
        restored, ids = restore_text(text, self._unmasking(text))
        return restored, len(set(ids))

    def _unmasking(self, text: str) -> list[Restore]:
        """The restores of the entities whose fake may be in ``text`` (``Vault.candidates_in``). Where the vault gives
        every entity it holds, whatever the text, they are kept while neither their count nor its version moved, with
        the conversations' restores (``_WHOLE_VAULT``); a vault that narrows them to the text has them made for each."""
        return self._whole_vault(text)[0]

    def _whole_vault(self, text: str) -> tuple[list[Restore], Callable[[str], Entity | None]]:
        """``_unmasking``'s restores for ``text``, and where the entity of one of their ids is found: among the entities
        the vault narrowed them from, or in the vault itself where it gives every entity it holds."""
        if type(self.vault).candidates_in is not Vault.candidates_in:  # overridden: they depend on the text
            candidates = self.vault.candidates_in(text)
            by_id = {e.id: e for e in candidates}
            return restores_for(candidates, parts=False, whole_vault=True), by_id.get
        count, version = self.vault.count, self.vault.version  # read first: a value kept meanwhile moves them past it
        kept = self._restores.get(_WHOLE_VAULT)
        if kept is not None and kept[:3] == (count, version, 0):
            return kept[3], self.vault.get
        found = restores_for(self.vault.candidates_in(text), parts=False, whole_vault=True)
        self._restores.put(_WHOLE_VAULT, (count, version, 0, found))
        return found, self.vault.get

    def unmask_checked(self, text: str, shown: str | None = None) -> Unmasked:
        """``text`` unmasked as ``unmask`` unmasks it, with the fakes the model wrote in another layout put back where
        it is safe (in the model's layout), and the places where a fake of the vault may still be
        (``guard.leftovers``): the applications API's unmask. ``shown``: the masked text the model was given, read for
        the fakes it holds by their exact forms alone (nothing restored from it, nothing answered of it); those fakes
        are in scope (design §3, "What `shown` does").

        - **Scope.** The fakes ``shown`` holds, as an unmask of it finds them (``Annotator``), and its words of
          ``loose.PART_SHORTEST`` letters or more outside them (``guard.clear_words``), which ``name-part`` leaves
          alone. Without ``shown``, none.
        - **Mismatch.** A fake ``text`` holds, found so, that ``shown`` does not: the wrong text given as ``shown``
          (another item's, the text in clear). ``shown_mismatch``, and ``text`` checked as without ``shown``, so that
          the parts of another text's fakes never land in it (design §3, "A `shown` that does not match"). A fake
          ``shown`` holds by one of its exact forms anywhere, inside a longer fake too (the domain of an address), is
          held, and in scope; and a fake put back by a loose match that ``shown`` does not hold is a mismatch too, the
          text then checked again as without ``shown`` (design revision item 8).
        - **One pass.** The whole vault's restores (``_unmasking``), the parts of the persons in scope
          (``restores_for(parts=True)``), the numbers of strict data mode in scope written otherwise
          (``_number_restores``: `9,974.76` for `9974.76`) and the loose keys of ``text``'s windows (``_loose_restore``;
          a `DATA` code in scope, ``_code_restore``), as one list (``rehydrate.merged``: a pattern two entities claim
          is refused), restored once (``restore_checked``); a number put back counts as a loose match. A loose
          run that holds a value the vault knows, of any kind (``Masker.known_in``), or is a fake retired before loose
          keys were kept (``Vault.retired_as_written``), is left as written. Where the vault could not read ``text``, or
          ``shown``, whole (``Vault.covered``), every loose key is refused, and from the run on whose lookups it stopped
          reading them whole, every later run: no loose restore rests on an answer that may be incomplete. None of
          these is kept: the whole vault's restores (``_restores``) hold no loose pattern, and a conversation's hold
          only those its own judgment found safe (``judge_loose``).
        - **Report.** ``guard.leftovers`` on what came back, with the scope; first, where the vault could not read
          ``text`` or ``shown`` whole, one `not-checked` place over the whole text restored. ``restored_parts``: the
          parts of a person's fake put back alone (``Restored.parts``), an initial with its surname as one.

        Entities are told apart by their ids alone: the vault may hold an older copy of an entry."""
        if not text:
            return Unmasked(text, 0, 0, 0, [], False)
        exact, entity_of = self._whole_vault(text)
        scope: list[Entity] = []
        shown_clear: frozenset[str] | None = None
        spans: list[tuple[int, int]] = []  # where shown holds the fakes of the scope
        mismatch = False
        if shown is not None:
            # Where a text holds a fake, by the whole vault's exact forms, as an unmask of it finds them, nothing
            # restored: a pattern two entities claim is none of theirs. Only for a mismatch: without shown, no pass.
            annotate = Annotator(exact).annotate
            in_text = annotate(text)[1]
            restores, of_shown = self._whole_vault(shown)
            in_shown = (annotate if restores is exact else Annotator(restores).annotate)(shown)[1]
            ids = {found.restore.entity_id for found in in_shown}
            unheld = {found.restore.entity_id for found in in_text} - ids
            # Held all the same where one of its exact forms is anywhere in shown: inside a longer fake (the domain of
            # an address), which the pass over shown finds alone (design revision item 8(a)).
            nested = (
                {r.entity_id for r in exact if r.entity_id in unheld and not r.refused and holds(shown, r)}
                if unheld
                else set()
            )
            mismatch = bool(unheld - nested)
            if not mismatch:
                found_ids = dict.fromkeys([*(found.restore.entity_id for found in in_shown), *sorted(nested)])
                scope = [e for i in found_ids if (e := of_shown(i) or entity_of(i)) is not None]  # each once, in order
                spans = [(found.start, found.end) for found in in_shown]
                shown_clear = clear_words(shown, spans, self.vault.text_words(shown))
        restored, places = self._checked(text, shown, exact, entity_of, scope, shown_clear, spans)
        in_scope = {e.id for e in scope}
        if shown is not None and not mismatch and any(i not in in_scope for i in restored.loose_ids):
            # A fake shown does not hold, put back by a loose match: another item's answer (design revision item
            # 8(b)), checked again as without shown, so that no part of a person shown stays in it.
            mismatch = True
            if scope:
                restored, places = self._checked(text, shown, exact, entity_of, [], None)
        return Unmasked(
            restored.text, len(set(restored.ids)), len(set(restored.loose_ids)), restored.parts, places, mismatch
        )

    def _checked(
        self,
        text: str,
        shown: str | None,
        exact: list[Restore],
        entity_of: Callable[[str], Entity | None],
        scope: list[Entity],
        shown_clear: frozenset[str] | None,
        shown_fakes: Sequence[tuple[int, int]] = (),
    ) -> tuple[Restored, list[Place]]:
        """``unmask_checked``'s restore of ``text`` and its places, with ``scope`` (the fakes ``shown`` holds) and the
        words ``shown`` holds in clear (``shown_clear``): the whole vault's restores ``exact`` (``_whole_vault``, its
        entities found by ``entity_of``), the parts of the persons in scope, the `DATA` numbers in scope written
        otherwise and the loose keys of the text's windows, a `DATA` code of the scope's among them. ``shown_fakes``:
        where ``shown`` holds the fakes of the scope (a number it holds outside them is in clear)."""
        in_scope = {e.id for e in scope}
        entities = {e.id: e for e in scope}
        claims: dict[str, LooseClaims] = {}
        # Those the vault asks for, bounded by its call's budget on a store's (``Vault.loose_windows``): a text of
        # millions of windows is read no further, and is not covered.
        for window in self.vault.loose_windows(text):
            if window.key not in claims:
                claims[window.key] = self.vault.loose_claims(window.key)

        def read_whole() -> bool:
            """Whether the vault read ``text``, and ``shown`` where it is given, whole (``Vault.covered``): an empty
            ``shown`` has nothing to read, and a server's vault asks nothing of it."""
            return self.vault.covered(text) and (not shown or self.vault.covered(shown))

        # Asked once the keys were looked up: where the vault could not read a text whole, the claims of its keys may
        # be incomplete, and no loose restore rests on them (Ruling R18): each is refused, reported `ambiguous`.
        whole = read_whole()
        codes: dict[str, list[Entity]] = {}  # the scope's `DATA` codes by their loose keys
        for entity in scope:
            if (code := data_code(entity)) is not None:
                codes.setdefault(code, []).append(entity)
        regions = self.vault.phone_regions
        # The numbers ``shown`` holds in clear: an id that is a number too (Ruling P2-11) is refused by them on the
        # code's path as on the number's (``_number_restores``), the model's form of it being either.
        clear = {loose_key(n) for n in _clear_numbers(shown, shown_fakes)} if shown else set()
        loose = [
            self._code_restore(
                key,
                claim,
                codes[key],
                _scope_keys(scope, codes[key], regions)
                | (clear if any(data_number(e) is not None for e in codes[key]) else set()),
                whole,
            )
            if key in codes
            else self._loose_restore(key, claim, in_scope, entities, whole)
            for key, claim in claims.items()
            if claim.fakes or key in codes
        ]
        parts = restores_for([e for e in scope if e.etype == "PERSON"], parts=True, whole_vault=True)
        numbers = _number_restores(text, _number_tables(scope), shown or "", shown_fakes)

        def admit(run: str) -> bool:
            """A loose run as written is restored unless it holds a value the vault knows, of any kind, or is a fake
            retired before loose keys were kept (``Vault.retired_as_written``, Ruling R19), and only while the vault
            still reads the text whole once those lookups were made: one that ran out refuses this run and, without
            asking again, every later one (Ruling R18). The values the run's words name are brought in first
            (``Vault.prefetch``): those alone, never every word of the text's (a server's vault asked for them with the
            loose read of the call's runs a fake's key claims, plan 2's Task 1, and asks again only for another run)."""
            nonlocal whole
            if not whole:
                return False
            self.vault.prefetch([run])
            clear = not self.masker.known_in(run) and not self.vault.retired_as_written(run)
            whole = read_whole()  # after the lookups, which a vault may count against what it can read
            return clear and whole

        restored = restore_checked(text, merged(exact, parts, numbers, loose), admit_loose=admit)
        if numbers:
            # A number put back in the model's layout is a loose match too (``Unmasked.loose``): its run, as written,
            # is a pattern of ``numbers``, never one of an exact form (``_number_restores``).
            laid = {r.pattern for r in numbers if not r.refused}
            by_value = [i for i, (s, e) in zip(restored.ids, restored.sources, strict=True) if text[s:e] in laid]
            if by_value:
                restored = replace(restored, loose_ids=[*restored.loose_ids, *by_value])
        self.vault.restored_from(text, restored)  # the guard reads it again only around its replacements
        for refusal in restored.refused:
            if refusal.entity_id not in entities and (entity := entity_of(refusal.entity_id)) is not None:
                entities[refusal.entity_id] = entity
        places = leftovers(restored, vault=self.vault, scope=scope, shown_clear=shown_clear, entities=entities)
        if not whole or not read_whole():
            # Ahead of the others, and over them: the guard's places never overlap one another, this one stands apart.
            places.insert(0, Place("", "", 0, len(restored.text), "not-checked"))
        return restored, places

    def _loose_restore(
        self, key: str, claims: LooseClaims, in_scope: set[str], entities: dict[str, Entity], whole: bool
    ) -> Restore:
        """The restore of the loose key ``key`` of a text, which the fakes of ``claims`` have (one at least), put back
        as their value's letters and digits of that kind (a phone's national number for its national key) and recorded
        under the entity of one of them: in scope (``in_scope``, ids) where one is, else the first; that entity is
        added to ``entities``. Restorable only when it is safe (design §1, "In scope or not", "Restored only when
        safe"), else the same refused, which leaves a match as written and reports it `ambiguous`:

        - the vault read the text whole (``whole``, ``Vault.covered``): else ``claims`` may be incomplete (Ruling R18);
        - the fakes are of one value (their values' loose keys equal), the key is no value's the vault knows
          (``value_taken``) and no retired fake's (``retired``);
        - that value's key is as long as ``key``, so that ``fill_like`` lays it out one for one;
        - the fake has ``DRAWN_IN_SCOPE`` characters drawn at random at least (``loose.drawn``), and is in scope, or
          has ``DRAWN_OUT_OF_SCOPE`` at least, is no phone and has ``key`` for its full key: a run of digits that
          belongs to nobody (an order number, a date) equals a short fake's key by chance in a large vault."""
        fakes = claims.fakes
        entity, kind = next((claim for claim in fakes if claim[0].id in in_scope), fakes[0])
        entities.setdefault(entity.id, entity)
        value = _loose_value(entity, kind, self.vault.phone_regions)
        safe = whole and _claimed_once(claims) and _drawn_enough(entity, kind, key, value, entity.id in in_scope)
        return Restore(key, value, entity.id, False, loose=True, refused=not safe)

    def _code_restore(
        self, key: str, claims: LooseClaims, coded: list[Entity], others: Container[str], whole: bool
    ) -> Restore:
        """The restore of the loose key ``key`` of a text, the key of the `DATA` codes ``coded`` of the scope
        (``vault.data_code``: `AFT86593438` for `AFT-8659-3438`), put back as their value's letters and digits and
        recorded under the first (plan 2's Task 6). A code's key is no key the vault keeps (``vault.loose_keys``: of
        ``LOOSE_TYPES`` alone), so its safety is checked here for the scope's few fakes; restorable only when:

        - the vault read the text whole (``whole``, Ruling R18);
        - no fake of ``LOOSE_TYPES`` has the key, no value the vault knows of them, no retired fake (``claims``);
        - the codes are of one value (their values' loose keys equal), no other fake of the scope has the key and no
          value of the scope (``others``: their loose keys, ``_scope_keys``; a phone's national number too);
        - that value's key is as long as ``key``, so that ``fill_like`` lays it out one for one.

        Else the same refused, which leaves a match as written and reports it `ambiguous`. Every code has
        ``DRAWN_IN_SCOPE`` letters and digits drawn at least (``data_code``), and is in scope (a conversation's
        too: ``judge_loose``)."""
        entity = coded[0]
        value = loose_key(as_read(entity)[1])
        values = {loose_key(as_read(e)[1]) for e in coded}
        safe = (
            whole
            and not claims.fakes
            and not claims.value_taken
            and not claims.retired
            and len(values) == 1
            and key not in others
            and len(value) == len(key)
        )
        return Restore(key, value, entity.id, False, loose=True, refused=not safe)


_loose_value = loose_value  # what a loose key of a fake of a kind is put back as (``vault.loose_value``)


def _claimed_once(claims: LooseClaims) -> bool:
    """Phase 1's rule of a loose key's claims (design section 1, "Restored only when safe"): the fakes of one value
    (their values' loose keys equal, two values of no key of their own never one), no value's key the vault knows, no
    retired fake's."""
    fakes = claims.fakes
    values = {loose_key(e.original) for e, _ in fakes}
    one = len({e.id for e, _ in fakes}) == 1 or (len(values) == 1 and "" not in values)
    return one and not claims.value_taken and not claims.retired


def _drawn_enough(entity: Entity, kind: KeyKind, key: str, value: str, scoped: bool) -> bool:
    """Phase 1's rules of a loose key of ``entity``'s fake alone: its value's (``value``) as long as ``key``, so that
    ``fill_like`` lays it out one for one; ``DRAWN_IN_SCOPE`` characters drawn at random at least (``loose.drawn``),
    and in scope, or ``DRAWN_OUT_OF_SCOPE`` at least, no phone and ``key`` its full key: a run of digits that belongs
    to nobody (an order number, a date) equals a short fake's key by chance in a large vault."""
    count = drawn(entity)
    return (
        len(value) == len(key)
        and count >= DRAWN_IN_SCOPE
        and (scoped or (count >= DRAWN_OUT_OF_SCOPE and kind == "full" and entity.etype != "PHONE"))
    )


def _scope_keys(scope: Sequence[Entity], coded: Sequence[Entity], regions: Sequence[str]) -> set[str]:
    """The loose keys a `DATA` code of ``coded`` is checked against in ``scope`` (``Engine._code_restore``): those of
    the fakes of ``scope`` other than ``coded``, and of every value of ``scope`` (a phone's national number too)."""
    ids = {e.id for e in coded}
    others = {k for e in scope if e.id not in ids for k, _ in loose_keys(e.etype, as_read(e)[0], regions)}
    return others | {k for e in scope for k, _ in loose_keys(e.etype, as_read(e)[1], regions)}


# The characters a loose run may hold (``rehydrate``): a key's (ASCII letters and digits) and the separators.
_KEY_CHARACTERS = frozenset(string.ascii_letters + string.digits)


def _holdable(entity: Entity) -> str:
    """The letters and digits of ``entity``'s value (``loose_key``) where a loose run may hold it as written, as a
    checked unmask's known values are read (``Masker.known_in``: a value long enough to be found again,
    ``terms.long_enough``): written in a key's letters and digits and separators alone. Empty for any other, which no
    such run holds."""
    value = entity.original
    if not long_enough(value, entity.etype) or not all(c in _KEY_CHARACTERS or is_separator(c) for c in value):
        return ""
    return loose_key(value)


def _held_values(
    entities: Sequence[Entity], letters: dict[str, str], keys: Sequence[str]
) -> dict[str, tuple[str, ...]]:
    """For each of ``keys`` (a conversation's loose patterns), the values of ``entities`` a run of it may hold as
    written, which the restore then leaves as written (``Restore.known``, found case kept): each whose letters and
    digits (``letters``, by id: ``_holdable``) the key holds in a row. Any other is in no such run. A value inside a
    word is taken too, where the known values' detector would want a whole word: it can only refuse more."""
    joined = "\x00".join(keys)  # a key's characters are letters and digits: no value's letters read across two
    found: dict[str, dict[str, None]] = {}
    for entity in entities:
        held = letters.get(entity.id, "")
        if not held or held not in joined:
            continue
        for key in keys:
            if held in key:
                found.setdefault(key, {})[entity.original] = None
    return {key: tuple(values) for key, values in found.items()}


class _Verdicts(dict[str, bool]):
    """``Session.loose_safe`` as ``Engine.judge_loose`` gives it: each fake's verdict by its entity's id, and the fake
    each was made for (``fakes``), given in one step, so that a verdict is never read for another fake of the same
    entity (its value forgotten and met again, a fake given anew), whatever another conversation judged meanwhile."""

    __slots__ = ("fakes",)

    def __init__(self, verdicts: dict[str, bool], fakes: dict[str, str]) -> None:
        super().__init__(verdicts)
        self.fakes = fakes


@dataclass(slots=True)
class _LooseOf:
    """What ``Engine.judge_loose`` and ``Engine.restores`` read of one entity of a conversation, made once in this
    process from ``entity`` as it was then (``made_of``), its phones read in ``regions``:

    - ``patterns``: its loose patterns, each a loose key, the value's letters and digits it is put back as, and its
      kind: a fake of ``LOOSE_TYPES``'s keys (``vault.loose_keys``, `full` and `national`; ``_loose_value``), a `DATA`
      code's (``vault.data_code``, `code`); none for another entity;
    - ``shaped``: each passes phase 1's rules of its fake alone (``_drawn_enough``, in scope; a code's value as long as
      its key), so that a judgment reads only the claims again;
    - ``judged``: its keys were asked of the whole vault in this process, and its fake whether it is retired as written
      (``Vault.loose_judged``), which ``retired`` says; ``refused``: the last judgment found it unsafe, and its keys
      are asked whole again at the next judgment;
    - ``keys``: the loose keys of its fake and of its value as they read, which a `DATA` code of a conversation that
      holds it is checked against (``keys_read``, made when first asked for);
    - ``letters``: those of its value where a loose run may hold it as written (``held_letters``, ``_holdable``), made
      when first asked for."""

    entity: Entity
    regions: tuple[str, ...]
    patterns: tuple[tuple[str, str, str], ...]
    shaped: bool
    judged: bool = False
    retired: bool = False
    refused: bool = False
    keys: tuple[frozenset[str], frozenset[str]] | None = None
    letters: str | None = None

    @classmethod
    def of(cls, entity: Entity, regions: tuple[str, ...]) -> _LooseOf:
        patterns = loose_patterns(entity, regions)
        shaped = all(
            len(value) == len(key) if kind == "code" else _drawn_enough(entity, cast(KeyKind, kind), key, value, True)
            for key, value, kind in patterns
        )
        return cls(entity, regions, tuple(patterns), shaped)

    def made_of(self, entity: Entity, regions: tuple[str, ...]) -> bool:
        """Whether it was made of ``entity`` as it is (the same type, value and fake), in ``regions``."""
        mine = self.entity
        return self.regions == regions and (
            mine is entity
            or (mine.etype, mine.original, mine.surrogate) == (entity.etype, entity.original, entity.surrogate)
        )

    def held_letters(self) -> str:
        """``_holdable`` of its entity, made when first asked for."""
        if self.letters is None:
            self.letters = _holdable(self.entity)
        return self.letters

    def keys_read(self) -> tuple[frozenset[str], frozenset[str]]:
        """The loose keys of its fake and of its value as they read (``vault.loose_keys``)."""
        if self.keys is None:
            fake, value = as_read(self.entity)
            self.keys = (
                frozenset(k for k, _ in loose_keys(self.entity.etype, fake, self.regions)),
                frozenset(k for k, _ in loose_keys(self.entity.etype, value, self.regions)),
            )
        return self.keys


def _clear_numbers(shown: str, fakes: Sequence[tuple[int, int]]) -> set[str]:
    """The numbers ``shown`` holds in clear, outside the places ``fakes`` (where its fakes are, in order, none over
    another), each reading of each (``loose.number_runs``, ``loose.number_value``)."""
    starts = [start for start, _ in fakes]
    found: set[str] = set()
    for start, end, readings in number_runs(shown):
        at = bisect.bisect_right(starts, start)
        inside = (at and fakes[at - 1][1] > start) or (at < len(fakes) and fakes[at][0] < end)
        if not inside:
            found.update(number_value(reading) for reading in readings)
    return found


@dataclass(frozen=True, slots=True)
class _NumberTables:
    """What ``_number_restores`` reads the `DATA` numbers of a scope by (``_made_tables``): the entities of each number
    a fake of the scope is (``vault.data_number``, by ``loose.number_value``: `9974.76` for `9,974.760`), in the scope's
    order (``fakes``); every fake of the scope as written and as it reads (``written``); the number of each `DATA` value
    of the scope (``values``). Never printed: it holds the conversation's entities."""

    fakes: Mapping[str, tuple[Entity, ...]] = field(repr=False)
    written: frozenset[str] = field(repr=False)
    values: frozenset[str] = field(repr=False)


def _made_tables(scope: Sequence[Entity]) -> _NumberTables:
    """``_NumberTables`` of ``scope``, made now: as 0.19.0 made them for each call (``_number_restores``), none past
    ``fakes`` where no fake of the scope is a number."""
    fakes: dict[str, list[Entity]] = {}
    for entity in scope:
        if (key := data_number(entity)) is not None:
            fakes.setdefault(number_value(key), []).append(entity)
    if not fakes:
        return _NumberTables({}, frozenset(), frozenset())
    written = frozenset(form for entity in scope for form in (entity.surrogate, as_read(entity)[0]))
    values = frozenset(number_value(key) for e in scope if e.etype == "DATA" and (key := number_key(as_read(e)[1])))
    return _NumberTables({number: tuple(claimed) for number, claimed in fakes.items()}, written, values)


class _NumberScope(tuple[Entity, ...]):
    """A conversation's `DATA` entities as ``Engine.number_scope`` gives them (``Engine._numbers_shown``), and the
    tables ``_number_restores`` reads their numbers by (``tables``), made once, where its request is prepared
    (``Engine.ready_restores``) or by the first call that asks: an entity is never changed in place, so the tables of a
    scope are those it makes at any time. The scope travels with each answer's context (``RestoreContext.number_scope``,
    the plugin's bridge, the recorder's snapshot), its tables with it. Never printed: it holds the conversation's
    entities."""

    @functools.cached_property
    def tables(self) -> _NumberTables:
        return _made_tables(self)


def _number_tables(scope: Sequence[Entity]) -> _NumberTables:
    """The tables ``_number_restores`` reads the `DATA` numbers of ``scope`` by: those of a conversation's number scope
    (``_NumberScope.tables``), made once for it; any other scope's made now (an unmask's, of the fakes its text holds).
    Read whole (``READ_WHOLE``), made now for every scope, as 0.19.0 made them for each call."""
    if isinstance(scope, _NumberScope) and not READ_WHOLE:
        return scope.tables
    return _made_tables(scope)


def _number_restores(
    text: str, tables: _NumberTables, shown: str = "", shown_fakes: Sequence[tuple[int, int]] = ()
) -> list[Restore]:
    """The restores of the `DATA` numbers of a scope (``vault.data_number``; ``tables``, made of it: ``_number_tables``)
    that ``text`` writes with other separators or grouping (plan 2's Task 6, design revision item 7): each run of it
    that is one number (``loose.number_runs``, one reading) of ``loose.DATA_NUMBER_DIGITS`` digits or more, the number
    of such a fake (``loose.number_value``: `9,974.760` is `9974.76`), as an exact pattern of that run, which puts back
    the fake's value in the run's layout (``loose.number_like``: `4,500.00` for `9,974.76`); refused (left as written,
    reported `ambiguous`) where two fakes of the scope have that number, a value of the scope is it, or ``shown`` holds
    it in clear, outside its fakes (``shown_fakes``, their places): a prose amount the model may write again
    (``_clear_numbers``). A run that is a fake of the scope as written is the exact restore's: none is made for it (its
    number may be another fake's too). Reads ``text`` and ``shown`` alone: the scope is read once, for its tables."""
    fakes = tables.fakes
    if not fakes:
        return []
    written, values = tables.written, tables.values
    clear = _clear_numbers(shown, shown_fakes) if shown else frozenset()
    found: dict[str, Restore] = {}
    for start, end, readings in number_runs(text):
        run = text[start:end]
        if len(readings) != 1 or run in written or run in found:
            continue
        number = number_value(readings[0])
        claimed = fakes.get(number)
        if claimed is None or sum(c.isdecimal() for c in run) < DATA_NUMBER_DIGITS:
            continue
        entity = claimed[0]
        refused = len(claimed) > 1 or number in values or number in clear
        found[run] = Restore(run, data_number_like(run, entity), entity.id, True, refused=refused)
    return list(found.values())


def conversation_numbers(text: str, scope: Sequence[Entity], current: Container[str]) -> list[Restore]:
    """The restores of the `DATA` numbers a tool call's arguments ``text`` writes with other separators or grouping, in
    a conversation (design revision item 16): ``_number_restores``' with ``scope`` the conversation's `DATA` entities
    (``Engine.number_scope``, whose tables are made once: ``_number_tables``), each put back where its fake is in
    ``current`` (masked for the first time in the request the answer is to), and refused where it is refused (two fakes
    or a value of the conversation have that number), left as written and kept for the report. Never in prose, where
    such a number is reported, not restored. Once ``json_numbers.NUMBERS_PUT_BACK`` is on, each is put back whatever
    ``current`` holds (design section 6, rule 8: a `DATA` number by its value, of every value the conversation was
    shown)."""
    found = _number_restores(text, _number_tables(scope))
    if json_numbers.NUMBERS_PUT_BACK:
        return found
    return [r for r in found if r.refused or r.entity_id in current]
