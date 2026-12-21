"""The answer's number tables made once (0.19.1's Task 5, the survey's S1 and S2): the tables a tool call's `DATA`
numbers are restored by, by value (``pipeline._number_tables``: the numbers of the scope's fakes, their forms as
written, the scope's values), made once for the scope ``Engine.number_scope`` gives, itself kept while the conversation's
log, the epoch of its ids, the vault's version, the rules' version, the marks' count and what memory holds are those it
was made at; made where the request is prepared (``Engine.ready_restores``), off the event loop. A tool call's input is
read for its JSON strings once, for its restore and for the memory of the model's texts alike. Every answer restores
what 0.19.0's did, its tables made for each call (``pipeline.READ_WHOLE``), byte for byte."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from latet.bridge.api import Bridge
from latet.engine import json_numbers, pipeline
from latet.engine.pipeline import SPACE_BLOCK_BYTES, SPACE_CACHE_BYTES, Engine, Session, _number_tables
from latet.engine.types import EntityClass
from latet.engine.vault import Entity
from latet.gateway.mediate import Mediator
from latet.protocols import rewrite
from latet.protocols.sse import serialize

from .test_conversation_loose import PROTOCOLS, _stream
from .test_conversation_loose import _whole as _whole_answer
from .test_given_back import _mediator, _prepare
from .test_unmask_checked import _learn

# The amounts a tool's result shows the conversation, each with the fake the vault keeps for it: two whose fakes are one
# number (`2145.10`, `2145.1`: refused, by either form), one whose fake's number is another's value (`6080.00`: refused).
VALUES = [
    ("4500.00", "9974.76"),
    ("1250.50", "8312.07"),
    ("7300.00", "2145.10"),
    ("6100.00", "2145.1"),
    ("3311.20", "6080.00"),
    ("6080.00", "1709.45"),
]
DOC = json.dumps({f"v{n}": value for n, (value, _) in enumerate(VALUES)})
TURNS = [("user", "check the invoice"), ("call", ("invoice", "{}")), ("result", DOC)]
# A value the vault keeps whose fake has the first fake's number (shown later, it refuses that number), one another
# conversation keeps later (the vault's version moves), and the fourth value given another fake (`2145.10` is one
# fake's number alone then).
LATER = ("5555.50", "9974.760")
ELSEWHERE = ("8800.00", "4417.32")
REDRAWN = ("6100.00", "3021.55")
BRIDGE = "3d2f9b84-6a1c-4e0f-b7d5-91c2e8a4f6b3"  # the plugin's session (a UUID)
SAID = "Total 9,974.76, then 8,312.07."

# A tool call's input: strings that write the fakes' numbers otherwise (regrouped, another point, trailing zeros), as
# written, and the values; and JSON numbers, the fakes' among them.
_STRINGS = [
    "9,974.76", "9974.760", "9 974.76", "8.312,07", "8 312,07", "2,145.10", "2145.10", "2.145,1", "6,080.00",
    "1,709.45", "4500.00", "9974.76", "ref 12", "pay 9,974.76 and 1,709.45 now", "9,974.760", "x",
]  # fmt: skip
_NUMBERS = ["9974.760", "9974.76", "2145.10", "2145.1", "8312.07", "6080.00", "1709.450", "-9974.76", "1e2", "12"]
_VALUE = st.one_of(
    st.lists(st.sampled_from(_STRINGS), min_size=1, max_size=3).map(lambda parts: json.dumps(" ".join(parts))),
    st.sampled_from(_NUMBERS),
)
_ARGS = st.lists(_VALUE, min_size=1, max_size=6).map(
    lambda values: "{" + ", ".join(f'"k{n}": {value}' for n, value in enumerate(values)) + "}"
)
# An input that tells each move apart: the numbers of two fakes that are one number, of one a fake shown later shares,
# of a fake whose number is a value, a fake's number regrouped.
_EVERY_FORM = '{"k0": "2,145.10 9,974.76", "k1": 9974.760, "k2": "1,709.45 6,080.00", "k3": 2145.1, "k4": "8 312,07"}'
# What moves between the request and its answer: nothing, a value of the vault shown to the conversation (the length
# of its log alone), one another conversation keeps (the vault's version alone), a value of the conversation given
# another fake (the version, and what memory holds under its id), a value marked (the marks' count), the rules, a
# Forget heard from another instance (the epoch of its ids, an entry gone), and one followed by a value shown (the
# epoch alone: as many entries as before).
_MOVES = ["none", "shown", "kept", "redrawn", "marked", "rules", "dropped", "swapped"]


@contextmanager
def _whole(whole: bool) -> Iterator[None]:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(pipeline, "READ_WHOLE", whole)
        yield


def _move(mediator: Mediator, session: Session, move: str, entities: list[Entity]) -> None:
    """``move`` made in ``session``, whose values are ``entities`` (``VALUES``, then ``LATER``, which it was not
    shown)."""
    engine = mediator.engine
    if move in ("shown", "swapped"):
        if move == "swapped":
            session.drop([entities[2].id])
        engine.show(session, [entities[-1].id])
    elif move == "kept":
        _learn(engine, "DATA", EntityClass.STRUCT, *ELSEWHERE)
    elif move == "redrawn":
        _learn(engine, "DATA", EntityClass.STRUCT, *REDRAWN)
    elif move == "marked":
        engine.vault.mark([entities[1].id])
    elif move == "rules":
        engine.rules_changed()
    elif move == "dropped":
        session.drop([entities[2].id])  # `2145.1` is one fake's number alone now: put back


def _wire(mediator: Mediator, prepared: Any, protocol: str, args: str, stream: bool) -> bytes:
    """The answer as the client got it, every byte: streamed, or whole."""
    if stream:
        transform = mediator.response_transform(prepared, "text/event-stream", None)
        assert transform is not None
        events = _stream(protocol, SAID, args)
        return b"".join(transform.feed(serialize(kind, json.dumps(event))) for kind, event in events) + transform.end()
    transform = mediator.response_transform(prepared, "application/json", None)
    assert transform is not None
    return transform.feed(json.dumps(_whole_answer(protocol, SAID, args)).encode()) + transform.end()


def _restored(protocol: str, stream: bool, move: str, args: str, whole: bool, parsed: list[str]) -> list[Any]:
    """Everything an answer whose tool call's input is ``args`` gives, ``move`` made between its request and it: the
    client's bytes, the input restored as a text with its replacements and refusals and what the memory of the model's
    texts was handed of it (``RestoreContext.restored_in``), and the plugin's restore of the same input. ``parsed``:
    each text read for its JSON strings (``rewrite.json_strings``); the input, once at most where it is restored as a
    text."""
    with _whole(whole):
        mediator = _mediator("max")
        engine = mediator.engine
        entities = [_learn(engine, "DATA", EntityClass.STRUCT, value, fake) for value, fake in [*VALUES, LATER]]
        prepared = _prepare(mediator, protocol, TURNS, stream=stream)
        assert prepared.block_reason is None and prepared.session is not None
        assert {e.id for e in entities[:-1]} <= prepared.current and entities[-1].id not in prepared.session.entity_ids
        _move(mediator, prepared.session, move, entities)
        out: list[Any] = [_wire(mediator, prepared, protocol, args, stream)]
        ctx = mediator.restore_context(prepared.session, prepared.current)
        checked: list[Any] = []
        ctx.checked = checked.append
        parsed.clear()
        text = ctx.json_text(args)
        assert parsed.count(args) <= 1, parsed  # for its restore and the memory's notes alike
        [done] = checked
        out += [text, done.ids, done.spans, done.sources, [(r.start, r.end, r.entity_id) for r in done.refused]]
        out.append(sorted(ctx.restored_in.items()))
        bridge = Bridge(mediator, "token")
        bridge._mask({"session": BRIDGE, "items": [{"text": DOC, "kind": "tool_result", "tool": "Bash"}]})
        _move(mediator, bridge._session({"session": BRIDGE}), move, entities)
        out.append(bridge._rehydrate({"session": BRIDGE, "items": [args], "model": True, "json": True})[:2])
        return out


@pytest.mark.parametrize("put_back", [True, False], ids=["numbers put back", "numbers stay"])
def test_number_restores_read_the_same_with_tables_made_once(monkeypatch, put_back):
    """Over random tool calls (the fakes' numbers in strings written otherwise, as written, the values, and as JSON
    numbers) in each protocol, streamed and whole, with something moved between the request and its answer or not,
    each answer gives the client the bytes, the restores, the refusals and the memory's notes it gives where the tables
    are made for each call (``READ_WHOLE``, 0.19.0's), and so does the plugin; the tables made once were read again,
    and a tool call's input restored as a text was read for its JSON strings once."""
    monkeypatch.setattr(json_numbers, "NUMBERS_PUT_BACK", put_back)
    made: dict[bool, int] = {True: 0, False: 0}
    real = pipeline._made_tables

    def counted(scope: Any) -> Any:
        made[pipeline.READ_WHOLE] += 1
        return real(scope)

    monkeypatch.setattr(pipeline, "_made_tables", counted)
    parsed: list[str] = []
    parse = rewrite.json_strings

    def noted(raw: str) -> list[tuple[int, int]]:
        parsed.append(raw)
        return parse(raw)

    monkeypatch.setattr(rewrite, "json_strings", noted)
    once: list[bool] = []

    @settings(max_examples=40, deadline=None, derandomize=True, database=None,
              suppress_health_check=[HealthCheck.too_slow])  # fmt: skip
    @given(st.sampled_from(PROTOCOLS), st.booleans(), st.sampled_from(_MOVES), _ARGS)
    @example("chat", True, "none", _EVERY_FORM)
    @example("anthropic", True, "shown", _EVERY_FORM)
    @example("responses", False, "kept", _EVERY_FORM)
    @example("gemini", True, "redrawn", _EVERY_FORM)
    @example("chat", False, "marked", _EVERY_FORM)
    @example("anthropic", False, "rules", _EVERY_FORM)
    @example("responses", True, "dropped", _EVERY_FORM)
    @example("chat", True, "swapped", _EVERY_FORM)
    def check(protocol: str, stream: bool, move: str, args: str) -> None:
        restored = _restored(protocol, stream, move, args, False, parsed)
        assert restored == _restored(protocol, stream, move, args, True, parsed)
        once.append(bool(restored[2]))  # values put back in the input restored as a text: 0.19.0 read it twice

    check()
    assert 0 < made[False] < made[True]
    assert any(once)


# --- what makes the tables again ---------------------------------------------------------------------------------------


def _shown(engine: Engine) -> tuple[Session, list[Entity]]:
    """A conversation shown ``VALUES``; the vault keeps ``LATER`` too, which it was not shown."""
    entities = [_learn(engine, "DATA", EntityClass.STRUCT, value, fake) for value, fake in [*VALUES, LATER]]
    session = engine.session("numbers")
    engine.show(session, [entity.id for entity in entities[:-1]])
    return session, entities


def _moved(part: str) -> Callable[[Engine, Session, list[Entity]], Session]:
    """What moves ``part`` of what the conversation's number scope is kept by; the conversation it is read for after."""

    def move(engine: Engine, session: Session, entities: list[Entity]) -> Session:
        if part == "session key":  # another conversation shown the same values
            other = engine.session("other")
            engine.show(other, [entity.id for entity in entities[:-1]])
            return other
        if part == "log size":
            engine.show(session, [entities[-1].id])  # a value the vault kept before: its version stays
        elif part == "epoch":
            session.drop([])  # as a Forget heard from another instance that took nothing out of it
        elif part == "vault version":
            _learn(engine, "DATA", EntityClass.STRUCT, *ELSEWHERE)
        elif part == "rules version":
            engine.rules_changed()
        elif part == "marks count":
            engine.vault.mark([entities[0].id])
        elif part == "swaps":
            engine.vault.swaps += 1  # an entity memory held replaced by another, or let go of
        return session

    return move


@pytest.mark.parametrize(
    "part",
    ["session key", "log size", "epoch", "vault version", "rules version", "marks count", "swaps"],
)
def test_a_new_entry_or_vault_version_makes_new_tables(monkeypatch, part):
    """The tables are made where the request is prepared (``ready_restores``), read by each answer's call while
    nothing moved, made again once any part of what the conversation's number scope is kept by moved: the
    conversation, the length of its log, the epoch of its ids, the vault's version, the rules' version, the marks'
    count, what memory holds. Read whole (``READ_WHOLE``), they are made for each call, as 0.19.0 made them."""
    made: list[tuple[Entity, ...]] = []
    real = pipeline._made_tables

    def counted(scope: Any) -> Any:
        made.append(tuple(scope))
        return real(scope)

    monkeypatch.setattr(pipeline, "_made_tables", counted)
    engine = _mediator("max").engine
    session, entities = _shown(engine)
    engine.ready_restores(session)
    assert len(made) == 1  # made off the event loop, where the request is prepared
    scope = engine.number_scope(session, frozenset())
    assert {e.id for e in scope} == {e.id for e in entities[:-1]}
    tables = _number_tables(scope)
    assert _number_tables(engine.number_scope(session, frozenset())) is tables and len(made) == 1
    assert pipeline.conversation_numbers('{"a": "9,974.76"}', scope, frozenset())[0].replacement == "4,500.00"
    assert len(made) == 1  # read again by the answer's call, not made

    session = _moved(part)(engine, session, entities)
    again = engine.number_scope(session, frozenset())
    assert again is not scope
    assert _number_tables(again) is not tables and len(made) == 2
    engine.ready_restores(session)
    assert _number_tables(engine.number_scope(session, frozenset())) is _number_tables(again) and len(made) == 2

    with _whole(True):  # 0.19.0's: the scope read and its tables made at each call
        whole = engine.number_scope(session, frozenset())
        assert whole == again and whole is not again
        _number_tables(again)
        _number_tables(again)
    assert len(made) == 4


@pytest.mark.parametrize("why", ["an id the vault does not find", "heavier than a space keeps"])
def test_a_scope_not_kept_has_no_tables_made_ahead(monkeypatch, why):
    """Where the conversation's number scope is not kept (it holds an id the vault does not find, and is read again at
    each use; it weighs more than a server's space keeps, ``SPACE_NUMBERS_LARGEST``), its request makes no tables
    ahead (``ready_restores``): no answer would read them. Its answer's call makes them where it asks, as 0.19.0 did,
    and restores what 0.19.0 restored."""
    made: list[tuple[Entity, ...]] = []
    real = pipeline._made_tables

    def counted(scope: Any) -> Any:
        made.append(tuple(scope))
        return real(scope)

    monkeypatch.setattr(pipeline, "_made_tables", counted)
    engine = _mediator("max").engine
    session, _ = _shown(engine)
    if why == "an id the vault does not find":
        engine.show(session, [engine.vault.entity_id("DATA", "1111.11")])  # never learnt, or let go of elsewhere
    else:
        monkeypatch.setattr(pipeline, "SPACE_NUMBERS_LARGEST", 64)
        engine.bound(SPACE_CACHE_BYTES, SPACE_BLOCK_BYTES)
    engine.ready_restores(session)
    assert engine._number_scopes.get(session.key) is None
    assert made == []  # nothing made ahead that no answer reads
    scope = engine.number_scope(session, frozenset())
    assert pipeline.conversation_numbers('{"a": "9,974.76"}', scope, frozenset())[0].replacement == "4,500.00"
    assert len(made) == 1  # made by the call that asks, as 0.19.0 made them
