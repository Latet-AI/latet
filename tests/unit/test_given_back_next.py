"""The request after new texts (0.19.0's Task 16C, the speed gate): a text new to its conversation is masked once, the
last step of masking reading it as it is masked (``_mask_new``); the next request sends it again, as it left, and the
step reads it so (``Mediator._step_kept``) under a key of its own (K, of the text as it left). Once the request has
left (``Mediator.left``), that reading is made ahead, on the engine's thread, while the model answers: the next
request finds it made where nothing it is keyed by moved, and reads the text again, as before, where something did
(a value typed in clear before it, the step's gate opened, the conversation shown another marked value, a mark made).
What leaves is the same either way."""

from __future__ import annotations

import asyncio
import contextlib
import json
import threading
from collections.abc import Callable
from typing import Any

import pytest

from latet.engine.types import EntityClass, SlotKind
from latet.gateway import mediate
from latet.gateway.mediate import Mediator
from latet.gateway.prepared import Prepared

from .test_given_back import CODE, CODE_FAKE, _mediator, _prepare
from .test_unmask_checked import CARD, PHONE, _learn

AMOUNT, AMOUNT_FAKE = "4500.05", "2145.13"
OTHER_PHONE, OTHER_PHONE_FAKE = "+39 333 1112233", "+39 348 7004411"
OTHER_CODE, OTHER_CODE_FAKE = "PO-5512-0098", "QX-7741-2290"
STRICT, STRICT_FAKE = "9182.74", "7713.62"  # a strict value: shown to a conversation, it opens the step's gate
# A tool's result the step reads (a run of ten digits and more: a phone's or a card's may be there, its gate shut) and
# writes nothing in; a model's call that holds one too; a person's text.
RESULT = json.dumps(
    {"rows": [{"ref": "order 1234567890123 shipped", "qty": 3}, {"ref": "pallet 9876543210", "qty": 7}]}
)
TURNS: list[tuple[str, Any]] = [
    ("user", "Look up the open orders."),
    ("call", ("orders", json.dumps({"page": 2, "after": "order 1234567890000"}))),
    ("result", RESULT),
]
MORE: list[tuple[str, Any]] = [*TURNS, ("said", "Two orders are open."), ("user", "Thanks, go on.")]


def _conversation(*, open_gate: bool = False) -> Mediator:
    """A project without strict data mode, two phones, a card, a code and an amount given back (marked), and a strict
    value known; its step's gate open where ``open_gate`` (the strict value shown to the conversation)."""
    mediator = _mediator("balanced")
    engine = mediator.engine
    learnt = [
        _learn(engine, "DATA", EntityClass.STRUCT, CODE, CODE_FAKE),
        _learn(engine, "PHONE", EntityClass.PII, PHONE, "+39 348 8641092"),
        _learn(engine, "CREDIT_CARD", EntityClass.PII, CARD, "4929 1234 5678 9012"),
        _learn(engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE),
        _learn(engine, "PHONE", EntityClass.PII, OTHER_PHONE, OTHER_PHONE_FAKE),  # never shown to it yet
    ]
    assert engine.vault.mark([entity.id for entity in learnt]) == [entity.id for entity in learnt]
    strict = _learn(engine, "DATA", EntityClass.STRUCT, STRICT, STRICT_FAKE)
    session = engine.session("session-id:one")
    if open_gate:
        engine.show(session, [strict.id])
    assert engine.last_step.step_open(session) == open_gate
    return mediator


def _left(mediator: Mediator, prepared: Prepared, *, ahead: bool = True) -> list[str]:
    """``prepared`` reached its provider (``Mediator.left``, on an event loop), its texts read ahead but where not
    ``ahead`` (a gateway before 0.19.0's Task 16C), and the engine's thread done with what that handed it: the threads
    the step's readings ahead ran on."""
    threads: list[str] = []
    real = Mediator._step_kept

    def noted(self: Mediator, *args: Any, **kwargs: Any) -> Any:
        try:
            asyncio.get_running_loop()
            threads.append("event loop")
        except RuntimeError:
            threads.append(threading.current_thread().name)
        return real(self, *args, **kwargs)

    async def leave() -> None:
        mediator.left(prepared)
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(mediator.executor, lambda: None)
        while mediator._next or mediator._next_running:
            await loop.run_in_executor(mediator.executor, lambda: None)

    if not ahead:
        prepared.ahead = ()
    Mediator._step_kept = noted  # type: ignore[method-assign]
    try:
        asyncio.run(leave())
    finally:
        Mediator._step_kept = real  # type: ignore[method-assign]
    return threads


@pytest.fixture
def documents_read(monkeypatch) -> list[SlotKind]:
    """The kinds of the JSON documents the step reads value by value (``Mediator._step_values``)."""
    read: list[SlotKind] = []
    real = Mediator._step_values

    def spy(self: Mediator, values: Any, kind: SlotKind, *args: Any, **kwargs: Any) -> Any:
        read.append(kind)
        return real(self, values, kind, *args, **kwargs)

    monkeypatch.setattr(Mediator, "_step_values", spy)
    return read


def _next_body(
    *, ahead: bool, open_gate: bool = False, between: Callable[[Mediator], None] | None = None, turns: Any = MORE
) -> bytes:
    """The next request's body, after a first one that left, its texts read ahead where ``ahead``; ``between``: what
    happens to the conversation between the two."""
    mediator = _conversation(open_gate=open_gate)
    first = _prepare(mediator, "chat", TURNS)
    _left(mediator, first, ahead=ahead)
    if between is not None:
        between(mediator)
    return _prepare(mediator, "chat", turns).body


def test_the_next_request_reads_no_new_text_of_the_last_one_again(documents_read):
    """The first request's tool result and the model's call (JSON documents, read value by value) are read once as they
    are masked, then once more, as they left, while the model answers, on the engine's thread: the next request reads
    neither of them again, and leaves as it leaves where they were not read ahead."""
    mediator = _conversation()
    first = _prepare(mediator, "chat", TURNS)
    assert documents_read == [SlotKind.TOOL_INPUT, SlotKind.TOOL_RESULT]  # read as they are masked
    documents_read.clear()
    threads = _left(mediator, first)
    assert documents_read == [SlotKind.TOOL_INPUT, SlotKind.TOOL_RESULT]  # read ahead, as they left
    assert threads and all(name.startswith("latet-engine") for name in threads), threads  # never on the event loop
    documents_read.clear()
    again = _prepare(mediator, "chat", MORE)
    assert documents_read == []
    assert again.body == _next_body(ahead=False)


def test_without_its_reading_ahead_the_next_request_reads_them_again(documents_read):
    """The same next request, its last one's texts not read ahead (or that one never said to have reached its
    provider: stopped, or not answered): it reads them itself, as before."""
    _next_body(ahead=False)
    assert documents_read.count(SlotKind.TOOL_RESULT) == 2  # once new, once as it left
    assert documents_read.count(SlotKind.TOOL_INPUT) == 2
    documents_read.clear()
    mediator = _conversation()
    _prepare(mediator, "chat", TURNS)
    _prepare(mediator, "chat", MORE)
    assert documents_read.count(SlotKind.TOOL_RESULT) == 2


def _strict_shown(mediator: Mediator) -> None:
    engine = mediator.engine
    strict = engine.vault.by_original(STRICT)
    assert strict is not None
    engine.show(engine.session("session-id:one"), [strict.id])


def _phone_shown(mediator: Mediator) -> None:
    engine = mediator.engine
    phone = engine.vault.by_original(OTHER_PHONE)
    assert phone is not None
    session = engine.session("session-id:one")
    count, conversation = engine.vault.marks_count, engine.last_step.step_conversation(session)
    engine.show(session, [phone.id])
    assert engine.vault.marks_count == count and engine.last_step.step_conversation(session) != conversation


def _marked(mediator: Mediator) -> None:
    engine = mediator.engine
    other = _learn(engine, "DATA", EntityClass.STRUCT, OTHER_CODE, OTHER_CODE_FAKE)
    assert engine.vault.mark([other.id]) == [other.id]


TYPED: list[tuple[str, Any]] = [("user", f"I paid {AMOUNT} yesterday."), *MORE]  # a person types it before the result


@pytest.mark.parametrize(
    ("open_gate", "between", "turns"),
    [
        (True, None, TYPED),  # a value typed in clear before it: the ids typed before it moved
        (False, _strict_shown, MORE),  # the step's gate opened (a strict value shown to the conversation)
        (True, _phone_shown, MORE),  # the conversation shown another marked value (``step_conversation``)
        (False, _marked, MORE),  # a mark made since (the marks' count)
    ],
    ids=["typed", "gate", "conversation", "marks"],
)
def test_where_its_key_moved_the_next_request_reads_it_again_and_leaves_as_it_would_have(
    documents_read, open_gate, between, turns
):
    """Where what the reading ahead is keyed by moved before the next request, that request reads the tool's result
    again, as it did before the reading ahead; and what leaves is what leaves without it."""
    read_ahead = _next_body(ahead=True, open_gate=open_gate, between=between, turns=turns)
    assert documents_read.count(SlotKind.TOOL_RESULT) == 3, documents_read  # new, read ahead, read again
    assert read_ahead == _next_body(ahead=False, open_gate=open_gate, between=between, turns=turns)


def test_a_reading_ahead_that_would_write_in_a_text_changes_nothing_and_keeps_nothing(documents_read):
    """A value given back after the request was masked and before its texts are read ahead (learnt and marked then, its
    gate open): read ahead, the step would write its fake in the tool's result and show it to the conversation. The
    reading ahead changes no conversation and keeps nothing: the next request reads the text again, and leaves as it
    leaves where it was not read ahead."""
    result = json.dumps({"rows": [{"ref": f"order {OTHER_CODE} shipped", "qty": 3}]})
    turns: list[tuple[str, Any]] = [*TURNS[:2], ("result", result)]
    after: list[tuple[str, Any]] = [*turns, ("said", "One order."), ("user", "Thanks.")]
    bodies = []
    for ahead in (True, False):
        mediator = _conversation(open_gate=True)
        engine = mediator.engine
        first = _prepare(mediator, "chat", turns)
        assert OTHER_CODE in first.body.decode()  # not known yet: it leaves as written
        _marked(mediator)
        session = engine.session("session-id:one")
        shown = set(session.entity_ids)
        documents_read.clear()
        _left(mediator, first, ahead=ahead)
        assert session.entity_ids == shown  # the reading ahead showed the conversation nothing
        assert documents_read.count(SlotKind.TOOL_RESULT) == int(ahead)
        documents_read.clear()
        bodies.append(_prepare(mediator, "chat", after).body)
        assert documents_read.count(SlotKind.TOOL_RESULT) == 1  # read again by the request
    assert bodies[0] == bodies[1]


def test_a_reading_ahead_lets_the_engines_thread_go_between_two_of_its_texts(monkeypatch, documents_read):
    """A reading ahead that takes longer than its slice (here none) goes on after what the engine's thread was given
    meanwhile: each of its texts is read all the same, one at least at each turn."""
    monkeypatch.setattr(mediate, "NEXT_READ_SLICE", 0.0)
    turns: list[str] = []
    real = Mediator.read_next

    def counted(self: Mediator) -> None:
        turns.append(threading.current_thread().name)
        real(self)

    monkeypatch.setattr(Mediator, "read_next", counted)
    mediator = _conversation()
    first = _prepare(mediator, "chat", TURNS)
    documents_read.clear()
    _left(mediator, first)
    assert documents_read == [SlotKind.TOOL_INPUT, SlotKind.TOOL_RESULT]
    assert len(turns) == len(first.ahead) + 1 > 2, turns  # one text a turn, the last finding none left
    documents_read.clear()
    _prepare(mediator, "chat", MORE)
    assert documents_read == []


def test_the_texts_waiting_to_be_read_ahead_are_bounded(monkeypatch):
    """Past ``NEXT_READ_MOST`` texts waiting, the oldest are dropped: their requests read them, as before; and none is
    read once the mediator closes."""
    monkeypatch.setattr(mediate, "NEXT_READ_MOST", 2)
    mediator = _conversation()
    first = _prepare(mediator, "chat", TURNS)
    assert len(first.ahead) > 2
    with mediator._next_lock:
        mediator._next_running = True  # a turn already handed: nothing runs meanwhile
    mediator.read_ahead(first.ahead)
    assert len(mediator._next) == 2
    mediator.close()
    assert not mediator._next


NAMED: list[tuple[str, Any]] = [  # a tool's result holding a phone the vault knows: masked, it names its entry
    *TURNS[:2],
    ("result", json.dumps({"rows": [{"ref": f"call {PHONE} today", "qty": 3}, {"ref": "pallet 9876543210"}]})),
]
NAMED_MORE: list[tuple[str, Any]] = [*NAMED, ("said", "One order."), ("user", "Thanks.")]


def _vault_asked(mediator: Mediator, monkeypatch, forgot: bool = False) -> list[tuple[str, Any]]:
    """What the vault is asked before the step reads a text kept as it left, in order: each ``weigh`` (its texts, and
    whether a ``holding`` was open on its thread), each ``forgot_any`` (its ids; answered ``forgot``), each JSON
    document the step reads (``Mediator._step_values``, its kind)."""
    vault = mediator.engine.vault
    asked: list[tuple[str, Any]] = []
    depth = threading.local()
    holding, weigh = vault.holding, vault.weigh

    @contextlib.contextmanager
    def held(*args: Any, **kwargs: Any) -> Any:
        depth.n = getattr(depth, "n", 0) + 1
        try:
            with holding(*args, **kwargs):
                yield
        finally:
            depth.n -= 1

    def weighed(texts: Any) -> None:
        asked.append(("weigh", (tuple(texts), getattr(depth, "n", 0) > 0)))
        weigh(texts)

    def forgot_any(ids: Any) -> bool:
        asked.append(("forgot_any", tuple(ids)))
        return forgot

    real = Mediator._step_values

    def spy(self: Mediator, values: Any, kind: SlotKind, *args: Any, **kwargs: Any) -> Any:
        asked.append(("read", kind))
        return real(self, values, kind, *args, **kwargs)

    monkeypatch.setattr(vault, "holding", held)
    monkeypatch.setattr(vault, "weigh", weighed)
    monkeypatch.setattr(vault, "forgot_any", forgot_any)
    monkeypatch.setattr(Mediator, "_step_values", spy)
    return asked


def test_a_reading_ahead_weighs_each_text_first_as_its_next_request_does(monkeypatch):
    """The next request that sends a text again brings into memory the values it holds (``Vault.weigh``, a vault that
    keeps most of its values in its store) and asks whether one of the entries it names was forgotten
    (``Vault.forgot_any``) before the step reads it (``_leaves_as_it_left``): the step's reading asks memory
    (``Vault.a_value_over_a_reading``), which its key does not name. Its reading ahead asks the vault the same, in the
    same order, each text weighed while what it reads of the vault is held."""
    mediator = _conversation()
    first = _prepare(mediator, "chat", NAMED)
    left = {ahead.left.text: ahead for ahead in first.ahead}
    asked = _vault_asked(mediator, monkeypatch)
    _left(mediator, first)
    for text, ahead in left.items():
        named = tuple(r.entity_id for r in ahead.left.replacements if r.entity_id)
        at = asked.index(("weigh", ((text,), True)))
        if named:
            assert asked[at + 1] == ("forgot_any", named)
        if ahead.kind in (SlotKind.TOOL_RESULT, SlotKind.TOOL_INPUT):
            assert ("read", ahead.kind) in asked[at:]
    assert [what for what, _ in asked].count("weigh") == len(left)


def test_a_text_whose_entry_was_forgotten_is_left_to_its_request(monkeypatch):
    """Where an entry a kept text names was forgotten since (``Vault.forgot_any``: an API key's vault, Task 11b), its
    next request masks it anew, never reading it as it left: its reading ahead reads it neither, and keeps nothing for
    it. What leaves is what leaves where it was not read ahead."""
    bodies = []
    for ahead in (True, False):
        mediator = _conversation()
        first = _prepare(mediator, "chat", NAMED)
        named = [a for a in first.ahead if any(r.entity_id for r in a.left.replacements)]
        assert [a.kind for a in named] == [SlotKind.TOOL_RESULT]  # the result names the phone's entry
        asked = _vault_asked(mediator, monkeypatch, forgot=True)
        _left(mediator, first, ahead=ahead)
        assert ("read", SlotKind.TOOL_RESULT) not in asked  # the result left to its request
        assert ("read", SlotKind.TOOL_INPUT) in asked or not ahead
        monkeypatch.undo()
        asked = _vault_asked(mediator, monkeypatch, forgot=True)
        bodies.append(_prepare(mediator, "chat", NAMED_MORE).body)
        monkeypatch.undo()
    assert bodies[0] == bodies[1]


@pytest.mark.parametrize("reads_store", [True, False], ids=["a server's vault", "a vault in memory"])
def test_a_vault_that_reads_a_store_is_never_read_ahead(documents_read, reads_store):
    """A vault that keeps its values in a store (``Vault.reads_store``: ``StoredVault``, a person's or an API key's on a
    server whose store keeps its words, read by parts or held whole) holds in memory what its request's words brought
    in, which the step's reading asks (``Vault.a_value_over_a_reading``) and a reading ahead, which has no request's
    words, cannot bring in as the request does: its texts are not read ahead (``Mediator.left`` queues nothing), and the
    next request reads them itself, as in 0.18, and sends the same bytes. A plain ``Vault``, which holds every value in
    memory (a computer's; on a server, one over a store that reads no vault by parts, or a person's whose words are not
    all made yet), is read ahead."""
    from latet.engine.stored import StoredVault

    assert StoredVault.reads_store is True
    mediator = _conversation()
    mediator.engine.vault.reads_store = reads_store  # a vault in memory taken for one on a store
    first = _prepare(mediator, "chat", TURNS)
    assert first.ahead  # kept as they left, whatever the vault
    documents_read.clear()
    threads = _left(mediator, first)
    assert not mediator._next and not mediator._next_running
    if reads_store:
        assert threads == [] and documents_read == []  # nothing read ahead
    else:
        assert threads and documents_read == [SlotKind.TOOL_INPUT, SlotKind.TOOL_RESULT]
    documents_read.clear()
    again = _prepare(mediator, "chat", MORE)
    if reads_store:
        assert documents_read == [SlotKind.TOOL_INPUT, SlotKind.TOOL_RESULT]  # read by the request itself
    else:
        assert documents_read == []
    assert again.body == _next_body(ahead=False)
