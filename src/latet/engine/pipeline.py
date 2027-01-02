"""The engine facade used by the gateway and the plugin bridge: cached, session-scoped masking."""

from __future__ import annotations

import bisect
import hashlib
import hmac
import itertools
import logging
import string
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Collection, Container, Iterable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Literal, Protocol, cast

from latet import observe
from latet.engine import document, number_scope
from latet.engine.cache import WeighedLRU
from latet.engine.detectors.terms import long_enough
from latet.engine.guard import ConversationScope, Place, Unmasked, clear_words, leftovers
from latet.engine.last_step import GATED_KINDS, LastStep, ShowsAhead, lines_read, long_lines, step_ahead
from latet.engine.loose import (
    DRAWN_IN_SCOPE,
    DRAWN_OUT_OF_SCOPE,
    NO_CLAIMS,
    KeyKind,
    LooseClaims,
    drawn,
    is_separator,
    loose_key,
)
from latet.engine.marks import mark_kind
from latet.engine.masker import ExtraValue, Masker, MaskReport
from latet.engine.number_scope import NumberScope, NumbersShown, NumberTables, clear_numbers, number_restores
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
from latet.engine.session import Scope, Session, SlotResult, Verdicts
from latet.engine.stored import on_a_loop
from latet.engine.types import EntityClass, Replacement, SlotKind, Span
from latet.engine.vault import (
    Entity,
    Vault,
    as_read,
    data_code,
    data_number,
    loose_keys,
    loose_patterns,
    loose_value,
)

if TYPE_CHECKING:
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
# Where the engine keeps the restores of every fake of its vault (``Engine.unmask``), beside each conversation's: a
# conversation's key is a string, so none is this.
_WHOLE_VAULT: tuple[None, bool] = (None, False)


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

# The known lines a computer keeps (``LocalConversations``), and the lines of one text of the model recorded at most:
# past them a line is read for the marks as any other text's (the vault's codes and phrases everywhere).
KNOWN_LINES = 50_000
LINES_OF_A_TEXT = 256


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
        # (``number_scope``, ``NumbersShown``): made where its request is prepared (``ready_restores``), read by its
        # answer's calls. Weighed, few, and in an identity's space on a server bounded by that too (``bound``).
        self._number_scopes: WeighedLRU[str, NumbersShown] = WeighedLRU(NUMBER_SCOPES_KEPT, NumbersShown.weight)
        self._judging = threading.Lock()  # one judgment at a time: a later one never lands before an earlier one
        self._unread_lock = threading.Lock()  # a conversation's ``domains_unread`` read and replaced at once (``show``)
        # The epochs of every conversation's verdicts (``Session.loose_epoch``): one counter for the engine, whose
        # restores are kept by a conversation's key, so that no epoch is given twice, whatever object holds it.
        self._epochs = itertools.count(1)
        self.scopes: ScopeSource | None = None  # projects with rules of their own
        # The entries forgotten in this process lately (``forgotten``): an answer's text that names one is not kept
        # (``remember_model_output``). The conversations' own where they keep one, which their Forget adds to too: an
        # engine made again over them (its settings saved) reads the Forgets made before.
        lately = getattr(self.conversations, "forgotten_lately", None)
        self.forgotten_lately = lately if isinstance(lately, ForgottenLately) else ForgottenLately()
        # The last step of masking, and what it keeps of what it read.
        self.last_step = LastStep(self)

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
        self.last_step.bound()

    @property
    def cached_bytes(self) -> int:
        """What the masked blocks, the restores, the records of loose fakes, the guard's entities, the restores' tries,
        the number scopes with their tables and what the last step of masking read kept take, roughly (a server's
        budget of spaces counts it)."""
        held = self._frozen.weight + self._restores.weight + self._loose_of.weight + self._guard_scopes.weight
        return held + self._tries.weight + self._number_scopes.weight + self.last_step.cached_bytes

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
            if step_ahead.get() and (left != session.domains_unread or not shown <= session.entity_ids):
                raise ShowsAhead  # a reading ahead changes no conversation (``LastStep.reading_ahead``)
            if left != session.domains_unread:
                session.domains_unread = frozenset(left)
        new = shown - session.entity_ids
        if new:
            # The strict values among them (``Session.strict_shown``), each counted once, as it is new to the
            # conversation; one whose entry the store did not answer for counts as one: the step reads more, never less.
            # Counted until a showing holds one, so that none is read past it (0.19.1's Task 3): what it decides asks
            # only whether the count is above zero (``LastStep._step_scope``, ``Mediator._kept_at``). On a server Valkey
            # does not keep the larger count: it holds the count an instance wrote last, by a plain field write
            # (``ValkeyConversations.update``), and each instance keeps the larger of its own and Valkey's
            # (``ValkeyConversations._merge``). That is still safe, since an instance writes the count only when it is
            # above zero and nothing writes 0, so a conversation that was shown a strict value never reads as shown
            # none.
            strict = 0
            if session.strict_shown <= 0:
                strict = sum(1 for i in new if i in unread or ((e := read.get(i)) is not None and _strict(e)))
            session.add(new)
            if strict:
                session.strict_shown += strict
            if session.kept:
                self.conversations.update(session, shown=new)

    def forgotten(self, entity_ids: Collection[str]) -> None:
        """What the last step read of the conversations and the person's texts that held one of ``entity_ids`` dropped
        (``LastStep.forgotten``), read again at their next step, and the number scopes that held one
        (``_number_scopes``), read again at their next use: nothing is kept after a Forget. And the ids remembered as
        forgotten lately (``forgotten_lately``), first: an answer in flight at the Forget keeps no record of the model's
        text that names one (``remember_model_output``)."""
        gone = set(entity_ids)
        self.forgotten_lately.add(gone)
        self.last_step.forgotten(gone)
        self._number_scopes.discard_if(lambda kept: any(entity.id in gone for entity in kept.scope))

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
        # Read before the masker, which ``use`` replaces before it moves the version: what an older masker made of the
        # text is never kept under the key of newer rules.
        rules = self.rules_version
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
                if (read := lines_read.get()) is not None:
                    read.answered.add(text)
                return SlotResult(exact, [], True, recalled=True)
        fkey = self._frozen_key(text, kind, scope, masker, rules, from_model, path, keep_surrogates, tool, field)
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
        masker: Masker,
        rules_version: int,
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
        tag = masker.stamp
        rules = f"F{rules_version}.{tag}" if tag else f"F{rules_version}"  # as before while none is synced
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
        rules = self.rules_version  # before the masker, as ``mask_text`` reads it
        scope = self.scope(session)
        if scope is not None and not scope.enabled:
            return True
        if from_model and self.conversations.recall(self._key("R", text)) is not None:
            return True
        masker = scope.masker if scope is not None else self.masker
        fkey = self._frozen_key(text, kind, scope, masker, rules, from_model, path, keep_surrogates, tool, field)
        hit = self._frozen.get(fkey)
        if hit is None or not self.vault.kept_since(hit[2]):
            return False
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
        shown (``mask_text``), and, by its keyed hash, never its text, each of its lines of
        ``last_step.KNOWN_LINE_CHARS`` characters or more that holds a given value (one that marks), with the ids
        restored in that line: a known line in another text has the last step look for them there
        (``LastStep.known_lines``; design section 5). ``places``: where the restore put each of ``ids`` in ``restored``
        (``Restored.spans``), which places each id in its line. A
        text with nothing restored in it keeps nothing: its record would speak for a given value of the same form once
        the real one is gone (the second review's C1). Nothing is kept where ``ids`` name an entry forgotten since its
        restore (an answer in flight at the Forget: ``forgotten_lately``), its records written under the lock the
        Forget's ids are added under, so that the Forget falls wholly before them or wholly after (the owner's decision
        10.3; 0.19.0's final review, I1). On the event loop too: nothing here reads a store (the entities as memory
        holds them), the text is read once, and the conversations write off the caller's thread."""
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
        known ones: each of ``last_step.KNOWN_LINE_CHARS`` characters or more where something was restored, with the
        ids of ``ids`` restored in it of which one at least marks, ``LINES_OF_A_TEXT`` at most, the first. Each id is
        placed by where the restore put it (``places``, one for each of ``ids``: ``_placed``); where they are not given
        so, each line is read for the entities memory holds (``_found_in_lines``). An entity out of memory, whose kind
        is not read here, counts as one that marks; one found in no line is named by none."""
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

    def number_scope(self, session: Session) -> tuple[Entity, ...]:
        """What the `DATA` numbers of a tool call's arguments are restored by, by value (``conversation_numbers``,
        design revision item 16): the conversation's `DATA` entities, where any of them is a number
        (``vault.data_number``); none else, there being no number to put back. Whatever the request masked: of every
        value the conversation was shown, the turn after the one that showed it too (design section 6, rule 8). From
        memory, as ``restores``: on the event loop too.

        The conversation's `DATA` entities are those kept for it (``_numbers_shown``), one scope whose tables are made
        once (``_number_tables``), while nothing they are kept by moved."""
        shown, numbered = self._numbers_shown(session)
        return shown if numbered else ()

    def _numbers_shown(self, session: Session) -> tuple[NumberScope, bool]:
        """``session``'s `DATA` entities, in the order 0.19.0 read them (its set of ids'), as one scope whose tables are
        made once (``NumberScope``), and whether one of them is a number (``vault.data_number``): those kept for it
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
        scope = NumberScope(e for e in found if e is not None and e.etype == "DATA")
        numbered = any(data_number(e) is not None for e in scope)
        if len(ids) == size and all(e is not None for e in found):
            self._number_scopes.put(session.key, NumbersShown(made_at, scope, numbered))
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
        (``guard.light``). And the numbers its fakes are (``ConversationScope.numbers``: some 14 ms for 1,000 entities,
        140 ms for 10,000), which every JSON number of its answers' calls is read by, and those two of its fakes or more
        are (``ConversationScope.shared_numbers``: some 3 ms for 1,000 entities, 30 ms for 10,000), which every number
        of a call given as an object is read by (``rewrite.NumbersBack.as_written``): made for each answer, they
        would hold the event loop, where one of 64 KiB or less is restored. A making that fails fails no request: its
        answer's blocks are checked on the engine's thread, which tries again, and are `not-checked` where it fails
        again (``rewrite.Guard``), and its numbers are made where its answer asks; its type logged alone."""
        try:
            scope = self.guard_scope(session)
            scope.tables(self.vault.phone_regions)
            scope.numbers()
            scope.shared_numbers()
        except Exception as error:
            log.error("a conversation's guard tables could not be made: %s", type(error).__name__)

    def _loose_restores(self, entities: Sequence[Entity], safe: Verdicts) -> tuple[list[Restore], bool]:
        """The loose patterns of ``entities`` whose loose form ``safe`` says safe (a conversation's verdicts,
        ``judge_loose``), each put back as its value's letters and digits of its kind (``_LooseOf.patterns``), the same
        in either mode (a loose key holds no character JSON escapes); and whether they are all those ``safe`` names.
        None for an entity whose fake is not the one its verdict was made for (``Verdicts.fakes``: met again with
        another fake since; a dict of verdicts that names none, none), nor one whose record no judgment of this process
        read (let go since): it waits for the next request's judgment, and what is made without it is not kept. A key
        two of them claim with other values is refused where the restore puts them in its trie (``_LooseTrie``, by
        ``merged``'s rule). Each carries the values of ``entities`` a run of it may hold as written (``_held_values``,
        ``Restore.known``): such a run is left as written (the fellow's I1)."""
        if not any(safe.values()):
            return [], True
        made_for = safe.fakes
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
        with the fake each verdict was made for (``Verdicts``) for its restores on the event loop (``restores``),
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
                session.loose_safe = Verdicts(dict.fromkeys(safe, False), dict(safe.fakes))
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
            if verdicts != session.loose_safe or fakes != session.loose_safe.fakes:
                # In one step with the fakes they were made for, then the epoch: who reads the epoch finds them.
                session.loose_safe = Verdicts(verdicts, fakes)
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
        restored, ids = restore_text(text, self._whole_vault(text)[0])
        return restored, len(set(ids))

    def _whole_vault(self, text: str) -> tuple[list[Restore], Callable[[str], Entity | None]]:
        """The restores of the entities whose fake may be in ``text`` (``Vault.candidates_in``), and where the entity
        of one of their ids is found. A vault that reads a store narrows them to the text: they are made for each,
        and found among the entities it narrowed them from. One that gives every entity it holds, whatever the text,
        has them kept while neither their count nor its version moved, with the conversations' restores
        (``_WHOLE_VAULT``), each found in the vault itself."""
        if self.vault.reads_store:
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
        - **One pass.** The whole vault's restores (``_whole_vault``), the parts of the persons in scope
          (``restores_for(parts=True)``), the numbers of strict data mode in scope written otherwise
          (``number_restores``: `9,974.76` for `9974.76`) and the loose keys of ``text``'s windows (``_loose_restore``;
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
        # code's path as on the number's (``number_restores``), the model's form of it being either.
        clear = {loose_key(n) for n in clear_numbers(shown, shown_fakes)} if shown else set()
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
        numbers = number_restores(text, _number_tables(scope), shown or "", shown_fakes)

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
            # is a pattern of ``numbers``, never one of an exact form (``number_restores``).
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
        value = loose_value(entity, kind, self.vault.phone_regions)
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


@dataclass(slots=True)
class _LooseOf:
    """What ``Engine.judge_loose`` and ``Engine.restores`` read of one entity of a conversation, made once in this
    process from ``entity`` as it was then (``made_of``), its phones read in ``regions``:

    - ``patterns``: its loose patterns, each a loose key, the value's letters and digits it is put back as, and its
      kind: a fake of ``LOOSE_TYPES``'s keys (``vault.loose_keys``, `full` and `national`; ``loose_value``), a `DATA`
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


def _number_tables(scope: Sequence[Entity]) -> NumberTables:
    """The tables ``number_restores`` reads the `DATA` numbers of ``scope`` by: those of a conversation's number scope
    (``NumberScope.tables``), made once for it; any other scope's made now (an unmask's, of the fakes its text
    holds)."""
    if isinstance(scope, NumberScope):
        return scope.tables
    # Through the module number_scope (not Engine.number_scope): a test that counts the tables made, by patching
    # number_scope.made_tables, sees every call only so.
    return number_scope.made_tables(scope)


def conversation_numbers(text: str, scope: Sequence[Entity]) -> list[Restore]:
    """The restores of the `DATA` numbers a tool call's arguments ``text`` writes with other separators or grouping, in
    a conversation (design revision item 16): ``number_restores``' with ``scope`` the conversation's `DATA` entities
    (``Engine.number_scope``, whose tables are made once: ``_number_tables``), each put back whatever its answer's
    request masked (design section 6, rule 8: a `DATA` number by its value, of every value the conversation was shown),
    and refused where it is refused (two fakes or a value of the conversation have that number), left as written and
    kept for the report. Never in prose, where such a number is reported, not restored."""
    return number_restores(text, _number_tables(scope))
