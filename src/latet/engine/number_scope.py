"""A conversation's `DATA` numbers as its answer's tool calls put them back by value: the tables a scope's numbers
are read by (``NumberTables``, made once for a conversation's scope: ``NumberScope``), what the engine keeps of a
conversation's scope (``NumbersShown``), and the restores of the numbers a text writes with other separators or
grouping (``number_restores``)."""

from __future__ import annotations

import bisect
import functools
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from latet.engine.loose import DATA_NUMBER_DIGITS, number_key, number_runs, number_value
from latet.engine.rehydrate import Restore
from latet.engine.vault import Entity, as_read, data_number, data_number_like


@dataclass(frozen=True, slots=True)
class NumberTables:
    """What ``number_restores`` reads the `DATA` numbers of a scope by (``made_tables``): the entities of each number
    a fake of the scope is (``vault.data_number``, by ``loose.number_value``: `9974.76` for `9,974.760`), in the scope's
    order (``fakes``); every fake of the scope as written and as it reads (``written``); the number of each `DATA` value
    of the scope (``values``). Never printed: it holds the conversation's entities."""

    fakes: Mapping[str, tuple[Entity, ...]] = field(repr=False)
    written: frozenset[str] = field(repr=False)
    values: frozenset[str] = field(repr=False)


def made_tables(scope: Sequence[Entity]) -> NumberTables:
    """``NumberTables`` of ``scope``, made now; none past ``fakes`` where no fake of the scope is a number."""
    fakes: dict[str, list[Entity]] = {}
    for entity in scope:
        if (key := data_number(entity)) is not None:
            fakes.setdefault(number_value(key), []).append(entity)
    if not fakes:
        return NumberTables({}, frozenset(), frozenset())
    written = frozenset(form for entity in scope for form in (entity.surrogate, as_read(entity)[0]))
    values = frozenset(number_value(key) for e in scope if e.etype == "DATA" and (key := number_key(as_read(e)[1])))
    return NumberTables({number: tuple(claimed) for number, claimed in fakes.items()}, written, values)


class NumberScope(tuple[Entity, ...]):
    """A conversation's `DATA` entities as ``Engine.number_scope`` gives them (``Engine._numbers_shown``), and the
    tables ``number_restores`` reads their numbers by (``tables``), made once, where its request is prepared
    (``Engine.ready_restores``) or by the first call that asks: an entity is never changed in place, so the tables of a
    scope are those it makes at any time. The scope travels with each answer's context (``RestoreContext.number_scope``,
    the plugin's bridge, the recorder's snapshot), its tables with it. Never printed: it holds the conversation's
    entities."""

    @functools.cached_property
    def tables(self) -> NumberTables:
        return made_tables(self)


# What a conversation's `DATA` entity weighs in its number scope, its tables made or not (``NumbersShown.weight``): its
# slot, and its share of the tables (``NumberTables``: its fake's number with the tuple that holds it, its fake's forms
# as written and its value's number, each in a set). About 250 bytes measured for 1,000 amounts, 280 for 10,000;
# rounded up.
_NUMBER_ENTITY_BYTES = 320


@dataclass(frozen=True, slots=True)
class NumbersShown:
    """A conversation's `DATA` entities as the `DATA` numbers of a tool call are put back by (``Engine.number_scope``),
    with the tables made of them once asked for (``NumberScope.tables``), whether one of them is a number
    (``vault.data_number``), and what they were read at (``made_at``): the epoch of its ids and the length of its log
    (``Session.ids_epoch``, ``Session.entity_log``), the vault's version, the marks' count, the rules' version and the
    vault's ``swaps`` (an entity memory held replaced or let go of)."""

    made_at: tuple[int, int, int, int, int, int]
    scope: NumberScope
    numbered: bool

    def weight(self) -> int:
        """What it takes, roughly: its entities' slots and their share of the tables, made or not."""
        return sys.getsizeof(self.scope) + _NUMBER_ENTITY_BYTES * len(self.scope)


def clear_numbers(shown: str, fakes: Sequence[tuple[int, int]]) -> set[str]:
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


def number_restores(
    text: str, tables: NumberTables, shown: str = "", shown_fakes: Sequence[tuple[int, int]] = ()
) -> list[Restore]:
    """The restores of the `DATA` numbers of a scope (``vault.data_number``; ``tables``, made of it:
    ``pipeline._number_tables``) that ``text`` writes with other separators or grouping: each run of it that is one
    number (``loose.number_runs``, one reading) of ``loose.DATA_NUMBER_DIGITS`` digits or more, the number of such a
    fake (``loose.number_value``: `9,974.760` is `9974.76`), as an exact pattern of that run, which puts back the fake's
    value in the run's layout (``loose.number_like``: `4,500.00` for `9,974.76`); refused (left as written, reported
    `ambiguous`) where two fakes of the scope have that number, a value of the scope is it, or ``shown`` holds it in
    clear, outside its fakes (``shown_fakes``, their places): a prose amount the model may write again
    (``clear_numbers``). A run that is a fake of the scope as written is the exact restore's: none is made for it (its
    number may be another fake's too). Reads ``text`` and ``shown`` alone: the scope is read once, for its tables."""
    fakes = tables.fakes
    if not fakes:
        return []
    written, values = tables.written, tables.values
    clear = clear_numbers(shown, shown_fakes) if shown else frozenset()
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
