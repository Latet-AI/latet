"""A conversation as the engine and its callers read it: what it was shown (``Session``) and how safe the loose form of
each of its fakes is (``Verdicts``), the rules of its project (``Scope``), and a text as masked (``SlotResult``)."""

from __future__ import annotations

import itertools
import threading
from collections.abc import Iterable
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from latet.vision.policy import ALLOW, ImagePolicy

if TYPE_CHECKING:
    from latet.config import LiveReview, LlmReview
    from latet.engine.masker import Masker
    from latet.engine.step import Choice
    from latet.engine.types import Replacement

# The epochs of conversations' ids (``Session.ids_epoch``): one counter for the process, so that a conversation's
# object made anew never meets an epoch an object before it had.
_ids_epochs = itertools.count(1)


class Verdicts(dict[str, bool]):
    """``Session.loose_safe`` as ``Engine.judge_loose`` gives it: each fake's verdict by its entity's id, and the fake
    each was made for (``fakes``), given in one step, so that a verdict is never read for another fake of the same
    entity (its value forgotten and met again, a fake given anew), whatever another conversation judged meanwhile."""

    __slots__ = ("fakes",)

    def __init__(self, verdicts: dict[str, bool], fakes: dict[str, str]) -> None:
        super().__init__(verdicts)
        self.fakes = fakes


@dataclass(slots=True)
class Session:
    """The entities a conversation has been shown: only these may be restored in its responses."""

    key: str
    entity_ids: set[str] = field(default_factory=set)
    # Moved whenever entries leave ``entity_ids`` (``drop``), and drawn anew for each object (``_ids_epochs``, never
    # given: its log, built where the object is made, is the object's own): within an epoch its entries only grow, so
    # that their count names them (``LastStep.step_conversation``). Never kept.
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
    loose_safe: Verdicts = field(default_factory=lambda: Verdicts({}, {}))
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
    # the rest; ``last_step.GATED_KINDS``), counted where ``Engine.show`` adds them, one the vault's store did not
    # answer for counted too, and only until the first showing that holds any (0.19.1's Task 3: read only as more than
    # none); on a Latet server kept with the conversation, where Valkey holds the count an instance wrote last (a plain
    # field write, never 0) and each instance keeps the larger of its own and Valkey's (``ValkeyConversations._merge``).
    # What opens the last step of masking in a project that masks no structure (``LastStep.step_open``).
    strict_shown: int = 0
    # Whether its history holds texts Latet has not read as they were written (design section 4): a request that
    # continues a response Latet cannot name, or that carries a tool's result whose call it does not; a resumed session
    # of the plugin, as its hook says (``Bridge.scope``). Never lowered once raised; kept with the conversation.
    history_unread: bool = False
    # The ids of the values the person typed in clear in it (the last step of masking leaves them: 0.19.0's Task 7).
    # Replaced whole, never changed in place, under its lock (``add_typed``, ``drop_typed``); kept with the
    # conversation.
    typed: frozenset[str] = frozenset()
    # The ids of ``entity_ids`` in the order each was first added (``add``), built from them where the object is made,
    # made again where entries leave (``drop``): within an epoch it only grows, so that a reading of the conversation
    # names what it read by its length, and the next reads what was added since alone (``LastStep._conversation_reads``,
    # ``LastStep.step_conversation``; 0.19.1's Task 1). Read with its epoch at once (``log_read``); never kept.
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

    def add_typed(self, ids: AbstractSet[str]) -> None:
        """``ids`` to those the person typed in clear in it, under its lock: a Forget may be taking some out."""
        with self._lock:
            if not ids <= self.typed:
                self.typed = self.typed | ids

    def drop_typed(self, ids: AbstractSet[str]) -> None:
        """``ids`` out of those the person typed in clear in it (a Forget), under its lock: a request may be adding."""
        with self._lock:
            if not ids.isdisjoint(self.typed):
                self.typed = self.typed - ids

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
class SlotResult:
    text: str
    replacements: list[Replacement]
    cached: bool
    # A model's text whose exact bytes a record gave back (``Conversations.recall``): the last step reads the rest
    # (words, dates, short codes) only where no record answered (design section 4).
    recalled: bool = False
    # The places the last step of masking wrote a marked value's fake in, each with its entry (``step.Choice``), in
    # ``text`` as the step read it: what a text once read keeps (``LastStep.given_back``'s ``chosen``).
    chosen: tuple[Choice, ...] = ()
