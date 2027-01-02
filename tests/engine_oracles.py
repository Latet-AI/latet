"""0.19.0's whole reads, the oracle the tests of 0.19.1's incremental reads compare the bytes that leave with
(``read_whole``). While it is open, the engine and the mediator keep no reading across requests and add no partial one:
a conversation's reads and its marked entries are read of its set of ids (``LastStep._conversation_reads``,
``LastStep.step_counted``), a text written in nowhere never stands unread (``LastStep.found_since``, ``mediate._named``),
every strict value shown is counted (``Engine.show``), the number scope is read and its tables are made at each call
(``Engine.number_scope``, ``Engine.ready_restores``, ``pipeline._number_tables``), every part of a kept text's key is
made for each text (``Mediator._kept_key``), and a document's values are read value by value
(``mediate._values_read``). It does not change what keeps nothing across requests and changes only how a text is
read, not what leaves: the strings of a call's arguments found once for each answer (``rewrite._Strings``), the
readers of the rest (``marks._rest_places``) and the reading ahead's limits (``Mediator.read_next``); nor
``number_restores``, which both sides run as 0.19.1 wrote it.

Each function here is the production one as 0.19.0 ran it, with everything it reads of its module read there at the
call (``pipeline.X``, ``last_step.X``, ``mediate.X``), so that a test's own patch of one reaches it as it reaches the production
code."""

from __future__ import annotations

import contextlib
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from typing import Any

import pytest

from latet.engine import last_step, number_scope, pipeline
from latet.engine.last_step import LastStep
from latet.engine.marks import Marks
from latet.engine.pipeline import Engine
from latet.engine.session import Session, SlotResult
from latet.engine.types import EntityClass, SlotKind
from latet.engine.vault import Entity
from latet.gateway import mediate
from latet.gateway.mediate import Mediator
from latet.state.protocols import Left

_reading = [False]


def reading_whole() -> bool:
    """Whether ``read_whole`` is open."""
    return _reading[0]


@contextlib.contextmanager
def read_whole(on: bool = True) -> Iterator[None]:
    """The engine and the mediator reading as 0.19.0 did while it is open (the module's docstring); as they are where
    ``on`` is false."""
    if not on:
        yield
        return
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Engine, "show", _show)
        patch.setattr(LastStep, "step_counted", _step_counted)
        patch.setattr(LastStep, "found_since", _found_since)
        patch.setattr(LastStep, "_conversation_reads", _conversation_reads)
        patch.setattr(Engine, "ready_restores", _ready_restores)
        patch.setattr(Engine, "number_scope", _number_scope)
        patch.setattr(pipeline, "_number_tables", _number_tables)
        patch.setattr(mediate, "_named", _named)
        patch.setattr(mediate, "_values_read", _values_read)
        patch.setattr(Mediator, "_kept_key", _kept_key)
        _reading[0] = True
        try:
            yield
        finally:
            _reading[0] = False


# --- the engine ------------------------------------------------------------------------------------------------------


def _show(self: Engine, session: Session, ids: Iterable[str]) -> None:
    """``Engine.show``, each strict value new to the conversation counted, whatever it was shown before."""
    shown = set(ids)
    asked = [*shown, *session.domains_unread]
    unread: set[str] = set()
    read = {i: e for i in asked if (e := self.vault.in_memory(i)) is not None}
    missing = [i for i in asked if i not in read]
    if missing:
        try:
            read.update(self.vault.get_many(missing))
        except Exception as error:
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
    with self._unread_lock:
        left = (session.domains_unread - looked) | unread
        if last_step.step_ahead.get() and (left != session.domains_unread or not shown <= session.entity_ids):
            raise last_step.ShowsAhead
        if left != session.domains_unread:
            session.domains_unread = frozenset(left)
    new = shown - session.entity_ids
    if new:
        strict = sum(1 for i in new if i in unread or ((e := read.get(i)) is not None and pipeline._strict(e)))
        session.add(new)
        if strict:
            session.strict_shown += strict
        if session.kept:
            self.conversations.update(session, shown=new)


def _step_counted(self: LastStep, session: Session) -> Any:
    """``LastStep.step_counted``, counted of the conversation's set of ids at each call."""
    epoch, _, size = session.log_read()
    count, rules = self.vault.marks_count, self.engine.rules_version
    marks = self.vault.marks
    held = marks.held_in(frozenset(session.entity_ids))
    found, digest = len(held), last_step._ids_digest(held)
    name = f"{found}:{digest:032x}"
    counted = last_step.Counted(session.key, size, epoch, count, rules, found, digest, name, marks.entries)
    self._step_conversations.put(session.key, counted)
    return counted


def _found_since(self: LastStep, session: Session, texts: Sequence[str], before: Any) -> bool:
    """``LastStep.found_since``: every text is read whole."""
    return True


def _conversation_reads(self: LastStep, session: Session, marks: Marks, count: int) -> Any:
    """``LastStep._conversation_reads``, read whole of the conversation's set of ids at each call."""
    epoch, _, size = session.log_read()
    swaps = self.vault.swaps
    version = self.vault.version
    new: Collection[str] = frozenset(session.entity_ids)
    found = self.vault.get_many(new)
    missing = frozenset(i for i in new if i not in found)
    rest = last_step._Below.of(i for i in new if (mark := marks.get(i)) is not None and mark.kind == "other")
    numbers: list[str] = []
    values: list[Any] = []
    whole: list[str] = []
    for entity in found.values():
        reading = last_step.fake_reading(entity)
        values.append((entity.surrogate, entity.etype, entity.eclass))
        if reading is not None:
            values.append((reading, entity.etype, entity.eclass))
        if last_step.short_fake(entity):
            whole += [entity.surrogate] if reading is None else [entity.surrogate, reading]
        if entity.eclass == EntityClass.STRUCT and (fake := last_step.as_read(entity)[0]):
            numbers += last_step.step.number_values(fake)
    fakes, of, figures = last_step.step.Fakes(values, whole), last_step._ReadOf.of(found), last_step._Below.of(numbers)
    held = all(self.vault.in_memory(i) is e for i, e in found.items())
    read = last_step._StepReads(epoch, size, of, missing, version, count, rest, figures, fakes, swaps if held else None)
    self._step_reads.put(session.key, read)
    return read.ids, read.rest, read.numbers, fakes


def _ready_restores(self: Engine, session: Session, modes: Sequence[bool] = (False, True)) -> None:
    """``Engine.ready_restores``, no number tables made ahead: each call that asks makes them."""
    count, version, epoch = len(session.entity_ids), self.vault.version, session.loose_epoch
    like = self._tries.get((session.key, not modes[0])) if modes else None
    for json_mode in modes:
        made = self._made(session, json_mode, count, version, epoch)
        kept = self._restores.get((session.key, json_mode))
        if kept is None or kept[3] is not made:
            continue
        tries = self._tries.get((session.key, json_mode))
        if tries is None or not tries.of_list(made):
            tries = pipeline.Tries.of(made, like)
            self._tries.put((session.key, json_mode), tries)
        like = tries


def _number_scope(self: Engine, session: Session) -> tuple[Entity, ...]:
    """``Engine.number_scope``, the conversation's entities each asked of the vault at each call."""
    shown = tuple(e for i in tuple(session.entity_ids) if (e := self.vault.get(i)) is not None and e.etype == "DATA")
    return shown if any(pipeline.data_number(e) is not None for e in shown) else ()


def _number_tables(scope: Sequence[Entity]) -> Any:
    """``pipeline._number_tables``, made for every scope at each call."""
    return number_scope.made_tables(scope)


# --- the mediator ----------------------------------------------------------------------------------------------------


def _named(keyed: Any, counted: Any) -> tuple[bytes, bytes | None]:
    """``mediate._named``, no key without the conversation's name: no reading stands unread."""
    keyed.update(mediate._framed(counted.name if counted is not None else "-1").encode())
    return keyed.digest(), None


def _written_whole(result: SlotResult) -> bool:
    """Whether ``result`` is one fake Latet wrote whole (a JSON number a rule masked)."""
    if len(result.replacements) != 1:
        return False
    (only,) = result.replacements
    return only.start == 0 and len(only.replacement) == len(result.text)


def _values_read(
    values: Mapping[tuple[str, str | None, bool], SlotResult], kinds: Any, both: bool, digits_only: bool
) -> tuple[list[Any], list[int], list[str]]:
    """``mediate._values_read``, value by value: which values the step reads and, of them, a tool's numbers the one
    test of both sides reads; and each one's parts of the key framed alone, whose join is the string 0.19.0 framed with
    the rest (a list's framing is its parts' framings joined: ``mediate._framed``)."""
    places: list[Any] = []
    numbers: list[int] = []
    for place, result in values.items():
        if not result.text or not mediate._may_be_read(kinds[place[2], result.recalled][2], result.text):
            continue
        if both and place[2]:
            if _written_whole(result):
                continue
            if digits_only and mediate._digits(result.text) < mediate.DIGITS_SHORTEST:
                continue
            numbers.append(len(places))
        places.append((place, result))
    framed = [
        mediate._framed(f"{field or ''}|{int(number)}{int(result.recalled)}", mediate._own_places(result), result.text)
        for (_, field, number), result in places
    ]
    return places, numbers, framed


def _kept_key(
    self: Mediator,
    left: Left,
    kind: SlotKind,
    session: Session,
    from_model: bool,
    path: str | None,
    tool: str | None,
    typed: frozenset[str],
    numbers_back: bool,
    calls: bool,
    *,
    gated: bool,
    numbers: bool,
    both: bool,
) -> tuple[bytes, int, bool]:
    """``Mediator._kept_key``, every part made for each text."""
    vault = self.engine.vault
    scope = self.engine.scope(session)
    flags = (
        f"{int(from_model)}{int(gated)}{int(self.engine.last_step.step_resumed(session))}{int(numbers_back)}"
        f"{int(session.history_unread)}{int(numbers)}{int(calls)}{int(left.exact)}"
    )
    named = from_model or both
    where = mediate._framed(
        session.key, kind.value, flags, path or "", tool or "",
        f"{self.engine.rules_version}|{scope.key if scope else ''}", ",".join(sorted(typed)),
        str(self.engine.last_step.step_conversation(session) if named else -1), left.text,
    )  # fmt: skip
    message = b"K\x00" + where.encode("utf-8", "surrogatepass")
    key = mediate.hmac.new(vault.cache_key, message, mediate.hashlib.sha256).digest()
    count = vault.marks_count
    kept = self._stepped.get(key)
    return key, count, kept is not None and kept[0] == count
