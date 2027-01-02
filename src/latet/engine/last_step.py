"""The last step of masking (design section 4): once a text is masked, the fakes of the vault's marked values (those
given back to an agent, ``Vault.marks``) written where the text still holds them in clear. What it reads of a
conversation and of its texts, and what it keeps of them across requests (``LastStep``, which an engine owns)."""

from __future__ import annotations

import bisect
import contextlib
import hashlib
import itertools
import threading
from collections.abc import Callable, Collection, Container, Iterable, Iterator, Mapping, Sequence
from collections.abc import Set as AbstractSet
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from latet.engine import json_numbers, step
from latet.engine.cache import WeighedLRU
from latet.engine.loose import number_value
from latet.engine.marks import Hit, MarkKind, Marks, Wanted
from latet.engine.masker import Masker
from latet.engine.session import Scope, Session, SlotResult
from latet.engine.step import Choice
from latet.engine.types import EntityClass, Policy, Replacement, SlotKind, Span
from latet.engine.vault import Entity, as_read, data_number, fake_reading, short_fake

if TYPE_CHECKING:
    from latet.engine.pipeline import Engine

# At most this much of what the last step of masking reads of a space's conversations (``LastStep._conversation_reads``:
# their fakes' matchers among it) and of its person's texts (``LastStep.typed_in``), none of a conversation heavier than
# this (read again at each use).
SPACE_STEP_BYTES = 8 * 1024 * 1024
SPACE_STEP_LARGEST = 4 * 1024 * 1024


def _place(hit: Hit) -> tuple[int, int]:
    return hit.start, hit.end


class _FakeNumbers(Container[str]):
    """The numbers condition 7 of ``json_numbers.comes_back`` reads, where the step asks the one test of both sides
    (``LastStep._by_both_sides``), one for each call of the step (a document's values, a person's text): those of the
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
    """A text's places the last step of masking may write (``LastStep._step_places``), read past all but a fake of the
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


# What the last step of masking reads of a conversation (``LastStep._conversation_reads``): its ids, its entries marked
# as the rest, the numbers of its fakes and its fakes.
_Reads = tuple[AbstractSet[str], AbstractSet[str], AbstractSet[str], step.Fakes]


@dataclass(frozen=True, slots=True)
class _StepReads:
    """What the last step of masking reads of a conversation (``LastStep._conversation_reads``): the epoch of its ids
    and the length of its log it read (``Session.ids_epoch``, ``Session.entity_log``), the entities read of them (by id)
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
class Counted:
    """A conversation's marked entries (``LastStep.step_counted``): how many, a digest of their ids (``_ids_digest``)
    and the name made of both (``name``: the same for the same entries, whatever object holds the conversation), with
    the conversation's key (``key``: a reading kept with another conversation's count is never this one's,
    ``LastStep.found_since``), the length of its log and the epoch of its ids (``Session.entity_log``,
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


def _ids_digest(ids: Iterable[str]) -> int:
    """A digest of ``ids``, a set: each id's own (128 bits of BLAKE2b) taken together by XOR, so that the digest of a
    set grown by others is the digest before XOR theirs. Two sets of ids have the same digest only where they are the
    same set, but for a chance of one in 2**128."""
    digest = 0
    for entity_id in ids:
        digest ^= int.from_bytes(hashlib.blake2b(entity_id.encode(), digest_size=16).digest(), "little")
    return digest


# The last step of masking reads a JSON document's values at once, each on a line of its own: no value of the marks
# reaches across a line's end (a run of digits, a code, a phrase, a word alone), nor holds a NUL.
_JOINT = "\n\x00\n"

# The conversation whose request is masked on this thread and whose state held none of its entities while the request
# carried a history (``LastStep.resuming``): what a restart, which empties a conversation, looks like (P13).
_resumed: ContextVar[str | None] = ContextVar("step_resumed", default=None)

# Whether the last step of masking reads a text ahead on this thread (``LastStep.reading_ahead``): a reading that would
# show its conversation anything is stopped there (``ShowsAhead``), before the conversation changes.
step_ahead: ContextVar[bool] = ContextVar("step_ahead", default=False)


class ShowsAhead(Exception):
    """A reading ahead (``LastStep.reading_ahead``) would show its conversation a value, or change what it holds unread:
    stopped before it does, and nothing of it kept."""


# A line of a model's text this long or longer, that holds a given value, is recorded by its keyed hash with the ids
# restored in it (``Engine.remember_model_output``): a known line in another text has the last step of masking look for
# its values there (design section 5). A shorter one is too common a line to tell anything.
KNOWN_LINE_CHARS = 16

# The texts a known line is read in by its record, besides a model's (design section 4's row "a known line"): a
# person's text and the system prompt.
_KNOWN_LINES_READ: frozenset[SlotKind] = frozenset({SlotKind.USER_TEXT, SlotKind.SYSTEM})

# The kinds of mark the last step of masking reads a text for only where its gate is open (``LastStep.step_open``):
# every kind but a phone's or a card's digits, which are looked for in every project (design section 4).
GATED_KINDS: frozenset[MarkKind] = frozenset({"code", "phrase", "amount", "integer", "other"})
_REST: frozenset[MarkKind] = frozenset({"other"})


@dataclass(slots=True)
class _LinesRead:
    """The known lines of the texts masked together on this thread (``LastStep.reading_lines``): the texts, whose lines
    are asked of the conversations at once the first time one of them is read where the step's gate is open
    (``known_lines``), less those a record answered by then (``Engine.mask_text``: they leave as the model wrote them);
    each text's lines of ``KNOWN_LINE_CHARS`` or more cut and hashed once (by the text), and what the conversations
    answered for each line's key (``Conversations.recall_lines``: the ids kept for it, None for no known line)."""

    texts: list[str]
    answered: set[str] = field(default_factory=set)
    asked: bool = False
    lines: dict[str, list[tuple[int, int, bytes]]] = field(default_factory=dict)
    answers: dict[bytes, tuple[str, ...] | None] = field(default_factory=dict)


lines_read: ContextVar[_LinesRead | None] = ContextVar("lines_read", default=None)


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


@dataclass(slots=True)
class StepRead:
    """What one call of the last step of masking (``LastStep.given_back_many``) read, told to its caller
    (``LastStep.found_since``): whether it read the marks (``read``: not only the places a reading before wrote in), and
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
# (``Counted``: a conversation's log grows between its texts, each counted anew) with that count's name and numbers,
# measured with tracemalloc (CPython 3.13, 64-bit) at 620 bytes where the conversation's epoch, the rules' version and
# the marks' name are those other readings hold, at 716 where every number is its own past the small ones; and each id
# it found, its string and its slot in the tuple of them (the first with the tuple: 109 bytes).
_READ_BEFORE_BYTES, _READ_BEFORE_ID_BYTES = 768, 120


@dataclass(frozen=True, slots=True)
class ReadBefore:
    """A reading of the last step of masking that read the marks and had no place to write in (``StepRead``), as the
    mediator keeps it by its key without the conversation's name (``Mediator._read_before``) for
    ``LastStep.found_since``: the marks' count it was keyed and read at (``count``), the conversation's count then
    (``since``, which carries the conversation's key: a reading of another conversation never stands for this one), the
    ids of the marked entries it found (``found``: the empty tuple shared by all that found none), and whether it read
    the rest of the conversation's entries (``rest``). Nothing else of the reading is kept."""

    count: int
    since: Counted
    found: tuple[str, ...]
    rest: bool

    @staticmethod
    def of(count: int, since: Counted, told: StepRead) -> ReadBefore | None:
        """What is kept of a reading keyed at the marks' count ``count`` while the conversation was counted ``since``,
        as it told (``told``); None where it did not read the marks, had a place to write in, or read them at another
        count: such a reading is never kept."""
        if not told.read or told.placed or told.count != count:
            return None
        return ReadBefore(count, since, told.found, told.rest)

    def weight(self) -> int:
        """What it keeps alive, at most (``_READ_BEFORE_BYTES``): the bytes ``Mediator._read_before`` weighs it at."""
        return _READ_BEFORE_BYTES + _READ_BEFORE_ID_BYTES * len(self.found)


class LastStep:
    """The last step of masking on the conversations of one engine (``engine``, which owns it: the rules, the projects
    and what a conversation is shown are the engine's), and what it keeps of what it read."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.vault = engine.vault
        self.conversations = engine.conversations
        # What the last step of masking reads of each conversation (``given_back``), by its key (``_StepReads``).
        self._step_reads: WeighedLRU[str, _StepReads] = WeighedLRU(1_000, _StepReads.weight)
        # The marked amounts and integers each person's text holds (``typed_in``), by a keyed hash of the text, with the
        # marks' count they were read at: ids alone.
        self._typed_reads: WeighedLRU[bytes, tuple[int, frozenset[str], frozenset[str]]] = WeighedLRU(
            10_000, lambda kept: _IDS_BYTES * (2 + len(kept[1]) + len(kept[2]))
        )
        # Each conversation's marked entries (``step_conversation``), with the count of its entries and their epoch, the
        # marks' count and the rules' version they were counted at, the entries counted and the marks' (``Counted``).
        self._step_conversations: WeighedLRU[str, Counted] = WeighedLRU(1_000, Counted.weight)

    def bound(self) -> None:
        """Keep at most ``SPACE_STEP_BYTES`` of what was read of the conversations, none of a conversation heavier than
        ``SPACE_STEP_LARGEST`` (read again at each use), and as much of the persons' texts (``Engine.bound``)."""
        self._step_reads.bound(SPACE_STEP_BYTES, SPACE_STEP_LARGEST)
        self._typed_reads.bound(SPACE_STEP_BYTES, None)

    @property
    def cached_bytes(self) -> int:
        """What it keeps takes, roughly (``Engine.cached_bytes``)."""
        return self._step_reads.weight + self._typed_reads.weight + self._step_conversations.weight

    def forgotten(self, gone: set[str]) -> None:
        """What was read of the conversations and the person's texts that held one of ``gone`` dropped
        (``Engine.forgotten``): ``_step_reads``, which holds their entities, and ``_typed_reads``."""
        self._step_reads.discard_if(lambda read: not gone.isdisjoint(read.of))
        self._typed_reads.discard_if(lambda kept: not (gone.isdisjoint(kept[1]) and gone.isdisjoint(kept[2])))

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
        return reads is not None and self._gate(session, reads[1])

    def step_conversation(self, session: Session) -> str:
        """What names ``session``'s marked entries, whatever their kind (how many, and a digest of their ids:
        ``Counted.name``): with the marks' count and the rules, what names the conversation where the mediator keeps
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

    def step_counted(self, session: Session) -> Counted:
        """``session``'s marked entries as ``step_conversation`` names them, with what they were counted at
        (``Counted``): its key, the length of its log and the epoch of its ids, the marks' count and the rules'
        version. Kept for each conversation, counted again once one of those moved."""
        epoch, log, size = session.log_read()  # at once: an epoch read before entries left is never kept with the rest
        count, rules = self.vault.marks_count, self.engine.rules_version
        kept = self._step_conversations.get(session.key)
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
            held = marks.held_in(itertools.islice(log, size))
            found, digest = len(held), _ids_digest(held)
        name = f"{found}:{digest:032x}"
        counted = Counted(session.key, size, epoch, count, rules, found, digest, name, marks.entries)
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
        they are left as that reading left them."""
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
        unread (``Engine.show``), raises ``ShowsAhead`` before it does: that text is left for its request to read."""
        token = step_ahead.set(True)
        try:
            yield
        finally:
            step_ahead.reset(token)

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
        outer = lines_read.get()
        if outer is not None:
            outer.texts.extend(text for text in texts if text)
            yield
            return
        token = lines_read.set(_LinesRead([text for text in texts if text]))
        try:
            yield
        finally:
            lines_read.reset(token)

    def _line_keys(self, text: str) -> list[tuple[int, int, bytes]]:
        """The lines of ``text`` a record may know (``long_lines``), each with its place and its keyed hash: within
        ``reading_lines`` made once for each text."""
        read = lines_read.get()
        found = read.lines.get(text) if read is not None else None
        if found is None:
            found = [(start, end, self.engine._key("L", line)) for _, start, end, line in long_lines(text)]
            if read is not None:
                read.lines[text] = found
        return found

    def _lines_answered(self, text: str, keys: list[bytes]) -> Mapping[bytes, tuple[str, ...] | None]:
        """What the conversations keep for each of ``keys`` (the known lines of ``text``): within ``reading_lines``,
        asked the first time with those of every text of it but the ones a record answered, then kept; those it did not
        ask asked when read, at once."""
        read = lines_read.get()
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
        """The known lines of ``original`` (records by line, ``Engine.remember_model_output``), as the last step of
        masking reads them (design section 4's row "a known line"): in a person's text, a system prompt or a model's
        text (a line added, in another conversation), each with the ids of the rest (words, dates) restored in it that
        are still marked (an entry forgotten since answers nothing), in ``original``'s places. None where the step's
        gate is shut, and nothing hashed nor asked there. A line's codes and phrases are the vault's everywhere; its
        amounts and integers are its ids too where ``numbers`` (``hides_numbers``: a person's text or a system prompt
        whose request's calls put numbers back), each then hidden by the one test of both sides
        (``step.by_both_sides``)."""
        if not original or not self.reads_lines(kind, from_model=from_model):
            return ()
        where = self._step_scope(session)
        if where is None or not self._gate(session, where[1]):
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
        ``json_numbers.puts_back``): only where its request's calls put numbers back (``numbers_back``) and the
        conversation is one Latet keeps; never else, so that no number is hidden that a call could not put back."""
        return numbers_back and session.kept

    def step_reads(self, session: Session) -> bool:
        """Whether the last step of masking reads ``session``'s texts at all (``_step_scope``): phones and cards as
        digits at least."""
        return self._step_scope(session) is not None

    def _step_scope(self, session: Session) -> tuple[Scope | None, Masker] | None:
        """The project and the masker the last step of masking reads ``session``'s texts by; None where it reads
        nothing at all (no mark, a session not ``kept``, Latet off in its project)."""
        if not session.kept or not self.vault.marks_on or len(self.vault.marks) == 0:
            return None
        scope = self.engine.scope(session)
        if scope is not None and not scope.enabled:
            return None
        return scope, scope.masker if scope is not None else self.engine.masker

    def _gate(self, session: Session, masker: Masker) -> bool:
        """``step_open``'s gate, once the step reads at all (``_step_scope``)."""
        if session.strict_shown > 0 or masker.masks_as_strict():
            return True
        return session.project_id is None and self.engine.scopes is not None and self.engine.scopes.any_strict()

    def given_back(
        self,
        result: SlotResult,
        kind: SlotKind,
        session: Session,
        *,
        from_model: bool,
        field: str | None,
        number: bool,
        typed: frozenset[str],
        numbers_back: bool,
        chosen: Sequence[Choice] | None = None,
        read: bool = True,
        known: Sequence[tuple[int, int, frozenset[str]]] = (),
        told: StepRead | None = None,
    ) -> SlotResult:
        """The last step of masking (design section 4): ``result``, a text as masked (``Engine.mask_text``), with the
        fakes of the vault's marked values (``Vault.marks``: given back to an agent) written where it holds them in
        clear, read by where it sits (``step.kinds_read``: ``kind``, ``from_model``, ``number``, a JSON number's place).
        Never read: what Latet itself wrote in it (``result.replacements``), a place inside a fake of the conversation
        (found as ``Masker.surrogates_in`` finds one, among ``session.entity_ids``'s alone: ``step.Fakes``; an amount or
        an integer that is the number of one, `2145.10` for `2145.1`), in a model's text one inside a fake of the vault
        that the conversation adopts so (``_adopted``: a restart empties a conversation, P13),
        what you let through (the allow list, a type your policies let through, a field your rule keeps in clear:
        ``Masker.clear_fields``); a number the person typed in clear before this text (``typed``, their ids: it stays,
        design section 4, "An amount the person types stays"). Of several entries of one place, the one ``chosen``
        names there (what the text was read with before), else the one marked first. The entries written are shown to
        the conversation (``Engine.show``) and join the replacements, in the original text's places, so that the answer
        restores them and the dashboard shows them; ``chosen`` of the result names them, and ``read`` False writes those
        places alone, unread (the text read with the same marks before: the mediator's ``_stepped``). ``numbers_back``:
        whether the calls of its answer put numbers back, read by the numbers of design section 4's (*) (0.19.0's Task
        12). ``known``: the known lines of the original text (``known_lines``, in its places), each read for the rest
        of its own entries too (words and dates; its numbers stay), wherever the text sits and whatever conversation
        holds them, where the gate is open (but in a JSON number's place, or a model's text a record gave back). An
        empty addition returns ``result`` itself. The vault's marks as memory holds them (``step_open``). ``told``:
        told what the reading found (``StepRead``)."""
        return self.given_back_many(
            [(result, field, number)], kind, session, from_model=from_model, typed=typed,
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
        _, masker = where
        gated = self._gate(session, masker)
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
            lambda: self.engine.guard_scope(session).numbers(),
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
        holds out of memory first (``Vault.fakes_out_of_memory``), as a resumed conversation adopts them
        (``Engine.adopt``). Only what may hold a place is asked for: a text of a thousand places costs a few thousand
        lookups, never a reading of the vault's fakes."""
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
            self.engine.show(session, found)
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
        self.engine.show(session, [r.entity_id for r in added if r.entity_id])
        return SlotResult("".join(pieces), replacements, result.cached, result.recalled, tuple(chosen))

    def _conversation_reads(self, session: Session, marks: Marks, count: int) -> _Reads:
        """What the last step reads of ``session`` (``_step_reads``): its entities, those marked as the rest, the
        numbers of its fakes (``step.number_values``) and its fakes (``step.Fakes``). Read for the entities it was shown
        since it was last read, where each entity read then is still the one memory holds (an entity is never changed
        in place: one given another fake, forgotten, learnt anew or let go of is another, or none); else read again
        whole, as the guard's scope is (``Engine.guard_scope``). An entity out of memory is asked of the vault.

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
        kept = self._step_reads.get(session.key)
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
        new: Collection[str] = [*log[since.size : size], *since.missing] if since is not None else log[:size]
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

    def typed_in(self, text: str, session: Session, numbers_back: bool = False) -> frozenset[str]:
        """The ids of the marked amounts, and of the conversation's marked integers, ``text`` holds in clear: a
        person's text, whose amounts stay, and stay from there on in the calls and the tools' results after it (design
        section 4, "And it stays from there on"). None where the step's gate is shut. Where its request's calls put
        numbers back (``numbers_back``, ``hides_numbers``), an amount or an integer of a known line's own that the step
        hides there (the one test of both sides: ``_by_both_sides``) is none the person typed in clear, but where the
        text holds it in clear elsewhere too: a compaction's summary is no amount the person typed."""
        reads = self._step_scope(session) if text else None
        if reads is None or not self._gate(session, reads[1]):
            return frozenset()
        # A request sends its person's texts again each time: each is read once for the marks it was read with.
        key, count = self.engine._key("T", text), self.vault.marks_count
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
