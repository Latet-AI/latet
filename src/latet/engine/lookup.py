"""The bounds of a stored vault's lookup of one call, and what is read past them: never a refusal (the owner's ruling
of 2026-10-29, Task 8's fix round 6: a request is never refused for its size where the previous release masked it).

Within the bounds a call's lookup is the fast one: its texts' words and their interior windows asked of the store a
statement at a time, each answer bounded before it is sent. Past them:

- the interior windows (``admit_windows``): the remaining runs of the call's texts have none, their words asked all
  the same; windows past their share of ``LOOKUP_WORD_ROLES``, or a lookup of windows past the candidates, characters
  or bytes, are dropped whole (``engine.stored``). 0.10.x had no windows;
- the words, candidates, characters and bytes (``past``): the call reads as the release before read, an API key's
  words as 0.10.2 asked them (its ``TooManyCandidates`` where it was), a person's whole vault as 0.10.0 held it.

``LookupLimitExceeded`` is how a store's bounded lookup says it met a bound; the stored vault reads past it, and no
caller of the vault sees it."""

from __future__ import annotations

from dataclasses import dataclass, field

from latet.engine.vault import Entity, MaskingError

INTERIOR_WINDOWS = 1_000_000
LOOKUP_WORD_ROLES = 100_000
LOOKUP_CANDIDATES = 100_000
LOOKUP_CHARACTERS = 16_777_216
LOOKUP_BYTES = 64 << 20
LOOKUP_BATCH = 5_000
LOOKUP_EXHAUSTED = "the vault lookup exceeded its safe work limit; no text was masked or restored"


class LookupLimitExceeded(MaskingError):
    """A store's bounded lookup met a bound of its call (fixed words, no values): the stored vault reads past it as the
    release before read (``LookupBudget.past``)."""

    def __init__(self) -> None:
        super().__init__(LOOKUP_EXHAUSTED)


class TooMany(MaskingError):
    """A store's refusal of a lookup whose words name more entries than one call may weigh (0.10.2's
    ``server.vault.TooManyCandidates``, 422): an API key's call is refused with it where 0.10.2 refused it; a person's
    reads the whole vault instead, as 0.10.0 held it (``StoredVault.whole_past_bounds``)."""


@dataclass(slots=True)
class LookupBudget:
    """One outer call's work, shared by masking and restoring and by all nested calls. A retry of the call after a
    refresh found the store changed (the applications API's second and last attempt, ``StoredVault.refresh(anew=True)``,
    Ruling R31) gets one of its own, of the same bounds and with every flag below cleared, ``loose_cut`` with the texts
    read: a call does at most twice the bounded work.

    Windows include duplicates; words count each requested role; candidates count repeated reads and unreadable
    rows too, and each per-text candidate selection. Characters count all candidate string fields; bytes count
    sealed rows before they are opened. Cached/memory candidates count again when selected for a new text, bounding
    the per-text matcher objects held until the call ends as well. Nothing here is logged.

    ``windows_off``: past ``INTERIOR_WINDOWS`` (or a lookup of windows dropped), no run of the call has windows from
    then on. ``past``: past a bound of words, candidates, characters or bytes, the call reads as the release before
    (``engine.stored``) and no bound raises. ``plain``: the words of the call's texts as 0.10.x read them (not their
    windows), which are asked whatever happens.

    The loose keys of its texts (``loose.windows``, the windows a regrouped fake may be in, a digit in each), their
    words for the parts of persons' fakes, and the runs asked as written (``StoredVault.loose_claims``, ``fake_part``,
    ``retired_as_written``) count as words do, each key by the hashes it is asked by; ``loose_windows``: the windows
    made, at most ``INTERIOR_WINDOWS`` too. What the loose share leaves unread is told apart by its reach (Task 11b,
    Ruling R27):

    - ``loose_cut``, by text: the call's share ran out at a text (its windows, keys or words past what the budget
      leaves, or the lookup of the texts read with it past a bound): that text and every one after it in the call are
      left unread, never ``covered``; the texts read whole before it stay covered, and the call's other lookups go on.
    - ``loose_off``, by call: a lookup of loose keys, words or runs unanswered by the store, or a run asked as written
      past the budget or unanswered (``retired_as_written``, inside a restore: Ruling R18's re-check): no text of the
      call is ``covered`` from then on (``covered``).
    """

    windows: int = 0
    words: int = 0
    candidates: int = 0
    characters: int = 0
    bytes: int = 0
    failed: bool = False
    windows_off: bool = False
    past: bool = False
    plain: set[str] = field(default_factory=set)
    loose_windows: int = 0
    loose_cut: bool = False
    loose_off: bool = False

    def admit_windows(self, count: int) -> bool:
        """Whether a run's ``count`` interior positions get their windows: counted before they are made, and none from
        the first run that does not fit on (the remaining runs read in the same order in every process)."""
        if self.windows_off or self.windows + count > INTERIOR_WINDOWS:
            self.windows_off = True
            return False
        self.windows += count
        return True

    interior = admit_windows  # ``anchors.words_and_windows``'s admission

    def querying(self, count: int) -> None:
        self.words += count
        self.check(self.words, LOOKUP_WORD_ROLES)

    def row(self, size: int = 0) -> None:
        self.candidates += 1
        self.bytes += size
        self.check(self.candidates, LOOKUP_CANDIDATES)
        self.check(self.bytes, LOOKUP_BYTES)

    def entity(self, entity: Entity, *, counted: bool = False) -> None:
        if not counted:
            self.row()
        self.characters += sum(
            len(value) for value in (entity.id, entity.etype, entity.original, entity.surrogate, entity.rule or "")
        )
        self.check(self.characters, LOOKUP_CHARACTERS)

    def relax(self) -> None:
        """Past a bound: the call reads as the release before read, and no bound raises from now on."""
        self.past, self.failed = True, False

    def covered(self) -> bool:
        """Whether what the call read answers for its texts, the parts that hold for the whole call: not once it reads
        past a bound (``past``), dropped windows (``windows_off``: a fake glued inside a word may be unread) or dropped
        a lookup of loose keys, words or runs (``loose_off``): every text checked then is said not checked
        (``Vault.covered``, ``guard``'s `not-checked`). A text past the call's loose share (``loose_cut``) is a text's
        own: the vault tells which texts it read whole (``StoredVault.covered``)."""
        return not (self.past or self.windows_off or self.loose_off)

    @property
    def row_room(self) -> int:
        return LOOKUP_CANDIDATES + 1 - self.candidates

    @property
    def byte_room(self) -> int:
        return LOOKUP_BYTES - self.bytes

    def check(self, value: int, limit: int) -> None:
        if self.past:
            return
        if self.failed or value > limit:
            self.failed = True
            raise LookupLimitExceeded()
