"""The key a text kept as it left is read again by (``Mediator._kept_key``, K; 0.19.1's Task 4, the survey's K1): the
parts of it that come before the text's own (the conversation, where the text sits and the step's gate, the rules and
its project's, the ids typed before it, the conversation's marked entries) framed and fed to a keyed hash once, kept
with what they were made at (the length of the conversation's log, the epoch of its ids, the marks' count, the rules'
version, its project's rules, whether it was shown a strict value, the ids typed before the text, by their object, and
the vault's version), and copied for each text. Each text's key is 0.19.0's to the byte (``pipeline.READ_WHOLE``), and
once any of what they were made at moves, they are made again."""

from __future__ import annotations

import contextlib
import contextvars
import hmac
import json
from collections.abc import Iterator
from typing import Any

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from latet.engine import pipeline
from latet.engine.pipeline import RequestScope, Scope, Session, request_scope
from latet.engine.types import EntityClass, SlotKind
from latet.engine.vault import Entity
from latet.gateway import mediate
from latet.gateway.mediate import Mediator
from latet.state.protocols import Left

from .test_given_back import AMOUNT, AMOUNT_FAKE, CODE, CODE_FAKE, _given, _mediator, _prepare
from .test_unmask_checked import _learn

# Phones given back (marked) or not: none is a strict value (``Session.strict_shown``), so that showing one moves the
# conversation's log alone. A code is one: showing it opens the step's gate.
PHONES = [(f"+39 347 555 12{n:02d}", f"+39 348 864 10{n:02d}") for n in range(6)]
CODES = [("PO-5512-0098", "QX-7741-2290"), ("INV-7310-4482", "KXB-2291-0457")]
# Texts as they left: JSON documents, one long, one whose length in characters is not its length in bytes (an accent, a
# sign out of the basic plane, a lone surrogate, which the key encodes as it stands).
TEXTS = [
    '{"n": 1}',
    '{"to": "+39 347 555 1200", "note": "call back"}',
    '{"rows": [' + ", ".join(f'{{"id": {n}, "ref": "pallet {n:05d}"}}' for n in range(300)) + "]}",
    '{"note": "caff' + chr(0xE8) + " " + chr(0x2615) + " " + chr(0x1F600) + " " + chr(0xD83D) + '"}',
]


class _Counting:
    """``hmac`` as the mediator reads it, each keyed hash begun with K's tag noted (``made``): the making of the parts
    of K that come before a text's own, which a key made whole for its text (0.19.0's) makes too."""

    def __init__(self, made: list[bytes]) -> None:
        self.made = made

    def new(self, key: bytes, msg: bytes | None = None, digestmod: Any = "") -> Any:
        if msg is not None and msg[:2] == b"K\x00":
            self.made.append(msg)
        return hmac.new(key, msg, digestmod)

    def __getattr__(self, name: str) -> Any:
        return getattr(hmac, name)


def _making(monkeypatch: pytest.MonkeyPatch) -> list[bytes]:
    """Each making of the parts of K before a text's own, in turn (``_Counting``)."""
    made: list[bytes] = []
    monkeypatch.setattr(mediate, "hmac", _Counting(made))
    return made


@contextlib.contextmanager
def _whole() -> Iterator[None]:
    """0.19.0's key while it is open: every part made for each text (``pipeline.READ_WHOLE``)."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(pipeline, "READ_WHOLE", True)
        yield


def _kept_key(
    mediator: Mediator, session: Session, text: str, way: dict[str, Any], typed: frozenset[str]
) -> tuple[bytes, int, bool]:
    """K of ``text`` sitting where ``way`` says, as ``Mediator._step_kept`` asks it: the step's gate, whether its rules
    read a JSON document's numbers and what decides ``both`` asked of the engine as it asks them, unless ``way`` gives
    them."""
    engine = mediator.engine
    kind, from_model, numbers_back = way["kind"], way["from_model"], way["numbers_back"]
    hides = not from_model and engine.hides_numbers(session, numbers_back)
    flags = {
        "gated": way.get("gated", engine.step_open(session)),
        "numbers": way.get("numbers", engine.json_numbers(session, kind, way["tool"], way["path"])),
        "both": way.get("both", kind == SlotKind.TOOL_RESULT and hides),
    }
    return mediator._kept_key(
        Left(text, (), way["exact"]), kind, session, from_model, way["path"], way["tool"], typed, numbers_back,
        way["calls"], **flags,
    )  # fmt: skip


# The ways a text sits, as ``_step_kept`` asks its key: a model's call, a tool's result whose numbers the one test of
# both sides reads, one under a path whose rules may read its numbers, a text whose replacements do not stand in it.
WAYS: list[dict[str, Any]] = [
    {"kind": SlotKind.TOOL_INPUT, "from_model": True, "path": None, "tool": "invoice", "numbers_back": False,
     "calls": True, "exact": True},
    {"kind": SlotKind.TOOL_RESULT, "from_model": False, "path": None, "tool": "invoice", "numbers_back": True,
     "calls": False, "exact": True},
    {"kind": SlotKind.TOOL_RESULT, "from_model": False, "path": "rows", "tool": "prices", "numbers_back": False,
     "calls": False, "exact": True},
    {"kind": SlotKind.TOOL_RESULT, "from_model": False, "path": None, "tool": "invoice", "numbers_back": True,
     "calls": False, "exact": False},
]  # fmt: skip

# The ops of a conversation's history between its texts' keys (each text asked in every way, with one of the lists
# of ids typed): each moves what the parts were made at, or nothing (a value shown again, a Forget of a value never
# shown).
_ENTRY = st.integers(0, len(PHONES) + len(CODES) - 1)
_OPS = st.lists(
    st.one_of(
        st.tuples(st.just("key"), st.integers(0, len(TEXTS) - 1), st.integers(0, 2)),
        st.tuples(st.just("show"), _ENTRY),
        st.tuples(st.just("mark"), _ENTRY),
        st.tuples(st.just("forget"), _ENTRY),
        st.tuples(st.just("rules")),
        st.tuples(st.just("scope"), st.integers(0, 2)),
        st.tuples(st.just("learn")),
        st.tuples(st.just("strict")),
        st.tuples(st.just("typed")),
    ),
    min_size=1,
    max_size=24,
)


def test_the_kept_key_is_the_same_bytes_with_its_part_made_once(monkeypatch):
    """Over a conversation's history (values shown, marked, forgotten; the rules, its project, the ids typed, the vault
    and the step's gate moving), each text's K is 0.19.0's (``READ_WHOLE``), byte for byte, in each of the ways a text
    sits; the parts before a text's own are made at most once for two texts asked in turn, and not at all where
    nothing moved since they were made for that way and the same ids typed (one kept for each way: the ids typed
    before a request's texts change along it, never back)."""
    made = _making(monkeypatch)

    @settings(max_examples=100, deadline=None, derandomize=True, database=None,
              suppress_health_check=[HealthCheck.too_slow])  # fmt: skip
    @given(_OPS)
    @example([("key", 0, 0), ("show", 1), ("key", 0, 0)])  # its log longer: a marked value more
    @example([("key", 0, 0), ("forget", 2), ("show", 1), ("key", 0, 0)])  # as long, its epoch moved
    @example([("key", 0, 0), ("mark", 2), ("key", 0, 0)])  # a value it was shown, marked
    @example([("key", 0, 1), ("key", 0, 2), ("key", 0, 1)])  # other ids typed, then the first again
    @example([("key", 0, 0), ("key", 1, 0), ("key", 2, 0)])  # nothing moved: copied
    def check(ops: list[tuple[Any, ...]]) -> None:
        mediator = _mediator(profile="balanced")
        engine = mediator.engine
        entries: list[Entity] = [_learn(engine, "PHONE", EntityClass.PII, v, f) for v, f in PHONES]
        entries += [_learn(engine, "DATA", EntityClass.STRUCT, v, f) for v, f in CODES]
        engine.vault.mark([entries[0].id, entries[1].id])
        session = engine.session("history")
        engine.show(session, [entries[0].id, entries[2].id])
        scopes = [None, *(Scope(key=k, tag=k, masker=engine.masker) for k in ("north", "south"))]
        typed = [frozenset(), frozenset({entries[0].id}), frozenset({entries[0].id, entries[3].id})]
        learnt = 0
        moves = 0  # the ops since the history began, but keys
        keyed: dict[int, tuple[int, int]] = {}  # each way's last key: the ops counted then, the ids typed
        tokens: list[contextvars.Token[Any]] = []
        try:
            for op in ops:
                if op[0] == "key":
                    text, other, ids = TEXTS[op[1]], TEXTS[(op[1] + 1) % len(TEXTS)], op[2]
                    for way in range(len(WAYS)):
                        made.clear()
                        first = _kept_key(mediator, session, text, WAYS[way], typed[ids])
                        second = _kept_key(mediator, session, other, WAYS[way], typed[ids])
                        assert len(made) <= 1  # the parts made once for both texts, at most
                        if keyed.get(way) == (moves, ids):
                            assert made == []  # nothing moved since they were made: copied
                        keyed[way] = (moves, ids)
                        with _whole():
                            assert _kept_key(mediator, session, text, WAYS[way], typed[ids]) == first
                            assert _kept_key(mediator, session, other, WAYS[way], typed[ids]) == second
                    continue
                moves += 1
                if op[0] == "show":
                    engine.show(session, [entries[op[1]].id])
                elif op[0] == "mark":
                    engine.vault.mark([entries[op[1]].id])
                elif op[0] == "forget":
                    session.drop([entries[op[1]].id])  # a Forget's, on the conversation
                elif op[0] == "rules":
                    engine.rules_changed()
                elif op[0] == "scope":
                    tokens.append(request_scope.set(RequestScope(session=session, scope=scopes[op[1]])))
                elif op[0] == "learn":
                    learnt += 1
                    _learn(engine, "PHONE", EntityClass.PII, f"+39 351 444 {learnt:04d}", f"+39 352 777 {learnt:04d}")
                elif op[0] == "strict":
                    session.strict_shown = max(session.strict_shown, 1)  # as Valkey's larger count lands
                else:  # the ids typed before each text, the same, each in another object
                    typed = [frozenset(list(ids)) for ids in typed]
        finally:
            for token in reversed(tokens):
                request_scope.reset(token)
            mediator.close()

    check()


# --- each of what the parts were made at, moved ----------------------------------------------------------------------

# The way a text sits in each of these: a model's call, the conversation's marked entries named in its key, the step's
# gate and the rest of its flags given, so that only what the parts were made at moves between its two keys.
_CALL = {**WAYS[0], "gated": False, "numbers": False, "both": False}
_TEXT = TEXTS[1]


def _values(mediator: Mediator, session: Session, typed: frozenset[str]) -> dict[str, Any]:
    """What K's parts before a text's own are kept with, as they are now."""
    engine = mediator.engine
    scope = engine.scope(session)
    return {
        "log size": len(session.entity_log),
        "epoch": session.ids_epoch,
        "marks count": engine.vault.marks_count,
        "rules version": engine.rules_version,
        "scope key": scope.key if scope is not None else "",
        "strict shown": session.strict_shown > 0,
        "typed": typed,
        "vault version": engine.vault.version,
    }


def _moved(before: dict[str, Any], after: dict[str, Any]) -> set[str]:
    return {
        name for name in before if (before[name] is not after[name] if name == "typed" else before[name] != after[name])
    }


# Each of them, in turn, and those that move 0.19.0's key of the same text with them.
MOVES = ["log size", "epoch", "marks count", "rules version", "scope key", "strict shown", "typed", "vault version"]
_KEY_MOVES = {"log size", "epoch", "marks count", "rules version", "scope key", "typed"}


def _move(
    moved: str, mediator: Mediator, session: Session, phones: list[Entity], typed: frozenset[str],
    stack: contextlib.ExitStack,
) -> frozenset[str]:  # fmt: skip
    """``moved`` moved alone; the ids typed before the text from now on: the conversation shown a marked value (its log
    longer, its marked entries more), a Forget and a value shown so that its log is as long (its epoch moved, its marked
    entries others), a value it was shown marked, the rules moved, another project's rules, a strict value counted (as
    Valkey's larger count lands: the gate given), other ids typed, a value the vault learnt that it was not shown."""
    engine = mediator.engine
    if moved == "log size":
        engine.show(session, [phones[4].id])
    elif moved == "epoch":
        session.drop([phones[0].id])
        engine.show(session, [phones[4].id])
    elif moved == "marks count":
        assert engine.vault.mark([phones[3].id]) == [phones[3].id]
    elif moved == "rules version":
        engine.rules_changed()
    elif moved == "scope key":
        scope = Scope(key="other", tag="other", masker=engine.masker)
        stack.callback(request_scope.reset, request_scope.set(RequestScope(session=session, scope=scope)))
    elif moved == "strict shown":
        session.strict_shown = 1
    elif moved == "typed":
        return frozenset({phones[0].id, phones[1].id})
    else:
        _learn(engine, "PHONE", EntityClass.PII, *PHONES[5])
    return typed


@pytest.mark.parametrize("moved", MOVES)
def test_each_moved_value_makes_the_part_again(monkeypatch, moved):
    """Each of what K's parts before a text's own are kept with, moved alone: the parts are made again, and the text's
    key is 0.19.0's (``READ_WHOLE``); where 0.19.0's key moves with it, parts kept from before would have given the key
    of the conversation as it was."""
    made = _making(monkeypatch)
    mediator = _mediator(profile="balanced")
    engine = mediator.engine
    phones = [_learn(engine, "PHONE", EntityClass.PII, v, f) for v, f in PHONES[:5]]
    engine.vault.mark([phones[n].id for n in (0, 1, 2, 4)])
    session = engine.session("moved")
    engine.show(session, [p.id for p in phones[:4]])  # three of them marked; the fourth not
    typed = frozenset({phones[0].id})
    with contextlib.ExitStack() as stack:
        stack.callback(mediator.close)
        before = _kept_key(mediator, session, _TEXT, _CALL, typed)[0]
        assert _kept_key(mediator, session, _TEXT, _CALL, typed)[0] == before
        assert len(made) == 1  # made once, then copied
        values = _values(mediator, session, typed)
        typed = _move(moved, mediator, session, phones, typed, stack)
        assert _moved(values, _values(mediator, session, typed)) == {moved}
        after = _kept_key(mediator, session, _TEXT, _CALL, typed)[0]
        assert len(made) == 2
        with _whole():
            assert _kept_key(mediator, session, _TEXT, _CALL, typed)[0] == after
        assert (after != before) == (moved in _KEY_MOVES)


def test_the_ids_typed_are_held_by_their_object(monkeypatch):
    """The ids typed before a text are held by their object and compared by it (never by an ``id()``, which another
    object may take once the first is gone): the same ids in another object make the parts again, the key the same."""
    made = _making(monkeypatch)
    mediator = _mediator(profile="balanced")
    session = mediator.engine.session("typed")
    typed = frozenset({"a" * 32, "b" * 32})
    try:
        before = _kept_key(mediator, session, _TEXT, _CALL, typed)[0]
        again = frozenset(list(typed))
        assert again == typed and again is not typed
        assert _kept_key(mediator, session, _TEXT, _CALL, again)[0] == before
        assert len(made) == 2
    finally:
        mediator.close()


def test_the_parts_kept_are_weighed_with_the_checks_memory():
    """What K's parts kept take is weighed with the checks' memory (``Mediator.checked_bytes``), which a server counts
    in the space."""
    mediator = _mediator(profile="balanced")
    session = mediator.engine.session("weighed")
    try:
        before = mediator.checked_bytes
        _kept_key(mediator, session, _TEXT, _CALL, frozenset())
        _kept_key(mediator, session, _TEXT, WAYS[1], frozenset())
        weight = mediator._kept_parts.weight
        assert weight > 0
        assert mediator.checked_bytes == before + weight
    finally:
        mediator.close()


def test_a_requests_kept_texts_make_the_parts_once_for_each_way(monkeypatch):
    """A history sent again, the step's gate open (strict data mode) and a person's text in it: each of its calls and
    results kept as it left is keyed (K) with the ids typed before it as ``Mediator.typed_before`` gives them, and the
    parts before a text's own are made once for each way its texts sit, not once for each text (one object of the ids
    typed for the texts up to one that types a new one: the parts are checked by that object). Sent once more, with
    nothing moved and no id typed anew, it makes none: its texts are given the conversation's own object."""
    mediator = _mediator(profile="max")
    _given(mediator, (CODE, CODE_FAKE))  # a value given back: the step reads every text
    turns: list[tuple[str, Any]] = [("user", "Go through the open invoices and pay the due ones.")]
    for n in range(12):
        result = {"invoice": f"INV-{1000 + n}-4821", "amount": 4500.0 + n, "customer": f"Customer {n}"}
        turns += [("call", ("invoice", json.dumps({"n": n}))), ("result", json.dumps(result))]
    turns += [("said", "Done."), ("user", "Thanks, go on.")]
    try:
        _prepare(mediator, "chat", turns, session="typed-request")
        made = _making(monkeypatch)
        ways: list[tuple[Any, ...]] = []
        real = Mediator._kept_key

        def noted(self: Mediator, left: Left, *args: Any, **flags: Any) -> tuple[bytes, int, bool]:
            kind, _session, from_model, path, tool, _typed, numbers_back, calls = args
            ways.append((kind, from_model, path, tool, numbers_back, calls, left.exact, *sorted(flags.items())))
            return real(self, left, *args, **flags)

        monkeypatch.setattr(Mediator, "_kept_key", noted)
        _prepare(mediator, "chat", turns, session="typed-request")
        assert len(ways) >= 24  # each call and each result kept as it left, keyed
        assert len(made) == len(set(ways))
        made.clear()
        _prepare(mediator, "chat", turns, session="typed-request")
        assert made == []
    finally:
        mediator.close()


def test_a_typed_amount_makes_the_parts_once_on_each_side_of_its_text(monkeypatch):
    """A history sent again, the step's gate open (strict data mode), a person's text in the middle of it typing a marked
    amount in clear (``Engine.typed_in``): the calls and results before that text are given one object of the ids typed
    before them, those after it another, holding the amount (``Mediator.typed_before``); the parts before a text's own
    are made once for each way its texts sit on each side of it, not once for each text."""
    mediator = _mediator(profile="max")
    _, amount = _given(mediator, (CODE, CODE_FAKE), (AMOUNT, AMOUNT_FAKE))

    def calls(first: int) -> list[tuple[str, Any]]:
        out: list[tuple[str, Any]] = []
        for n in range(first, first + 6):
            result = {"invoice": f"INV-{1000 + n}-4821", "amount": 1200.0 + n, "customer": f"Customer {n}"}
            out += [("call", ("invoice", json.dumps({"n": n}))), ("result", json.dumps(result))]
        return out

    turns = [
        ("user", "Go through the open invoices."), *calls(0), ("said", f"Shall I pay {AMOUNT}?"),
        ("user", f"Yes, pay {AMOUNT}."), *calls(6), ("said", "Done."), ("user", "Thanks, go on."),
    ]  # fmt: skip
    try:
        _prepare(mediator, "chat", turns, session="typed-amount")
        assert mediator.engine.session("session-id:typed-amount").typed == {amount.id}
        made = _making(monkeypatch)
        asked: list[tuple[tuple[Any, ...], bool, int]] = []  # each text keyed: its way, the amount typed, parts made
        real = Mediator._kept_key

        def noted(self: Mediator, left: Left, *args: Any, **flags: Any) -> tuple[bytes, int, bool]:
            kind, _session, from_model, path, tool, typed, numbers_back, calls = args
            before = len(made)
            done = real(self, left, *args, **flags)
            way = (kind, from_model, path, tool, numbers_back, calls, left.exact, *sorted(flags.items()))
            asked.append((way, amount.id in typed, len(made) - before))
            return done

        monkeypatch.setattr(Mediator, "_kept_key", noted)
        _prepare(mediator, "chat", turns, session="typed-amount")
    finally:
        mediator.close()
    for after in (False, True):  # before the person's text that types the amount, and from it on
        side = [(way, parts) for way, typed, parts in asked if typed == after]
        assert len(side) >= 12  # each call and each result on that side, keyed
        assert sum(parts for _, parts in side) == len({way for way, _ in side})
