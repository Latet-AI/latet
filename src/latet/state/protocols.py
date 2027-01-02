"""What a Latet keeps, behind protocols: the vault and the history, the conversations and the blocks they recorded,
their texts as they left, what waits for a person, the approved new parts (and, with Latet Enterprise, the record of
who met each company field), the live feeds, the dashboard's sign-ins, the settings, the AWS sessions and the locks of
jobs.

On a computer they are this process's memory, SQLite and files (``latet.state.local``); on a Latet server PostgreSQL
and Valkey (``latet.server``), so that any instance serves any request. The engine, the gateway, the bridge and the
dashboard reach what they keep through these and nothing else.

The methods are plain calls, not coroutines, and each protocol says which thread makes them today. The event loop
serves every stream of the daemon between two of its own steps: a method called on it must answer without waiting on
a network (from this process's memory, kept current some other way), or its caller must first be moved to a thread.
The worker threads (the engine's, the plugin's, the recorder's, the dashboard's) may wait."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, MutableMapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal, Protocol, runtime_checkable

if TYPE_CHECKING:
    import asyncio
    from datetime import datetime

    from latet.config import Config
    from latet.engine.session import Session
    from latet.engine.types import Replacement
    from latet.engine.vault import Entity
    from latet.gateway.approvals import Batch, Change, Decision
    from latet.gateway.approved_parts import ApprovedPart, Destination, PartsScope, PartState, Weighed, WeighedApart
    from latet.gateway.cards import CardsChange, CardsKept
    from latet.gateway.declared_parts import Declared
    from latet.gateway.new_parts import NewPart
    from latet.gateway.sigv4 import AwsCredentials
    from latet.server.vault import LooseRow
    from latet.storage.exchanges import ExchangeRecord
    from latet.storage.forgets import Forgets


@dataclass(frozen=True)
class IdentityRef:
    """Whose space a runtime is, on a Latet server: a person or an API key. None on a computer."""

    id: str  # "u_" and 10 lowercase base32 characters
    name: str
    kind: Literal["person", "key"]


class VaultStore(Protocol):
    """The values masked and their fakes, the local reviewer's answers and your decisions on images, sealed with the
    root key (``storage.db.Store`` on a computer).

    Who calls: ``save_entity`` and ``save_rule`` the thread that masks (the engine's, the plugin's, a worker of the
    dashboard), inside the vault's lock, so one new value is kept at a time and every other new value waits for it;
    the image decisions those threads too. ``load_review`` and ``save_review`` both those threads and worker threads of
    the local reviewer (it runs on the event loop, and asks them off it), and ``forget_entity`` the dashboard's work
    threads (its Vault page) and the start. ``load_entities`` and ``unreadable`` the start,
    ``forget_reviews`` a worker thread, ``load_entity`` nobody yet (an instance of a server will, to learn a value
    another one kept)."""

    unreadable: int  # values sealed with another root key, skipped (`latet doctor` says so)
    forgets: Forgets  # what it forgets while the local reviewer's answers are on their way to it

    def load_entities(self) -> list[Entity]: ...

    def load_entity(self, entity_id: str) -> Entity | None:
        """One value by its id (one another process kept, say); None when there is none. An entry that is there and
        cannot be opened is not the same as none: a server's store raises ``UnreadableEntry`` for it (its callers leave
        it out, and mask its value as it is found)."""
        ...

    def save_entity(self, e: Entity) -> Entity | None:
        """Keep ``e``. None: kept as given. An entity: the same value kept first by another process, which the vault
        uses in its place. Raises ``FakeTaken`` when ``e``'s fake is another value's (a server's store, also when a fake
        in escapes reads as a string the vault knows, ``vault.fake_reading``): the vault tries its next one."""
        ...

    def save_rule(self, e: Entity) -> None: ...

    def replace_fake(self, old: Entity, new: Entity) -> Entity | None:
        """Keep ``new``'s fake in place of ``old``'s, in the entry of their value (one whose fake shows its value, drawn
        again at load: ``Vault``'s ``on_replace``), sealed as every fake is. None: kept so. An entity: the entry as
        another process changed it first, which the vault uses in its place. Raises ``FakeTaken`` when ``new``'s fake is
        another value's, or a string the vault knows: the vault tries its next one; ``EntryGone`` when the entry is gone
        (another process forgot it meanwhile): the vault forgets it too."""
        ...

    def forget_entity(self, entity_id: str) -> None: ...

    def forget_entities(self, entity_ids: Iterable[str]) -> None:
        """``forget_entity`` for many values at once (the names today's filters reject, at the start): a computer's
        vault does them, and its upgrade copies, in one pass."""
        ...

    def load_review(self, key: bytes) -> dict[str, Any] | None:
        """What the local reviewer answered for a text it read before, by a keyed hash of that text:
        ``{"findings": [[value, category], ...], "block": bool}``, with ``"unlocated"`` (as ``findings``) for values it
        saw in an image and Latet could not place. The values are in clear: kept sealed. None when there is none, or it
        cannot be opened. An implementation may forget an answer nobody asked for in a long while (a computer: 90
        days): the text is then reviewed again."""
        ...

    def save_review(self, key: bytes, answer: dict[str, Any]) -> None:
        """Keep that answer, sealed, in place of an earlier one for the same text."""
        ...

    def forget_reviews(self) -> None:
        """Every answer of the local reviewer: what it read is read again."""
        ...

    def load_image_decision(self, key: str) -> dict[str, Any] | None:
        """What you decided on an image in the Live Reviewer, by the image's own key (a hash of its bytes, which the
        store keys again): ``{"rects": [[x0, y0, x1, y1], ...], "withhold": bool}``, with ``"reason"`` when the local
        reviewer had it withheld. None when you decided nothing on it, or it cannot be opened. Kept, sealed, for as long
        as the vault is: the same image sent again is painted or withheld the same way."""
        ...

    def save_image_decision(self, key: str, decision: dict[str, Any]) -> None:
        """Keep that decision, sealed, in place of an earlier one on the same image."""
        ...

    def close(self) -> None: ...


# Which of an entity's two strings a word is of: its value's or its fake's.
Role = Literal["original", "surrogate"]


@runtime_checkable
class KeyVaultStore(VaultStore, Protocol):
    """An API key's vault, read from the store as it is needed rather than whole (a server's ``PgVaultStore``): how
    many values it holds, its newest ones, those whose value or fake has no anchor word (``engine.anchors``), one value
    by itself or by its fake, and the values and fakes a text may hold, by their anchor words. The store keeps each word
    as a keyed hash alone, and every lookup is the identity's own.

    An entry that does not open (sealed with another root key, changed in the database) is left out of what these
    answer, and counted in ``unreadable``, as ``load_entities`` leaves it out.

    Who calls: the thread that builds the space (``backfill_words``, ``count_entities``, ``load_recent``,
    ``load_unanchored``), the threads that mask and unmask (the lookups) and the one that catches the space up
    (``by_ids``, ``count_entities``), which may wait; never the event loop (``engine.stored.StoredVault`` answers
    there from its memory alone)."""

    # The values of the vault, as ``save_entity`` holds them to its limit (``VaultFull``): a space that does not load
    # the vault whole sets it from ``count_entities``, and the space keeps it true as values arrive and go.
    count: int
    # The generation the vault draws its new fakes in (``engine.vault.Vault._seed``), as the store last read it: moved
    # by each forget of values by themselves (Task 11b). ``save_entity`` refuses a value drawn in an older one
    # (``server.vault.OlderGeneration``, a ``FakeTaken``), reading the new one, so that the vault draws it again.
    generation: int
    # Whether the store's loose keys were all made when last judged (``loose_complete``): until then a key it does not
    # answer may still be one of its values' or fakes' (``backfill_loose`` makes them in the background).
    loose_ready: bool

    def load_generation(self) -> int:
        """The generation as the store has it now, kept as ``generation`` and answered."""
        ...

    def count_entities(self) -> int:
        """How many values the vault holds, as the store counts them now."""
        ...

    def load_recent(self, n: int) -> list[Entity]:
        """The ``n`` values kept last, the newest first."""
        ...

    def load_unanchored(self) -> list[Entity]:
        """The values whose value or fake has no anchor word, which no text's words find: the oldest first."""
        ...

    def load_held(self, n: int) -> list[Entity]:
        """The ``n`` newest secrets that no text's words find glued to letters or digits (``stored.held_glued``), the
        newest first: those a space holds in memory for good (``key_held_secrets``, Ruling 10b-R3)."""
        ...

    def load_glued(self) -> list[Entity]:
        """The values whose value or fake no text's words find glued to letters or digits on both sides
        (``stored.glued_both``: one run longer than an edge, kept with a head and a tail row of one role), the oldest
        first: those a person's space holds in memory for good, whatever their age (``StoredVault(glued_all=True)``)."""
        ...

    def current(self) -> bool:
        """Whether values kept elsewhere (another instance's) were taken in since the last call, which a call asks
        first (``StoredVault.holding``): a store whose lookups read PostgreSQL itself answers no, as each finds them
        there."""
        ...

    def by_original(self, value: str) -> Entity | None:
        """The entity of ``value``, written as it was kept; None when there is none."""
        ...

    def by_surrogate(self, fake: str) -> Entity | None:
        """The entity whose fake is ``fake``, written as it was given; None when there is none."""
        ...

    def by_reading(self, reading: str) -> Entity | None:
        """The entity whose fake, written in escapes, reads as ``reading`` (``vault.fake_reading``), found by that
        string alone, never by opening the fakes that share a word with it; None when there is none."""
        ...

    def with_words(
        self, role: Role | tuple[Role, ...], words: Iterable[str], *, most: int | None = None
    ) -> list[Entity]:
        """The entities whose value (``original``) or fake (``surrogate``), or either (both roles, in one statement),
        has one of ``words`` among its words (``stored.words_of``: its anchor or a fake's dotted word, and its edges; a
        text's words are ``anchors.words_in``, with ``dotted``), each once, however many of its words are asked. A
        store may refuse a call that would open more entities than it allows, or than ``most`` when it is given (a
        ``MaskingError`` whose words name no value): never answered with a part of them."""
        ...

    def by_ids(self, ids: Iterable[str]) -> list[Entity]:
        """The entities of ``ids`` that the vault holds, each once (one that does not open left out): what a space
        holds in memory, asked whether the vault still has it, never the whole vault."""
        ...

    def paged(
        self,
        offset: int,
        limit: int,
        *,
        etype: str | None = None,
        eclass: int | None = None,
        of_types: Iterable[str] | None = None,
        of_ids: Iterable[str] | None = None,
    ) -> tuple[list[Entity], int]:
        """A page of the vault's values, the newest first (by when each was kept, then by id), ``limit`` at most after
        the first ``offset`` (one that does not open left out): those of the type ``etype`` and of the class ``eclass``
        where given, and, where ``of_types`` or ``of_ids`` is given, only those of one of its types or ids; and how many
        values match in all. What a page of the vault shows (an API key's, in Latet Enterprise), the vault never read
        whole. (Named apart from the server's own ``listed``, a person's page searched by its store.)"""
        ...

    def types_held(self) -> dict[str, int]:
        """How many values of each type the vault holds, as the store counts them now."""
        ...

    def backfill_words(self) -> int:
        """Make the anchor words that are not there or not as ``anchors.anchor`` makes them now, a part of the vault at
        a time: those of the values kept before the store kept any (a vault of an earlier Latet), those made by an
        older version of the anchors (``anchors.ANCHORS_VERSION``), and the NULL ones (an entry that did not open when
        its words were made); how many values got a word. Safe to call again, and on two instances at once: a word of
        the current version is left as it is, and a NULL one with no word to give stays NULL."""
        ...

    def loose_hash(self, key: str, kind: str) -> bytes:
        """The keyed hash the store keeps of a loose key ``key`` (``engine.loose.loose_key``, a phone's
        ``loose.national_key``, a word of a person's fake) as one of ``kind``: ``fake-full``, ``fake-national``,
        ``value-full``, ``value-national`` or ``fake-part``, each under a label of its own. What a fake key's row's
        ``value_hash`` is compared with: ``loose_hash(loose_key(value), "value-full")``."""
        ...

    def loose_rows(self, keys: Iterable[str], *, fresh: bool = False) -> dict[str, list[LooseRow]]:
        """The rows of the store's loose keys each of ``keys`` finds, by the key (a key no row has is not answered):
        a fake's whose key it is (its entry, ``fake-full`` or ``fake-national``, its value's key's hash), a value's
        (``value-full``, ``value-national``), a fake's that left its entry (no entry, ``retired-full`` or
        ``retired-national``). Asked of the store at once, whatever the number of keys; ``fresh``, as the store has
        them now (a fake being drawn), never through what it holds in memory. A store may also say, in memory,
        which keys and words it would ask its database for (``loose_present(keys, words)``, a server's: those one of
        whose prints its index holds, None where it cannot say), so that a call counts those alone
        (``engine.stored.StoredVault``); one without it has every one counted."""
        ...

    def part_words(self, words: Iterable[str]) -> set[str]:
        """Those of ``words`` that are, casefolded, a word of 3 letters or more of a person's fake the vault keeps
        (``engine.vault.fake_parts``), as given."""
        ...

    def retired_strings(self, runs: Iterable[str]) -> set[str]:
        """Those of ``runs`` that are, as written, a fake the vault retired (forgotten, or given anew): what a fake
        retired before its loose keys were kept is known by (``engine.vault.Vault.retired_as_written``)."""
        ...

    def backfill_loose(self) -> int:
        """Make the loose keys of the values kept before the store kept them (or kept them by an older version of the
        keys, ``engine.loose.LOOSE_VERSION``), a part of the vault at a time; how many values got a key. Safe to call
        again, and on two instances at once: a key there is left as it is. Never at a space's build: it reads every
        value of those kinds that lacks them (``loose_complete`` says whether one does)."""
        ...

    def loose_complete(self) -> bool:
        """Whether every value of a kind of loose key, and every person, has its loose keys in the store, judged by
        counts alone (no value read): kept as ``loose_ready`` and answered."""
        ...

    def save_marks(self, entity_ids: Sequence[str]) -> tuple[int, list[str]]:
        """Mark the entries of ``entity_ids`` as given back to an agent (``engine.vault.Vault.mark``: Latet 0.19.0,
        notes/tool-numbers-design.md section 3), those the store holds alone (one forgotten meanwhile is no error), in
        one transaction committed before it answers, and tell it: the count of the marks it committed (0 when it marked
        none it had not marked before), and the ids of ``entity_ids`` marked once done, in their order. Ids and counts
        alone, never a value. A store whose values are forgotten by themselves (an API key's) refuses: its vault marks
        nothing."""
        ...

    def marks_since(self, count: int) -> tuple[int, list[str], bool]:
        """The marks committed past ``count`` (``save_marks``'), read in one snapshot: the count read, the ids of the
        entries marked past ``count`` and up to it, and whether a forget moved the count of forgets since this store
        last read its marks (or it never read them, or ``count`` is 0): then the ids are every mark it holds, read
        whole, since a forget takes its entry's mark with it, and the reader holds those alone."""
        ...


class Together(Protocol):
    """The values one thread keeps in a key's vault (``save_entity``) from when a store's ``together()`` gave it
    until ``commit`` or ``rollback``, kept together (a server's ``PgVaultStore``: in one transaction): none of them
    kept, nor told to the other instances, before it commits; that thread's own lookups find them meanwhile, no
    other's. A store that keeps them so has ``together()`` beside ``KeyVaultStore``'s methods
    (``engine.stored.StoredVault`` asks for it in an applications call, Ruling T10i); one that does not, or that has
    no room for another call keeping its values so (Ruling 10b-R2), keeps each at once."""

    # The store had no room for one more call keeping its values together (Ruling 10b-R2): each is kept at once, and
    # none is the call's to undo if it fails (review 10b's N4).
    at_once: bool

    def commit(self) -> None:
        """Keep every change, and tell each once kept. Raises when they are not kept (none is)."""
        ...

    def rollback(self) -> None:
        """Keep none of them. Never raises: a store that cannot answer keeps none either."""
        ...


class HistoryStore(Protocol):
    """The dashboard's record of what left: exchanges, the blocks they carried, the images as sent, the local
    reviewer's records (``storage.exchanges.ExchangeStore`` on a computer). Its public methods are today's. It prunes
    nothing when it opens: whoever owns it calls ``prune()`` once the retention is known (a store that pruned at
    connection with a default retention would drop what a longer retention keeps).

    What its methods answer is said below; ``ExchangeStore`` is the reference for every key (the recorder writes
    them, the dashboard reads them), and what it keeps is masked text only, sealed.

    Who calls: never the event loop. The recorder's thread (``record``, ``known_blocks``, ``block_types``,
    ``block_id``, ``image_id``, and ``prune`` under the job lock), the threads that mask (``record_review``,
    ``block_id``), worker threads of the dashboard (every read, ``clear``) and the start (``prune``);
    ``retention_days`` is assigned under the runtime's lock when the setting changes."""

    retention_days: int

    def block_id(self, masked: str) -> str:
        """A block's id: a keyed hash of its masked text, the same in every process of one Latet."""
        ...

    def image_id(self, data: str) -> str:
        """An image's id, ``im_`` and a keyed hash of its base64 as it was sent."""
        ...

    def known_blocks(self, ids: Iterable[str]) -> set[str]:
        """Those of ``ids`` whose block is stored already."""
        ...

    def history_group(self, source: str) -> str:
        """A private authenticated history handle derived from exact raw source, never an engine or policy key."""
        ...

    def last_used(self, current_names: Sequence[str] | None = None) -> dict[str, float]:
        """Last use of supplied current configured names; None asks only the seven fixed builtin routes."""
        ...

    def destinations(self, ids: Iterable[str], current_names: Sequence[str]) -> dict[str, str]:
        """Which of these exchanges went to which of the supplied current configured destinations, by the keyed index
        the store keeps (the summary shows ``custom``): exchange id → name, for the history owner's dashboard alone."""
        ...

    def block_types(self, ids: Iterable[str]) -> dict[str, list[tuple[str, str, str, int]]]:
        """The values masked in stored blocks, by block id: ``(type, class, module, count)``, sorted."""
        ...

    def record(self, rec: ExchangeRecord) -> str:
        """Keep an exchange whole or not at all, and answer its id: ``rec.summary["id"]``, or a new one put there
        (``ex_`` and hexadecimal digits). A block whose ``masked`` is None is stored already, and every block it
        carries counts as seen now."""
        ...

    def record_review(
        self,
        summary: dict[str, Any],
        *,
        session_source: str | None = None,
        project_id: str | None = None,
    ) -> str:
        """Keep what the local reviewer said of one block (categories and places, never a value), and answer its id
        (``rv_`` and hexadecimal digits). Explicit session_source is raw; absent uses the old raw summary input. Project
        association requires an explicit registered project_id, never summary inference."""
        ...

    def reviews(self, limit: int = 100, session: str | None = None) -> list[dict[str, Any]]:
        """The reviews recorded, the newest first: each summary as recorded, with its ``id``."""
        ...

    def prune(self, now: float | None = None) -> int:
        """Drop the exchanges and the reviews older than ``retention_days``, and the blocks and images no exchange
        carried since; how many exchanges went."""
        ...

    def clear(self) -> None: ...

    def in_order(self, session: str) -> list[str]:
        """The ids of one conversation's exchanges, in the order they were recorded (not by their time)."""
        ...

    def detail(self, exchange_id: str) -> dict[str, Any] | None:
        """One exchange: ``{"summary", "request": {"headers", "slots", "images", "body_bytes"}, "response", "leaks"}``.
        A slot is ``{"block", "path", "kind", "from_model", "new", "masked", "replacements", "tool", "source"}``
        (``tool``: the tool whose output a tool result is, ``source``: the file or the web address it came from, None
        when not known; a block pruned since is left out); an image
        ``{"id", "path", "state", "block", "kept"}``. None for an id it does not have."""
        ...

    def image(self, image_id: str) -> tuple[str, bytes] | None:
        """An image as it was sent: its media type and its bytes."""
        ...

    def sessions(self, limit: int = 50) -> list[dict[str, Any]]:
        """The conversations, the latest first: ``{"key", "agent", "first_ts", "last_ts", "exchanges", "masked",
        "blocked"}``."""
        ...

    def summaries_since(self, ts: float) -> list[dict[str, Any]]:
        """The summaries of the exchanges from ``ts`` on, the oldest first."""
        ...

    def summaries_parts(self, ts: float, most: int) -> Iterator[list[dict[str, Any]]]:
        """The summaries of the exchanges from ``ts`` on, the latest ``most`` at most, the newest first, a part at a
        time (the dashboard's stats, which aggregate each part before the next is read): never the whole history at
        once, which on a server is up to some millions of exchanges in the memory every identity shares."""
        ...

    def close(self) -> None: ...

    # Last: a method named `list` hides the builtin in the annotations written after it.
    def list(
        self,
        limit: int = 100,
        before: str | None = None,
        session: str | None = None,
        agent: str | None = None,
        flag: str | None = None,
        project: str | None = None,
    ) -> tuple[list[dict[str, Any]], str | None]:
        """A page of summaries as the recorder wrote them, the newest first, and the cursor of the next page: the id
        of this page's last exchange, None when it is the last page. ``before``: a cursor; the others filter (a
        ``flag`` also matches its ``flag:detail`` forms)."""
        ...


class Conversations(Protocol):
    """What the engine knows of each conversation (the entities it was shown, its project, the texts approved in it),
    what the model wrote by its restored form, and the conversation of each response id.

    It is one Latet's: a computer's, or one identity's space on a server, where a conversation's key, a response id
    or a text of the model of one identity answers nothing to another.

    What it may forget: a computer keeps the last 10,000 conversations, 50,000 texts of the model (each with the ids
    restored in it), 50,000 known lines and 50,000 response ids, and a server as many for each identity, which it also
    lets go by age and by what they take (an entity past a conversation's own ceiling is restored only where the
    conversation is held; a text of the model, its ids and a known line a week after their last use, within a limit in
    bytes). A conversation forgotten starts again: the fakes it was shown are no longer restored in what the model
    writes next, and the texts approved in it wait once more. A text of the model or a known line forgotten is read
    for the marks as any other text. After a Forget (``forgotten``, where an implementation has it) nothing is kept of
    the value: a text of the model and a known line that named its entry go whole.

    Who calls: the threads that mask (the engine's and the plugin's) ``session``, ``update``, ``named``, ``recall``,
    ``recall_ids``, ``recall_lines`` and ``recall_written``; the event loop ``name``, ``remember``, ``remember_ids``,
    ``remember_lines`` and ``remember_written``
    while a response is restored (the engine's thread, for an answer, an event or a message too large to restore on
    the loop: ``gateway.response_transforms.RESTORED_ON_LOOP``), ``sessions`` for the dashboard, and at times
    ``session`` and ``update`` too (a WebSocket opening, a decision that carries your masks, a plugin's route check). On
    the loop none may wait on a network."""

    def session(self, key: str) -> Session:
        """The conversation, made at its first use. The same object each time it is asked in one process: the engine,
        the recorder and a WebSocket's rewriter read the entities of the one they hold from one request to the next
        (``Engine.restores``), so what another process adds must reach that object, not a copy handed out later."""
        ...

    def update(self, session: Session, shown: Iterable[str] = (), typed: Iterable[str] = ()) -> None:
        """After its entities, its project or its approved texts changed: kept for every process that serves it.
        Entities and approved texts only add up (two processes adding to one conversation keep both). An
        implementation may forget the oldest approved texts of a conversation (the session it is given holds at most
        2,000, ``gateway.mediate.APPROVED_KEPT``): one forgotten only waits for you again. ``shown``: the entities the
        call just added to it (``Engine.show``), which an implementation that does not hold the conversation writes
        alone; ``typed``: likewise, the ids typed in clear the call just added to ``Session.typed`` (0.19.0's last step
        of masking), so that one a Forget took is never written back."""
        ...

    def sessions(self) -> list[Session]:
        """The conversations this space knows (the dashboard's vault page counts them)."""
        ...

    def remember(self, key: bytes, masked: str) -> None:
        """What the model wrote, by a keyed hash of its restored form. It never waits on a network: another process may
        learn it a moment later (a server writes it off the caller's thread), and until then masks anew the text sent
        back, the vault giving a known value the same fake."""
        ...

    def recall(self, key: bytes) -> str | None:
        """What the model wrote for that key; None when it is not kept (any more)."""
        ...

    def remember_ids(self, key: bytes, ids: tuple[str, ...]) -> None:
        """The ids of the entities restored in what the model wrote (0.19.0's Task 8: shown to the conversation that
        sends it back, ``Engine.mask_text``), by the key of its record (``remember``), under a key of their own beside
        it, so that a process of 0.18 reads the record as it did. It never waits on a network, as ``remember``."""
        ...

    def recall_ids(self, key: bytes) -> tuple[str, ...]:
        """The ids kept for the record of that key; none when none are kept (any more, or a record of 0.18)."""
        ...

    def remember_lines(self, lines: Sequence[tuple[bytes, tuple[str, ...]]]) -> None:
        """Known lines (0.19.0's Task 8, design section 5): each a keyed hash of a line of what the model wrote that
        holds a given value, with the ids of the entities restored in it; never the line's text. It never waits on a
        network, as ``remember``."""
        ...

    def recall_lines(self, keys: Sequence[bytes]) -> list[tuple[str, ...] | None]:
        """The ids kept for each of ``keys``, in their order, None for one that is no known line (any more): asked
        once for every line of a request, in one round trip on a server."""
        ...

    def remember_written(self, key: bytes) -> None:
        """That the model wrote a text (``Verifier.wrote``), by a keyed hash of the verifier's own, so that another
        process finds it: kept apart from the records of what the model wrote, an hour after its last use on a server,
        as before 0.19.0. It never waits on a network, as ``remember``."""
        ...

    def recall_written(self, key: bytes) -> bool:
        """Whether ``remember_written`` kept that key (still)."""
        ...

    def name(self, response_id: str, key: str) -> None:
        """The conversation a response belongs to (the Responses API's ``previous_response_id``). It never waits on a
        network: another process may learn it a moment later (a server writes it off the caller's thread)."""
        ...

    def named(self, response_id: str) -> str | None:
        """That conversation's key; None when the response is not known (any more)."""
        ...


class SentBlocks(Protocol):
    """Which blocks each conversation recorded already (a block's first time counts as new). A computer keeps the
    last 200,000 pairs; one forgotten shows its block as new once more in the dashboard, nothing else.

    Who calls: the recorder's thread, which may wait."""

    def first(self, session: str, block: str) -> bool:
        """True the first time ``block`` is recorded in ``session``, which then counts as recorded."""
        ...


@dataclass(frozen=True)
class Left:
    """A text as it left: masked, what was replaced in it, and whether the offsets fit the text (a ``Masked``'s). The
    replacements hold the values (but as a server keeps them: see ``Given``), and a text kept before the vault learnt a
    value holds that value in clear: no ``repr`` shows either (a log line, an error, a failed assertion)."""

    text: str = field(repr=False)
    replacements: tuple[Replacement, ...] = field(repr=False)
    exact: bool


class Given(Protocol):
    """What a conversation's texts were when they left, and what the final check saw leave, for every process that
    serves the conversation (on a server in Valkey, sealed with the identity's key, the replacements without their
    values: below). A text sent again to the same provider leaves as it left, whatever the vault learnt since; a block
    that left once to a provider never blocks the conversation again there.

    A text is kept as it is masked, before its request leaves (it may never leave: you decline it, its client gives
    up), and kept again when it is masked again (with what the local reviewer or you found in it, or what a later text
    of its request taught the vault). So before the mediator sends a text as it was kept, it asks whether the text
    shows in clear no value the vault knows, or the final check saw that very text leave in its conversation to the
    provider it goes to: when the text is masked, and again once every text of its request is, if a later one taught
    the vault a value (``Mediator.mask_value``, ``Mediator.settle``). Otherwise the text is masked anew.

    What it may forget: a computer keeps the last 50,000 texts and 200,000 blocks, a server as many for each identity,
    which it also lets go by age and by the bytes the texts take, and no text larger than a limit. A text forgotten is
    masked anew with what the vault knows; a block forgotten counts as new once more. What it may leave out: a
    replacement's value (a server keeps none: a text read back holds, in its place, nothing where the replacement has an
    entity, whose id is there, and a keyed hash of the value where it has none, which tells values apart as the dump
    guard counts them).

    Who calls: the threads that mask and check (the engine's and the plugin's: every ``Mediator.mask_value`` and
    ``Verifier.verify`` runs in one of them), which may wait."""

    def masked(self, key: bytes) -> Left | None:
        """How the text of ``key`` (the mediator's: conversation, rules, kind, text) was kept last; None: never kept,
        or forgotten."""
        ...

    def keep(self, key: bytes, left: Left) -> None:
        """How the text of ``key`` is masked to leave from now on, in place of what was kept for it before."""
        ...

    def checked(self, session: str, key: bytes) -> bool:
        """Whether the final check saw the block of ``key`` leave in ``session``: the verifier's key, which names the
        block and the provider it left to (``Verifier.sent``); one kept by 0.18, by the block alone, is never asked."""
        ...

    def keep_checked(self, session: str, keys: Iterable[bytes]) -> None:
        """The blocks of ``keys`` left in ``session``, each to the provider its key names: the final check let their
        request out."""
        ...


class Feed(Protocol):
    """A dashboard's live feed: what one process publishes, every viewer hears (``recorder.Broadcaster`` here).

    Who calls: the event loop alone (a thread hands ``publish`` over to it), but for the Live Reviewer's "pending"
    event, which its queue's ``store`` publishes where it keeps the batch (``ApprovalsBackend.store``): a server's
    queue does it in its own thread, whose feed (``server.live.ValkeyFeed``) sends to Valkey and touches no viewer's
    queue. ``publish`` returns at once whatever a viewer does: one that stopped reading misses events (a computer's
    holds 500), and neither the others nor the one that publishes wait for it."""

    def subscribe(self) -> asyncio.Queue[Any]:
        """A queue of what is published from now on, for one viewer on the running loop."""
        ...

    def unsubscribe(self, queue: asyncio.Queue[Any]) -> None: ...

    def publish(self, payload: Any, event: str = "exchange") -> None:
        """An exchange's summary, or another ``event`` (``(event, payload)`` on the queues)."""
        ...


@dataclass(frozen=True, slots=True)
class Timing:
    """What the Live Reviewer's reaper reads of a batch waiting (``ApprovalsBackend.timings``), and nothing else of it,
    never its texts: when it was made, its time limit, whether the plugin asks for it, how many ask now in every
    process, and when one last did (``seen``, on this process's monotonic clock)."""

    id: str
    created: float
    timeout_s: int | None
    polled: bool
    waiting: int
    seen: float
    decides: str = "self"  # who decides on it (E5): the reaper's words for one the security team let run out of time
    agent: str | None = None  # its agent: the event of how it ended names it

    @classmethod
    def of(cls, batch: Batch) -> Timing:
        """A batch's timing, as this process holds it."""
        return cls(
            batch.id,
            batch.created,
            batch.timeout_s,
            batch.polled,
            batch.waiting,
            batch.seen,
            batch.decides,
            batch.agent,
        )


class ApprovalsBackend(Protocol):
    """What waits for a person, as every process that serves them sees it: the Live Reviewer's batches and the
    decisions on them, the answers the plugin asks for, the changes to the settings and how they ended, and how many
    dashboards watch (``gateway.approvals.Approvals`` keeps its queue here).

    Who calls: every method but ``viewers`` the event loop of the process, and that loop alone. ``store`` makes the
    batch's future on it, ``settle``, ``settle_all`` and ``give`` wake what waits on it, ``store``, ``listed``,
    ``fetch``, ``fetch_image``, ``settle_all``, ``decision`` and ``answer`` are awaited on it (a dashboard's decision
    reads its batch, and its view of an image that image), and ``polled``, ``get``, ``waiting``, ``timings`` (the
    reaper's, every few seconds) and ``image`` are asked between two of its steps. So only those awaited may wait, and
    none of the others on a network. ``viewers`` is asked in worker threads, several at once (the dashboards count
    themselves there), and on the loop by the bridge's answers and a status. ``changes`` and ``settled`` are read and
    written by worker threads, one at a time under the runtime's lock, ``changes`` read by the dashboard's worker
    threads too, and both read on the loop (a command that waits asks whether its change still waits, then how it
    ended)."""

    changes: MutableMapping[str, Change]  # the change waiting for you, by id (at most one)
    # How the latest changes ended, by id. The backend keeps the 100 written last and forgets the oldest by itself:
    # whoever writes one neither counts them nor relies on the order they iterate in.
    settled: MutableMapping[str, str]

    def open(self, change: Change) -> tuple[Change, list[str]]:
        """Atomically keep equivalent config/base or supersede all waiting changes and insert this one. Return the
        waiting change and superseded ids after commit. Return the supplied object only when inserted; a kept change
        is returned as another object, allowing the caller to announce only its own insert. Worker threads only,
        under the runtime's lock on a computer and the identity's database lock on a server."""
        ...

    def end(self, change_id: str, state: str) -> bool:
        """End a still-waiting change once, keeping the first terminal state. True only for the winning write.
        Missing/already-ended changes are untouched. Called under the runtime's lock, in worker threads."""
        ...

    async def store(self, batch: Batch, announce: Callable[[], None] | None = None) -> None:
        """``batch`` waits, listed for every dashboard and decided from any, its future and images kept here; then
        ``announce``, once the batch can be read by every process, to tell the dashboards. A backend that bounds what it
        keeps refuses a batch past its bounds (a server's ``BatchRefused``), nothing kept and nothing announced then.
        Awaited by the Live Reviewer's requests (``Approvals.open``): where keeping a batch costs the loop (a server
        makes its records, seals them and writes them to Valkey), that work runs in a thread, ``announce`` too, and the
        loop serves the other requests meanwhile."""
        ...

    async def replace(
        self, batch_id: str, items: list[dict[str, Any]], pictures: Mapping[int, tuple[str, str]] | None = None
    ) -> Batch | None:
        """The previews of a batch this process opened and that still waits, made again (the rules or the vault changed
        while it waited, ``Mediator.refresh_live``): stored for every process to read, the batch as old as it was, with
        ``pictures``, its images painted again (by item: base64 and media type, as each would leave now), which
        ``image`` shows from then on as they would leave, each image not painted again as it was; the batch, or None
        when it no longer waits here (decided, being decided, or held by another process), nothing changed then. A
        backend that bounds what it keeps refuses previews or pictures past its bounds the same way."""
        ...

    def get(self, batch_id: str) -> Batch | None:
        """A batch still waiting: its summary and what deciding needs, as any process sees it."""
        ...

    async def fetch(self, batch_id: str) -> Batch | None:
        """``get`` for a caller on the event loop that awaits it (a dashboard's decision on the batch): where reading a
        batch costs the loop (a server opens its record, its texts with it), it is read in a thread."""
        ...

    def waiting(self) -> list[Batch]:
        """Every batch waiting, oldest first."""
        ...

    async def listed(self) -> list[Batch]:
        """``waiting`` for a caller on the event loop that awaits it (what a dashboard asks of the whole queue): where
        reading every batch costs the loop (a server opens each one's record, its texts with it), it is read in a
        thread."""
        ...

    def timings(self) -> list[Timing]:
        """What the reaper reads, every few seconds, of each batch this process holds (opened here, waiting): its
        ``Timing``, its polls and when it was last seen as every process counts them, and never its texts. A server
        reads it from its memory and the polls' small keys, no record: a batch another instance holds is that
        instance's to give up, and leaves the queue within ``HELD_MS`` once that instance stops."""
        ...

    def settle(self, batch_id: str, decision: Decision) -> bool:
        """The decision on a batch, the first one only: it leaves the queue and wakes whoever waits for it, in any
        process. False when it was not waiting."""
        ...

    async def settle_all(self, decisions: list[tuple[str, Decision]], told: Callable[[str, Decision], None]) -> int:
        """``settle`` for each of ``decisions`` (a dashboard's "approve all"), ``told`` called with each batch settled
        (the dashboards' "settled"); how many were. Where settling costs the loop (a server's round trips, fifty
        batches' at most), it runs in a thread, ``told`` too, and the waits of this process are woken on the loop."""
        ...

    async def decision(self, batch: Batch, hold: float | None) -> Decision | None:
        """The decision on ``batch`` once taken, here or in another process; None when ``hold`` seconds pass. Where no
        decision can come, a server's answers one not approved (``state`` ``abandoned``): the batch left its queue with
        none, what is in its decision's place does not open, or its space closed in this process."""
        ...

    def polled(self, batch: Batch, delta: int) -> None:
        """A poll on ``batch`` begins (1) or ends (-1): a batch the plugin asks about is not given up."""
        ...

    def image(self, batch_id: str, item: int, sent: bool) -> tuple[str, str] | None:
        """An image of a waiting batch, base64 and media type: as it came, or as it would leave (``sent``)."""
        ...

    async def fetch_image(self, batch_id: str, item: int, sent: bool) -> tuple[str, str] | None:
        """``image`` for a caller on the event loop that awaits it (a dashboard's view of the image): where reading an
        image costs the loop (a server opens its record, the image as it came and as it would leave), it is read in a
        thread."""
        ...

    def give(self, batch_id: str, answer: dict[str, Any]) -> bool:
        """What the plugin gets for a batch decided, for whichever process it asks. Raises ``ValueError``, and keeps
        nothing, while the batch still waits: the answer is what leaves, and only your decision lets it. Where no call
        waits for an answer with this id (never stored, not one the plugin asks about, or its answer handed over or
        given up and forgotten already) it does nothing: no error, and nothing kept for a later poll. True only when the
        answer was kept as given for the call that waits for it: False where nothing was kept, or something else in its
        place (a server's queue past the identity's bytes keeps an error), so that a decider's approval is taken only
        for texts the plugin gets (the re-review of the final security review's fix rounds, R1)."""
        ...

    async def answer(self, batch_id: str, hold: float) -> dict[str, Any] | None:
        """That answer once given; None when ``hold`` seconds pass first (asking keeps the batch alive). Raises
        ``KeyError`` when nothing waits with this id. The answer is handed over once: a later call for the same batch
        raises ``KeyError`` too."""
        ...

    def viewers(self, delta: int = 0) -> int:
        """How many dashboards watch, after adding ``delta``."""
        ...


class SignIns(Protocol):
    """The dashboard's one-time codes and sessions, each for a subject: an identity's id on a server, "" on a computer
    (you). An implementation keeps a code and a session id only as their hash (what is stolen from the store opens no
    session).

    Who calls: the event loop. ``subject_of`` at every request of the dashboard, ``redeem`` and ``open`` at a sign-in,
    ``issue_code`` when `latet dashboard` asks for a code (the tutorial makes its first before its loop runs). None
    may wait on a network."""

    def issue_code(self, subject: str) -> str:
        """A one-time code, good for two minutes."""
        ...

    def redeem(self, code: str) -> str | None:
        """The code's subject, once; None for a code unknown, used or late."""
        ...

    def open(self, subject: str, *, via: Literal["code", "sso"] = "code") -> str:
        """A new session's id, for the cookie; ``via``: how it was opened (a server's ``code`` or ``sso``)."""
        ...

    def subject_of(self, sid: str) -> str | None:
        """The session's subject; None for one unknown, ended or expired. A computer's session lasts twelve hours from
        its last use (each call starts them again), a server's twelve hours from its opening, whatever its use."""
        ...

    def end(self, sid: str | None = None, subject: str | None = None) -> None:
        """End a session, or every session and code of a subject."""
        ...


class SettingsStore(Protocol):
    """The settings and the last ones approved: ``config.yaml`` and ``config.reviewed.json`` on a computer.

    Who calls: worker threads, one at a time under the runtime's lock, and the thread that starts the runtime. Never
    the event loop: they may wait."""

    def load(self) -> Config:
        """The settings kept. Raises ``ValueError`` when what is kept is not valid settings and ``OSError`` when it
        cannot be read: a reload answers those two as "cannot read the configuration" and applies nothing, and a start
        stops on them before a key is made or a store opened. An implementation raises its store's own failures as one
        of the two."""
        ...

    def save(self, config: Config) -> None:
        """Keep them. Raises ``OSError`` when they cannot be kept (a store's own failure, as that): whoever asked for
        the change is told it failed, and the settings do not count as approved."""
        ...

    def reviewed(self) -> Config | None:
        """The last settings approved; None when there are none, or when what is kept is not valid settings (another
        version of Latet's). Ones that are there and cannot be opened: None on a computer; a server's raises
        ``ValueError`` (the space does not start), so that a row changed by hand never counts as no approval. Whoever
        writes a server's database can still delete the row, which makes the approval look absent (the settings kept
        then count as approved, whatever they hold), or write back an older one he kept: no seal shows either, and a
        copy of the database kept elsewhere does (``latet.server.space_settings``)."""
        ...

    def save_reviewed(self, config: Config) -> None:
        """Keep ``config`` as the settings approved last. Raises ``OSError`` when it cannot. On a computer it is written
        before the change it records applies, and the change is refused (``SettingsUnrecorded``) when it cannot be.
        For settings it holds already, applied again, and on a server for a space's settings once kept, the runtime says
        so in its log and goes on with them."""
        ...

    def move_to_ask(self) -> bool:
        """The upgrade to 0.16.0's move (``protection.move_to_ask``) of the settings and the settings approved last as
        they are kept, written together, before a start reads and compares them; ``load`` and ``reviewed`` read a
        record not moved yet as moved all the same. True when anything was written. Raises ``OSError`` when it cannot
        be written, and ``ValueError`` for what is kept and cannot be read: the start says so and goes on."""
        ...

    def prepare(self, config: Config, *, strict: bool = False) -> Config:
        """The settings as they apply: ``config`` itself on a computer; on a server the shared settings with the
        identity's part of ``config`` on top. With ``strict``, raises when ``config`` drops an item set for
        everyone."""
        ...


class JobLock(Protocol):
    """A job that runs in one process at a time (the history's pruning; later the term sync and the SIEM).

    Who calls: the thread that runs the job (the recorder's, for the pruning), which may wait."""

    def hold(self, name: str, seconds: float) -> AbstractContextManager[bool]:
        """True inside when this process runs the job now; ``seconds``: when another may, if this one stops."""
        ...


class AwsSessions(Protocol):
    """The AWS credentials `latet claude` hands over for its sessions: never written in clear.

    Who calls: the event loop. The plugin bridge's routes (``add_session``, ``drop_session``, and ``has_session`` at
    each beat of the connection `latet claude` holds its session with, ``bridge.api.SESSION_BEAT``) and the route that
    signs a request (``session``). None may wait on a network."""

    def add_session(self, credentials: AwsCredentials) -> str:
        """Keep them for a new session, and answer its id: only who holds the id is given them."""
        ...

    def session(self, session: str) -> AwsCredentials:
        """A session's credentials; raises ``AwsError`` (``aws-session-gone``) once dropped or ended."""
        ...

    def has_session(self, session: str) -> bool:
        """Whether a session's credentials are still here: not dropped, not past their end."""
        ...

    def drop_session(self, session: str) -> bool:
        """Forget them; whether they were here."""
        ...


class PartsBackend(Protocol):
    """The approved new parts (``gateway.approved_parts``): what a card's approval made, kept sealed (each holds a
    request's value, a member's name, the place it was met at) for every process that serves its scope, with a counter
    that every write moves in its own transaction and that only grows, so that whoever holds them in memory
    (``gateway.approved_parts.ApprovedParts``, at the counter it read them at) knows when to read them again. And the
    cards that wait for someone to decide them (``gateway.cards``), their parts' tallies and the refused parts'
    records, sealed too, each row bound to the counter it was written at. A computer's is ``state.local.LocalParts``,
    a server's space's ``server.space_parts.PgParts`` (whose counter every write moves, cards' too, so that the other
    instances read both again).

    Who calls: the event loop, awaiting each method (the new parts read again, a decision on a card, a revoke, a
    renewal from the dashboard): where its store is a disk or a network away, the work runs in a thread and the loop
    serves the other requests meanwhile."""

    async def load(self) -> tuple[list[ApprovedPart], int]:
        """Every approved part kept, and the counter they were read at. One that does not open (another root key's), is
        not a record this version reads, or was written back over a later write of it is left out: it grants nothing."""
        ...

    async def write_approvals(self, rows: Sequence[ApprovedPart], *, card: str | None = None) -> int:
        """Keep ``rows``, new approvals, in one transaction with the end of ``card`` (the card they decide, its row
        gone at the write after its own); the counter after it. Raises ``ValueError`` for an id kept already, and
        ``gateway.approved_parts.ApprovalsFull`` for approvals past their scope's bound as the store counts it then:
        nothing is written either way. No rows: no approval written, the counter as it is."""
        ...

    async def load_cards(self) -> CardsKept:
        """The cards that wait (``gateway.cards``), their parts' tallies and the refused parts' records, read at one
        moment. One that does not open (another root key's), is not a record this version reads, sits under another id
        or scope than its row's, or was written back below the highest write of it, is left out: it counts for
        nothing."""
        ...

    async def write_cards(self, change: CardsChange) -> int:
        """Write ``change`` in one transaction: each card, tally and refused part at its counter, one past the one kept
        (1 for a new row), its row sealed and bound to its scope, id and counter (``<kind>:<owner>:<id>:<counter>``),
        or gone; a card's counter row kept 30 days after it is decided or dropped, the highest counter of each only
        growing; and the approvals of a decision (``change.approvals``), counted against their bound as
        ``write_approvals`` counts them, which move the approvals' counter. The approvals' counter after it. Raises
        ``gateway.cards.CardStale`` for a row not at the write it was read at (another process wrote it, or it ended),
        and ``ApprovalsFull``: nothing is written either way."""
        ...

    async def set_state(self, id: str, state: PartState, *, actor: str | None = None) -> int | None:
        """One approval's state (a revoke, a suspension), the counter after it; None where no approval of that id is
        kept. A revoked one stays revoked (``ValueError``), and ``declared`` is a release's alone (``declare``:
        ``ValueError`` here, nothing written). A revoke ends it at the store's own time (its end moved back to then,
        never before it was granted), so that ``prune`` lets it go 30 days later. ``actor``: who revoked it, as a
        server's administration log names them (the person, ``admin:<token id>``), always given by the caller; a
        server's store refuses a revoke without one (``ValueError``)."""
        ...

    async def declare(self, declared: Collection[Declared], *, actor: str | None = None) -> int:
        """Each approval a release declares moved to ``declared`` (``gateway.declared_parts.declaring``: one in force,
        by its value, that an entry of ``declared`` names exactly), ending at the store's own time (``declared_at``),
        so that ``prune`` lets it go 30 days later; read and written in one write, which moves the counter once. The
        counter after it: as it was where none is. Safe to run twice, and at once: a row moved already is left as it
        is. ``actor``: who declared it, as a server's administration log names it (``declared_parts.ACTOR``); a
        server's store refuses a declaration without one (``ValueError``) and writes an entry for each approval it
        moves, by kind and place, never a value (``approval.new_part.declared``)."""
        ...

    async def prune(self, before: datetime) -> int:
        """Every approval whose end is before ``before`` (one that ended, or was revoked, by then) deleted, in one
        write that moves the counter; the counter after it, as it was where none is. It only narrows: an approval
        ended grants nothing."""
        ...

    async def refuse_for(self, id: str, person: str) -> int | None:
        """A company's approval refused by ``person`` for themselves (their requests ask again), the counter after it;
        None where no approval of that id is kept."""
        ...

    async def renew(
        self,
        id: str,
        ends: datetime,
        *,
        actor: str | None = None,
        active: bool = False,
        weighed: bool = False,
        as_read: Weighed | WeighedApart | None = None,
    ) -> int | None:
        """One approval renewed until ``ends``, granted anew at the store's own time, never at one the caller gives: a
        computer's clock (``LocalParts``), a server's database clock (its space's and the company's stores). An
        ``ends`` more than 90 days (of elapsed time) past that time raises ``ValueError``, nothing written. One
        revoked or declared, as the write finds it, raises ``NotRenewable`` (``gateway.approved_parts``), nothing
        written; with ``active`` (the security team's renewal), so does one not in use at that time (ended, or
        suspended); with ``weighed`` (the security team's too), one that keeps nothing of what its decision weighed
        raises ``NotWeighed``, and so does one whose record names other inputs than ``as_read`` (where given: its
        ``ApprovedPart.weighed`` as the caller read them, the renewal weighed on them). The counter after it; None
        where no approval of that id is kept. ``actor``: who renewed it, as ``set_state``'s."""
        ...

    async def weighed(self, row: ApprovedPart) -> Weighed:
        """What the decision of ``row`` (an approval this backend gave) weighed, whole (``ApprovedPart.weighed``), for
        the security team's renewal alone: as ``row`` holds it (``approved_parts.weighed_held``), or, where the store
        keeps it apart from the approvals' records (``WeighedApart``, the company's on a server), read then for that
        approval alone, and given only where it opens under its id and has the digest its record names. Raises
        ``NotWeighed`` where it keeps none, they overflowed, or they cannot be read so: nobody renews it then;
        ``ApprovalGone`` where its store keeps no approval of that id any more (pruned since ``row`` was read)."""
        ...


class MetRecord(Protocol):
    """The record of who met each company field (Latet Enterprise's ``ee.new_part_met.NewPartMet``, the company's
    ``NewParts.met``; none on a computer nor a Community server): for every request a company book judges and blocks,
    that its requester met each of its new parts, kept 30 days after the last such meeting, whatever becomes of the
    request (a card opened or joined, a refused part's record, a limit, a request too large); and for every request an
    approval of the requester's own lets through, that its requester met each part such an approval admitted (the
    addendum's A.3); so that the requesters' rule counts them (``notes/company-met-record-design.md`` §5). It keeps no
    value, field, place, profile or requester in clear.

    Who calls: the event loop, awaiting ``meet`` (``gateway.parts_service.NewParts.blocked``, before the request is
    answered) and ``passed`` (``gateway.parts_service.NewParts.passed``, before the request is sent): what either writes
    runs in a thread, and the loop serves the other requests meanwhile."""

    async def meet(
        self,
        parts: Sequence[NewPart],
        *,
        requester: str,
        kind: Literal["identity", "key"],
        scope: PartsScope,
        destination: Destination,
        profile: str,
    ) -> None:
        """That ``requester`` (an identity's id, or an API key's: ``kind``) met each distinct part of ``parts`` in
        ``scope`` (the company's, or the requester's own for a destination of theirs), for ``destination`` and the
        request profile ``profile``. Never raises: a write that fails is lost, said in the log by its exception's type
        alone, and the request is answered as it would be."""
        ...

    async def passed(
        self,
        values: Sequence[NewPart],
        fields: Sequence[NewPart],
        *,
        requester: str,
        kind: Literal["identity", "key"],
        scope: PartsScope,
        destination: Destination,
        profile: str,
    ) -> None:
        """That ``requester`` (an identity's id, or an API key's: ``kind``), in a request an approval of their own lets
        through, met each distinct part of ``values``, by its value, and some value of the field of each of ``fields``
        (parts let through as any text, recorded by their field alone), in ``scope`` (the company's, or the requester's
        own for a destination of theirs), for ``destination`` and the request profile ``profile``. Off the requests' hot
        path: what this instance remembers writing is left on the event loop's side, and one requester's meetings wait
        for each other, so that one requester's flood never delays another's. With no bound on the wait: the request is
        sent once it returns. Never raises: a write that fails is lost, said in the log by its exception's type alone,
        and the request is sent as it would be."""
        ...


@dataclass(frozen=True)
class StateBackends:
    """Where one Latet (a computer's, or an identity's space on a server) keeps what it keeps: ``make_runtime``'s."""

    vault: VaultStore
    history: HistoryStore | None  # None: nothing recorded (`latet start --no-record`)
    conversations: Conversations
    sent: SentBlocks
    given: Given  # the conversations' texts as they left, and what the final check saw leave
    approvals: ApprovalsBackend
    feed: Feed  # the exchanges' live feed
    approvals_feed: Feed  # the Live Reviewer's
    sign_ins: SignIns
    settings: SettingsStore
    jobs: JobLock
    aws: AwsSessions
    echoes: Echoes | None = None


class Echoes(Protocol):
    """Opaque observation metadata; network operations run only on the engine worker."""

    @property
    def ceiling(self) -> Callable[[int], str | None] | None: ...

    @ceiling.setter
    def ceiling(self, value: Callable[[int], str | None] | None) -> None: ...

    @property
    def retained_bytes(self) -> int: ...
    def reserve(self, size: int) -> bool: ...
    def release(self, size: int) -> None: ...
    def read(self, members: tuple[bytes, ...]) -> tuple[frozenset[bytes], float]: ...
    def keep(self, conversation: bytes, members: tuple[bytes, ...]) -> bool: ...
    def close(self) -> None: ...
