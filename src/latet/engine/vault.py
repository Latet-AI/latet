"""The vault: one entry per sensitive value, mapping it to its surrogate (and back).

Surrogates are derived deterministically from a per-install key, so the vault is effectively the
cache of a function plus rare collision counters. Entries can be persisted through ``on_insert``.
``on_insert`` keeps a new entity and answers None, or the entity of the same value another process
kept first (used in its place); it raises FakeTaken when the fake is another value's. ``on_replace``
keeps a new fake in place of an entry's old one, at load (``Vault.__init__``), and answers as
``on_insert`` does. ``on_mark`` keeps the marks of entries whose value was given back to an agent
(``Vault.mark``), and answers the ids it marked.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import logging
import threading
import time
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from typing import TYPE_CHECKING

from latet.engine.detectors.ids import ID_TYPES
from latet.engine.detectors.pii import DEFAULT_PHONE_REGIONS
from latet.engine.escapes import TAIL, ends_with_escape, plus_as_space, readings, written_like
from latet.engine.known import Matchers, ValueMatchers, value_chars
from latet.engine.loose import (
    DATA_NUMBER_DIGITS,
    DRAWN_IN_SCOPE,
    LOOSE_TYPES,
    NO_CLAIMS,
    PART_SHORTEST,
    KeyKind,
    LooseClaims,
    Window,
    loose_key,
    may_be_key,
    national_key,
    number_key,
    number_like,
    windows,
)
from latet.engine.marks import PENDING_MOST, Marked, Marks, marked
from latet.engine.modules import AGAIN, kept
from latet.engine.response_guard import safe_text
from latet.engine.surrogates.data.names import NAME_EDGES, PUBLIC_MAIL_DOMAINS
from latet.engine.surrogates.generators import (
    _ISO_DATE,
    _SCHEME,
    GENERATORS,
    WIDE,
    WIDER,
    Drbg,
    email_domain,
    every_ip,
    gen_company,
    gen_data,
    gen_email,
    gen_secret,
    gen_short_secret,
    secret_shape,
    shape,
)
from latet.engine.types import SECRET_FAKE_SHORTEST, SHORT_FAKE_LONGEST, EntityClass

if TYPE_CHECKING:
    from latet.engine.rehydrate import Restored

log = logging.getLogger(__name__)

_MAX_ATTEMPTS = 16  # fakes drawn in each form of a value's (``Vault._draws``) before the next, wider one
COMPILE_TRIES = 3  # compiles of the marks' automata whose marks moved meanwhile, made again on them (``compile_marks``)
_MAX_GROWTH = 4  # characters a value of a structure's fake may gain when its shape has no free one left
# Fakes a store may refuse for one value (FakeTaken: another process gave them first), each a round trip to it on a
# server: past them the value fails as it did when it had 16 fakes to try (80, those of a value of a structure). The
# vault's own strings are passed over before the store is asked, so a full space costs no round trip.
_REFUSED_MOST = (_MAX_GROWTH + 1) * 16
# Values changed and not yet read by the vault's detectors that are kept track of one by one: past it, they read every
# value again (a catch-up of a whole vault on a server, with no masking meanwhile).
_TOUCHED_KEPT = 16_384
_SHAPE_SECRETS = {"PASSWORD", "PRIVATE_KEY", "URL_PASSWORD"}
# The longest value whose fake is drawn from a seed of the whole of it (``Vault._generate``): a longer one's seed holds
# a digest of it, so that its fake is drawn in time linear in its length. A PEM key of RSA 4096 bits, a certificate, a
# token keep the seed they always had, and a fake the vault keeps stays as it is; a secret's fake drawn anew since
# 0.15.0 is drawn otherwise from that seed (``generators.secret_shape``), whatever its length.
SEED_LONGEST = 4096
# Entity types whose surrogates are ordinary words: they are restored only as whole words.
_WORDLIKE = {"PERSON", "USERNAME", "CLIENT", "COMPANY", "ORG", "CUSTOM", "PROJECT", "STREET_ADDRESS", "CITY"}


def restored_whole(etype: str, eclass: EntityClass) -> bool:
    """A surrogate of this kind is restored only where it stands as a whole word."""
    return etype in _WORDLIKE or eclass in (EntityClass.CUSTOM, EntityClass.NER, EntityClass.LLM, EntityClass.STRUCT)


def short_fake(entity: Entity) -> bool:
    """Whether ``entity``'s fake is a secret's of ``SHORT_FAKE_LONGEST`` characters or fewer: one 0.10.0 gave a short
    secret (of its shape, kept for ever, R7), or one a recognizer of yours gives in its rule's shape. A text that never
    held the secret can hold it by chance inside an id or a number (`5821` in `order_id=9958213`). The one decision for
    the entity, of its fake as written, for its restores and for the detectors of its fake (``known._Part``)."""
    return entity.eclass == EntityClass.SECRET and len(entity.surrogate) <= SHORT_FAKE_LONGEST


def fake_restored_whole(entity: Entity, whole_vault: bool = False) -> bool:
    """Whether ``entity``'s fake is restored only where it stands as a whole word (no letter, digit or underscore
    next to it): a fake of a word (``restored_whole``); and, where the fakes of the whole vault are restored
    (``whole_vault``: ``Engine.unmask``, which reads every fake of the vault for every text), a short one
    (``short_fake``), which a text can hold by chance inside an id or a number. A conversation's restore, of the fakes
    it was shown alone, restores a short fake inside a word too, as 0.10.0 did: a secret glued to letters (`xhunter2y`)
    was masked there, and comes back there, as every other fake does."""
    return restored_whole(entity.etype, entity.eclass) or (whole_vault and short_fake(entity))


def _shows(candidate: str, original: str) -> bool:
    """Whether a fake shows its value: it is it, or holds it, whatever the case (``emily37`` for ``emily``). Such a fake
    leaves the value in the text the model reads, and the final check finds it there and stops the request (a computer
    named ``host`` and its ``host-1a2b3c``): it is drawn again, whatever made it (a recognizer's, a country's)."""
    return original.casefold() in candidate.casefold()


def _occurs(candidate: str, text: str, whole: bool) -> bool:
    """``candidate`` is in ``text``: as a whole word, the way a restore would find it, when ``whole``."""
    if not whole:
        return candidate in text
    word = str.isalnum
    at = text.find(candidate)
    while at >= 0:
        end = at + len(candidate)
        before = at == 0 or not (word(text[at - 1]) or text[at - 1] == "_")
        before = before or ends_with_escape(text[max(0, at - TAIL) : at])
        after = end == len(text) or not (word(text[end]) or text[end] == "_")
        if before and after:
            return True
        at = text.find(candidate, at + 1)
    return False


def _in_form(generate: Callable[[str, Drbg, int], str], wide: int) -> Callable[[str, Drbg], str]:
    """``generate``, drawing its form ``wide`` (``generators.WIDE``)."""
    return lambda original, rng: generate(original, rng, wide)


class MaskingError(RuntimeError):
    """No collision-free surrogate could be produced: the caller must fail closed."""


class FakeTaken(Exception):
    """The fake made for a value is already another value's in the store (another process gave it first): the vault
    tries its next counter."""


class EntryGone(Exception):
    """The value's entry is no longer in the store (another process forgot it meanwhile): the vault forgets it too."""


class MarkFailed(Exception):
    """The marks of values given back to an agent could not be written: the store did not answer. The vault holds
    none of them as marked, and the answer that would give them back stops before they go out. Its words name how
    many values and the store's error by its type alone, never a value nor a fake."""


def _unheld_read(read: Callable[[list[str]], dict[str, Entity]], ids: list[str]) -> dict[str, Entity]:
    """The entries of ``ids`` memory does not hold, as ``read`` (``Vault._marks_unheld``) reads them; ``MarkFailed``
    where they cannot be, its error named by its type alone."""
    try:
        return read(ids)
    except Exception as error:
        raise MarkFailed(
            f"the entries of {len(ids)} values to mark could not be read ({type(error).__name__})"
        ) from None


def _marks_written(on_mark: Callable[[Sequence[str]], list[str]], ids: list[str]) -> set[str]:
    """The ids of ``ids`` the store marked (``Vault.mark``'s ``on_mark``); ``MarkFailed`` when it does not answer, its
    error named by its type alone: a driver's words can quote what it was given."""
    try:
        return set(on_mark(ids))
    except Exception as error:
        raise MarkFailed(f"the marks of {len(ids)} values could not be written ({type(error).__name__})") from None


@dataclass(frozen=True, slots=True)
class Entity:
    id: str
    etype: str
    eclass: EntityClass
    original: str = field(repr=False)  # never in a log line
    surrogate: str
    counter: int
    created: float
    rule: str | None = None  # the detector rule of its first sighting (None: recorded before rules were kept)
    # How its value was found: where the text's escapes read as what they stand for (True, ``Span.value``: the decoded
    # reading), or as it is written (False); None: kept before Latet recorded it (0.9.9 and earlier). A column of the
    # store's, `decoded`, in clear as the rule is.
    decoded: bool | None = None


def written_in_words(etype: str, eclass: EntityClass) -> bool:
    """A value of this kind is written in words, a space between two (a name, a term, a street): a `+` in it, kept as
    a form's value writes it (`Mario+Rossi`), is a space. In any other value it is a sign: a phone's `+39`, a
    sub-address's `+crm`, a token's (``escapes.readings``). Only for an entry kept before Latet recorded how its value
    was found (``written_in_escapes``)."""
    return eclass != EntityClass.STRUCT and restored_whole(etype, eclass)


ESCAPE_SIGNS = ("%", "+", "\\", "&")  # what a value written in escapes holds one of, at least


def written_in_escapes(entity: Entity) -> bool | None:
    """Whether ``entity``'s value is kept as written in escapes, its fake given the forms and the reading of such a
    value (``fake_reading``, ``restores_for``): None where it is not, else whether a `+` in it is a form's space (the
    ``words`` of ``escapes.readings``). From how the value was found (``Entity.decoded``): found as it is written, it
    reads as it is written; found where escapes read as what they stand for, its `+` were a form's spaces where nothing
    else of it is an escape (``escapes.plus_as_space``: `333+1234567`), or in a value written in words, as 0.9.9 read
    them (`Ren\\u00e9+Dupont` in a link held in a JSON string). An entry kept before that was recorded keeps 0.9.9's
    rule: a `+` is a form's space in a value written in words alone (``written_in_words``)."""
    if entity.decoded is False or not any(sign in entity.original for sign in ESCAPE_SIGNS):
        return None
    words = written_in_words(entity.etype, entity.eclass)
    if entity.decoded is None:
        return words
    return plus_as_space(entity.original) or words


def fake_reading(entity: Entity) -> str | None:
    """How the fake of a value kept as written in escapes reads, where it reads otherwise (`Nicola Greco` for
    `Nicola%20Greco`): kept apart from every other value and fake as a fake is (Ruling 099-R2), sent back in a later
    text as a fake is (an echo), and given back as the value reads (``restores_for``). None for a value found as it is
    written, and for one that reads as it is written (``written_in_escapes``)."""
    words = written_in_escapes(entity)
    if words is None:
        return None
    read = readings(entity.original, entity.surrogate, words=words)
    return read[0] if read is not None and read[0] != entity.surrogate else None


def as_read(entity: Entity) -> tuple[str, str]:
    """``entity``'s fake and value as they read where its value is kept as written in escapes (`333 1234567` for
    `333%201234567`, as ``rehydrate.restores_for`` gives them back), else as they are written: what their loose keys
    are read from, never an escape (`%20` is no `20` a model writes). A server's vault reads them so too
    (``server.vault.PgVaultStore``, ``vault_loose``)."""
    words = written_in_escapes(entity)
    read = readings(entity.original, entity.surrogate, words=words) if words is not None else None
    return read if read is not None else (entity.surrogate, entity.original)


def loose_keys(etype: str, text: str, regions: Sequence[str]) -> list[tuple[str, KeyKind]]:
    """The loose keys of ``text``, a fake or a value of ``etype`` as it reads, each with its kind: its letters and
    digits (``loose.loose_key``), and a phone's national number (``loose.national_key``), each where it holds an ASCII
    digit (``loose.may_be_key``, Ruling R30): a fake of letters alone (a value without a digit in a field typed as an
    IBAN, its fake drawn in its shape) has none, and comes back in its exact form alone. None empty."""
    keys: list[tuple[str, KeyKind]] = []
    if (full := loose_key(text)) and may_be_key(full):
        keys.append((full, "full"))
    if etype == "PHONE" and (national := national_key(text, regions)) and may_be_key(national):
        keys.append((national, "national"))
    return keys


def data_number(entity: Entity) -> str | None:
    """The number of ``entity``'s fake (``loose.number_key``), where it is a `DATA` value of strict data mode that is a
    number, its fake one too (``generators.gen_data``: `9974.76` for `4500.00`), of ``loose.DATA_NUMBER_DIGITS`` digits
    or more: one a model may write with other separators or grouping (`9,974.76`), restored by its value in scope, and
    rounded or cut (`9,975`) reported (plan 2's Task 6). None for any other entity, and for a value read otherwise
    (`00123`, a code; `9,974`, two ways)."""
    if entity.etype != "DATA":
        return None
    fake, value = as_read(entity)
    key = number_key(fake)
    if key is None or number_key(value) is None or sum(c.isdigit() for c in key) < DATA_NUMBER_DIGITS:
        return None
    return key


def data_code(entity: Entity) -> str | None:
    """The loose key of ``entity``'s fake (``loose.loose_key``), where it is a `DATA` value of strict data mode that is
    a code (`AFT-8659-3438`; `5042113377` for `0042113377`, a value no number), not a date (``gen_data`` moves a date
    within two years, no character of it drawn), holding a digit (``loose.may_be_key``) and ``DRAWN_IN_SCOPE`` letters
    and digits or more drawn at random (``gen_data`` draws each, a link's scheme kept): a fake a model may regroup
    (`AFT86593438`), restored loosely in scope only (plan 2's Task 6). A number of ``data_number``'s is no code, but a
    whole one of ``DRAWN_IN_SCOPE`` digits or more, an id (`91736652`, `+812846102937` its sign not read), is both: a
    model regroups it as a code (`9173 6652`, `+81 2846 102937`) as well as a number (Ruling P2-11). None for any other
    entity."""
    if entity.etype != "DATA":
        return None
    fake, value = as_read(entity)
    number = data_number(entity)
    if (number is not None and not (number.isdigit() and len(number) >= DRAWN_IN_SCOPE)) or _ISO_DATE.match(value):
        return None
    key = loose_key(fake)
    scheme = _SCHEME.match(value)
    kept = len(loose_key(scheme.group())) if scheme else 0
    return key if may_be_key(key) and len(key) - kept >= DRAWN_IN_SCOPE else None


def loose_value(entity: Entity, kind: KeyKind, regions: Sequence[str]) -> str:
    """What a loose key of ``entity``'s fake of that ``kind`` is put back as: its value's letters and digits, or for a
    phone's national number its value's (empty where it has none)."""
    return loose_key(entity.original) if kind == "full" else national_key(entity.original, regions) or ""


def loose_patterns(entity: Entity, regions: Sequence[str]) -> list[tuple[str, str, str]]:
    """The loose patterns of ``entity``'s fake, each a loose key, the value's letters and digits it is put back as, and
    its kind: a fake of ``LOOSE_TYPES``'s keys (``loose_keys``, `full` and `national`: ``loose_value``), a `DATA` code's
    (``data_code``, `code`); none for another entity. What a conversation's loose restores are made of
    (``Engine.judge_loose``), and what the history lays a loose match's value out by (``recorder.reconstruct``)."""
    if entity.etype in LOOSE_TYPES:
        keys = loose_keys(entity.etype, as_read(entity)[0], regions)
        return [(key, loose_value(entity, kind, regions), kind) for key, kind in keys]
    if (code := data_code(entity)) is not None:
        return [(code, loose_key(as_read(entity)[1]), "code")]
    return []


def data_number_like(run: str, entity: Entity) -> str:
    """The value of ``entity``, a `DATA` number (``data_number``), laid out as ``run``, its fake as a model wrote it
    with other separators or grouping (`4,500.00` for `9,974.76`, ``loose.number_like``), its decimal separator the
    value's where ``run`` tells none."""
    _, value = as_read(entity)
    point = next((c for c in reversed(value) if c in ".,"), ".")
    return number_like(run, number_key(value) or "", point)


def fake_parts(entity: Entity) -> set[str]:
    """The words of a person's fake as it reads (``as_read``) of ``loose.PART_SHORTEST`` characters or more,
    casefolded: what ``Vault.fake_part`` finds (`luca` and `ferri` of `Luca De Ferri`). Never its value's."""
    fake, _ = as_read(entity)
    return {word.casefold() for word in fake.split() if len(word) >= PART_SHORTEST}


@dataclass(slots=True)
class _LooseIndex:
    """What ``Vault.loose_claims`` and ``Vault.fake_part`` read, for the entities the vault holds, its phones read in
    ``regions``: each loose key of a fake of ``LOOSE_TYPES`` with the entities whose fake has it, each with the kind of
    key and its value's loose key (``fakes``); the loose keys of their values (``values``); the words of persons'
    fakes, casefolded (``parts``). Made once from the vault's entities, then kept current in place as each entity
    joins or leaves it (``Vault._keyed``, under the vault's lock), so that a draw never walks every entity (plan 2's
    Task 3b): how many entities give each value's key and each word is counted beside (``_given``), so that one
    leaving takes out only its own share."""

    regions: tuple[str, ...]
    fakes: dict[str, tuple[tuple[Entity, KeyKind, str], ...]] = field(default_factory=dict)
    values: set[str] = field(default_factory=set)
    parts: set[str] = field(default_factory=set)
    _given: dict[tuple[bool, str], int] = field(default_factory=dict)  # (a word of a person's?, key) to how many

    def add(self, entity: Entity) -> None:
        """``entity``'s keys, or its fake's words if it is a person's. Each key's claims are a new tuple, given in one
        step: a lookup on another thread, which takes no lock, reads them before or after, never in between."""
        if entity.etype == "PERSON":
            self._more(self.parts, True, fake_parts(entity))
            return
        if entity.etype not in LOOSE_TYPES:
            return
        fake, value = as_read(entity)
        own = loose_key(value)
        for key, kind in loose_keys(entity.etype, fake, self.regions):
            self.fakes[key] = (*self.fakes.get(key, ()), (entity, kind, own))
        self._more(self.values, False, {key for key, _ in loose_keys(entity.etype, value, self.regions)})

    def remove(self, entity: Entity) -> None:
        """``entity``, as ``add`` added it (the same object), taken out: its claims, and its share of each value's key
        and word. Called after the entity that takes its place was added (``Vault._keyed``), so that a key both give
        is never missing in between."""
        if entity.etype == "PERSON":
            self._less(self.parts, True, fake_parts(entity))
            return
        if entity.etype not in LOOSE_TYPES:
            return
        fake, value = as_read(entity)
        for key in {key for key, _ in loose_keys(entity.etype, fake, self.regions)}:
            left = tuple(claim for claim in self.fakes.get(key, ()) if claim[0] is not entity)
            if left:
                self.fakes[key] = left
            else:
                self.fakes.pop(key, None)
        self._less(self.values, False, {key for key, _ in loose_keys(entity.etype, value, self.regions)})

    def _more(self, held: set[str], part: bool, keys: Iterable[str]) -> None:
        for key in keys:
            self._given[part, key] = self._given.get((part, key), 0) + 1
            held.add(key)

    def _less(self, held: set[str], part: bool, keys: Iterable[str]) -> None:
        for key in keys:
            left = self._given.get((part, key), 0) - 1
            if left > 0:
                self._given[part, key] = left
            else:
                self._given.pop((part, key), None)
                held.discard(key)


def _kept(entity: Entity) -> Entity:
    """``entity`` with its rule as the vault keeps it (``modules.kept``): one kept before with a field's name in it, by
    the field's kind. A name the name model found before it left quotes out (`'Francesca Solieri`, from a string
    console.table printed) is known without them: found with it, the quote went into the fake (`Marta Galli'`)."""
    rule = kept(entity.rule)
    original = entity.original
    if entity.eclass == EntityClass.NER:
        original = original.strip(NAME_EDGES) or original
    return (
        entity if (rule, original) == (entity.rule, entity.original) else replace(entity, rule=rule, original=original)
    )


def derive_keys(root: bytes) -> dict[str, bytes]:
    return {name: hmac.new(root, name.encode(), hashlib.sha256).digest() for name in ("id", "surrogate", "cache")}


def normalize(etype: str, value: str) -> str:
    if etype in ("EMAIL", "DOMAIN", "HOSTNAME"):
        return value.lower()
    if etype == "PHONE":
        return "".join(c for c in value if c.isdigit())
    if etype in ("IBAN", "CREDIT_CARD", "VAT_NUMBER") or etype in ID_TYPES:
        return "".join(c for c in value if c.isalnum()).upper()
    return value


class Vault:
    # Whether its prefetch reads a store (``engine.stored.StoredVault``'s does): one that reads none looks nothing up,
    # so ``prefetch`` hands it nothing and spends nothing on screening its texts (root's ruling on R-2's cost).
    reads_store = False
    # The countries of the phone numbers its masker reads (``PiiDetector``), set from the configuration where the masker
    # is built (``build.build_masker``): those a phone's national number is read in (``loose.national_key``).
    phone_regions: tuple[str, ...] = DEFAULT_PHONE_REGIONS

    def __init__(
        self,
        root_key: bytes,
        entities: Iterable[Entity] = (),
        on_insert: Callable[[Entity], Entity | None] | None = None,
        on_rule: Callable[[Entity], None] | None = None,
        on_learn: Callable[[Entity], None] | None = None,
        on_replace: Callable[[Entity, Entity], Entity | None] | None = None,
        on_mark: Callable[[Sequence[str]], list[str]] | None = None,
        marked: Iterable[str] = (),
        marks_on: bool = True,
    ) -> None:
        keys = derive_keys(root_key)
        self._k_id = keys["id"]
        self._k_sur = keys["surrogate"]
        self.cache_key = keys["cache"]
        self._lock = threading.RLock()
        # The entries whose value was given back to an agent (``mark``), by id: those it holds of the ids ``marked``
        # read at the start, and those marked since, each kept through ``on_mark`` first (none: in memory alone). A
        # mark is no change of an entry: it moves ``marks_count``, never ``version``, so that nothing masked or
        # restored before is made again for it. ``marks_on``: whether it marks at all (not an API key's vault, whose
        # applications hold both texts).
        self._on_mark = on_mark
        self.marks_on = marks_on
        self._marked: set[str] = set()
        # The entries a mark is being written and held for (``mark``), not marked yet: each is marked (``_marked``)
        # once its reading is held, so that another answer that gives back the same value waits for that mark instead
        # of going on before its reading is (0.19.0's security review, Important 2). A forget meanwhile takes it out.
        self._marking: set[str] = set()
        # The readings of its marked entries (``engine.marks``): what a text is read for by the last step of a masking.
        # Replaced whole under the lock (``mark``, ``forget``, ``marks_caught_up``, an entry read anew), read with no
        # lock: the engine's thread reads one while the marks' thread makes the next.
        self.marks = Marks()
        # The marked entries forgotten since ``marks`` dropped their readings: dropped at once, or at the end of a
        # Forget of many (``forgetting``), so that each forget does not copy the readings again.
        self._marks_out: list[str] = []
        self._forgetting = 0
        # One mark's check, write and hold at a time, and no Forget's two parts, the vault's and the store's, in between
        # (``forgetting``): taken before the vault's lock, never while it is held.
        self._marks_lock = threading.Lock()
        # Moved by each mark that added an entry, each forget of a marked one and each change of ``marks``: what is read
        # by the marks (a text's last step) is keyed by it. Moved last, once the marks it names are held: a reader takes
        # no lock and reads the count first, so that one that reads a new count reads the marks it names, and one that
        # read the old count keeps what it read under a count no later reading asks (0.19.0's Task 16, fix round 2).
        self.marks_count = 0
        # The count of its store's marks it holds every mark up to (a server's: ``marks_caught_up``), its own included.
        self.marks_read = 0
        # While its marks are read (``marks_caught_up``): the ids it forgot meanwhile, whose marks read are not held.
        self._unmarked_while: set[str] | None = None
        self._by_key: dict[tuple[str, str], Entity] = {}
        self._by_surrogate: dict[str, Entity] = {}
        self._by_reading: dict[str, Entity] = {}  # how a fake written in escapes reads (``fake_reading``)
        self._by_original: dict[str, Entity] = {}
        self._by_id: dict[str, Entity] = {}
        # How many times an entity memory held under its id was replaced by another or let go of (under the lock, once
        # it is): where it has not moved, each entity read from memory before is still the one it holds
        # (``LastStep._conversation_reads``). A value learnt anew moves the version, not this.
        self.swaps = 0
        self._on_insert = on_insert
        self._on_rule = on_rule
        self._on_learn = on_learn
        self.version = 0
        # Told each time the version moves (a value kept, learnt or forgotten), under the lock, from the thread that
        # moved it: the Live Reviewer's previews of the texts still waiting are made again from it
        # (``Mediator.live_changed``), which must return at once.
        self.on_change: Callable[[], None] | None = None
        # Why it lacks a value another process keeps, which ``on_learn`` refused (``learn``): every text masked or
        # checked through it is refused with these words from then on (``Masker``), since only its own detector would
        # find that value. None: it lacks none.
        self.lacking: str | None = None
        # The characters its values' detectors hold of them, each value's or its fake's, the longer (``value_chars``):
        # counted as each value comes and goes, where the detectors count them at their next reading. A server weighs a
        # value's length by it as the value is kept (``server.spaces``).
        self.chars = 0
        # The values changed since the detectors of its values last read them (``take_changes``), or every one.
        self._touched: dict[tuple[str, str], None] = {}
        self._touched_all = True
        # The detectors of its values and of their fakes (``latet.engine.known``): made by the first reading and shared
        # by every masker of this vault, a project's included, so that a process holding many maskers (an identity's
        # space on a server, one for each project) holds one pair, made again in part as the vault changes.
        self._matchers: ValueMatchers | None = None
        # The loose keys of its fakes and values, and the words of its persons' fakes (``_loose``): made when first
        # read, then kept current in place as values join and leave memory (``_keyed``).
        self._loose_index: _LooseIndex | None = None
        # The loose keys of the fakes that left their entry (``_retire_loose``: forgotten, drawn anew, replaced): no new
        # fake takes one, and a fake regrouped on one is restored as nobody's. In memory alone, for the life of the
        # process, as it keeps no fake it forgot either.
        self._retired_loose: set[str] = set()
        # The fake to try first for a value, before those its generator draws (``_draws``): given the value's type, the
        # value and its address's domain's fake (an e-mail address's), a fake, or None for the generator's. None here:
        # every vault draws its fakes. The tutorial's sandbox gives the fakes its chapters show (``tutorial.fakes``); a
        # fake given is refused as a drawn one is (taken, showing its value, in the text), and the drawn ones follow.
        self.chosen: Callable[[str, str, str | None], str | None] | None = None
        for e in entities:
            self._index(_kept(e))
        if on_replace is not None:
            # A fake kept before the vault refused one that shows its value (`emily59` for `emily`) leaves the value in
            # the text the model reads: drawn again at load, and kept in the store in its place.
            for entity in [e for e in self._by_key.values() if _shows(e.surrogate, e.original)]:
                self._redraw(entity, on_replace)
        if marks_on:  # a mark of an entry it does not hold (one that does not open, gone meanwhile) is not held
            # In the order they were marked (``Store.load_marks``): of several entries of one number, the one marked
            # first is found first (design section 4).
            held = [entity_id for entity_id in dict.fromkeys(marked) if entity_id in self._by_id]
            self._marked.update(held)
            # Read whole, its automata compiled, at the start: off the event loop, as the vault is made.
            self.marks = Marks().plus(self._marks_readings(held)).compiled(self._marks_extra_most())

    # --- lookups ---------------------------------------------------------------------------------

    def entity_id(self, etype: str, original: str) -> str:
        """The id of ``original``'s entry, a keyed hash of its type and value, in the vault's generation
        (``_generation``): the first, 0, adds nothing, so that every id made before generations were is made again as
        it was; a later one (a value forgotten by itself and met again, Task 11b) gives another, so that nothing kept
        under the old id (a conversation's, a history's) names the value met again (Ruling 11b-R1). The generation
        leads, after a character no type begins with: never the text of generation 0's for another value."""
        generation = self._generation()
        named = f"\x00generation\x00{generation}\x00{etype}\x00{original}" if generation else f"{etype}\x00{original}"
        return hmac.new(self._k_id, named.encode(), hashlib.sha256).hexdigest()[:20]

    def by_surrogate(self, surrogate: str, as_read: bool = True, memory_only: bool = False) -> Entity | None:
        """The entity of a fake, or (``as_read``) of how a fake written in escapes reads (`Nicola Greco` for
        `Nicola%20Greco`). A store keeps one value per fake as written: what another process kept is compared so.
        ``memory_only``: memory's answer, no store asked about the string (for a text ``memory_alone`` reads from
        memory alone, ``Engine.adopt``): here memory's anyway."""
        found = self._by_surrogate.get(surrogate)
        return found if found is not None or not as_read else self._by_reading.get(surrogate)

    def by_original(self, original: str) -> Entity | None:
        return self._by_original.get(original)

    def get(self, entity_id: str) -> Entity | None:
        return self._by_id.get(entity_id)

    def get_many(self, ids: Iterable[str]) -> dict[str, Entity]:
        """The entities of ``ids`` this vault holds, by id, as ``get`` finds each (an API key's vault asks its store for
        those out of memory in one call). Raises what its store raises when it does not answer."""
        return {i: e for i in dict.fromkeys(ids) if (e := self.get(i)) is not None}

    def in_memory(self, entity_id: str) -> Entity | None:
        """The entity this vault holds in memory under ``entity_id``, its store never asked (an API key's vault, which
        holds its working set alone, asks its store in ``get``)."""
        return self._by_id.get(entity_id)

    def taught_domain(self, entity: Entity) -> Entity | None:
        """The entity of the domain an e-mail address taught the vault as it was kept (``intern``: its domain as it
        reads, at no mailbox provider, a `DOMAIN`, or the value of another type it was first), whose fake is the domain
        of the address's fake; None for any other entity, for an address at a mailbox provider, and where the vault
        keeps no such entity now (the domain forgotten by itself, or kept again with another fake). Found as
        ``by_original`` finds a value: an API key's vault asks its store where memory does not hold it."""
        if entity.etype != "EMAIL":
            return None
        fake, value = as_read(entity)
        domain, fake_domain = email_domain(value).lower(), email_domain(fake).lower()
        if not domain or not fake_domain or domain in PUBLIC_MAIL_DOMAINS:
            return None
        found = self.by_original(domain)
        return found if found is not None and found.surrogate.lower() == fake_domain else None

    def forgot_any(self, ids: Sequence[str]) -> bool:
        """Whether a value of the entries ``ids`` (those a text kept as it left names) was forgotten since, so that the
        text is masked anew rather than sent with an old fake (Task 11b, Ruling 11b-R1): never here. A person's Forget
        leaves a conversation's texts as they left (review 11b's N2); an API key's vault, whose forgets move it to a new
        generation of fakes and entries, says so (``engine.stored.StoredVault``)."""
        return False

    def entities(self) -> list[Entity]:
        with self._lock:
            return list(self._by_key.values())

    def candidates_in(self, text: str) -> list[Entity]:
        """The entities whose fake may be in ``text``, which restoring it from the whole vault reads
        (``Engine.unmask``): here every one the vault holds, whatever the text. A vault that keeps most of its values
        elsewhere overrides it to narrow them to the text's, and the engine then makes their restores for each text."""
        return self.entities()

    def prefetch(self, texts: Sequence[str]) -> None:
        """Bring into memory the values ``texts`` may hold, before they are masked, so that its detectors
        (``matchers``) find them as they find every value in memory (``_prefetch``). The one point every path that masks
        asks through (the gateway's slots, the engine's texts, the plugin's and the applications' calls): a text that
        holds a live launch key is never handed on, masked as its turn comes (P2-6a's re-review, R-2)."""
        if not self.reads_store:
            return  # no store is read: nothing to hand over, nothing to screen
        self._prefetch([text for text in texts if safe_text(text)])

    def _prefetch(self, texts: Sequence[str]) -> None:
        """What ``prefetch`` asks for: here nothing, as every value is in memory. A vault that keeps most of its values
        elsewhere (``engine.stored.StoredVault``) asks for them there, once for all the texts."""

    def weigh(self, texts: Sequence[str]) -> None:
        """Bring into memory the values ``texts`` hold among those this thread's call found already (``prefetch``),
        with no other call to a store: a text kept in another form than its request writes it. Here nothing, as every
        value is in memory."""

    def hold(self, ids: Iterable[str], key: str | None = None) -> object | None:
        """Bring the entities of ``ids`` into memory and use them now, those a conversation was shown, so that its
        answer, restored on the event loop where nothing waits on a store, finds each one there; with ``key``, keep
        them there until ``release(key, held)``, ``held`` what this returns: here nothing, as every entity is in
        memory."""
        return None

    def release(self, key: str, held: object | None) -> None:
        """What one ``hold`` kept in memory under ``key`` (``held``, its answer) may go again: here nothing."""

    def fakes_out_of_memory(self, text: str) -> list[Entity]:
        """The entities whose fake ``text`` holds and that its memory does not (its detectors of fakes cannot find
        them): here none, as every fake is in memory."""
        return []

    def memory_alone(self, text: str) -> bool:
        """Whether what ``text`` holds is read from memory alone, a store asked nothing of its words (``Engine.adopt``
        asks ``by_surrogate`` so): never here, as no store is read and every value is in memory. A vault that keeps most
        of its values elsewhere says so on the event loop and for a text that holds a live launch key, and never looks
        up a string that holds one as a fake in its store, nor remembers it as no fake
        (``engine.stored.StoredVault``)."""
        return False

    def prefetch_fakes(self, texts: Sequence[str]) -> None:
        """Ask once, for all of ``texts``, for the fakes they may hold, which ``candidates_in`` then gives for each of
        them while this thread's call lasts (``holding``; ``_prefetch_fakes``), never for a text that holds a live
        launch key (R-2)."""
        if not self.reads_store:
            return
        self._prefetch_fakes([text for text in texts if safe_text(text)])

    def _prefetch_fakes(self, texts: Sequence[str]) -> None:
        """What ``prefetch_fakes`` asks for: here nothing, as every fake is in memory."""

    @contextlib.contextmanager
    def holding(self, *, scoped: bool = False, memory_only: bool = False) -> Iterator[None]:
        """While it is open, what this thread brings into memory (``prefetch``) or keeps stays there: a call holds the
        values it found until it is done with them. Here nothing is ever let go. ``scoped``: a call that brings every
        value its texts hold into memory first (an applications call), which a vault that keeps most of its values
        elsewhere reads each of its texts for by its words (``engine.stored``); here every value is read, as always.
        ``memory_only``: a call whose texts a vault that keeps most of its values elsewhere reads for what its memory
        holds alone, asking its store nothing (the final check of texts a call masked, which asked for their words);
        here every value is in memory."""
        yield

    def whole_vault_call(self) -> bool:
        """Whether this thread's call is an applications call (``holding(scoped=True)``), whose texts an unmask of the
        whole vault restores (``Engine.unmask``): its masking takes a short fake (``short_fake``) for a fake only where
        it stands as a whole word, as that unmask restores it (``known.Matched.echo_inside``). Never here: a person's
        vault serves conversations alone."""
        return False

    def holds_since(self, version: int) -> bool:
        """Whether every value it learnt or kept since ``version`` is still in its memory, so that its detectors alone
        find each one in a text checked at that version (``Engine.mask_text``'s cache): here always. A vault that lets
        values go (``engine.stored.StoredVault``) answers no once it let some go since."""
        return True

    def kept_since(self, version: int) -> bool:
        """Whether every fake it gave since ``version`` is still its own, so that a text masked at that version may be
        sent again as it was (``Engine.mask_text``'s cache): here always. A vault whose call can fail to keep the values
        it made (``engine.stored.StoredVault``: an applications call's, kept together) answers no once one did: a text
        masked then may hold a fake of theirs, which no unmask would find."""
        return True

    def displaced_by(self, entity: Entity) -> list[Entity]:
        """The entities its memory holds under ``entity``'s fake or value with another id, which knowing ``entity``
        puts out (a value forgotten elsewhere, its fake or its value given anew since): in memory alone, as a store
        keeps one value for each fake and one entity for each value (``server.spaces``)."""
        found = (self._by_surrogate.get(entity.surrogate), self._by_original.get(entity.original))
        return list({other.id: other for other in found if other is not None and other.id != entity.id}.values())

    @property
    def count(self) -> int:
        """How many values it knows, without copying them (a server weighs every space by it)."""
        return len(self._by_key)

    def is_surrogate(self, value: str) -> bool:
        """Whether ``value`` is a fake: one as written, or how a fake written in escapes reads, unless that reading is
        a value the vault knows too (a real Nicola Greco learnt after `Nicola%20Greco` went out): the value wins, and
        is masked and checked as one."""
        return value in self._by_surrogate or (value in self._by_reading and value not in self._by_original)

    def a_value_over_a_reading(self, forms: Iterable[str]) -> bool:
        """Whether ``forms`` (how a text found as a fake is written and how it reads) are no fake as written, and one is
        how a fake written in escapes reads and a value the vault knows too: the value wins (``is_surrogate``)."""
        forms = list(forms)
        if any(form in self._by_surrogate for form in forms):
            return False
        return any(form in self._by_reading and form in self._by_original for form in forms)

    def _taken(self, candidate: str) -> bool:
        """Whether ``candidate`` is a value the vault knows, a fake, or how a fake written in escapes reads: a fake
        drawn so would leave a real name in the text, or bring another value back."""
        return candidate in self._by_surrogate or candidate in self._by_original or candidate in self._by_reading

    def _read_as(self, entity: Entity, kept: bool) -> None:
        """How ``entity``'s fake reads, where it is written in escapes and reads otherwise: indexed (``kept``) or
        not."""
        reading = fake_reading(entity)
        if reading is None:
            return
        if kept:
            self._by_reading[reading] = entity
        elif self._by_reading.get(reading) is entity:
            del self._by_reading[reading]

    @property
    def matchers(self) -> Matchers:
        """The detectors of its values and of their fakes, one for the vault (``latet.engine.known``)."""
        found = self._matchers
        if found is None:
            with self._lock:
                if self._matchers is None:
                    self._matchers = ValueMatchers(self)
                found = self._matchers
        return found

    def take_changes(
        self, *, whole: bool = False
    ) -> tuple[int, list[Entity] | None, dict[tuple[str, str], Entity | None]]:
        """For its detectors (``ValueMatchers``, the one reader): in one step under its lock, its version and either
        every entity it holds (the first reading, ``whole``, or more values changed than kept track of) or, for each
        value changed since the last call, its entity now (None: gone). What changes after is in the next call's."""
        with self._lock:
            touched, self._touched = self._touched, {}
            if whole or self._touched_all:
                self._touched_all = False
                return self.version, list(self._by_key.values()), {}
            return self.version, None, {key: self._by_key.get(key) for key in touched}

    def _touch(self, key: tuple[str, str]) -> None:
        """``key``'s entity changed (under the lock): its detectors read it again. Past ``_TOUCHED_KEPT`` values changed
        and not read yet, every value is read again instead."""
        if not self._touched_all:
            self._touched[key] = None
            if len(self._touched) > _TOUCHED_KEPT:
                self._touched_all, self._touched = True, {}

    def forget(self, entity_id: str) -> Entity | None:
        """Drop an entity: its surrogate is no longer restored, and its original no longer known. Its fake's loose keys
        are retired (``_retire_loose``): no new fake takes one, and the fake regrouped is restored as nobody's. Its mark
        goes with it, under the same lock a mark is held under (``mark``): the value met again is no marked one."""
        with self._lock:
            self._unmarked(entity_id)  # held in memory or not
            entity = self._by_id.get(entity_id)
            if entity is None:
                return None
            self._retire_loose(entity)
            self._unindex(entity)
            self._moved()
            return entity

    def learn(self, entity: Entity) -> None:
        """An entity another process kept (another instance of a Latet server): known here from now on, as if it were
        made here. Nothing is saved: the store has it already. It takes the place of what this vault knew under the same
        id (a rule learned elsewhere, a value kept again with another fake), in memory only, so that the next sighting
        finds, masks and restores the new one alone.

        A value it does not know goes through ``on_learn`` first. One refused there (a ``MaskingError``, its words
        naming no value: on a server, its space past its share of the memory) is not learnt and the refusal raised: the
        vault lacks it from then on (``lacking``), and its version moves, so that a text checked clean before is checked
        again."""
        entity = _kept(entity)
        with self._lock:
            known = self._by_id.get(entity.id)
            if known == entity:
                return
            if known is None and self._on_learn is not None:
                try:
                    self._on_learn(entity)
                except MaskingError as refused:
                    self.lacking = str(refused)
                    self._moved()
                    raise
            if known is not None:
                self._retire_loose(known, entity)  # a fake replaced by another process's leaves its entry
            self._swapped(known, entity)
            self._moved()

    def _swapped(self, known: Entity | None, entity: Entity) -> None:
        """``entity`` in every index in place of ``known``, the entity memory holds under its id (None: none), under the
        lock, the version left as it is. The lookups take no lock (a response restored, a text masked in another
        thread): each index goes from the old entity to the new one in one step, so the value is never unknown in
        between. What only the old one still holds (its fake, when the new one has another) goes last."""
        self._touch((entity.etype, entity.original))
        if known is not None:
            self._touch((known.etype, known.original))
        self._marks_read_anew(entity)
        self._keyed((entity.etype, entity.original), entity)
        self._by_surrogate[entity.surrogate] = entity
        self._read_as(entity, True)
        first = self._by_original.get(entity.original)
        if first is None or first is known:  # another type's entity of the same value stays: its sighting was first
            self._by_original[entity.original] = entity
        self._held_in_place(entity)
        if known is not None:
            if self._by_key.get((known.etype, known.original)) is known:
                self._keyed((known.etype, known.original), None)
            if self._by_surrogate.get(known.surrogate) is known:
                del self._by_surrogate[known.surrogate]
            self._read_as(known, False)
            if self._by_original.get(known.original) is known:
                del self._by_original[known.original]

    # --- marks -----------------------------------------------------------------------------------

    def mark(self, ids: Collection[str]) -> list[str]:
        """Mark the entries of ``ids`` as given back to an agent: those it holds and had not marked yet are kept through
        ``on_mark`` first, in one call, then held, under the vault's lock, where the store marked them and the vault
        still holds them. The three steps hold the marks' own lock, which a Forget of both the vault and its store
        holds too (``forgetting``): such a Forget falls wholly before a mark or wholly after it, and a value forgotten,
        then learnt again (the same id), is never marked by a write that began before. A Forget that does not wait
        (another process's) leaves no mark either: the store marks only the entries it has, and the vault drops a mark
        as it forgets (``forget``). Answers the ids of ``ids`` it holds as marked once done, in their order, those
        marked before included; none where its marks are off (``marks_on``). Raises ``MarkFailed`` when the store does
        not answer: no mark is held for any of them. Never called with the vault's lock held, nor from ``on_mark``.
        The readings of the new marks are held (``marks``), then the entries marked (``is_marked``: until then another
        answer that gives back one of them calls this too, and waits for the marks' lock), then the count moved, and
        their automata left to ``compile_marks``. Those memory does not hold are read where a server's vault lets
        entries go (``_marks_unheld``), each marked where it is of a kind that marks: an answer on the event loop
        reads memory alone, and counts such a value as one that marks (``marking``; 0.19.0's security review, Minor
        1). ``MarkFailed`` too where they cannot be read. Every other one asked and not marked is written, also one
        memory lets go of meanwhile (the store marks only the entries it holds), and one the store marked that memory
        no longer holds is read back from the store and marked here too (0.19.0's final review, N1)."""
        if not self.marks_on:
            return []
        asked = list(dict.fromkeys(ids))
        with self._marks_lock:
            with self._lock:
                marking = [entity_id for entity_id in asked if entity_id not in self._marked]
                unheld = [entity_id for entity_id in marking if entity_id not in self._by_id]
                self._marking.update(marking)  # a forget meanwhile takes one out (``_unmarked``)
            try:
                read = _unheld_read(self._marks_unheld, unheld) if unheld else {}
                with self._lock:
                    # One memory did not hold, where the store read it (of a kind that marks); and one it held, also
                    # where a trim let it go during that read: the store's write decides whether its entry is there.
                    # One forgotten meanwhile is no longer being marked.
                    unread = set(unheld).difference(read)
                    new = [entity_id for entity_id in marking if entity_id in self._marking and entity_id not in unread]
                if new:
                    self._marks_written_and_held(new, read)
            finally:
                with self._lock:
                    self._marking.difference_update(marking)
            return [entity_id for entity_id in asked if entity_id in self._marked]

    def _marks_written_and_held(self, new: list[str], read: Mapping[str, Entity]) -> None:
        """``mark``'s write of ``new`` and its hold, under the marks' own lock, ``new`` among those being marked
        (``_marking``); ``read``, those of them memory did not hold, as the store holds them (``_marks_unheld``)."""
        # Off the vault's lock: masking goes on while the store writes (a server's is a network away).
        written = set(new) if self._on_mark is None else _marks_written(self._on_mark, new)
        asked_back: set[str] = set()
        while True:
            with self._lock:
                # One the store marked that memory let go of since (a server's trim, its conversation's hold lapsed),
                # neither read before nor forgotten meanwhile: read back from the store, once, to be held here too.
                back = [
                    entity_id
                    for entity_id in new
                    if entity_id in written
                    and entity_id not in self._by_id
                    and entity_id not in read
                    and entity_id not in asked_back
                    and entity_id in self._marking
                ]
                if not back:
                    # Those of one write by their ids, as the stores read them again (``load_marks``,
                    # ``marks_since``): of several entries of one number, the one found first is the same here, after a
                    # restart and on another instance. One forgotten meanwhile is no longer being marked.
                    added = sorted(
                        entity_id
                        for entity_id in new
                        if entity_id in written
                        and (entity_id in self._by_id or entity_id in read)
                        and entity_id in self._marking
                        and entity_id not in self._marked
                    )
                    held = {
                        entity_id: entity if (entity := self._by_id.get(entity_id)) is not None else read[entity_id]
                        for entity_id in added
                    }
                    every = all(entity_id in self._marked or entity_id in held for entity_id in written)
                    break
            asked_back.update(back)
            read = {**read, **_unheld_read(self._marks_unheld, back)}
        if held:  # its phrases found by ``str.find`` until ``compile_marks``, off the answer's path
            self._marks_read([found for entity in held.values() if (found := marked(entity)) is not None])
        if added:
            with self._lock:
                # Marked once their readings are held, those forgotten meanwhile left out; one read anew meanwhile
                # (another process's version of it, a fake drawn again) read again now that it is marked.
                now = [entity_id for entity_id in added if entity_id in self._marking]
                self._marked.update(now)
                for entity_id in now:
                    entity = self._by_id.get(entity_id)
                    if entity is not None and entity is not held[entity_id]:
                        self._marks_read_anew(entity)
                self.marks_count += 1  # last: once their readings are held and they are marked (``marks_count``)
        self._marks_held(every)

    def _marks_held(self, every: bool) -> None:
        """After ``mark``'s write and hold, under the marks' own lock: ``every``, whether it holds each entry the store
        marked (one let go of from memory meanwhile is marked there and not here). A server's vault keeps the count
        it committed only then (``StoredVault``); here, nothing."""

    @contextlib.contextmanager
    def forgetting(self, *, then_compile: bool = True) -> Iterator[None]:
        """While it is open, no mark is checked, written or held (``mark``): a Forget of values from this vault and from
        its store, both done inside it (``Runtime.forget``), falls wholly before a mark or wholly after it. A mark held
        before goes with the entry, from memory (``forget``) and from the store; the same value learnt again after it
        is no marked one. Entered before the vault's lock, never while it is held, nor from ``on_mark``: ``mark`` holds
        it while it takes the vault's lock and calls ``on_mark``. At its end the readings of the marked entries it
        forgot go, then the parts of the automata that held one of their terms are compiled again (``compile_marks``),
        after the marks' lock, so that a mark does not wait for it: every Forget runs on a thread of its own
        (``Runtime.forget``, ``forget_all``, a space's ``_forget``), never on the event loop. ``then_compile`` False:
        the compile is left to the caller, which runs it once its own lock is let go of (``Runtime.forget``: a save of
        the settings waits for the runtime's lock, never for the parts compiled again)."""
        with self._marks_lock:
            with self._lock:
                self._forgetting += 1
            try:
                yield
            finally:
                with self._lock:
                    self._forgetting -= 1
                    if not self._forgetting:
                        self._marks_dropped()
        if then_compile:
            self.compile_marks()

    @contextlib.contextmanager
    def between_forgets(self) -> Iterator[None]:
        """While it is open, no Forget (``forgetting``) is half done, out of memory and not yet of the store: each has
        ended before it, or begins after it. Entered as ``forgetting`` is, and never on the event loop: it waits for
        one under way. Nothing is looked up inside it, only kept (``intern``): a server's vault makes its memory current
        before a lookup (``StoredVault.refresh``), its marks too (``marks_caught_up``), which takes this lock again."""
        with self._marks_lock:
            yield

    def is_marked(self, entity_id: str) -> bool:
        """Whether the entry of ``entity_id`` is marked as given back to an agent (``mark``). Read with no lock, as the
        other lookups are."""
        return entity_id in self._marked

    def marks_caught_up(self, since: Callable[[int], tuple[int, list[str], bool]]) -> int:
        """The marks another process committed past the count this vault read them up to (``marks_read``), read
        through ``since`` (a server's store's ``marks_since``) and held, an entry out of memory too: a mark names an
        entry the store holds, and one this vault learns later is marked already. Answered whole (a forget elsewhere
        took its entry's mark with it, or none was read yet), they are its marks from then on, every other one
        dropped. Under the marks' own lock, which ``mark`` and a Forget of the vault and its store (``forgetting``)
        hold too: none of them falls between the read and the hold, so that a mark read before a Forget here is
        dropped by it, never held after it. A forget that holds no lock of the marks (a value put out by one learnt,
        ``spaces._learned``) is remembered while they are read (``_unmarked``): no mark of its entry is held then, nor
        when the same value was learnt again meanwhile, under the same id. Whether the vault holds an entry is not
        asked: a mark of one not learnt yet, or out of memory, would be lost once its count was read past it.
        ``marks_count`` moves when its marks changed. The count read, up to which it holds every mark (``marks_read``).
        Raises what ``since`` raises, holding nothing new: a mark that cannot be read refuses the request, as a vault
        that cannot be read does. Where its marks are off (``marks_on``), nothing is read. Never called with the vault's
        lock held, nor from ``on_mark``."""
        if not self.marks_on:
            return self.marks_read
        with self._marks_lock:
            with self._lock:
                self._unmarked_while = set()
            try:
                return self._marks_read_and_held(since)
            finally:
                with self._lock:
                    self._unmarked_while = None

    def _marks_read_and_held(self, since: Callable[[int], tuple[int, list[str], bool]]) -> int:
        """``marks_caught_up``'s, under the marks' own lock: those of an entry forgotten while they were read
        (``_unmarked_while``) are not held. Its snapshot may be older than the forget, which runs with no hold of the
        marks' lock where it cannot wait for a store (``spaces._learned``, on the event loop too): the mark it read went
        with the entry, also when the same value was learnt again since, under the same id. The count it read up to is
        then not kept (``marks_read`` stays where it was): such a value marked again elsewhere within the read is read
        again at the next refresh, never passed by its count (carried 112)."""
        count, ids, whole = since(self.marks_read)
        # The readings of those it holds none of, off the vault's lock (a server's vault reads those out of memory from
        # its store, letting them go after): a mark whose reading cannot be read refuses the request, holding nothing.
        known = self.marks
        readings = self._marks_readings([entity_id for entity_id in dict.fromkeys(ids) if entity_id not in known])
        with self._lock:
            gone = self._unmarked_while or set()
            passed = not gone.isdisjoint(ids)  # a mark read of an entry forgotten meanwhile: not held, read again
            ids = [entity_id for entity_id in ids if entity_id not in gone]
            held = set(ids) if whole else self._marked
            new = [entity_id for entity_id in ids if entity_id not in self._marked]
            marks = self.marks
            dropped = [entity_id for entity_id in marks if entity_id not in held] if whole else []
            if dropped:
                marks = marks.minus(dropped)
            fresh = set(new)
            kept = [found for found in readings if found.entity_id in held or found.entity_id in fresh]  # read above
            self.marks = marks.plus(kept)
            # Marked once their readings are held (``mark``'s order: a lookup takes no lock).
            if whole:
                moved = held != self._marked
                if moved:
                    self._marked = held  # in one step: the lookups read it with no lock
            else:
                moved = bool(new)
                self._marked.update(new)
            if moved or dropped or kept:
                self.marks_count += 1  # last: once the marks it names are held (``marks_count``)
            if not passed:
                self.marks_read = max(self.marks_read, count)
            read = self.marks_read
        if self.marks.pending >= PENDING_MOST:
            self.compile_marks()  # another instance's many: a bounded compile, few are found by ``str.find`` meanwhile
        return read

    def _unmarked(self, entity_id: str) -> None:
        """Under the vault's lock: the mark of ``entity_id`` dropped as its entry is forgotten (``forget``), and the id
        remembered while the marks are read (``marks_caught_up``), so that a mark read before the forget is not held
        after it."""
        if self._unmarked_while is not None:
            self._unmarked_while.add(entity_id)
        self._marking.discard(entity_id)  # a mark being written for it is not held (``mark``)
        moved = entity_id in self._marked
        self._marked.discard(entity_id)
        if entity_id in self.marks:
            self._marks_out.append(entity_id)
            if not self._forgetting:
                self._marks_dropped()  # its reading dropped, then the count moved (``marks_count``)
                return
        if moved:  # in a Forget of many its reading is still held: the count moves again once it is dropped
            self.marks_count += 1

    def _marks_dropped(self) -> None:
        """Under the vault's lock: the readings of the marked entries forgotten (``_unmarked``) out of ``marks``, in one
        step."""
        if self._marks_out:
            self.marks = self.marks.minus(self._marks_out)
            self._marks_out = []
            self.marks_count += 1  # once the readings are dropped: at a forget, or at the end of a Forget of many

    def _marks_unheld(self, ids: list[str]) -> dict[str, Entity]:
        """``mark``'s entries of ``ids``, none in memory, read where memory does not hold every entry (``StoredVault``),
        those of a kind that marks (``marks.marked``): none here, where memory holds every entry, and one it does not
        hold is forgotten."""
        return {}

    def _marks_readings(self, ids: Sequence[str]) -> list[Marked]:
        """The readings of the entries of ``ids`` (``marks.marked``), from memory: a server's vault reads those it
        holds out of memory from its store (``StoredVault``). One of a kind never marked has none."""
        found = []
        for entity_id in ids:
            entity = self._by_id.get(entity_id)
            if entity is not None and (reading := marked(entity)) is not None:
                found.append(reading)
        return found

    def _marks_read(self, readings: list[Marked]) -> None:
        """``readings`` of entries being marked (``mark``), made off the vault's lock, held in ``marks`` under it:
        those of entries no longer being marked meanwhile (a forget that does not wait for the marks' lock) left out."""
        base = self.marks
        made = base.plus(readings)
        with self._lock:
            if self.marks is not base:
                made = self.marks.plus(readings)
            self.marks = made.minus([found.entity_id for found in readings if found.entity_id not in self._marking])

    def compile_marks(self) -> None:
        """The automata of ``marks`` compiled (``Marks.compiled``: the terms waiting for a part, and the parts that hold
        a term of an entry gone) off the vault's lock and with no lock of the marks, held where nothing changed them
        meanwhile, else made again on them as they are now, ``COMPILE_TRIES`` times at most: a mark, a Forget that
        does not wait or another instance's marks read during the compile would otherwise leave a forgotten value's
        term in a part until another compile. A term not compiled is found all the same (``str.find``). Off the
        answer's path: on the marks' thread after an answer goes on (``Mediator.compile_marks``), at the end of a Forget
        (``forgetting``), at the start, and where a reading of another instance's marks leaves more than
        ``PENDING_MOST`` terms waiting. Never on the event loop: a compile holds the GIL. One with nothing to do reads
        nothing."""
        for _ in range(COMPILE_TRIES):
            base = self.marks
            made = base.compiled(self._marks_extra_most())
            if made is base:
                return
            with self._lock:
                if self.marks is base:
                    self.marks = made
                    return

    def _marks_extra_most(self) -> int | None:
        """What the automata of its marks may take past RE2's ordinary budget (``Marks.compiled``): no bound on a
        computer, the memory its person's own; a server's vault bounds it (``StoredVault``)."""
        return None

    def _marks_read_anew(self, entity: Entity) -> None:
        """Under the lock: a marked entry in memory anew (another process's version of it, a fake drawn again, one
        marked before this vault held it) read again where its reading changed (``marks.marked``), the count moved
        then."""
        if entity.id not in self._marked:
            return
        reading = marked(entity)
        if reading is None:
            if entity.id not in self.marks:
                return
            self.marks = self.marks.minus([entity.id])
        elif reading != self.marks.get(entity.id):
            self.marks = self.marks.plus([reading])  # one marked before this vault held its entry: held now
        else:
            return
        self.marks_count += 1  # once the reading is held (``marks_count``)

    # --- loose keys ------------------------------------------------------------------------------

    def loose_claims(self, key: str) -> LooseClaims:
        """Who claims the loose key ``key`` (``loose.loose_key``, a phone's ``loose.national_key``): the fakes of
        ``LOOSE_TYPES`` whose key it is, each with its kind; whether it is a key of a value the vault knows, or of a
        fake that left its entry (``_retire_loose``)."""
        index = self._loose()
        fakes = index.fakes.get(key, ())
        taken, retired = key in index.values, key in self._retired_loose
        if not fakes and not taken and not retired:
            return NO_CLAIMS
        return LooseClaims(tuple((entity, kind) for entity, kind, _ in fakes), taken, retired)

    def loose_judged(
        self, keys: Collection[str], fakes: Collection[str], judged: Collection[str] = ()
    ) -> tuple[dict[str, LooseClaims], frozenset[str]] | None:
        """What a conversation's loose fakes are judged by (``Engine.judge_loose``, plan 2's Task 9a), over the whole
        vault: the claims of each of ``keys`` (``loose_claims``), and those of ``fakes`` (fakes as written) that are
        retired as written (``retired_as_written``); None where it cannot answer whole, and then no loose form is
        safe. ``judged``: those of ``keys`` asked whole before in this process, which a vault that keeps most of its
        values elsewhere asks its store again only where a value may have taken one since (``engine.stored``). Here
        memory's, which holds every value: at any time, on the event loop too."""
        return {key: self.loose_claims(key) for key in keys}, frozenset(f for f in fakes if self.retired_as_written(f))

    def fake_part(self, word: str) -> bool:
        """Whether ``word``, whatever its case, is a word of a person's fake of ``loose.PART_SHORTEST`` letters or more
        (`Luca` of `Luca Ferri`), which a model may write alone."""
        return word.casefold() in self._loose().parts

    def text_words(self, text: str) -> tuple[tuple[int, int, str], ...]:
        """The words of ``text`` a part of a person's fake may be, each with where it is (``guard.name_words``), which
        a check reads (``guard.leftovers``, ``guard.clear_words``): here read at each ask. A vault that reads a call's
        texts for its store first keeps them with the call (``engine.stored.StoredVault``): each text's are read once,
        and a text nothing was restored in is the very text its loose read read."""
        from latet.engine.guard import name_words  # the guard reads a vault: asked for here, never at import

        return name_words(text)

    def restored_from(self, text: str, restored: Restored) -> None:
        """``restored`` was made of ``text`` by a check (``Engine.unmask_checked``), which reads it next: here nothing
        is kept, each text being read at each ask. A vault that keeps a call's texts read (``engine.stored``) reads the
        restored text's words and windows again only around its replacements."""

    def covered(self, text: str) -> bool:
        """Whether ``loose_claims`` and ``fake_part`` answer for every loose key and word of ``text``: here always, as
        every value is in memory. A vault that keeps most of its values elsewhere (``engine.stored.StoredVault``)
        answers for each text by itself, and for its whole call at once:

        - by text: no for a text its call never asked for, one it may not ask its store about, or one at or after the
          text where the call's share of loose keys ran out (its windows cut, or their lookup past its bounds); a text
          read whole before that stays covered;
        - by call: no for every text once the call's lookups of the exact restore read past their bounds or dropped
          windows, once a lookup of loose keys, words or runs went unanswered or ran out (``retired_as_written``), or
          while the store's loose keys are not all made. These count for the lookups made later in the same call too
          (``Masker.known_in`` of a run, ``retired_as_written``): asked again after them, it answers no once they ran
          out (``Engine.unmask_checked``'s ``admit``, Ruling R18).

        "The call" is one attempt: a retry after a refresh found the store changed (the applications API's second
        attempt, ``StoredVault.refresh(anew=True)``, Ruling R31) reads its texts again with a budget of its own, and
        answers by what that attempt read alone."""
        return True

    def loose_windows(self, text: str) -> list[Window]:
        """The windows of ``text`` (``loose.windows``: those that may be a key, an ASCII digit in each) whose keys
        ``loose_claims`` is asked for: here every one. A vault that asks its store for them bounds them by its call's
        budget (``engine.stored.StoredVault``), so that a text of millions of windows costs no more than the budget
        allows, and says such a text not ``covered``."""
        return windows(text)

    def retired_as_written(self, run: str) -> bool:
        """Whether ``run``, as written, is a fake retired before loose keys were kept, whose loose keys were never
        retired with it (design §1, "Fakes retired before the migration"): a loose match on such a run is never
        restored (``Engine.unmask_checked``). Never here: this vault holds no fake retired before then, and retires
        the loose keys of every fake it forgets (``_retire_loose``). A server's vault reads the strings its store
        retired (``engine.stored.StoredVault``), and answers True where it cannot tell (its store could not be read, or
        the call's lookups ran out): a run it cannot clear is never restored."""
        return False

    def _loose_taken(self, etype: str, original: str, candidate: str) -> bool:
        """Whether ``candidate``, a fake drawn for ``original`` (each as it reads), shares a loose key with a value the
        vault knows (``original`` too), a fake it forgot, or another value's fake: a model that regrouped it would
        bring back another value, or read a real one. A fake of the same value in another layout (`333 123 4567` and
        `3331234567`, their loose keys equal) has the same digits by construction (``_seed``), and is no other
        value's. For the kinds of ``LOOSE_TYPES`` alone. A vault that keeps most of its values elsewhere asks its
        store (``engine.stored.StoredVault``)."""
        if etype not in LOOSE_TYPES:
            return False
        own = {key for key, _ in loose_keys(etype, original, self.phone_regions)}
        value = loose_key(original)
        index = self._loose()
        for key, _ in loose_keys(etype, candidate, self.phone_regions):
            if key in own or key in index.values or key in self._retired_loose:
                return True
            # Another value's fake has it; two values of no key of their own (no ASCII digit) are never one.
            if any(other != value or not value for _, _, other in index.fakes.get(key, ())):
                return True
        return False

    def _loose(self) -> _LooseIndex:
        """What ``loose_claims`` and ``fake_part`` read: made from every entity the first time it is read (and again
        if its phones' regions changed since), then kept current in place as entities join and leave the vault
        (``_keyed``), never made again by a draw."""
        index = self._loose_index
        if index is not None and index.regions == self.phone_regions:
            return index
        with self._lock:
            index = self._loose_index
            if index is None or index.regions != self.phone_regions:
                index = _LooseIndex(tuple(self.phone_regions))
                for entity in self._by_key.values():
                    index.add(entity)
                self._loose_index = index
            return index

    def _retire_loose(self, entity: Entity, kept: Entity | None = None) -> None:
        """The loose keys of ``entity``'s fake, which leaves its entry (forgotten here or by another process, drawn
        anew, replaced by another process's), retired for the life of the process (under the lock); but those of the
        fake ``kept`` in its place, which stay the entry's."""
        if entity.etype not in LOOSE_TYPES:
            return
        keys = {key for key, _ in loose_keys(entity.etype, as_read(entity)[0], self.phone_regions)}
        if kept is not None:
            keys -= {key for key, _ in loose_keys(kept.etype, as_read(kept)[0], self.phone_regions)}
        self._retired(keys)

    def _retired(self, keys: set[str]) -> None:
        """``keys``, the loose keys of a fake that left its entry, retired in memory (under the lock): for the life of
        the process here. A vault whose store keeps them retired keeps the newest alone (``engine.stored``)."""
        self._retired_loose.update(keys)

    def start_afresh(self) -> None:
        """The vault, emptied of every value (``forget``), as a new one: the loose keys of the fakes it forgot let go,
        so that a value met again gets the fake it got first. Only for a vault emptied together with every text that
        held its fakes, where no model can write an old fake back (the tutorial's Start over: its history emptied, a
        new conversation, the pretend model made new); refused while it holds a value. An API key's vault, whose store
        keeps them for every instance, refuses (``engine.stored.StoredVault``)."""
        with self._lock:
            if self._by_key:
                raise MaskingError("the vault still holds values: forget them first")
            self._retired_loose.clear()

    # --- interning -------------------------------------------------------------------------------

    def intern(
        self,
        etype: str,
        eclass: EntityClass,
        original: str,
        context: str = "",
        rule: str | None = None,
        generate: Callable[[str, Drbg], str] | None = None,
        reads: str | None = None,
    ) -> Entity:
        """The entity for ``original``, creating it (and its surrogate) on first sight.

        ``context`` is the text being masked: a candidate surrogate that already occurs in it would
        make the restore ambiguous, so it is rejected. ``rule`` is the detector rule that found it,
        kept for the dashboard (like the type, the first sighting's wins), as it is kept in clear
        (``modules.kept``: a field's name in it, which can be a value, is named by its kind). ``generate``
        makes the fake for a type of the user's own recognizers (it follows the rule's shape and checksum).
        A candidate that holds ``original``, whatever the case, is rejected as one equal to it (``_shows``).
        ``reads``: what ``original`` reads, where it is written in escapes (`Niccol%C3%B2%20Ferri`): the fake is drawn
        from it (a name for a name, an address for an address), and written in the escapes ``original`` is written
        in where they are part of the syntax (``escapes.written_like``), so that a URL stays one.
        """
        rule = kept(rule)
        with self._lock:
            # One surrogate per value: the type of its first sighting wins, so a value detected
            # as two types (an ASSIGNED_SECRET here, a PASSWORD there) is masked the same everywhere.
            found = self._by_original.get(original)
            if found is not None:
                if found.rule is None and rule and rule not in AGAIN:
                    found = self._learn_rule(found, rule)
                return found
            reads = reads if reads is not None and reads != original else None
            domain_surrogate = self._domain_fake(etype, reads or original, context, rule)
            whole = restored_whole(etype, eclass)
            refused = 0  # fakes the store refused: another process's
            for counter, drawn in self._draws(etype, eclass, original, domain_surrogate, generate, reads):
                candidate = self._accepted(etype, drawn, original, reads, context, whole)
                if candidate is None:
                    continue
                entity = Entity(
                    id=self.entity_id(etype, original),
                    etype=etype,
                    eclass=eclass,
                    original=original,
                    surrogate=candidate,
                    counter=counter,
                    created=time.time(),
                    rule=rule,
                    decoded=reads is not None,
                )
                if self._on_insert is not None:
                    try:
                        first = self._on_insert(entity)
                    except FakeTaken:
                        refused += 1  # another process gave this fake to another value: the next counter
                        if refused >= _REFUSED_MOST:
                            break
                        continue
                    if first is not None:
                        entity = first  # the same value, kept first by another process
                self._index(entity)
                return entity
            raise MaskingError(f"no collision-free surrogate for a {etype}")

    def _domain_fake(self, etype: str, value: str, context: str, rule: str | None) -> str | None:
        """The fake of an e-mail address's domain, which the address's fake keeps; None for another type, and for a
        public provider's domain, which stays as it is."""
        if etype != "EMAIL":
            return None
        domain = email_domain(value)
        if not domain or domain.lower() in PUBLIC_MAIL_DOMAINS:
            return None
        return self.intern("DOMAIN", EntityClass.PII, domain.lower(), context, rule).surrogate

    def _accepted(
        self, etype: str, candidate: str, original: str, reads: str | None, context: str, whole: bool
    ) -> str | None:
        """``candidate``, drawn for ``original`` (from what it reads, ``reads``, where it is written in escapes), as it
        is kept: written in the escapes ``original`` is written in; None where it is refused, as one that shows the
        value, one the vault knows (a value's or a fake's), one in the text (``context``), or one whose loose keys are
        taken."""
        loose = (original, candidate)  # the value and the fake as they read, for ``_loose_taken``
        if reads is not None:
            # As it reads, the fake is none of the values the vault knows nor of their fakes, nor in the text, as any
            # fake is none: the model would read a real name, or write one that comes back as another value (the
            # reviewer named in the same text as the fake reads).
            if _shows(candidate, reads) or self._taken(candidate) or (context and _occurs(candidate, context, whole)):
                return None
            loose = (reads, candidate)
            candidate = written_like(candidate, original, reads)
        if (
            _shows(candidate, original)
            or self._taken(candidate)
            or (context and _occurs(candidate, context, whole))
            or self._loose_taken(etype, *loose)
        ):
            return None
        return candidate

    def _redraw(self, entity: Entity, keep: Callable[[Entity, Entity], Entity | None]) -> None:
        """``entity``, whose fake shows its value, given the fake its value gets now, as ``intern`` draws it (a fake
        shown by none of the vault's strings, a value's or a fake's, nor showing its own), kept by ``keep`` in place of
        the old one: None when kept so, or the entry as another process changed it first, used in its place; FakeTaken
        when the store knows that fake already, and the next counter is tried; EntryGone when another process forgot
        the value meanwhile, and the vault forgets it too. Its id stays (the same value), so that the texts and the
        history that name it find it again. When no fake can be drawn, the old one stays, and the log says so by the
        entry's id."""
        etype, eclass, original = entity.etype, entity.eclass, entity.original
        _, value = as_read(entity)
        reads = value if value != original else None
        domain_surrogate = self._domain_fake(etype, reads or original, "", entity.rule)
        refused = 0
        for counter, candidate in self._draws(etype, eclass, original, domain_surrogate, None, reads):
            fake = self._accepted(etype, candidate, original, reads, "", whole=False)  # no text: nothing occurs in it
            if fake is None:
                continue
            drawn = replace(entity, surrogate=fake, counter=counter)
            try:
                kept = keep(entity, drawn)
            except FakeTaken:
                refused += 1  # another process gave this fake to another value: the next counter
                if refused >= _REFUSED_MOST:
                    break
                continue
            except EntryGone:
                self._retire_loose(entity)
                self._unindex(entity)  # forgotten by another process: known here no more
                return
            new = kept if kept is not None else drawn
            self._retire_loose(entity, new)  # the old fake leaves its entry
            self._unindex(entity)
            self._index(new)
            return
        log.warning("vault entry %s keeps a fake that shows its value: no other could be drawn", entity.id)

    def _learn_rule(self, entity: Entity, rule: str) -> Entity:
        """A value from a vault older than the rules: keep the rule it is found by now.

        The version stays: what is masked and restored does not change, only what the dashboard says.
        """
        updated = replace(entity, rule=rule)
        if self._by_key.get((entity.etype, entity.original)) is entity:
            self._keyed((entity.etype, entity.original), updated)
        if self._by_surrogate.get(entity.surrogate) is entity:
            self._by_surrogate[entity.surrogate] = updated
        if (reading := fake_reading(entity)) is not None and self._by_reading.get(reading) is entity:
            self._by_reading[reading] = updated
        if self._by_original.get(entity.original) is entity:
            self._by_original[entity.original] = updated
        self._held_in_place(updated)
        if self._on_rule is not None:
            self._on_rule(updated)
        return updated

    def _draws(
        self,
        etype: str,
        eclass: EntityClass,
        original: str,
        domain_surrogate: str | None,
        generate: Callable[[str, Drbg], str] | None,
        reads: str | None = None,
    ) -> Iterator[tuple[int, str]]:
        """The fakes ``original`` may get, in the order they are tried, each with the counter it is kept with:
        ``_MAX_ATTEMPTS`` of each of its forms, the first the one Latet always drew (counters 0 to 15: a value that
        finds a free fake there gets the fake it always got), then the wider ones, so that a vault never runs out of
        fakes while a wider form has one. A value of a structure whose shape has no free fake left (hundreds of 3-digit
        ids in one output) gets a longer one, a character at a time. Words drawn from lists (names, companies, towns)
        go through each wider form of their generator (``generators.WIDER``), then the value's own shape, as a value no
        generator can fake gets. An IPv4 address goes to the benchmarking block too, then to every address of its
        blocks in turn (``every_ip``). A recognizer of yours (``generate``) has its one form."""

        def draw(counter: int, grow: int = 0, wide: int = 0) -> str:
            return self._generate(etype, eclass, original, counter, domain_surrogate, generate, grow, reads, wide)

        if self.chosen is not None and generate is None and reads is None:
            first = self.chosen(etype, original, domain_surrogate)
            if first is not None:
                yield 0, first  # then the drawn ones, from the first counter, as without it

        if eclass == EntityClass.STRUCT:
            for grow in range(_MAX_GROWTH + 1):
                for counter in range(_MAX_ATTEMPTS):
                    yield counter, draw(counter, grow)
            return
        drawn = reads if reads is not None else original
        mine = generate is None
        company = etype not in GENERATORS and eclass == EntityClass.CUSTOM and drawn.replace(" ", "").isalpha()
        words = mine and (etype in WIDER or company)
        ip = mine and etype == "IP_ADDRESS"
        forms = WIDER.get(etype, WIDER["COMPANY"]) if words else 1 if ip else 0
        counter = 0
        for wide in range(forms + 1):
            for _ in range(_MAX_ATTEMPTS):
                yield counter, draw(counter, wide=wide)
                counter += 1
        if words:
            for _ in range(_MAX_ATTEMPTS):
                yield counter, shape(drawn, Drbg(self._k_sur, self._seed(etype, original, counter) + b"\x00shape"))
                counter += 1
        elif ip:
            for address in every_ip(drawn, Drbg(self._k_sur, self._seed(etype, original, counter))):
                yield counter, address
                counter += 1

    def _seed(self, etype: str, original: str, counter: int) -> bytes:
        """What the fake of ``original`` (as written) is drawn from at ``counter``, in the vault's generation
        (``_generation``): the first, 0, adds nothing, so that every fake drawn before generations were is drawn
        again as it was."""
        value = normalize(etype, original)
        if len(value) > SEED_LONGEST:  # its digest: the generator hashes the seed again for every 32 bytes it draws
            value = "sha256:" + hashlib.sha256(value.encode()).hexdigest()
        generation = self._generation()
        if generation:
            return f"{etype}\x00{value}\x00{counter}\x00generation\x00{generation}".encode()
        return f"{etype}\x00{value}\x00{counter}".encode()

    def _generation(self) -> int:
        """The generation the vault draws its new fakes in: 0 here. An API key's vault draws in its store's, which each
        forget of values by themselves moves (``engine.stored.StoredVault``, Task 11b), so that a value forgotten and
        met again gets a new fake, not the one the texts masked before hold."""
        return 0

    def _generate(
        self,
        etype: str,
        eclass: EntityClass,
        original: str,
        counter: int,
        domain_surrogate: str | None,
        generate: Callable[[str, Drbg], str] | None = None,
        grow: int = 0,
        reads: str | None = None,
        wide: int = 0,
    ) -> str:
        """A fake for ``original``, drawn from it, or from what it reads (``reads``) where it is written in escapes (the
        seed is the value as written: each written form has a fake of its own), in its generator's form ``wide``
        (``_draws``)."""
        seed = self._seed(etype, original, counter)
        original = reads if reads is not None else original
        if grow:  # the shape of a value of a structure, `grow` characters longer: its last one again
            return gen_data(original + original[-1] * grow, Drbg(self._k_sur, seed + f"\x00grow{grow}".encode()))
        rng = Drbg(self._k_sur, seed)
        generator = generate or GENERATORS.get(etype)
        if etype == "EMAIL":
            domain_of = (lambda _d: domain_surrogate) if domain_surrogate else None
            generator = partial(gen_email, domain_surrogate=domain_of, wide=wide)
        elif wide and generate is None and etype in WIDE:
            generator = _in_form(WIDE[etype], wide)
        if generator is not None:
            try:
                return generator(original, rng)
            except (ValueError, IndexError):  # no fake of its kind (every name would show it)
                drawn = secret_shape if eclass == EntityClass.SECRET else shape  # a secret's: of its runs' kinds
                return drawn(original, Drbg(self._k_sur, seed + b"\x00shape"))
        if eclass == EntityClass.STRUCT:
            return gen_data(original, rng)
        if eclass == EntityClass.SECRET:
            if len(original) < SECRET_FAKE_SHORTEST:  # 0.10.2: a fake no id or number holds by chance
                return gen_short_secret(original, rng)
            return secret_shape(original, rng) if etype in _SHAPE_SECRETS else gen_secret(original, rng, etype)
        if eclass == EntityClass.CUSTOM and original.replace(" ", "").isalpha():
            try:
                return gen_company(original, rng, wide)
            except IndexError:  # every company's word would show it
                return shape(original, Drbg(self._k_sur, seed + b"\x00shape"))
        return shape(original, rng)

    def _keyed(self, key: tuple[str, str], entity: Entity | None) -> None:
        """``key``'s entity set in its place (None: taken out), counted in ``chars`` (under the lock)."""
        old = self._by_key.get(key)
        if old is not None:
            self.chars -= value_chars(old)
        if entity is None:
            self._by_key.pop(key, None)
        else:
            self._by_key[key] = entity
            self.chars += value_chars(entity)
        index = self._loose_index
        if index is not None and old is not entity:  # kept current in place: the new one first, then the old one out
            if entity is not None:
                index.add(entity)
            if old is not None:
                index.remove(old)

    def _index(self, entity: Entity) -> None:
        self._place(entity)
        self._moved()

    def _place(self, entity: Entity) -> None:
        """``entity`` in every index (under the lock), the version left as it is: ``_index`` moves it."""
        self._touch((entity.etype, entity.original))
        self._keyed((entity.etype, entity.original), entity)
        self._by_surrogate[entity.surrogate] = entity
        self._read_as(entity, True)
        self._by_original.setdefault(entity.original, entity)
        self._held_in_place(entity)
        self._marks_read_anew(entity)

    def _held_in_place(self, entity: Entity) -> None:
        """``entity`` in memory under its id (under the lock); ``swaps`` moved after, where it replaced another."""
        before = self._by_id.get(entity.id)
        self._by_id[entity.id] = entity
        if before is not None and before is not entity:
            self.swaps += 1

    def _moved(self) -> None:
        """The version moved (under the lock), and ``on_change`` told."""
        self.version += 1
        if self.on_change is not None:
            self.on_change()

    def _unindex(self, entity: Entity) -> None:
        """Take an entity out of every index, in memory only: nothing reaches the store."""
        self._touch((entity.etype, entity.original))
        if self._by_id.pop(entity.id, None) is not None:
            self.swaps += 1  # after: a reading that saw it held counts it moved
        self._keyed((entity.etype, entity.original), None)
        if self._by_surrogate.get(entity.surrogate) is entity:
            del self._by_surrogate[entity.surrogate]
        self._read_as(entity, False)
        if self._by_original.get(entity.original) is entity:
            del self._by_original[entity.original]
