"""Restoring originals in responses: streaming event rewriters and static body restorers.

Events that need no change are forwarded as their exact bytes by the transport. Thinking and
reasoning content is never touched. Every completed model block is remembered (restored text →
masked bytes) so the history the client sends back maps to exactly what the model produced.
"""

from __future__ import annotations

import bisect
import copy
import hashlib
import json
import logging
import re
from collections import Counter
from collections.abc import Callable, Container, Iterable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from latet.engine import json_numbers, wellformed
from latet.engine.guard import ConversationScope, Place, conversation_leftovers, light
from latet.engine.json_numbers import comes_back, fake_numbers, number_fake, plain, puts_back, shared_numbers
from latet.engine.loose import number_key, number_value, shifted
from latet.engine.marks import mark_kind
from latet.engine.pipeline import Session, conversation_numbers
from latet.engine.rehydrate import Refusal, Restore, Restored, StreamRehydrator, Tries
from latet.engine.stored import on_a_loop
from latet.engine.vault import Entity, Vault, as_read
from latet.protocols import sse
from latet.protocols.base import STRING, is_number, json_number

log = logging.getLogger(__name__)


class _BufferBudget:
    """One stream's held JSON input and metadata, with headroom for reconstruction and wire serialization."""

    def __init__(self) -> None:
        self.limit = sse.MAX_DECODED
        self.held = 0
        self.reconstructed = 0

    def check(self, extra: int = 0) -> None:
        if self.held + extra > self.limit:
            raise sse.too_large(self.limit)

    def keep(self, size: int) -> None:
        self.check(size)
        self.held += size

    def release(self, size: int) -> None:
        self.held -= size

    def keep_reconstructed(self, size: int) -> None:
        self.keep(size)
        self.reconstructed += size

    def release_reconstructed(self) -> None:
        self.release(self.reconstructed)
        self.reconstructed = 0


def _quoted_size(text: str) -> int:
    """UTF-8 bytes of a compact JSON string, without constructing its escaped representation."""
    total = 2
    for char in text:
        number = ord(char)
        total += (
            2
            if char in '\\"\b\f\n\r\t'
            else 6
            if number < 32
            else 1
            if number < 128
            else 2
            if number < 2048
            else 3
            if number < 65536
            else 4
        )
    return total


def _utf8_size(text: str) -> int:
    """A candidate replacement can itself exceed the budget: do not encode a copy before admission."""
    if text.isascii():
        return len(text)
    return sum(1 if ord(char) < 128 else 2 if ord(char) < 2048 else 3 if ord(char) < 65536 else 4 for char in text)


def _unfinished() -> sse.ResponseError:
    return sse.ResponseError("the provider's tool arguments did not finish as a JSON document")


def _json_size(value: Any) -> int:
    """Size of compact UTF-8 JSON before asking the encoder to construct it."""
    if isinstance(value, str):
        return _quoted_size(value)
    if isinstance(value, dict):
        return 2 + max(0, len(value) - 1) + sum(_quoted_size(key) + 1 + _json_size(part) for key, part in value.items())
    if isinstance(value, list):
        return 2 + max(0, len(value) - 1) + sum(_json_size(part) for part in value)
    return len(json.dumps(value).encode("utf-8"))


def _json_bound(value: Any) -> int:
    """At least ``_json_size(value)``, found by walking its nodes and none of its characters: a string of n code points
    is at most 2 + 6n bytes of compact JSON, a control's six-byte escape being the most one code point takes. Within a
    limit, so is the exact size; past it, only the exact count says (``Mediator._serialize_body``)."""
    if isinstance(value, str):
        return 2 + 6 * len(value)
    if isinstance(value, dict):
        return 2 + max(0, len(value) - 1) + sum(3 + 6 * len(key) + _json_bound(part) for key, part in value.items())
    if isinstance(value, list):
        return 2 + max(0, len(value) - 1) + sum(_json_bound(part) for part in value)
    return len(json.dumps(value).encode("utf-8"))


def json_strings(raw: str) -> list[tuple[int, int]]:
    """Where each string of the JSON text ``raw`` is, its quotes included, in order: read as a JSON reader reads them
    (a backslash escapes the next character), whatever else ``raw`` holds."""
    found: list[tuple[int, int]] = []
    i, n = 0, len(raw)
    while i < n:
        if raw[i] != '"':
            i += 1
            continue
        j = i + 1
        while j < n and raw[j] != '"':
            j += 2 if raw[j] == "\\" else 1
        found.append((i, min(j + 1, n)))
        i = j + 1
    return found


class _Strings:
    """Where the strings of the JSON text ``raw`` are (``json_strings``), found when first asked for and kept: a tool
    call's arguments written as a text are read for them by their restore (``tool_restored``) and by the memory of the
    model's texts (``RestoreContext._note_document``), once (0.19.1's Task 5, the survey's S2)."""

    __slots__ = ("_found", "raw")

    def __init__(self, raw: str) -> None:
        self.raw = raw
        self._found: list[tuple[int, int]] | None = None

    def __call__(self) -> list[tuple[int, int]]:
        found = self._found
        if found is None:
            found = self._found = json_strings(self.raw)
        return found


def in_string(strings: Sequence[tuple[int, int]], at: int) -> bool:
    """Whether the character at ``at`` stands inside one of ``strings`` (``json_strings``), past its opening quote."""
    k = bisect.bisect_right(strings, (at, at + 1)) - 1
    return k >= 0 and strings[k][0] < at < strings[k][1]


# A JSON document's tokens, a string or a number (``_number_tokens``): read from its start, a string whole, so that a
# number is never found inside one.
_DOCUMENT_TOKENS = re.compile(STRING + r"|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][-+]?[0-9]+)?", re.DOTALL)


@dataclass(slots=True, eq=False)
class NumbersBack:
    """What a JSON number of a tool call of a conversation's answer is put back by (design section 6; 0.19.0's Task
    11): the conversation (``session``), every entity it was shown (``scope``: ``Engine.guard_scope``; rule 8, not the
    request's alone), whether its request's calls put numbers back (``numbers_back``: ``Prepared.numbers_back``), and
    what says whether a value put back marks as given back (``marks``: ``marking``): one that would not is never put
    back as a number, which the request reads by its mark alone when the agent sends the call back. The numbers its
    fakes are (``json_numbers.fake_numbers``) are read at the first number asked: those the conversation's guard keeps
    with its tables (``ConversationScope.numbers``: made where its request was prepared, off the event loop, one making
    for every answer of the conversation), else made then, on whichever thread asks; asked again they read the same.
    ``rewritten``: the numbers it reads were written again by a reader that drops the zeros that end a number's
    decimals, Python's float (a call given as an object: ``objects``), and are read as the model wrote them where that
    can be told (``as_written``); ``doubles``: those numbers are doubles with no integer form on the wire (Gemini's),
    so that an integer among them may be a number with a point whose zeros the wire dropped (the model's `2145.00`
    comes as `2145`), read so too. Never printed: it holds the conversation's entities."""

    session: Session = field(repr=False)
    scope: Sequence[Entity] = field(repr=False)
    numbers_back: bool
    marks: Callable[[str, str], bool] = field(repr=False)
    rewritten: bool = False
    doubles: bool = False
    _by_id: dict[str, Entity] | None = field(default=None, repr=False)
    _fakes: dict[str, str] | None = field(default=None, repr=False)
    _shared: frozenset[str] | None = field(default=None, repr=False)

    def _numbers(self) -> dict[str, str]:
        found = self._fakes
        if found is None:
            scope = self.scope
            found = scope.numbers() if isinstance(scope, ConversationScope) else fake_numbers(scope)
            self._fakes = found
        return found

    def written(self, token: str, entity_id: str) -> str | None:
        """What ``token``, a whole JSON number of a call that holds the fake of ``entity_id``, is put back as: the value
        written as a number where the (*) rule says yes (``json_numbers.puts_back``, ``comes_back``), else None (it
        stays as the model wrote it, refused). A number ``rewritten`` is read as ``as_written`` reads it (none where
        two fakes are its number), so that a call given as an object puts back what the same call written as a text
        does: the value with the decimals of the fake as written (`4500.05` for `2145.10`, which Python's float writes
        `2145.1`). An integer is read as written (``integers=False``): Python keeps it apart from a float, so the
        model's `2145` is its own, never the fake `2145.00` (Task 13's re-review 1, Minor 2), unless its numbers are
        ``doubles``, whose integers are read as the bridge reads JavaScript's (fix round 2's amendment)."""
        if self.rewritten:
            asked = self.as_written(token, integers=self.doubles)
            if asked is None:
                return None
            token = asked
        entity = self._entity(entity_id)
        if entity is None:
            return None
        others = self._numbers()
        if not puts_back(token, entity, self.session, others, self.numbers_back):
            return None
        written = comes_back(token, entity, others)
        # Its kind of mark read on the entity the conversation holds too: one memory let go of counts as marking where
        # no entity is at hand (``marking``), and a secret's number is never put back (0.19.0's final review, N2).
        marks = written is not None and mark_kind(entity) is not None and self.marks(entity_id, written)
        return written if marks else None

    def fake_of(self, token: str) -> str | None:
        """The id of the fake of the conversation that ``token``, a JSON number of a call no restore matched, reads as
        by its value (`2.1451e3`, `698765432` for `06 9876 5432`: ``json_numbers.number_fake``), else None."""
        return number_fake(token, self._numbers())

    def as_written(self, token: str, *, integers: bool = True) -> str | None:
        """``token``, a JSON number of a call that a reader wrote again without the zeros that end its decimals
        (JavaScript's ``String(value)``: the plugin's hook sends the model's `2145.10` as `2145.1`, its `2145.0` as
        `2145`), as the model wrote it where that can be told: the number of the one fake of the conversation that
        reads as it, written with that fake's decimals (``number_key``: `2145.10`; ``token``'s sign kept), so that
        condition 6 counts the decimals the step read the fake by (design section 4's (*) rule reads the fake as
        written, ``step.written``); ``token`` itself where no fake written with more decimals reads as it. None where
        the fakes of two entities of the conversation or more read as its number (``shared_numbers``: `2145.10` and
        `2145.1`): which one the model wrote cannot be told, and none is put back. A model that dropped the zero itself
        is read so too: the value put back is the one fake's, exact. For the plugin's bridge (0.19.0's Task 13), whose
        numbers come so, and for a call the gateway is given as an object (``rewritten``: Python's float writes
        `2145.10` as `2145.1` and `2145.00` as `2145.0`; Task 13's review, fix round 1's amendment); a call written as a
        text is read by its tokens as the model wrote them (condition 6 refuses `2145.1` for `4500.05` there).
        ``integers``: whether an integer is read so too, as the bridge reads it (JavaScript writes `2145.00` as `2145`);
        the gateway's object readers say no, Python's float keeping its point (`2145.0`): its integer is the model's
        own, read as written, as a call written as a text reads it (Task 13's re-review 1, Minor 2)."""
        read = plain(token)
        if read is None or (not integers and "." not in token):
            return token
        number = read.removeprefix("-")
        entity_id = self._numbers().get(number)
        if entity_id is None:
            return token
        if number in self._shared_numbers():
            return None
        entity = self._entity(entity_id)
        if entity is None:
            return token
        key = number_key(as_read(entity)[0])
        if key is None or number_value(key) != number or len(key.partition(".")[2]) <= len(read.partition(".")[2]):
            return token
        return f"-{key}" if read.startswith("-") else key

    def _entity(self, entity_id: str) -> Entity | None:
        if self._by_id is None:
            self._by_id = {entity.id: entity for entity in self.scope}
        return self._by_id.get(entity_id)

    def _shared_numbers(self) -> frozenset[str]:
        found = self._shared
        if found is None:
            scope = self.scope
            found = scope.shared_numbers() if isinstance(scope, ConversationScope) else shared_numbers(scope)
            self._shared = found
        return found

    def refusing(self) -> NumbersBack:
        """The same, putting no number back: what a number that passes as it came is read by."""
        return NumbersBack(
            self.session,
            self.scope,
            False,
            self.marks,
            self.rewritten,
            self.doubles,
            self._by_id,
            self._fakes,
            self._shared,
        )

    def objects(self, doubles: bool = False) -> NumbersBack:
        """The same, for the numbers of a call given as an object (Anthropic's whole answer, Gemini's), which Python's
        float wrote again (``rewritten``): what the answer's object readers (``RestoreContext.object_numbers``) and the
        recorder read such a call by. ``doubles``: Gemini's, whose numbers have no integer form on the wire."""
        return NumbersBack(
            self.session,
            self.scope,
            self.numbers_back,
            self.marks,
            True,
            doubles,
            self._by_id,
            self._fakes,
            self._shared,
        )


def tool_restored(
    text: str,
    restores: Sequence[Restore],
    scope: Sequence[Entity] = (),
    current: Container[str] = frozenset(),
    *,
    document: bool,
    _admit: Callable[[str], None] | None = None,
    tries: Tries | None = None,
    numbers: NumbersBack | None = None,
    strings: _Strings | None = None,
) -> tuple[Restored, list[Restore], frozenset[str]]:
    """A tool call's arguments restored (design revision items 16 and 18): ``text`` as the model wrote it, a JSON
    document (``document``, restored by the JSON restores) or a string of one (by the text restores), with
    ``restores`` and the `DATA` numbers of ``scope`` whose fakes are in ``current`` by their value
    (``conversation_numbers``); and the restore of each replacement, one for each of its ``spans``. In a document,
    only its strings (keys and values) are restored: a match outside them, a JSON number (`9974.76`, `[9974,76]`),
    whatever restore it is of (exact, loose or a number's), is left as written and among its ``refused``, kept for the
    report. A value put back as a JSON number would leave in clear when the agent sends the call back (the request reads
    a tool call's numbers as no text, so none is ever given back as the model wrote it), and an agent could read
    another document; arguments given as an object are restored in their strings alone too (``restore_leaves``), so
    every shape agrees. The recorder reads a tool call so too (``Recorder._record``), and finds the bytes the client
    got. And the patterns of those numbers (``conversation_numbers``), which none of ``restores`` is. ``tries``: the
    tries of ``restores`` made ahead (``Tries``), read where nothing is added to them.

    ``numbers``, once ``json_numbers.NUMBERS_PUT_BACK`` is on (0.19.0's Task 11, design section 6): a match outside
    the strings of a document that is one whole JSON number of it is put back as its value where ``numbers`` says so
    (``NumbersBack.written``), written as a number in its token's place, else left as written and refused; and a JSON
    number no restore matched that reads as a fake of the conversation by its value (an exponent, a landline that lost
    its leading 0) is refused too, so that it is reported (``_numbers_read``).

    ``strings``: where the strings of ``text`` are (``_Strings``), read once for whoever else reads them (the memory of
    the model's texts, ``RestoreContext.json_checked``); read here where none is given."""
    by_value = conversation_numbers(text, scope, current) if scope else []
    patterns = frozenset(r.pattern for r in by_value)
    stream = StreamRehydrator([*restores, *by_value] if by_value else restores, _admit=_admit, tries=tries)
    out = stream.feed(text) + stream.flush()
    done = Restored(out, stream.restored, stream.loose_ids, stream.spans, stream.refused, stream.sources, stream.parts)
    matched = stream.matched
    if strings is None or strings.raw is not text:
        strings = _Strings(text)
    if document and numbers is not None and json_numbers.NUMBERS_PUT_BACK:
        done, matched = _numbers_read(text, done, matched, numbers, strings())
        return done, matched, patterns
    if not document or not done.sources:
        return done, matched, patterns
    found = strings()
    bad = {i for i, (start, _) in enumerate(done.sources) if not in_string(found, start)}
    if not bad:
        return done, matched, patterns
    return _left_as_written(text, done, matched, bad), [r for i, r in enumerate(matched) if i not in bad], patterns


def _number_tokens(raw: str) -> dict[int, int]:
    """Where each number of the JSON text ``raw`` is, outside its strings: its end by its start."""
    return {m.start(): m.end() for m in _DOCUMENT_TOKENS.finditer(raw) if raw[m.start()] != '"'}


def _parses(raw: str) -> bool:
    """Whether ``raw`` is a JSON document: a number is put back in one alone, whose tokens an agent reads as written."""
    try:
        wellformed.read(raw)
    except (ValueError, RecursionError):
        return False
    return True


def _numbers_read(
    raw: str, done: Restored, matched: list[Restore], numbers: NumbersBack, strings: Sequence[tuple[int, int]]
) -> tuple[Restored, list[Restore]]:
    """``done``, the restore of the JSON document ``raw``, with each match outside its strings (``strings``:
    ``json_strings``) put back as a number or refused (``tool_restored``'s ``numbers``), and a refusal for each number
    of it no restore matched that reads as a fake of the conversation (``NumbersBack.fake_of``): with the matches that
    put a value back, in order."""
    bad = {i for i, (start, _) in enumerate(done.sources) if not in_string(strings, start)}
    tokens = _number_tokens(raw)
    # A token's digits after its `-`: a match by a number's value (``conversation_numbers``, whose runs begin at a
    # digit) of a negative token holds them alone (Python's `-2145.1` for the model's `-2145.10`, a fake ending in 0).
    unsigned = {start + 1: end for start, end in tokens.items() if raw[start] == "-"}
    whole = [
        i
        for i in sorted(bad)
        if done.sources[i][1] in (tokens.get(done.sources[i][0]), unsigned.get(done.sources[i][0]))
    ]
    back: dict[int, str] = {}
    if whole and _parses(raw):  # condition 1: a whole number token of a document
        for i in whole:
            start, end = done.sources[i]
            signed = tokens.get(start) != end  # its token's `-` stands before it, outside the match
            written = numbers.written(raw[start - 1 if signed else start : end], matched[i].entity_id)
            if written is not None and signed:
                # The token's `-` stays where it is: the value put back after it is a negative value's digits; one of
                # another sign (condition 3 asks the fake's) could not be written there, and stays.
                written = written[1:] if written.startswith("-") else None
            if written is not None:
                back[i] = written
    starts = [start for start, _ in done.sources]
    extra: list[tuple[int, int, str]] = []
    for start, end in tokens.items():
        k = bisect.bisect_left(starts, end) - 1  # the one match that may hold a part of it: the last before its end
        if k >= 0 and done.sources[k][1] > start:
            continue
        if (entity_id := numbers.fake_of(raw[start:end])) is not None:
            extra.append((start, end, entity_id))
    if not bad and not extra:
        return done, matched
    refused = bad - back.keys()
    kept = [r for i, r in enumerate(matched) if i not in refused]
    return _left_as_written(raw, done, matched, refused, back, extra), kept


def _left_as_written(
    raw: str,
    done: Restored,
    matched: list[Restore],
    bad: set[int],
    back: dict[int, str] | None = None,
    extra: Sequence[tuple[int, int, str]] = (),
) -> Restored:
    """``done``, the restore of ``raw``, with the replacements ``bad`` (by their place among its ``spans``) left as
    written and each a refusal of its entity, the matches the stream left as written moved with them. ``back``: the
    replacements written otherwise, by their place (a number put back as a number, ``_numbers_read``); ``extra``:
    places of ``raw`` that are refusals too (where it starts and ends, and the id of its entity), none in a
    replacement; one over a match the stream left as written is that match's place already."""
    back = back or {}
    out: list[str] = []
    ids: list[str] = []
    loose: list[str] = []
    spans: list[tuple[int, int]] = []
    sources: list[tuple[int, int]] = []
    refused: list[Refusal] = []
    moves: list[tuple[int, int]] = []  # (where a run written otherwise ends in ``done.text``, the shift from there)
    ends: list[int] = []  # where each replacement ends in ``raw``
    shifts: list[int] = []  # and the shift from ``raw`` to the output from there
    parts = shift = taken = size = 0  # ``taken``: of ``raw`` copied so far; ``size``: of the output made so far
    for i, ((start, end), (at, until), restore) in enumerate(zip(done.sources, done.spans, matched, strict=True)):
        out.append(raw[taken:start])
        size += start - taken
        if i in bad:
            out.append(raw[start:end])
            refused.append(Refusal(size, size + end - start, restore.entity_id))
            size += end - start
            shift += (end - start) - (until - at)
            moves.append((until, shift))
        else:
            piece = back.get(i)
            if piece is None:
                piece = done.text[at:until]
            else:
                shift += len(piece) - (until - at)
                moves.append((until, shift))
            out.append(piece)
            ids.append(restore.entity_id)
            if restore.loose:
                loose.append(restore.entity_id)
            spans.append((size, size + len(piece)))
            sources.append((start, end))
            parts += restore.part
            size += len(piece)
        taken = end
        ends.append(end)
        shifts.append(size - end)
    out.append(raw[taken:])
    for r in done.refused:  # where the stream left a match as written: moved by the runs left before it
        k = bisect.bisect_right(moves, (r.start, len(done.text) + 1)) - 1
        moved = moves[k][1] if k >= 0 else 0
        refused.append(Refusal(r.start + moved, r.end + moved, r.entity_id))
    refused.sort(key=lambda r: r.start)
    if extra:
        held = [r.start for r in refused]  # none over another: the last that starts before a place is all it may meet
        found: list[Refusal] = []
        for start, end, entity_id in extra:  # a place of ``raw``: moved by the replacements before it
            k = bisect.bisect_right(ends, start) - 1
            moved = shifts[k] if k >= 0 else 0
            at, until = start + moved, end + moved
            j = bisect.bisect_left(held, until) - 1
            if j < 0 or refused[j].end <= at:  # a match the stream left as written there already is its place
                found.append(Refusal(at, until, entity_id))
        refused = sorted([*refused, *found], key=lambda r: r.start)
    return Restored("".join(out), ids, loose, spans, refused, sources, parts)


_UNHELD = "unheld"  # ``marking``'s kind of an entry memory does not hold: its mark decides (``Vault.mark``)


def marking(vault: Vault) -> Callable[[str, str], bool] | None:
    """What says whether a value put back in an answer marks as given back (design section 3, "What"): its entry's kind
    of mark (``marks.mark_kind``: a strict value, a field rule's, a phone or a card, never a secret), and, for a phone
    or a card, that it was put back as digits alone (``written``: what its replacement wrote), as a tool reads a number;
    put back with its `+` or its spaces, it is no number a tool acts on. Each entry's kind read once (``Vault.get``:
    memory's alone on the event loop, where the answer's values are held). One memory does not hold (a server's vault
    lets an entry go once its conversation's hold lapsed) counts as one that marks, whatever it is written as: the
    vault's mark, off the loop, reads it from its store and marks it where it is of a kind that marks (``Vault.mark``,
    0.19.0's security review, Minor 1). None where the vault marks nothing (an API key's: ``Vault.marks_on``). The one
    place this is decided, for the gateway's answers and the plugin's bridge."""
    if not vault.marks_on:
        return None
    kinds: dict[str, str | None] = {}

    def marks(entity_id: str, written: str) -> bool:
        if entity_id not in kinds:
            entity = vault.get(entity_id)
            kinds[entity_id] = mark_kind(entity) if entity is not None else _UNHELD
        kind = kinds[entity_id]
        return kind is not None and (kind != "digits" or written.isdecimal())

    return marks


def given_back(done: Restored, marks: Callable[[str, str], bool] | None) -> list[str]:
    """The ids of the values ``done`` put back that mark as given back (``marking``), each once, in their order."""
    if marks is None:
        return []
    return list(dict.fromkeys(i for i, (a, b) in zip(done.ids, done.spans, strict=True) if marks(i, done.text[a:b])))


def _restored(
    text: str, restores: Sequence[Restore], admit: Callable[[str], None] | None, tries: Tries | None = None
) -> Restored:
    """``text`` restored whole by ``restores`` (their ``tries`` made ahead, where they are theirs), with where each
    replacement is and the matches left as written (``rehydrate.restore_checked``), each piece admitted by ``admit``
    (``RestoreContext._admission``)."""
    stream = StreamRehydrator(restores, _admit=admit, tries=tries)
    out = stream.feed(text) + stream.flush()
    return Restored(out, stream.restored, stream.loose_ids, stream.spans, stream.refused, stream.sources, stream.parts)


# The longest block of an answer the guard checks on the event loop (``Guard.check``), in characters; a longer one met
# there is checked on the engine's thread (``Guard.run_pending``), as an answer too large to restore on the loop is
# restored there (``mediate.RESTORED_ON_LOOP``). The guard reads 10 KB of coding-agent output in about 3 ms with a
# conversation of 430 entities (plan 2's Task 10a report), so that a block this long holds the loop some 5 ms at most.
GUARD_ON_LOOP = 16 * 1024


@dataclass(slots=True)
class Checked:
    """One block of an answer (a text, or a tool call's arguments: ``tool``) as the guard read it once restored (plan
    2's Task 10a; design section 6): the places where a fake of the conversation may still be, in the text restored
    (``guard.conversation_leftovers``), one `not-checked` place over the whole block first where it could not be
    checked whole (the conversation's last judgment could not decide, the check failed, or it waits for the engine's
    thread and was never read); and where each value put back is in it, with where its run was in the text as the model
    wrote it (``spans``, ``sources``). What the report on the exchange reads (Task 10b), with the block as the model
    wrote it (``written``; a tool call's arguments given as an object, as the history writes them): what the recorder
    finds the block by among the texts it keeps of the answer, whose lanes and calls each protocol keys otherwise, so
    that its places are kept as offsets there. Never printed."""

    tool: bool
    places: list[Place]
    spans: list[tuple[int, int]] = field(default_factory=list)
    sources: list[tuple[int, int]] = field(default_factory=list)
    written: str = field(default="", repr=False)
    # A tool call's name as the model wrote it, where its protocol gives one: what the rule "hold" names when it stops
    # the call (``held_words``, which repeats it only when it has the shape of a tool's name).
    name: str = field(default="", repr=False)

    @property
    def not_checked(self) -> bool:
        return any(place.reason == "not-checked" for place in self.places)

    def as_written(self) -> list[Place]:
        """Its places in the text as the model wrote it (a tool call's arguments given as an object: as the history
        writes them, ``RestoreContext.leaves_block``), each moved back by the values put back before it: a place is
        never over one. A document written anew (``RestoreContext.json_checked``, two keys that would be one) has no
        replacement to move by, and keeps its places as they are."""
        back = shifted(self.spans, self.sources)
        return [replace(place, start=back(place.start), end=back(place.end)) for place in self.places]


# What a tool's name is, as Latet repeats it in a refusal: the agents' tools are named so (Anthropic's and OpenAI's
# `[A-Za-z0-9_-]`, an MCP tool's `mcp__server__tool`, a dotted one). A name of another shape, which a model could write
# with anything in it, is never repeated.
_TOOL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")


def held_words(tool: str, reasons: Sequence[str]) -> str:
    """What an agent is told of a tool call the rule "hold" stopped (``leftovers: hold``; plan 2's Task 12a): the tool,
    by its name, and the reasons by their codes (``guard.Reason``); never a value, a fake or a text of the call."""
    named = f"the tool {tool}" if _TOOL_NAME.fullmatch(tool or "") else "a tool"
    return (
        f"Latet held this answer's call to {named}: a fake may be left in its input ({', '.join(reasons)}). The call "
        "and the rest of the answer were not passed on (the rule leftovers: hold); the exchange is in Latet's dashboard"
    )


def unread_words() -> str:
    """What an agent is told of an answer the rule "hold" stopped because Latet could not read it, so could not check
    its tool calls (Ruling P2-29): an answer that does not parse, of a content type Latet does not read, or the bytes a
    stream never ended."""
    return (
        "Latet held this answer: it could not be read, so its tool calls could not be checked for a fake left "
        "(not-checked). The rest of the answer was not passed on (the rule leftovers: hold); the exchange is in "
        "Latet's dashboard"
    )


class LeftoverHeld(sse.ResponseError):
    """A tool call of an answer the rule "hold" stopped: one with a place where a fake may be left, or whose check
    failed or could not run (`not-checked`). Its words are ``held_words``: the tool and the reason codes; for an answer
    Latet could not read at all (``unread``), ``unread_words``."""

    def __init__(self, tool: str, reasons: Sequence[str], *, unread: bool = False) -> None:
        self.tool = tool
        self.reasons = list(reasons)
        self.unread = unread
        super().__init__(unread_words() if unread else held_words(tool, self.reasons))


def held_reasons(blocks: Iterable[Checked | None]) -> list[str]:
    """The reasons of the places of ``blocks``, each once, in the order they are first found: what a hold names."""
    return list(dict.fromkeys(place.reason for block in blocks if block is not None for place in block.places))


def leftover_counts(blocks: Iterable[Checked | None]) -> dict[str, int]:
    """The places of ``blocks`` by reason, as the report on an exchange counts them (plan 2's Task 10b: the summary's
    and the event's ``leftovers``, the plugin's ``rehydrate`` answer): every place, `not-checked` ones too, whether the
    history can show where it is or not."""
    return dict(Counter(place.reason for block in blocks if block is not None for place in block.places))


@dataclass(slots=True)
class Guard:
    """What checks each block of a conversation's answer once, at its end (``RestoreContext.check``; design section 6,
    revision item 11): the conversation's entities (``Engine.guard_scope``, with the tables made of them once), its
    vault, whether its blocks cannot be checked whole (``undecided``: ``Session.leftovers_unchecked``, its last judgment
    undecided or an address's domain unread, read as each block is checked; a block is then `not-checked`, Rulings
    P2-16 and P2-37), and the blocks checked, in order (``blocks``: its request's,
    ``Prepared.checked``). A block met on the event loop that is longer than ``GUARD_ON_LOOP``, or whose conversation's
    tables are not made yet and are not ``guard.light`` (made of every entity, they would hold the loop longer than a
    block does) or failed to be made, is kept in ``pending``, `not-checked` until ``run_pending`` checks it on the
    engine's thread (``Mediator.checked_off_loop``): such tables are made there, or where the request was prepared
    (``Engine.ready_guard``), never on the loop."""

    scope: Sequence[Entity]
    vault: Vault
    undecided: Callable[[], bool] = lambda: False
    blocks: list[Checked] = field(default_factory=list)
    pending: list[tuple[Checked, Restored, frozenset[str]]] = field(default_factory=list)
    # The rule "hold" (``leftovers: hold``, plan 2's Task 12a): a tool call's block with a place, `not-checked`
    # included, is the one its answer stops at (``held``, the first found). Its stream holds a tool's input whole
    # meanwhile (``_Channel``), and waits for a block kept for the engine's thread (``waiting``) before what follows it
    # goes out.
    hold: bool = False
    held: Checked | None = None
    # Under the rule "hold": a part of the answer passed on unread (``unread``), which stops it where it has not gone
    # out yet (Ruling P2-29: whose check could not run, fail closed).
    held_unread: bool = False

    def check(self, done: Restored, tool: bool, current: frozenset[str], written: str = "", name: str = "") -> None:
        """``done``, a block restored, checked now or, long and on the event loop, kept for the engine's thread: its
        place among ``blocks`` taken now. ``current``: the ids of the entities its request masked for the first time;
        ``written``: the block as the model wrote it (``Checked.written``); ``name``: a tool call's name. A block of no
        text is none."""
        if not done.text:
            return
        if on_a_loop() and not self._on_loop(done):
            whole = [Place("", "", 0, len(done.text), "not-checked")]
            block = Checked(tool, whole, list(done.spans), list(done.sources), written, name)
            self.pending.append((block, done, current))
        else:
            block = self.checked(done, tool, current, written, name)
            self._hold(block)
        self.blocks.append(block)

    def _hold(self, block: Checked) -> None:
        if self.hold and block.tool and block.places and self.held is None:
            self.held = block

    def waiting(self) -> bool:
        """Whether a tool call's block waits for the engine's thread under the rule "hold": what follows its end waits
        for its check (``Mediator.checked_off_loop``)."""
        return self.hold and any(block.tool for block, _, _ in self.pending)

    def stop(self) -> LeftoverHeld | None:
        """The error that stops the answer at the tool call held (``held``), or where a part of it could not be read
        (``held_unread``); None while neither is."""
        block = self.held
        if block is not None:
            return LeftoverHeld(block.name, held_reasons([block]))
        return LeftoverHeld("", ["not-checked"], unread=True) if self.held_unread else None

    def unread(self) -> None:
        """A part of the answer passed on as it came, never read (an answer that does not parse or that Latet does not
        read, a content type it does not read, the last event of a stream that never ended it; Ruling P2-26): one block
        `not-checked`, which nothing places, so the exchange is never reported clean. Under the rule "hold" it stops
        the answer (``stop``)."""
        self.blocks.append(Checked(False, [Place("", "", 0, 0, "not-checked")]))
        self.held_unread = self.hold

    def _on_loop(self, done: Restored) -> bool:
        """Whether ``done``, met on the event loop, is checked there: a block of ``GUARD_ON_LOOP`` characters at most,
        whose scope's tables are made, or may be made there (``guard.light``) and did not fail to be (made there
        then)."""
        if len(done.text) > GUARD_ON_LOOP:
            return False
        scope = self.scope
        if not isinstance(scope, ConversationScope):
            return light(scope)  # made at each read
        regions = self.vault.phone_regions
        return scope.tabled(regions) or (scope.light() and not scope.failed(regions))

    def checked(
        self, done: Restored, tool: bool, current: frozenset[str], written: str = "", name: str = ""
    ) -> Checked:
        """``done`` checked now: a check that fails leaves it `not-checked`, never clean, and logs the error's type
        alone (its message could quote the text)."""
        whole = [Place("", "", 0, len(done.text), "not-checked")]
        block = Checked(tool, whole, list(done.spans), list(done.sources), written, name)
        self._run(block, done, current)
        return block

    def _run(self, block: Checked, done: Restored, current: frozenset[str]) -> None:
        try:
            places = conversation_leftovers(
                done.text, scope=self.scope, current=current, vault=self.vault, refused=done.refused, spans=done.spans
            )
        except Exception as error:  # a block not checked is reported so, and the answer goes on
            log.error("a block of an answer could not be checked for fakes left: %s", type(error).__name__)
            return
        if self.undecided():
            # Ahead of the others, and over them: the guard's places never overlap one another, this one stands apart.
            places.insert(0, Place("", "", 0, len(done.text), "not-checked"))
        block.places = places

    def run_pending(self) -> None:
        """The blocks kept for the engine's thread, checked there."""
        pending, self.pending = self.pending, []
        for block, done, current in pending:
            self._run(block, done, current)
            self._hold(block)


# A text restored, as ``RestoreContext.restored_in`` notes it: the text it was restored to (None where not known), the
# ids put back in it, and where each was put back in that text (none where not known).
type _Noted = tuple[str | None, tuple[str, ...], tuple[tuple[int, int], ...]]


def _leaf_places(
    text: str, token: tuple[int, int], spans: Sequence[tuple[int, int]]
) -> tuple[str, tuple[tuple[int, int], ...]] | None:
    """The string of the JSON text ``text`` at ``token`` (its quotes included, ``json_strings``) as decoded, and each of
    ``spans`` (places in ``text`` inside that string, in order) as a place in it. None where one is not inside it, or
    where the string or a piece of it does not decode. Each piece decoded once."""
    begin, end = token
    at, length = begin + 1, 0
    if any(start < at or stop > end - 1 or stop < start for start, stop in spans):
        return None
    inner = text[begin + 1 : end - 1]
    if "\\" not in inner:
        return inner, tuple((start - begin - 1, stop - begin - 1) for start, stop in spans)
    places: list[tuple[int, int]] = []
    try:
        for start, stop in spans:
            if start < at:
                return None
            length += len(json.loads(f'"{text[at:start]}"'))
            first = length
            length += len(json.loads(f'"{text[start:stop]}"'))
            places.append((first, length))
            at = stop
        leaf = json.loads(text[begin:end])
    except ValueError:
        return None
    return (leaf, tuple(places)) if isinstance(leaf, str) else None


@dataclass(slots=True)
class RestoreContext:
    text_restores: list[Restore]
    json_restores: list[Restore]
    # Keeps a text of the answer as the model wrote it by its restored form, with the ids restored in it and where each
    # was put back in it (``Engine.remember_model_output``): called by ``remember_text``, or with a stream's own
    # (``_Channel.finish``).
    remember: Callable[[str, str, Sequence[str], Sequence[tuple[int, int]]], None] = (
        lambda masked, restored, ids, places: None
    )
    restored_ids: list[str] = field(default_factory=list)
    budget: _BufferBudget | None = None
    _admit: Callable[[str], None] | None = None
    _json_scope: bool = False
    # The entities masked for the first time in the request the answer is to (``Prepared.current``), and the
    # conversation's `DATA` entities where one of them is a number (``Engine.number_scope``): a `DATA` number a tool
    # call's arguments write with other separators is put back by its value for a fake of ``current`` alone (design
    # revision items 15 and 16).
    current: frozenset[str] = frozenset()
    number_scope: tuple[Entity, ...] = ()
    # What a JSON number of a tool call is put back by (``NumbersBack``; design section 6), None where none is: a
    # conversation's answer whose values mark as given back (``marking``). Read once ``json_numbers.NUMBERS_PUT_BACK``
    # is on.
    numbers: NumbersBack | None = None
    _objects: NumbersBack | None = None  # ``numbers`` for a call given as an object (``object_numbers``)
    _doubles: NumbersBack | None = None  # and for one whose numbers are doubles alone (Gemini's)
    # Each tool call's arguments written as a text, restored, as ``json_checked`` gives them (where each replacement is,
    # the matches left as written), at every restore of them: on a Responses stream several times for one call (its
    # channel's end, then ``function_call_arguments.done``, ``output_item.done``, ``response.completed``), and with
    # nothing to give where the document is written anew. The guard does not read it: it reads each block once, at its
    # end (``guard``).
    checked: Callable[[Restored], None] = lambda done: None
    # What checks each block of the answer once, at its end (plan 2's Task 10a), None where nothing does: a text's or a
    # tool call's arguments as their channel ends (``_Channel.finish``: the stream's own restore, every piece of it); a
    # whole answer's, or a block a stream gives whole and no channel carries (a Gemini call's or a Responses shell
    # call's arguments, given as an object; a Gemini signed part; a Responses item no delta carried), as it is
    # restored (``text_block``, ``json_block``, ``leaves_block``). The other restores of a block a stream repeats (the
    # events that end a Responses item or response, ``text`` and ``json_text``) are checked no more.
    guard: Guard | None = None
    # The tries of ``text_restores`` and ``json_restores`` (``rehydrate.Tries``): made ahead where the request was
    # prepared (``Engine.ready_restores``), and read for those very lists alone; else made once, by the first restore of
    # the answer that reads them, for every other (``tries``).
    text_tries: Tries | None = None
    json_tries: Tries | None = None
    # The values put back in the answer that mark as given back (``marking``; design section 3, "What"), by their ids:
    # kept as each piece is restored (``given``), on whichever thread restores it, and taken by the transform after its
    # await, before the event that holds them goes out (``Mediator.marked_off_loop``). None marks nothing.
    to_mark: set[str] = field(default_factory=set)
    marking: Callable[[str, str], bool] | None = None
    # What each text of the answer was restored to and with, by the text as the model wrote it: the text restored,
    # the ids put back in it (``Restored.ids``, one for each replacement) and where in it (``Restored.spans``), a JSON
    # leaf's those of the replacements inside its own place in the document (P15). Noted as each is restored (``text``,
    # ``text_block``, ``leaf``, ``json_checked``), taken as it is remembered (``remember_text``); a text with none
    # restored is noted nowhere.
    restored_in: dict[str, _Noted] = field(default_factory=dict)

    def _note(self, masked: str, done: Restored) -> None:
        if done.ids:
            places = tuple(done.spans) if len(done.spans) == len(done.ids) else ()
            self.restored_in[masked] = (done.text, tuple(done.ids), places)

    def _note_document(self, raw: str, done: Restored, read: _Strings | None = None) -> None:
        """The ids ``done``, the restore of the JSON text ``raw`` where it is written, put back in each string of it (a
        key or a value), noted by that string as decoded, with where each was put back in the string restored: a leaf's
        ids are those of the replacements inside its own place (P15). Every restore of a document says where it read
        each replacement (``Restored.sources``) and where it wrote it (``Restored.spans``): exact and loose matches and
        the `DATA` numbers put back by their value alike (``StreamRehydrator``, ``tool_restored``). ``read``: where the
        strings of ``raw`` are, as its restore read them (``_Strings``)."""
        if not done.ids or len(done.sources) != len(done.ids) or len(done.spans) != len(done.ids):
            return
        if read is None or read.raw is not raw:
            read = _Strings(raw)
        strings, written = read(), json_strings(done.text)
        starts = [start for start, _ in strings]
        found: dict[int, list[tuple[str, tuple[int, int]]]] = {}
        for (start, _), span, entity_id in zip(done.sources, done.spans, done.ids, strict=True):
            at = bisect.bisect_right(starts, start) - 1
            if at >= 0 and strings[at][0] < start < strings[at][1]:
                found.setdefault(at, []).append((entity_id, span))
        for at, put in found.items():
            begin, end = strings[at]
            try:
                leaf = json.loads(raw[begin:end])
            except ValueError:
                continue
            if not isinstance(leaf, str):
                continue
            ids = tuple(entity_id for entity_id, _ in put)
            placed = (
                _leaf_places(done.text, written[at], [span for _, span in put])
                if len(written) == len(strings)
                else None
            )
            self.restored_in[leaf] = (placed[0], ids, placed[1]) if placed is not None else (None, ids, ())

    def remember_text(self, masked: str, restored: str) -> None:
        """``remember``, with the ids ``masked`` was restored with (``restored_in``), and where in ``restored`` where it
        is the text they were noted with: taken, a later restore of the same text noting them again."""
        noted = self.restored_in.pop(masked, None)
        if noted is None:
            self.remember(masked, restored, (), ())
            return
        text, ids, places = noted
        self.remember(masked, restored, ids, places if text == restored else ())

    def given(self, ids: Sequence[str], written: Sequence[str]) -> None:
        """The values of ``ids`` put back, each as ``written`` (its replacement): those that mark kept in
        ``to_mark``."""
        if self.marking is None:
            return
        for entity_id, piece in zip(ids, written, strict=True):
            if entity_id not in self.to_mark and self.marking(entity_id, piece):
                self.to_mark.add(entity_id)

    def _given_whole(self, done: Restored) -> None:
        """``given``, for a text restored whole: each replacement as ``done`` wrote it."""
        if self.marking is not None and done.ids:
            self.to_mark.update(given_back(done, self.marking))

    def tries(self, json_mode: bool) -> Tries:
        """The tries of the restores of that mode: those given, where they are of that very list, else made now and
        kept for the answer's other restores. Made whole before they are kept, never changed after: a restore on the
        engine's thread and one on the loop read the same, or each its own."""
        restores = self.json_restores if json_mode else self.text_restores
        tries = self.json_tries if json_mode else self.text_tries
        if tries is None or not tries.of_list(restores):
            tries = Tries.of(restores)
            if json_mode:
                self.json_tries = tries
            else:
                self.text_tries = tries
        return tries

    def check(self, done: Restored, tool: bool, written: str, name: str = "") -> None:
        """``done``, a block of the answer restored whole, checked by ``guard`` (a tool call's arguments: ``tool``, the
        tool's ``name``); ``written``: the block as the model wrote it."""
        if self.guard is not None:
            self.guard.check(done, tool, self.current, written, name)

    @property
    def holds(self) -> bool:
        """Whether a tool's input is held whole until it is checked (the rule "hold")."""
        return self.guard is not None and self.guard.hold

    def unread(self) -> None:
        """A part of the answer passed on as it came, never read: reported `not-checked` (``Guard.unread``)."""
        if self.guard is not None:
            self.guard.unread()

    def _admission(self, value: str) -> Callable[[str], None] | None:
        if self.budget is None:
            return None
        budget = self.budget
        size = 3 * len(value.encode("utf-8"))
        budget.check(size)

        def admit(piece: str) -> None:
            nonlocal size
            # Restored text, JSON escaping and the outer event's serialization coexist. Check before the
            # rehydrator retains a replacement or joins its output; the replacement itself is borrowed.
            size += 3 * _utf8_size(piece) + 4 * (_quoted_size(piece) - 2)
            budget.check(size)

        return admit

    def text(self, value: str) -> str:
        admit = self._admit or (self._admission(value) if self._json_scope else None)
        done = _restored(value, self.text_restores, admit, self.tries(False))
        self.restored_ids.extend(done.ids)
        self._note(value, done)
        self._given_whole(done)
        return done.text

    def text_block(self, value: str, tool: bool = False, name: str = "") -> str:
        """A whole block of text (a whole answer's, or one a stream gives whole), restored as ``text`` and checked (a
        tool's input written as a text: ``tool``, the tool's ``name``)."""
        admit = self._admit or (self._admission(value) if self._json_scope else None)
        done = _restored(value, self.text_restores, admit, self.tries(False))
        self.restored_ids.extend(done.ids)
        self._note(value, done)
        self._given_whole(done)
        self.check(done, tool, value, name)
        return done.text

    def json_block(self, value: str, name: str = "") -> str:
        """A whole tool call's arguments written as a text, restored as ``json_text`` and checked (the tool's
        ``name``)."""
        done = self.json_checked(value)
        self.check(done, True, value, name)
        return done.text

    def leaves_block(self, value: Any, name: str = "", doubles: bool = False) -> Any:
        """A whole tool call's arguments given as an object, restored (``restore_leaves``) and checked as the history
        reads them (``Recorder._record``): written compactly as JSON and restored as a document is (``tool_restored``,
        its strings alone, as ``restore_leaves`` restores them), so that the places' offsets are in the text the history
        keeps. Restored that once more only where a guard reads it; its numbers as ``number_leaf`` reads them
        (``object_numbers``; ``doubles``: Gemini's), so that a number put back is no place."""
        restored = restore_leaves(self, value, doubles)
        if self.guard is not None:
            raw = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            done, _, _ = tool_restored(
                raw,
                self.json_restores,
                self.number_scope,
                self.current,
                document=True,
                tries=self.tries(True),
                numbers=self.object_numbers(doubles),
            )
            self.check(done, True, raw, name)
        return restored

    def object_numbers(self, doubles: bool = False) -> NumbersBack | None:
        """``numbers`` for a call given as an object (``NumbersBack.objects``): its numbers are Python's floats, written
        again without the zeros that end their decimals (the model's `2145.10` is `2145.1`), and read as the model
        wrote them where that can be told (``NumbersBack.as_written``), as the plugin's bridge reads JavaScript's
        (Task 13's review, fix round 1's amendment). ``doubles``: a call whose numbers are doubles with no integer form
        on the wire (Gemini's), whose integers are read so too (``NumbersBack.doubles``: fix round 2's amendment); a
        call whose wire keeps an integer apart (Anthropic's) has its integers read as written. Each made once for the
        answer."""
        numbers = self.numbers
        if numbers is None:
            return None
        if doubles:
            found = self._doubles
            if found is None:
                found = self._doubles = numbers.objects(True)
            return found
        found = self._objects
        if found is None:
            found = self._objects = numbers.objects()
        return found

    def number_leaf(self, value: int | float, doubles: bool = False) -> int | float:
        """A number of a tool call's arguments given as an object (``restore_leaves``), read as a number of a document
        is (``tool_restored``'s ``numbers``): its token as Python writes it (an integer's digits, a float's repr), a
        document of that token alone, read as the model wrote it where Python dropped the zeros that end its decimals
        (``object_numbers``: `2145.10` for `2145.1`, none put back where two fakes are its number); the value it is put
        back as, as Python reads it, kept to be marked as given back. The number as it came where none is put back, and
        while ``json_numbers.NUMBERS_PUT_BACK`` is off. ``doubles``: Gemini's (``object_numbers``)."""
        numbers = self.object_numbers(doubles)
        if numbers is None or not json_numbers.NUMBERS_PUT_BACK:
            return value
        token = json.dumps(value)
        done, _, _ = tool_restored(
            token,
            self.json_restores,
            self.number_scope,
            self.current,
            document=True,
            tries=self.tries(True),
            numbers=numbers,
        )
        written = json_number(done.text) if done.ids else None
        if written is None:
            return value
        self.restored_ids.extend(done.ids)
        self._given_whole(done)
        return written

    def number_piece(self, value: Any, name: str = "") -> None:
        """A number of a call's arguments streamed in pieces (Gemini's `numberValue`), which passes as it came: no
        number is put back in arguments that come so (``Prepared.numbers_back``; a piece is no whole document). Checked
        as a block of its own, the tool's ``name``'s, so that one that holds a fake of the conversation is reported (and
        held under the rule "hold"), read as a Gemini object's number is (``object_numbers``: a double). Nothing while
        ``json_numbers.NUMBERS_PUT_BACK`` is off."""
        if not json_numbers.NUMBERS_PUT_BACK or not is_number(value):
            return
        token = json.dumps(value)
        done, _, _ = tool_restored(
            token,
            self.json_restores,
            self.number_scope,
            self.current,
            document=True,
            tries=self.tries(True),
            numbers=numbers.refusing() if (numbers := self.object_numbers(True)) is not None else None,
        )
        self.check(done, True, token, name)

    def leaf(self, value: str) -> str:
        """A string of a tool call's arguments given as an object (``restore_leaves``): restored as a text, and the
        `DATA` numbers of ``current`` by their value (``tool_restored``), as in arguments written as a text."""
        if not self.number_scope:
            return self.text(value)
        admit = self._admit or (self._admission(value) if self._json_scope else None)
        done, _, _ = tool_restored(
            value,
            self.text_restores,
            self.number_scope,
            self.current,
            document=False,
            _admit=admit,
            tries=self.tries(False),
        )
        self.restored_ids.extend(done.ids)
        self._note(value, done)
        self._given_whole(done)
        return done.text

    def json_text(self, value: str) -> str:
        """``json_checked``'s text."""
        return self.json_checked(value).text

    def json_checked(self, value: str) -> Restored:
        """A JSON document the model wrote as a text (a tool call's arguments), restored where it is written, its keys
        too, loose matches and the `DATA` numbers of ``current`` among them (``tool_restored``), with where each
        replacement is and the matches left as written, handed to ``checked``. Two keys of an object that would be one
        so (a fake beside the value it stands for) are each left as the model wrote them, as ``restore_leaves`` leaves
        them: the document is then restored string by string and written anew, compactly (an object holds a key once,
        and an agent would read the last of the two), and no replacement has a place of its own to give. The document is
        read for its strings once, for its restore and its notes alike (``_Strings``)."""
        admit = self._admission(value)
        strings = _Strings(value)
        done, _, _ = tool_restored(
            value,
            self.json_restores,
            self.number_scope,
            self.current,
            document=True,
            _admit=admit,
            tries=self.tries(True),
            numbers=self.numbers,
            strings=strings,
        )
        out, ids = done.text, done.ids
        found = written_anew(value, done)
        if found is not None:
            previous = self._admit
            self._admit = admit
            try:
                restored = restore_leaves(self, found.doc)
                if self.budget is not None:
                    self.budget.check(3 * len(value.encode("utf-8")) + 15 * _json_size(restored))
                out = json.dumps(restored, ensure_ascii=False, separators=(",", ":"))
            finally:
                self._admit = previous
            ids = []
            done = Restored(out, [], [], [], [])  # written anew: each leaf's restores counted as it was restored
        # Each string by its own (written anew: as each leaf was restored, ``leaf``).
        self._note_document(value, done, strings)
        if self.budget is not None:
            result_charge = 3 * _utf8_size(out) + 2 * _quoted_size(out)
            self.budget.check(3 * len(value.encode("utf-8")) + result_charge)
            self.budget.keep_reconstructed(result_charge)
        self.restored_ids.extend(ids)
        self._given_whole(done)  # written anew: each leaf's values were kept as it was restored (``leaf``)
        self.checked(done)
        return done

    def stream(self, json_mode: bool) -> StreamRehydrator:
        return StreamRehydrator(self.json_restores if json_mode else self.text_restores, tries=self.tries(json_mode))


def _repeats(raw: str) -> bool:
    """Whether an object of the JSON text ``raw`` gives a key twice (a text that is not JSON gives none)."""
    try:
        return wellformed.read(raw).repeated
    except ValueError:
        return False


def written_anew(raw: str, done: Restored) -> wellformed.Read | None:
    """The JSON text ``raw`` read (``wellformed.read``), a tool call's arguments the model wrote as a text, where
    ``RestoreContext.json_checked`` writes it anew, leaf by leaf: its restore ``done`` gives a key twice that ``raw``
    gives once (a fake beside the value it stands for). Its numbers are then Python's, read as a call given as an
    object reads them (``RestoreContext.object_numbers``), and the recorder reads it so too (Task 13's re-review 1,
    Minor 3). None where it is restored where it is written."""
    if not done.ids or not _repeats(done.text):
        return None
    try:
        found = wellformed.read(raw)
    except ValueError:
        return None
    return None if found.repeated else found


def _remember_json_leaves(ctx: RestoreContext, masked_raw: str, restored_raw: str) -> None:
    """Pair the string leaves of a masked and a restored JSON document and remember each, and each key: a key is
    restored as a value is, so that sent back it leaves as the model wrote it too. Each with its own ids (P15: those
    the document's restore put back inside its place, ``RestoreContext.restored_in``)."""
    try:
        masked, restored = wellformed.loads(masked_raw), wellformed.loads(restored_raw)
    except ValueError:
        return

    def walk(m: Any, r: Any) -> None:
        if isinstance(m, str) and isinstance(r, str):
            ctx.remember_text(m, r)
        elif isinstance(m, dict) and isinstance(r, dict):
            if len(m) == len(r):  # restored key by key, in order: each key and its value paired with their own
                for (mk, mv), (rk, rv) in zip(m.items(), r.items(), strict=True):
                    ctx.remember_text(mk, rk)
                    walk(mv, rv)
                return
            for k in m:  # two keys restored into one: the others paired by their names
                if k in r:
                    walk(m[k], r[k])
        elif isinstance(m, list) and isinstance(r, list):
            for a, b in zip(m, r, strict=False):
                walk(a, b)

    previous = ctx._json_scope
    ctx._json_scope = True
    try:
        walk(masked, restored)
    finally:
        ctx._json_scope = previous


def restore_leaves(ctx: RestoreContext, value: Any, doubles: bool = False) -> Any:
    """Restore every string inside a JSON value (tool_use.input objects), its keys too: a key the model wrote with a
    fake in it gets its value back, as a string does. Two keys that would be one so (a fake beside the value it stands
    for) are each left as the model wrote them: an object holds a key once, and a value would be lost. A number is read
    as a number of a document is (``RestoreContext.number_leaf``): as it came while ``json_numbers.NUMBERS_PUT_BACK``
    is off; ``doubles``, Gemini's, whose numbers have no integer form on the wire."""
    if isinstance(value, str):
        return ctx.leaf(value)
    if isinstance(value, dict):
        keys = list(value)
        names = [ctx.leaf(k) for k in keys]
        while len(set(names)) != len(names):  # what one key restores to, another is: those keep their own
            counts = Counter(names)
            names = [key if counts[name] > 1 else name for key, name in zip(keys, names, strict=True)]
        return {name: restore_leaves(ctx, value[key], doubles) for key, name in zip(keys, names, strict=True)}
    if isinstance(value, list):
        return [restore_leaves(ctx, v, doubles) for v in value]
    if is_number(value):  # put back as a number of a document is (``RestoreContext.number_leaf``)
        return ctx.number_leaf(value, doubles)
    return value


class _Channel:
    """One block of a stream (a text, a tool call's arguments), restored as it comes, and checked once at its end
    (``finish``: ``RestoreContext.check``). ``tool``: a tool call's input (its arguments as JSON, ``json_mode``, or a
    tool's input written as a text: a Responses custom tool's, a Gemini argument streamed), and its ``name``. Arguments
    as JSON are held whole until their end; a tool's input written as a text is too under the rule "hold"
    (``held``): what it restores goes out at its end, once checked, and its values are given back (``given``) there
    alone."""

    __slots__ = (
        "charge", "ctx", "done", "held", "initial", "json_mode", "masked", "name", "restored", "stream", "tool",
    )  # fmt: skip

    def __init__(
        self, ctx: RestoreContext, json_mode: bool, identity: tuple = (), tool: bool | None = None, name: str = ""
    ) -> None:
        self.ctx = ctx
        self.stream = ctx.stream(json_mode)
        self.json_mode = json_mode
        self.tool = json_mode if tool is None else tool
        self.name = name
        self.held = self.tool and not json_mode and ctx.holds
        self.done: Restored | None = None  # in JSON mode, the arguments restored whole at the end (``flush``)
        self.masked: list[str] = []
        self.restored: list[str] = []
        self.charge = 0
        self.initial = False
        if json_mode and ctx.budget is not None:
            self.charge = 128 + len(json.dumps(identity, ensure_ascii=False).encode("utf-8"))
            ctx.budget.keep(self.charge)

    def feed(self, piece: str) -> str:
        if self.json_mode:
            if self.initial and piece:
                raise sse.ResponseError("the provider supplied two sources for one tool's arguments")
            if piece:
                size = len(piece.encode("utf-8")) + 64
                if self.ctx.budget is not None:
                    self.ctx.budget.keep(size)
                self.charge += size
                self.masked.append(piece)
            return ""
        self.masked.append(piece)
        stream = self.stream
        before = len(stream.restored)
        out = stream.feed(piece)
        if len(stream.restored) > before and not self.held:  # the values this piece put back, marked before it goes out
            self.ctx.given(stream.restored[before:], stream.written[before:])
        self.restored.append(out)
        return "" if self.held else out

    def flush(self) -> str:
        if self.json_mode:
            if self.ctx.budget is not None:
                self.ctx.budget.check(sum(len(piece.encode("utf-8")) for piece in self.masked))
            raw = "".join(self.masked)
            try:
                wellformed.read(raw)
            except (ValueError, RecursionError):
                raise _unfinished() from None
            self.done = self.ctx.json_checked(raw)
            self.restored = [self.done.text]
            return self.done.text
        stream = self.stream
        # Held, its text goes out whole now: the values each piece put back are given (marked) with it, never before.
        before = 0 if self.held else len(stream.restored)
        out = stream.flush()
        if len(stream.restored) > before:
            self.ctx.given(stream.restored[before:], stream.written[before:])
        self.restored.append(out)
        return "".join(self.restored) if self.held else out

    def finish(self, ctx: RestoreContext) -> None:
        if not self.json_mode:
            ctx.restored_ids.extend(self.stream.restored)
        masked, restored = "".join(self.masked), "".join(self.restored)
        if self.json_mode:
            _remember_json_leaves(ctx, masked, restored)
            if self.done is not None:
                ctx.check(self.done, self.tool, masked, self.name)
        else:
            stream = self.stream  # its offsets are the block's: the stream began with it
            places = stream.spans if len(stream.spans) == len(stream.restored) else ()
            ctx.remember(masked, restored, tuple(stream.restored), tuple(places))
            ctx.check(
                Restored(restored, stream.restored, stream.loose_ids, stream.spans, stream.refused, stream.sources),
                self.tool,
                masked,
                self.name,
            )
        if self.json_mode and ctx.budget is not None:
            ctx.budget.release(self.charge)
        self.masked.clear()
        self.restored.clear()


def _name(value: Any) -> str:
    """A tool call's name as its protocol gives it, "" where it gives none."""
    return value if isinstance(value, str) else ""


class _Stream:
    def __init__(self, ctx: RestoreContext) -> None:
        self.ctx = ctx
        self.budget = ctx.budget = _BufferBudget()
        self.channels: dict[Any, _Channel] = {}
        # Each tool call's name, by what its protocol keys the call's later events with (a Chat call's index, a
        # Responses item's id, a Gemini candidate's open call), where those events carry none: what a hold names.
        self.names: dict[Any, str] = {}

    def close(self) -> None:
        for channel in self.channels.values():  # arguments never ended: what was kept of them goes (``finish``)
            if channel.json_mode:
                self.budget.release(channel.charge)
        self.channels.clear()
        self.names.clear()

    def on_end(self) -> list[dict[str, Any]]:
        if any(channel.json_mode for channel in self.channels.values()):
            raise _unfinished()
        self.close()
        return []


# --- Anthropic Messages ----------------------------------------------------------------------------


class AnthropicStream(_Stream):
    """``content_block_*`` events: text and tool_use blocks restored; thinking untouched."""

    def __init__(self, ctx: RestoreContext) -> None:
        super().__init__(ctx)

    def on_event(self, event: dict[str, Any]) -> list[dict[str, Any]] | None:
        etype = event.get("type")
        if etype == "content_block_start":
            block = event.get("content_block") or {}
            index = event.get("index", 0)
            if block.get("type") == "text":
                self.channels[index] = _Channel(self.ctx, json_mode=False)
                if block.get("text"):
                    out = copy.deepcopy(event)
                    out["content_block"]["text"] = self.channels[index].feed(block["text"])
                    return [out]
            elif block.get("type") == "tool_use":
                self.channels[index] = _Channel(
                    self.ctx, json_mode=True, identity=(index,), name=_name(block.get("name"))
                )
                if block.get("input"):
                    channel = self.channels[index]
                    channel.feed(json.dumps(block["input"], ensure_ascii=False, separators=(",", ":")))
                    channel.initial = True
                    out = copy.deepcopy(event)
                    out["content_block"]["input"] = {}
                    return [out]
            return None
        if etype == "content_block_delta":
            channel = self.channels.get(event.get("index", 0))
            delta = event.get("delta") or {}
            if channel is None:
                return None
            key = {"text_delta": "text", "input_json_delta": "partial_json"}.get(delta.get("type", ""))
            if key is None or not isinstance(delta.get(key), str):
                return None
            restored = channel.feed(delta[key])
            if restored == delta[key]:
                return None
            if not restored:
                return []
            out = copy.deepcopy(event)
            out["delta"][key] = restored
            return [out]
        if etype == "content_block_stop":
            index = event.get("index", 0)
            channel = self.channels.pop(index, None)
            if channel is None:
                return None
            tail = channel.flush()
            channel.finish(self.ctx)
            if not tail:
                return None
            key, dtype = ("partial_json", "input_json_delta") if channel.json_mode else ("text", "text_delta")
            synthetic = {"type": "content_block_delta", "index": index, "delta": {"type": dtype, key: tail}}
            return [synthetic, event]
        if etype in ("message_stop", "error"):
            added = self._flush_texts()
            _Stream.on_end(self)
            return [*added, event] if added else None
        return None

    def _flush_texts(self) -> list[dict[str, Any]]:
        """What a text block still holds back where the message ends with no block's end: never dropped, each block
        ended (and checked) there."""
        added = []
        for index in [i for i, channel in self.channels.items() if not channel.json_mode]:
            channel = self.channels.pop(index)
            tail = channel.flush()
            channel.finish(self.ctx)
            if tail:
                added.append(
                    {"type": "content_block_delta", "index": index, "delta": {"type": "text_delta", "text": tail}}
                )
        return added

    def on_end(self) -> list[dict[str, Any]]:
        """A stream cut short, with no ``message_stop``: what its text blocks still hold goes out, as at the message's
        end (9b's review, minor M4); an unfinished tool call stops it, as before."""
        if any(channel.json_mode for channel in self.channels.values()):
            raise _unfinished()
        added = self._flush_texts()
        super().on_end()
        return added


def restore_anthropic_message(ctx: RestoreContext, body: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(body)
    for block in out.get("content") or []:
        if block.get("type") == "text" and isinstance(block.get("text"), str):
            original = block["text"]
            block["text"] = ctx.text_block(original)
            ctx.remember_text(original, block["text"])
        elif block.get("type") == "tool_use" and "input" in block:
            masked = block["input"]
            block["input"] = ctx.leaves_block(masked, _name(block.get("name")))
            _remember_json_leaves(ctx, json.dumps(masked), json.dumps(block["input"]))
    return out


# --- OpenAI Chat Completions ---------------------------------------------------------------------------


class ChatStream(_Stream):
    def __init__(self, ctx: RestoreContext) -> None:
        super().__init__(ctx)
        self.last: dict[str, Any] | None = None
        self.last_charge = 0

    def _last(self, chunk: dict[str, Any] | None) -> None:
        self.budget.release(self.last_charge)
        self.last_charge = 0
        self.last = None
        if chunk is not None:
            metadata = {k: v for k, v in chunk.items() if k in ("id", "object", "created", "model")}
            charge = _json_size(metadata) + 128
            self.budget.keep(charge)
            self.last, self.last_charge = metadata, charge

    def close(self) -> None:
        super().close()
        self._last(None)

    def _channel(self, key: tuple, json_mode: bool, tool: bool | None = None) -> _Channel:
        if key not in self.channels:
            self.channels[key] = _Channel(self.ctx, json_mode, identity=key, tool=tool, name=self.names.get(key, ""))
        channel = self.channels[key]
        channel.name = channel.name or self.names.get(key, "")
        return channel

    def on_chunk(self, chunk: dict[str, Any]) -> dict[str, Any] | None:
        self._last(chunk)
        if "error" in chunk:
            self.on_end()
        changed = False
        out = copy.deepcopy(chunk)
        for choice in out.get("choices") or []:
            ci = choice.get("index", 0)
            delta = choice.get("delta") or {}
            if isinstance(delta.get("content"), str):
                restored = self._channel((ci, "content"), False).feed(delta["content"])
                changed |= restored != delta["content"]
                delta["content"] = restored
            # The legacy `function_call` and a custom tool's call (final review, agent M2): restored, checked at their
            # end and held under the rule "hold", as `tool_calls[].function` is.
            legacy = delta.get("function_call")
            if isinstance(legacy, dict):
                changed |= self._fed(legacy, (ci, "function_call", 0), "name", "arguments", True)
            for call in delta.get("tool_calls") or []:
                if isinstance(call.get("custom"), dict):
                    changed |= self._fed(call["custom"], (ci, "custom", call.get("index", 0)), "name", "input", False)
                    continue
                fn = call.get("function") or {}
                changed |= self._fed(fn, (ci, "tool", call.get("index", 0)), "name", "arguments", True)
            if choice.get("finish_reason"):
                for key in [k for k in self.channels if k[0] == ci]:
                    channel = self.channels.pop(key)
                    tail = channel.flush()
                    channel.finish(self.ctx)
                    if not tail:
                        continue
                    changed = True
                    _chat_tail(choice.setdefault("delta", {}), key, tail)
        if not self.channels:
            self._last(None)
        return out if changed else None

    def _fed(self, call: dict[str, Any], key: tuple, name_key: str, input_key: str, json_mode: bool) -> bool:
        """A piece of a tool call's input, ``call[input_key]``, fed to its channel ``key`` (its arguments as JSON, or a
        custom tool's input written as a text) and replaced by what it restores; its name noted. Whether it changed."""
        if _name(call.get(name_key)):
            self.names[key] = call[name_key]
        piece = call.get(input_key)
        if not isinstance(piece, str):
            return False
        restored = self._channel(key, json_mode, tool=True).feed(piece)
        call[input_key] = restored
        return restored != piece

    def on_end(self) -> list[dict[str, Any]]:
        """A stream cut short, with no ``finish_reason`` nor ``[DONE]``: what its text channels still hold goes out in
        one chunk, each ended (and checked) there, as at ``[DONE]``; an unfinished tool call stops it, as before. Ended
        by an error chunk (``on_chunk``), its text channels are ended and checked there, what they held back not sent
        (as before)."""
        if any(channel.json_mode for channel in self.channels.values()):
            raise _unfinished()
        extra = self.on_done()
        super().on_end()
        return [extra] if extra is not None else []

    def on_done(self) -> dict[str, Any] | None:
        """Leftovers when no chunk carried a finish_reason: one synthetic chunk before ``[DONE]``."""
        if not self.channels:
            return None
        base = {k: v for k, v in (self.last or {}).items() if k in ("id", "object", "created", "model")}
        choices = []
        for key, channel in self.channels.items():
            tail = channel.flush()
            channel.finish(self.ctx)
            if tail and key[1] == "content":
                choices.append({"index": key[0], "delta": {"content": tail}, "finish_reason": None})
            elif tail:
                delta: dict[str, Any] = {}
                _chat_tail(delta, key, tail)
                choices.append({"index": key[0], "delta": delta})
        self.channels.clear()
        self._last(None)
        return {**base, "choices": choices} if choices else None


def _chat_tail(delta: dict[str, Any], key: tuple, tail: str) -> None:
    """What a Chat channel ``key`` still held, ``tail``, added to ``delta`` in its shape: the text's, a tool call's
    arguments, the legacy `function_call`'s, a custom tool's input."""
    if key[1] == "content":
        delta["content"] = (delta.get("content") or "") + tail
    elif key[1] == "function_call":
        legacy = delta.setdefault("function_call", {})
        legacy["arguments"] = (legacy.get("arguments") or "") + tail
    elif key[1] == "custom":
        delta.setdefault("tool_calls", []).append({"index": key[2], "custom": {"input": tail}})
    else:
        delta.setdefault("tool_calls", []).append({"index": key[2], "function": {"arguments": tail}})


def restore_chat_completion(ctx: RestoreContext, body: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(body)
    for choice in out.get("choices") or []:
        message = choice.get("message") or {}
        if isinstance(message.get("content"), str):
            original = message["content"]
            message["content"] = ctx.text_block(original)
            ctx.remember_text(original, message["content"])
        # The legacy `function_call` beside `tool_calls`, and a custom tool's call (final review, agent M2).
        calls = [*(message.get("tool_calls") or []), {"function": message.get("function_call")}]
        for call in calls:
            custom = call.get("custom")
            if isinstance(custom, dict) and isinstance(custom.get("input"), str):
                masked = custom["input"]
                custom["input"] = ctx.text_block(masked, tool=True, name=_name(custom.get("name")))
                ctx.remember_text(masked, custom["input"])
                continue
            fn = call.get("function")
            if isinstance(fn, dict) and isinstance(fn.get("arguments"), str):
                masked = fn["arguments"]
                fn["arguments"] = ctx.json_block(masked, _name(fn.get("name")))
                _remember_json_leaves(ctx, masked, fn["arguments"])
    return out


# --- OpenAI Responses ----------------------------------------------------------------------------------

_RESPONSES_DELTAS = {
    "response.output_text.delta": ("delta", False, "content_index"),
    "response.function_call_arguments.delta": ("delta", True, "args"),
    "response.custom_tool_call_input.delta": ("delta", False, "input"),
}
_RESPONSES_DONE = {
    "response.output_text.done": ("text", False, "content_index"),
    "response.function_call_arguments.done": ("arguments", True, "args"),
    "response.custom_tool_call_input.done": ("input", False, "input"),
}


# The Responses items that are tool calls, whose input the rule "hold" checks (``restore_response_item``).
_TOOL_ITEMS = frozenset({"function_call", "mcp_call", "custom_tool_call", "local_shell_call", "shell_call"})


def _input_of(item: dict[str, Any]) -> str | None:
    """A Responses tool call's input as its item gives it (its arguments, its input, a shell call's action written as
    JSON), None where it gives none: what a check of the item read, compared by content (``ResponsesStream``)."""
    itype = item.get("type")
    if itype in ("function_call", "mcp_call") and isinstance(item.get("arguments"), str):
        return item["arguments"] or None
    if itype == "custom_tool_call" and isinstance(item.get("input"), str):
        return item["input"] or None
    if itype in ("local_shell_call", "shell_call") and item.get("action"):
        return json.dumps(item["action"], ensure_ascii=False, sort_keys=True)
    return None


def _no_id(item_id: Any) -> bool:
    """Whether ``item_id`` names no item: none, or an empty text, which some providers give every item (vLLM 0.10's
    Responses stream)."""
    return item_id is None or item_id == ""


def _item_key(item_id: Any, output_index: Any) -> Any:
    """What a Responses stream knows an item by: its id; with none, its place in the response's output (every event of
    an item carries its ``output_index``, and `response.completed`'s ``output[i]`` is the item at ``i``), so that an
    item with no id is never taken for another with none (Task 15's parked finding, review Important 1). An empty id is
    none (``_no_id``). None where it gives neither: an item that cannot be told from another, checked wherever it is
    met (fail closed)."""
    if not _no_id(item_id):
        return item_id
    return ("index", output_index) if type(output_index) is int else None


def _parts(item: dict[str, Any]) -> list[tuple[tuple[str, Any], str]]:
    """The parts of a Responses item a check reads, each where a stream carries it (its channel's ``(sub, at)``: a
    message's text by its ``content_index``, a call's input), with its text as given; a part with no text is none."""
    if item.get("type") == "message":
        content = item.get("content")
        return [
            (("content_index", at), part["text"])
            for at, part in enumerate(content if isinstance(content, list) else [])
            if isinstance(part, dict)
            and part.get("type") in ("output_text", "text")
            and isinstance(part.get("text"), str)
            and part["text"]
        ]
    given = _input_of(item)
    if given is None:
        return []
    itype = item.get("type")
    sub = "args" if itype in ("function_call", "mcp_call") else "input" if itype == "custom_tool_call" else "action"
    return [((sub, sub), given)]


def _digest(text: str) -> bytes:
    """What a text checked is kept as: its SHA-256, so that what an answer's items said is compared, never kept."""
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).digest()


def _wire_at(key: Any) -> dict[str, Any]:
    """Where an event Latet writes into the stream puts itself for the item ``key`` names (``_item_key``): its id, or
    none and its place for an item known by its place alone."""
    return {"item_id": None, "output_index": key[1]} if isinstance(key, tuple) else {"item_id": key}


def restore_response_item(
    ctx: RestoreContext, item: dict[str, Any], remember: bool = False, *, whole: bool = False, checked: bool = False
) -> dict[str, Any]:
    """An output item restored in a copy, remembered where ``remember``. ``whole``: no delta gave its blocks (a whole
    answer's item, or a stream's that came at once), each checked here (``RestoreContext.check``); a shell call's
    action, which no delta carries, is checked wherever it is remembered (the item's end, once), unless ``checked``
    (checked before with this very input, ``ResponsesStream``)."""
    out = copy.deepcopy(item)
    itype = out.get("type")
    if itype == "message":
        for part in out.get("content") or []:
            if part.get("type") in ("output_text", "text") and isinstance(part.get("text"), str):
                masked = part["text"]
                part["text"] = ctx.text_block(masked) if whole else ctx.text(masked)
                if remember:
                    ctx.remember_text(masked, part["text"])
    elif itype in ("function_call", "mcp_call") and isinstance(out.get("arguments"), str):
        masked = out["arguments"]
        out["arguments"] = ctx.json_block(masked, _name(out.get("name"))) if whole else ctx.json_text(masked)
        if remember:
            _remember_json_leaves(ctx, masked, out["arguments"])
    elif itype == "custom_tool_call" and isinstance(out.get("input"), str):
        masked = out["input"]
        out["input"] = ctx.text_block(masked, tool=True, name=_name(out.get("name"))) if whole else ctx.text(masked)
        if remember:
            ctx.remember_text(masked, out["input"])
    elif itype in ("local_shell_call", "shell_call") and isinstance(out.get("action"), dict):
        # An item the rule "hold" checks where a stream gives it whole and unseen.
        checking = (remember or whole) and not checked
        out["action"] = ctx.leaves_block(out["action"], itype) if checking else restore_leaves(ctx, out["action"])
    return out


class ResponsesStream(_Stream):
    """Responses events over SSE or WebSocket. Deltas are restored in place; when a channel ends with
    text still held back, the last delta of that channel (kept one event late) carries it, so the
    event count and ``sequence_number`` stay as the server sent them."""

    def __init__(self, ctx: RestoreContext) -> None:
        super().__init__(ctx)
        self.held: tuple[tuple, dict[str, Any], str] | None = None  # (channel, event, key)
        self.held_charge = 0
        self.seq_offset = 0
        # Each of the three below knows an item by ``_item_key``: its id, or with none its place in the output.
        # The items a delta gave a block of: their blocks are checked as their channels end, an item's own end restoring
        # them again unchecked (``restore_response_item``'s ``whole``) where it says the same (``_met``).
        self.channelled: set[Any] = set()
        # The items an `output_item.done` gave: the response's end checks those it gives that were never seen
        # (``_unseen``).
        self.seen: set[Any] = set()
        # What was checked of a tool call's input, and of any part of an item with no id: by ``(key, sub, at)``, its
        # channel's key, the digest (``_digest``) of what it said last, given by deltas or whole. A later event that
        # says the same there is not checked again; one that says another thing is (re-review P2-42, and re-review
        # Important 1 of 0.18.1's Tasks 1 to 3). What is known by neither id nor place is never kept here: each event
        # of it is checked.
        self.checked_parts: dict[tuple[Any, str, Any], bytes] = {}

    def _emit_held(self, tail: str = "") -> list[dict[str, Any]]:
        if self.held is None:
            return []
        _, event, key = self.held
        self.held = None
        self.budget.release(self.held_charge)
        self.held_charge = 0
        if tail:
            event[key] = event[key] + tail
        return [event]

    def _flush_texts(self) -> list[dict[str, Any]]:
        """What the text channels still hold back where the response ends with no event that ends them (a stream may
        go from its last delta to ``response.completed``): never dropped. A channel whose last delta is the one kept
        late puts it there; another's goes out as one delta of its own, before the end. A loose match at the end of a
        delta (whether a digit follows is not known yet) and an exact one that needs a word's end are held so."""
        added: list[dict[str, Any]] = []
        for chan_key in [k for k, channel in self.channels.items() if not channel.json_mode]:
            _, tail = self._end(chan_key)
            if not tail:
                continue
            if self.held is not None and self.held[0] == chan_key:
                _, event, key = self.held
                event[key] = event[key] + tail
                continue
            item, sub, at = _wire_at(chan_key[0]), chan_key[1], chan_key[2]
            if sub == "content_index":
                added.append({"type": "response.output_text.delta", **item, "content_index": at, "delta": tail})
            else:
                added.append({"type": "response.custom_tool_call_input.delta", **item, "delta": tail})
        return added

    def _end(self, chan_key: tuple[Any, str, Any]) -> tuple[str, str]:
        """The channel ``chan_key`` ended and checked: all it was given, and what it still held back, restored."""
        channel = self.channels.pop(chan_key)
        said = "".join(channel.masked)
        tail = channel.flush()
        channel.finish(self.ctx)
        self._keep(chan_key, said)
        return said, tail

    def _renumber(self, event: dict[str, Any]) -> dict[str, Any]:
        if self.seq_offset and isinstance(event.get("sequence_number"), int):
            event = dict(event)
            event["sequence_number"] += self.seq_offset
        return event

    def _ended_tools(self, item_key: Any = None, every: bool = False) -> list[dict[str, Any]]:
        """Under the rule "hold" (fix round 1 of plan 2's Task 12a): the tool inputs still open of the item ``item_key``
        (of every item: ``every``) ended and checked now, as their own `.done` would end them, where a provider ends the
        item or the response without it: a call held then stops the answer at this event (``Guard.held``), and none of
        its input went out. What a clean one held goes out in the delta kept late, or in one of its own."""
        emitted: list[dict[str, Any]] = []
        for chan_key in [k for k, c in self.channels.items() if c.tool and (every or k[0] == item_key)]:
            kind = "function_call_arguments" if self.channels[chan_key].json_mode else "custom_tool_call_input"
            _, tail = self._end(chan_key)
            if self.held is not None and self.held[0] == chan_key:
                emitted += self._emit_held(tail)
            elif tail:
                emitted += self._emit_held()
                emitted.append({"type": f"response.{kind}.delta", **_wire_at(chan_key[0]), "delta": tail})
        return emitted

    def _unseen(self, item: Any, index: int) -> bool:
        """Whether an item the response's end gives at ``index`` was never seen, so never checked: checked there under
        either rule (final review, agent M3: checking changes no byte). An item is known by its id, or with none by its
        place (``_item_key``: a message with no id given only there is checked, Task 15's parked finding); a tool call
        with no id is checked again under the rule "hold" all the same, fail closed (Ruling P2-33)."""
        if not isinstance(item, dict):
            return False
        if _no_id(item.get("id")) and self.ctx.holds and item.get("type") in _TOOL_ITEMS:
            return True
        key = _item_key(item.get("id"), index)
        parts = _parts(item)
        if self._met(key, parts):
            return False
        # A message with an id, or an item that says nothing, is checked where no event gave it (re-review P2-44);
        # what is compared by content, where nothing checked says the same: a provider may lay its end's items out
        # otherwise than its stream.
        return any(self._compared((key, *at)) for at, _ in parts) or key not in self.seen

    def _compared(self, at: tuple[Any, str, Any]) -> bool:
        """Whether the part ``at`` is passed over by what it says alone: a tool call's input, which no event may change
        after its check, and any part of an item known by its place alone, as a provider may give one place to two
        items. A message's text with an id is not: it is checked as its channel ends, and no rule holds it."""
        return isinstance(at[0], tuple) or at[1] != "content_index"

    def _met(self, key: Any, parts: list[tuple[tuple[str, Any], str]]) -> bool:
        """Whether the item ``key``, which gives ``parts`` whole, was given by deltas or checked before, saying the
        same where what it says is compared (``_compared``); else it is checked again, fail closed."""
        if key is None:
            return False
        compared = [((key, *at), text) for at, text in parts if self._compared((key, *at))]
        return all(self._was_checked(at, text) for at, text in compared) if compared else key in self.channelled

    def _was_checked(self, at: tuple[Any, str, Any], text: str) -> bool:
        """Whether the part ``at`` was checked saying ``text``, or is being given by deltas that say it so far: those
        are checked as their channel ends. Not so a tool call's under the rule "hold", of which nothing goes out before
        its check."""
        channel = self.channels.get(at)
        if channel is not None and not (channel.tool and self.ctx.holds) and "".join(channel.masked) == text:
            return True
        return at in self.checked_parts and self.checked_parts[at] == _digest(text)

    def _keep(self, at: tuple[Any, str, Any], text: str) -> None:
        """The part ``at`` checked, saying ``text``."""
        if at[0] is not None and self._compared(at):
            self.checked_parts[at] = _digest(text)

    def _ending(self, at: tuple[Any, str, Any], text: Any) -> tuple[Any, str, Any]:
        """The channel that the end of the part ``at``, which gives ``text`` whole, ends: its own; where it has none and
        gives no id, the one of the place before, whose deltas, with no id either, said the same: vLLM 0.10.1 ends an
        item at the place after the one it gave its deltas at. An end that says nothing tells no place from another."""
        if text and at not in self.channels and isinstance(at[0], tuple):
            before = (("index", at[0][1] - 1), *at[1:])
            channel = self.channels.get(before)
            if channel is not None and "".join(channel.masked) == text:
                return before
        return at

    def on_event(self, event: dict[str, Any]) -> list[dict[str, Any]] | None:
        etype = event.get("type", "")
        ended: list[dict[str, Any]] = []
        if self.ctx.holds:  # a call ended otherwise than by its `.done`: checked before anything of it goes out
            if etype == "response.output_item.done" and isinstance(event.get("item"), dict):
                ended = self._ended_tools(_item_key(event["item"].get("id"), event.get("output_index")))
            elif etype in ("response.completed", "response.done", "response.incomplete"):
                ended = self._ended_tools(every=True)
        if etype in ("response.completed", "response.done", "response.incomplete", "error") and any(
            channel.json_mode for channel in self.channels.values()
        ):
            raise _unfinished()
        if etype in _RESPONSES_DELTAS:
            key, json_mode, sub = _RESPONSES_DELTAS[etype]
            item_key = _item_key(event.get("item_id"), event.get("output_index"))
            chan_key = (item_key, sub, event.get(sub) if sub == "content_index" else sub)
            if chan_key not in self.channels:
                name = self.names.get(item_key, "")
                self.channels[chan_key] = _Channel(
                    self.ctx, json_mode, identity=chan_key, tool=sub != "content_index", name=name
                )
                if item_key is not None:  # one known by neither id nor place is checked again wherever it is met
                    self.channelled.add(item_key)
            channel = self.channels[chan_key]
            out = dict(event)
            out[key] = channel.feed(event.get(key) or "")
            emitted = self._emit_held()
            self.held_charge = _json_size(out) + 128
            self.budget.keep(self.held_charge)
            self.held = (chan_key, self._renumber(out), key)
            return emitted
        if etype in _RESPONSES_DONE:
            key, json_mode, sub = _RESPONSES_DONE[etype]
            item_key = _item_key(event.get("item_id"), event.get("output_index"))
            own = (item_key, sub, event.get(sub) if sub == "content_index" else sub)
            chan_key = self._ending(own, event.get(key))
            emitted: list[dict[str, Any]] = []
            said, tail = self._end(chan_key) if chan_key in self.channels else (None, "")
            if self.held is not None and self.held[0] == chan_key:
                emitted += self._emit_held(tail)
            else:
                emitted += self._emit_held()
                if tail:  # rare: interleaved channels; insert one delta and shift later numbers
                    delta_type = etype.replace(".done", ".delta")
                    synthetic = {"type": delta_type, "item_id": event.get("item_id"), "delta": tail}
                    if "output_index" in event:
                        synthetic["output_index"] = event["output_index"]
                    if sub == "content_index":
                        synthetic.update(output_index=event.get("output_index"), content_index=event.get(sub))
                    if chan_key != own:
                        synthetic.update(_wire_at(chan_key[0]))
                    if isinstance(event.get("sequence_number"), int):
                        synthetic["sequence_number"] = event["sequence_number"] + self.seq_offset
                        self.seq_offset += 1
                    emitted.append(synthetic)
            out = dict(event)
            if isinstance(event.get(key), str):
                value, tool = event[key], sub != "content_index"
                # What its deltas said was checked as its channel ended. Checked here: a text its end gives otherwise;
                # and a tool's input given whole in its own `.done`, no delta before it (final review, agent I1), so
                # that under the rule "hold" a call held stops the answer at this very event, none of its input gone
                # out. Its item's end, giving the same input, restores it again unchecked.
                again = (
                    said != value if said is not None else tool and not self._met(item_key, [((sub, own[2]), value)])
                )
                if again:
                    name = self.names.get(item_key, "") if tool else ""
                    out[key] = (
                        self.ctx.json_block(value, name)
                        if json_mode
                        else self.ctx.text_block(value, tool=tool, name=name)
                    )
                else:
                    out[key] = self.ctx.json_text(value) if json_mode else self.ctx.text(value)
                if again or chan_key != own:
                    self._keep(own, value)
            emitted.append(self._renumber(out))
            return emitted
        ends = etype in ("response.completed", "response.done", "response.incomplete", "response.failed", "error")
        added = self._flush_texts() if ends else []
        emitted = ended + self._emit_held() + added
        out = event
        if etype in ("response.output_item.added", "response.output_item.done") and isinstance(event.get("item"), dict):
            item_key = _item_key(event["item"].get("id"), event.get("output_index"))
            if _name(event["item"].get("name")):
                self.names[item_key] = event["item"]["name"]
            out = dict(event)
            done = etype.endswith(".done")
            if item_key is None and self.ctx.holds:  # an item that cannot be told from another: read as unread
                self.ctx.unread()
            if done and item_key is not None:
                self.seen.add(item_key)
            parts = _parts(event["item"])
            met = self._met(item_key, parts)
            # Under the rule "hold", a tool call whose item, as it is added, already carries its input is checked here
            # too (final review, agent I1), before any of it goes out; its end, or its `.done`, giving the same input
            # restores it again unchecked, and another (the whole after a part) checks it again.
            whole = not met and (done or (self.ctx.holds and _input_of(event["item"]) is not None))
            if whole:
                for at, text in parts:
                    self._keep((item_key, *at), text)
            out["item"] = restore_response_item(self.ctx, event["item"], remember=done, whole=whole, checked=met)
        elif etype in ("response.content_part.added", "response.content_part.done") and isinstance(
            event.get("part"), dict
        ):
            part = event["part"]
            if isinstance(part.get("text"), str):
                out = dict(event)
                out["part"] = {**part, "text": self.ctx.text(part["text"])}
        elif etype in ("response.completed", "response.done", "response.incomplete") and isinstance(
            event.get("response"), dict
        ):
            response = event["response"]
            if isinstance(response.get("output"), list):
                out = dict(event)
                out["response"] = {
                    **response,
                    "output": [
                        restore_response_item(self.ctx, item, whole=self._unseen(item, at))
                        for at, item in enumerate(response["output"])
                    ],
                }
        out = self._renumber(out)
        if out is event and not emitted:
            return None
        return [*emitted, out]

    def on_end(self) -> list[dict[str, Any]]:
        if any(channel.json_mode for channel in self.channels.values()):
            raise _unfinished()
        added = self._flush_texts()
        emitted = self._emit_held() + added
        super().on_end()
        return emitted

    def close(self) -> None:
        super().close()
        self.held = None
        self.held_charge = 0
        self.channelled = set()
        self.seen = set()
        self.checked_parts = {}


def restore_response_body(ctx: RestoreContext, body: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(body)
    if isinstance(out.get("output"), list):
        out["output"] = [restore_response_item(ctx, i, remember=True, whole=True) for i in out["output"]]
    return out


# --- Google's Gemini API ----------------------------------------------------------------------------------------------

# What every event of a Gemini stream repeats, and every candidate of it: an event that holds nothing else, its text
# all held back, is not sent (the next one carries the text). The rest (a prompt's feedback, grounding, citations, a
# finish) is sent, its text flushed so that no part is empty.
_GEMINI_REPEATED = frozenset(
    {
        "candidates",
        "usageMetadata",
        "usage_metadata",
        "modelVersion",
        "model_version",
        "responseId",
        "response_id",
        "createTime",
        "create_time",
        "modelStatus",
        "model_status",
    }
)
_GEMINI_CANDIDATE_REPEATED = frozenset({"index", "content", "safetyRatings", "safety_ratings"})


def _gemini_field(obj: dict[str, Any], name: str) -> tuple[str | None, Any]:
    """``obj``'s field under its camelCase name (what Google answers in) or its snake_case one: (its key, its value)."""
    snake = "".join(f"_{c.lower()}" if c.isupper() else c for c in name)
    for key in (name, snake):
        if key in obj:
            return key, obj[key]
    return None, None


def _gemini_content(candidate: Any) -> dict[str, Any] | None:
    """A candidate's content, when it holds a list of parts."""
    if not isinstance(candidate, dict):
        return None
    _, content = _gemini_field(candidate, "content")
    return content if isinstance(content, dict) and isinstance(content.get("parts"), list) else None


def _gemini_parts(candidate: Any) -> list[Any] | None:
    content = _gemini_content(candidate)
    return content["parts"] if content is not None else None


def _plain(part: Any) -> bool:
    """A part of text the model wrote for the reader: not a thought, and carrying no signature."""
    return (
        isinstance(part, dict)
        and isinstance(part.get("text"), str)
        and not part.get("thought")
        and _gemini_field(part, "thoughtSignature")[0] is None
    )


def _restore_call(ctx: RestoreContext, part: dict[str, Any], remember: bool) -> None:
    """A whole function call's arguments, restored in place, keys too; remembered leaf by leaf when ``remember``."""
    key, call = _gemini_field(part, "functionCall")
    if key is None or not isinstance(call, dict):
        return
    args_key, args = _gemini_field(call, "args")
    if args_key is None or not isinstance(args, dict):
        return
    # Remembered: its end, checked once. Its numbers are doubles, with no integer form on the wire (``doubles``).
    restored = (
        ctx.leaves_block(args, _name(call.get("name")), doubles=True)
        if remember
        else restore_leaves(ctx, args, doubles=True)
    )
    if remember:
        _remember_json_leaves(ctx, json.dumps(args), json.dumps(restored))
    call[args_key] = restored


def restore_gemini_answer(ctx: RestoreContext, body: dict[str, Any] | list[Any]) -> dict[str, Any] | list[Any]:
    """A whole answer (``generateContent``), or an array of them (``streamGenerateContent`` without ``alt=sse``, a
    stream sent at once, restored as one: ``GeminiStream``), restored in a copy: each candidate's text and each
    function call's arguments, remembered so that, sent back, they leave as the model wrote them; thoughts as the model
    wrote them."""
    if isinstance(body, list):
        stream = GeminiStream(ctx)
        events: list[Any] = []
        for answer in body:
            restored = stream.on_event(answer) if isinstance(answer, dict) else None
            events.extend([copy.deepcopy(answer)] if restored is None else restored)
        return events + stream.on_end()
    out = copy.deepcopy(body)
    candidates = _gemini_field(out, "candidates")[1]
    for candidate in candidates if isinstance(candidates, list) else []:
        for part in _gemini_parts(candidate) or []:
            if not isinstance(part, dict):
                continue
            if isinstance(part.get("text"), str) and not part.get("thought"):
                masked = part["text"]
                part["text"] = ctx.text_block(masked)
                ctx.remember_text(masked, part["text"])
            else:
                _restore_call(ctx, part, remember=True)
    return out


class GeminiStream(_Stream):
    """Gemini's events (``alt=sse``), each a whole answer holding only the new parts. Each candidate's text goes through
    a channel of its own, so that a stand-in cut between two events comes back whole; what is held back goes out before
    the next part of another kind, at the candidate's finish, or at the stream's end. Every event sent is one Gemini CLI
    and Google's JS SDK accept: no part that is empty, no candidate without parts, a signed part never merged with
    another, and kept where the model put it."""

    def _flush(self, index: Any) -> str:
        channel = self.channels.pop((index, "text"), None)
        if channel is None:
            return ""
        tail = channel.flush()
        channel.finish(self.ctx)
        return tail

    def _close(self, index: Any, path: str) -> str:
        """The end of one argument a call streams: what its channel held, its whole value remembered."""
        channel = self.channels.pop((index, "args", path), None)
        if channel is None:
            return ""
        tail = channel.flush()
        channel.finish(self.ctx)
        return tail

    def _streamed_args(self, index: Any, part: dict[str, Any]) -> None:
        """Vertex's streamed arguments (``partialArgs``): each argument's text pieces through a channel of their own,
        named by the argument's path, the call being the candidate's open one (its later events carry no name). A piece
        that ends its argument, and the call's end, flush what is held into that piece, or into one added for it. A
        number piece (`numberValue`) passes as it came, checked (``RestoreContext.number_piece``)."""
        key, call = _gemini_field(part, "functionCall")
        if key is None or not isinstance(call, dict):
            return
        if _name(call.get("name")):
            self.names[index] = call["name"]
        pieces_key, pieces = _gemini_field(call, "partialArgs")
        for piece in pieces if isinstance(pieces, list) else []:
            if not isinstance(piece, dict) or not isinstance(piece.get("jsonPath"), str):
                continue
            if (found := _gemini_field(piece, "numberValue"))[0] is not None:
                self.ctx.number_piece(found[1], self.names.get(index, ""))  # passes as it came, checked
                continue
            value_key, value = _gemini_field(piece, "stringValue")
            if value_key is None or not isinstance(value, str):
                continue
            path = piece["jsonPath"]
            channel = self.channels.get((index, "args", path))
            if channel is None:
                channel = self.channels[(index, "args", path)] = _Channel(
                    self.ctx, json_mode=False, tool=True, name=self.names.get(index, "")
                )
            piece[value_key] = channel.feed(value)
            if not _gemini_field(piece, "willContinue")[1]:
                piece[value_key] += self._close(index, path)
        if _gemini_field(call, "willContinue")[1]:
            return
        open_paths = [k[2] for k in self.channels if k[0] == index and k[1] == "args"]
        added = [{"jsonPath": path, "stringValue": tail} for path in open_paths if (tail := self._close(index, path))]
        if added:
            call.setdefault(pieces_key or "partialArgs", []).extend(added)

    def _text(self, index: Any, part: dict[str, Any]) -> str:
        channel = self.channels.get((index, "text"))
        if channel is None:
            channel = self.channels[(index, "text")] = _Channel(self.ctx, json_mode=False)
        return channel.feed(part["text"])

    def _candidate(self, candidate: dict[str, Any], index: Any, parts: list[Any]) -> tuple[list[Any], bool]:
        """A candidate's parts as they go out, and whether any changed."""
        out: list[Any] = []
        changed = False
        for part in parts:
            if _plain(part):
                restored = self._text(index, part)
                changed |= restored != part["text"]
                if restored:
                    out.append({**part, "text": restored})
                continue
            tail = self._flush(index)  # what was held goes out before a part of another kind
            if tail:
                out.append({"text": tail})
                changed = True
            if not isinstance(part, dict):
                out.append(part)
            elif isinstance(part.get("text"), str) and not part.get("thought"):  # signed: restored whole, in place
                restored = self.ctx.text_block(part["text"])
                self.ctx.remember_text(part["text"], restored)
                changed |= restored != part["text"]
                out.append({**part, "text": restored})
            else:
                before = json.dumps(part, sort_keys=True)
                part = copy.deepcopy(part)
                _restore_call(self.ctx, part, remember=True)
                self._streamed_args(index, part)
                changed |= json.dumps(part, sort_keys=True) != before
                out.append(part)
        if _gemini_field(candidate, "finishReason")[1]:
            tail = self._flush(index)
            if tail:
                changed = True
                if out and _plain(out[-1]):
                    out[-1] = {**out[-1], "text": out[-1]["text"] + tail}
                else:
                    out.append({"text": tail})
        return out, changed

    def on_event(self, event: dict[str, Any]) -> list[dict[str, Any]] | None:
        key, candidates = _gemini_field(event, "candidates")
        if key is None or not isinstance(candidates, list):
            return None
        out = copy.deepcopy(event)
        changed = False
        emptied: list[tuple[dict[str, Any], Any, list[Any]]] = []  # every part held back: content, index, parts
        for position, candidate in enumerate(out[key]):
            content = _gemini_content(candidate)
            if content is None:  # a finish with no content of its own carries what its candidate still holds
                finished = isinstance(candidate, dict) and _gemini_field(candidate, "finishReason")[1]
                if finished and (tail := self._flush(candidate.get("index", position))):
                    candidate["content"] = {"role": "model", "parts": [{"text": tail}]}
                    changed = True
                continue
            index = candidate.get("index", position)
            parts = content["parts"]
            restored, touched = self._candidate(candidate, index, parts)
            changed |= touched
            content["parts"] = restored
            if parts and not restored:
                emptied.append((content, index, parts))
        if not emptied:
            return [out] if changed else None
        repeated = set(out) <= _GEMINI_REPEATED and all(
            not isinstance(c, dict) or set(c) <= _GEMINI_CANDIDATE_REPEATED for c in out[key]
        )
        if repeated and all(not _gemini_parts(c) for c in out[key]):
            return []  # nothing but text held back: the next event carries it
        for content, index, parts in emptied:  # sent all the same: what is held goes out, so no candidate is empty
            tail = self._flush(index)
            content["parts"] = [{"text": tail}] if tail else parts  # nothing held: its parts as Google sent them
        return [out]

    def on_end(self) -> list[dict[str, Any]]:
        """What the candidates still hold when the stream ends, text and streamed arguments, in one event."""
        held: dict[Any, tuple[list[dict[str, Any]], list[dict[str, Any]]]] = {}
        for key in list(self.channels):
            texts, pieces = held.setdefault(key[0], ([], []))
            if key[1] == "text":
                if tail := self._flush(key[0]):
                    texts.append({"text": tail})
            elif tail := self._close(key[0], key[2]):
                pieces.append({"jsonPath": key[2], "stringValue": tail})
        self.close()
        candidates = [
            {
                "index": index,
                "content": {
                    "role": "model",
                    "parts": texts + ([{"functionCall": {"partialArgs": pieces}}] if pieces else []),
                },
            }
            for index, (texts, pieces) in held.items()
            if texts or pieces
        ]
        return [{"candidates": candidates}] if candidates else []
