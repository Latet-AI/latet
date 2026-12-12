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
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Collection, Container, Iterable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Literal, Protocol, cast

from latet import observe
from latet.engine import document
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
from latet.engine.stored import on_a_loop
from latet.engine.types import EntityClass, Replacement, SlotKind, Span
from latet.engine.vault import (
    Entity,
    Vault,
    as_read,
    data_code,
    data_number,
    data_number_like,
    loose_keys,
    loose_patterns,
    loose_value,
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
# fake), beside the texts it holds (``_guard_weight``).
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
        with self._lock:
            keys = [key for key, value in self._data.items() if gone is None or gone(value)]
            for key in keys:
                self._discard(key)
            return len(keys)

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

    def add(self, ids: Iterable[str]) -> None:
        self.entity_ids.update(ids)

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


class ScopeSource(Protocol):
    def scope_for(self, session: Session) -> Scope | None: ...

    def attach(self, session: Session, cwd: Any) -> object: ...


@dataclass(slots=True)
class SlotResult:
    text: str
    replacements: list[Replacement]
    cached: bool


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
        self._judging = threading.Lock()  # one judgment at a time: a later one never lands before an earlier one
        self._unread_lock = threading.Lock()  # a conversation's ``domains_unread`` read and replaced at once (``show``)
        # The epochs of every conversation's verdicts (``Session.loose_epoch``): one counter for the engine, whose
        # restores are kept by a conversation's key, so that no epoch is given twice, whatever object holds it.
        self._epochs = itertools.count(1)
        self.scopes: ScopeSource | None = None  # projects with rules of their own

    def _key(self, tag: str, text: str) -> bytes:
        return hmac.new(self.vault.cache_key, f"{tag}\x00{text}".encode(), hashlib.sha256).digest()

    def bound(self, budget: int, largest: int) -> None:
        """Keep at most ``budget`` bytes of the blocks masked, and none over ``largest`` (masked again when it comes
        back), and at most ``SPACE_RESTORES_BYTES`` of the conversations' restores, none over ``SPACE_RESTORE_LARGEST``
        (made again, whole, at each use), at most ``SPACE_LOOSE_BYTES`` of the records of conversations' loose fakes
        (``_loose_of``), at most ``SPACE_GUARD_BYTES`` of the conversations' entities as their guard reads them, none
        over ``SPACE_GUARD_LARGEST`` (``guard_scope``), and at most ``SPACE_TRIES_BYTES`` of the tries of their
        restores, none over ``SPACE_TRIES_LARGEST`` (``ready_restores``): an identity's space on a Latet server, one of
        many in its process's memory."""
        self._frozen.bound(budget, largest)
        self._restores.bound(SPACE_RESTORES_BYTES, SPACE_RESTORE_LARGEST)
        self._loose_of.bound(SPACE_LOOSE_BYTES, None)
        self._guard_scopes.bound(SPACE_GUARD_BYTES, SPACE_GUARD_LARGEST)
        self._tries.bound(SPACE_TRIES_BYTES, SPACE_TRIES_LARGEST)

    @property
    def cached_bytes(self) -> int:
        """What the masked blocks, the restores, the records of loose fakes, the guard's entities and the restores'
        tries kept take, roughly (a server's budget of spaces counts it)."""
        held = self._frozen.weight + self._restores.weight + self._loose_of.weight + self._guard_scopes.weight
        return held + self._tries.weight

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
            if left != session.domains_unread:
                session.domains_unread = frozenset(left)
        new = shown - session.entity_ids
        if new:
            session.add(new)
            if session.kept:
                self.conversations.update(session, shown=new)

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
            exact = self.conversations.recall(self._key("R", text))
            if exact is not None:
                return SlotResult(exact, [], True)  # the bytes the model produced, restored earlier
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

    def adopt(self, session: Session, text: str, masker: Masker) -> None:
        """Surrogates already in ``text`` (a resumed conversation) belong to ``session`` too, those its vault keeps out
        of memory as well (``Vault.fakes_out_of_memory``). For a text its vault reads from memory alone
        (``Vault.memory_alone``: one that holds a live launch key, the minors after 0.11, item 11), memory's alone: its
        store is asked nothing about the text's fakes, not even by the keyed hash of each whole one (``by_surrogate``),
        as ``fakes_out_of_memory`` asks it nothing for that text."""
        alone = self.vault.memory_alone(text)
        found = [
            e.id for s in masker.surrogates_in(text) if (e := self.vault.by_surrogate(s.of(text), memory_only=alone))
        ]
        self.show(session, [*found, *(e.id for e in self.vault.fakes_out_of_memory(text))])

    def remember_model_output(self, masked: str, restored: str) -> None:
        """When the client sends back ``restored`` as history, send the model's exact ``masked``."""
        if masked != restored and safe_text(masked) and safe_text(restored):
            self.conversations.remember(self._key("R", restored), masked)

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
        and those made since have theirs made with the restore that reads them. Tries are kept for a list kept alone."""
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
        else, there being no number to put back. From memory, as ``restores``: on the event loop too."""
        if not any((e := self.vault.get(i)) is not None and data_number(e) is not None for i in tuple(current)):
            return ()
        return tuple(e for i in tuple(session.entity_ids) if (e := self.vault.get(i)) is not None and e.etype == "DATA")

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
        (``guard.light``). A making that fails fails no request: its answer's blocks are checked on the engine's
        thread, which tries again, and are `not-checked` where it fails again (``rewrite.Guard``); its type logged
        alone."""
        try:
            self.guard_scope(session).tables(self.vault.phone_regions)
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
        numbers = _number_restores(text, scope, shown or "", shown_fakes)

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


def _number_restores(
    text: str, scope: Sequence[Entity], shown: str = "", shown_fakes: Sequence[tuple[int, int]] = ()
) -> list[Restore]:
    """The restores of the `DATA` numbers of ``scope`` (``vault.data_number``) that ``text`` writes with other
    separators or grouping (plan 2's Task 6, design revision item 7): each run of it that is one number
    (``loose.number_runs``, one reading) of ``loose.DATA_NUMBER_DIGITS`` digits or more, the number of such a fake
    (``loose.number_value``: `9,974.760` is `9974.76`), as an exact pattern of that run, which puts back the fake's
    value in the run's layout (``loose.number_like``: `4,500.00` for `9,974.76`); refused (left as written, reported
    `ambiguous`) where two fakes of the scope have that number, a value of the scope is it, or ``shown`` holds it in
    clear, outside its fakes (``shown_fakes``, their places): a prose amount the model may write again
    (``_clear_numbers``). A run that is a fake of the scope as written is the exact restore's: none is made for it (its
    number may be another fake's too)."""
    fakes: dict[str, list[Entity]] = {}
    for entity in scope:
        if (key := data_number(entity)) is not None:
            fakes.setdefault(number_value(key), []).append(entity)
    if not fakes:
        return []
    written = {form for entity in scope for form in (entity.surrogate, as_read(entity)[0])}
    values = {number_value(key) for e in scope if e.etype == "DATA" and (key := number_key(as_read(e)[1]))}
    values |= _clear_numbers(shown, shown_fakes) if shown else set()
    found: dict[str, Restore] = {}
    for start, end, readings in number_runs(text):
        run = text[start:end]
        if len(readings) != 1 or run in written or run in found:
            continue
        claimed = fakes.get(number_value(readings[0]))
        if claimed is None or sum(c.isdecimal() for c in run) < DATA_NUMBER_DIGITS:
            continue
        entity = claimed[0]
        refused = len(claimed) > 1 or number_value(readings[0]) in values
        found[run] = Restore(run, data_number_like(run, entity), entity.id, True, refused=refused)
    return list(found.values())


def conversation_numbers(text: str, scope: Sequence[Entity], current: Container[str]) -> list[Restore]:
    """The restores of the `DATA` numbers a tool call's arguments ``text`` writes with other separators or grouping, in
    a conversation (design revision item 16): ``_number_restores``' with ``scope`` the conversation's `DATA` entities
    (``Engine.number_scope``), each put back where its fake is in ``current`` (masked for the first time in the request
    the answer is to), and refused where it is refused (two fakes or a value of the conversation have that number), left
    as written and kept for the report. Never in prose, where such a number is reported, not restored."""
    return [r for r in _number_restores(text, scope) if r.refused or r.entity_id in current]
