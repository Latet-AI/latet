"""Settle reuses the first pass (0.19.1's Task 6, the survey's R1). A request's texts masked again once a later one
taught the vault a value (``Mediator.settle``) were each read again by the last step of masking where it reads the
conversation's entries: what it kept of each text was keyed by the conversation's name, which moved as the request
showed the conversation marked values. A text the step wrote nothing in is kept too by its key without the name
(``Mediator._read_before``), and stands unread while nothing the conversation was shown since is found in it
(``LastStep.found_since``); one that holds such a value is read whole, as 0.19.0 read it. The bytes that leave are those
of a whole read (``read_whole``), the step runs once for each text of a long history, and a reading kept by one
conversation never stands for another (ruling R-c)."""

from __future__ import annotations

import dataclasses
import gc
import json
import random
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from latet.config import Config, IdentityConfig, Profile
from latet.engine import last_step
from latet.engine.build import build
from latet.engine.last_step import LastStep
from latet.engine.session import SlotResult
from latet.engine.types import EntityClass, SlotKind
from latet.engine.vault import Entity, Vault
from latet.gateway.mediate import Mediator
from latet.gateway.routes import Upstream

from .. import engine_oracles
from ..conftest import ROOT_KEY
from . import test_request_coverage
from .test_conversation_log import _UNIT, SESSION, _mediator, _turns
from .test_given_back import AMOUNT, CODE, _body, _prepare

OPENAI = Upstream("openai", "/openai", "http://127.0.0.1:1")
# Values a tool's result shows the conversation late: its integer and word, two codes of the vault, its amount.
_LATE = ["2048", "pending", "BKR-4410-2981", "LNV-3307-1164", AMOUNT, CODE]


@contextmanager
def _readings() -> Iterator[dict[str, list[str]]]:
    """Each reading of the last step of masking (``LastStep.given_back_many``) from now on, by the pass that made it: the
    first (``first``) or the request's texts masked again (``settle``); each the texts it read, joined."""
    seen: dict[str, list[str]] = {"first": [], "settle": []}
    pass_of = ["first"]
    real_given, real_settle = LastStep.given_back_many, Mediator.settle

    def given(self: LastStep, texts: Any, *args: Any, **kwargs: Any) -> Any:
        seen[pass_of[0]].append("|".join(result.text for result, _, _ in texts))
        return real_given(self, texts, *args, **kwargs)

    def settle(self: Mediator, call: Any) -> None:
        pass_of[0] = "settle"
        try:
            real_settle(self, call)
        finally:
            pass_of[0] = "first"

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(LastStep, "given_back_many", given)
        patch.setattr(Mediator, "settle", settle)
        yield seen


# --- the bytes of a whole read --------------------------------------------------------------------------------------


def _sent(units: list[Any], strict: bool, whole: bool) -> list[tuple[int, bytes]]:
    """A conversation's request of all ``units`` at once (each of its texts new to the conversation), then the same
    with the model's next text (each kept), through the gateway of ``test_request_coverage``
    (``test_conversation_log``'s ``_sent``, whose requests grow by one unit): each one's status, and the body sent to
    the provider."""
    headers = {"session-id": SESSION, "authorization": "Bearer sk-test", "content-type": "application/json"}
    out: list[tuple[int, bytes]] = []
    with engine_oracles.read_whole(whole), pytest.MonkeyPatch.context() as patch:
        patch.setattr(test_request_coverage, "_mediator", lambda: _mediator(strict))
        with test_request_coverage.gateway() as (client, transport, _, _):
            for turns in (_turns(units), [*_turns(units), ("said", "Done.")]):
                body = json.dumps(_body("chat", turns)).encode()
                before = len(transport.sent)
                response = client.post("/openai/v1/chat/completions", headers=headers, content=body)
                sent = transport.sent[before:]
                out.append((response.status_code, sent[0].content if sent else b""))
    return out


@pytest.mark.parametrize("strict", [True, False], ids=["strict", "normal"])
def test_settle_writes_what_a_whole_read_writes(monkeypatch, strict):
    """Over random histories (``test_conversation_log``'s: a person's texts, the model's, its calls and their results,
    holding values given back, an integer and a word of the conversation's, their fakes) with a model's text among
    them, then a call whose result shows the conversation some of those values late, with an address the vault learns
    there (so the request's texts are masked again), sent at once and then again with one more text (``_sent``), each
    request sends the provider the bytes it does where the step reads every text whole (``read_whole``): values shown
    late that stand in the request's earlier texts are written there, and texts they do not stand in stand unread.
    Both happened."""
    real = Mediator._stands
    stood: list[bool] = []

    def noted(self: Mediator, *args: Any) -> bool:
        done = real(self, *args)
        if not engine_oracles.reading_whole():
            stood.append(done)
        return done

    monkeypatch.setattr(Mediator, "_stands", noted)
    real_since = LastStep.found_since
    found: list[bool] = []

    def since(self: LastStep, *args: Any) -> bool:
        done = real_since(self, *args)
        found.append(done)
        return done

    monkeypatch.setattr(LastStep, "found_since", since)

    @settings(max_examples=100, deadline=None, derandomize=True, database=None,
              suppress_health_check=[HealthCheck.too_slow])  # fmt: skip
    @given(
        st.lists(_UNIT, max_size=5),
        st.lists(st.sampled_from([*_LATE, "rows", "ref", "\n"]), min_size=1, max_size=4),
        st.integers(0, 5),
        st.lists(st.sampled_from(_LATE), min_size=1, max_size=3),
    )
    def check(units: list[Any], said: list[str], at: int, late: list[str]) -> None:
        shown = json.dumps({"rows": late, "contact": "nora.blake@acme.com"})
        units = [*units[:at], ("said", " ".join(said)), *units[at:], ("call", json.dumps({"ref": "late"}), shown)]
        assert _sent(units, strict, whole=False) == _sent(units, strict, whole=True)

    check()
    assert True in stood and True in found  # some texts stood unread, and some were read whole for what they held


def _settled(turns: list[tuple[str, Any]], whole: bool, session: str = "settled") -> tuple[bytes, dict[str, list[str]]]:
    """The request of ``turns`` prepared by a mediator of ``test_conversation_log`` (strict data mode on): the body it
    sends, and each reading of the step it made."""
    mediator = _mediator(strict=True)
    try:
        with engine_oracles.read_whole(whole), _readings() as seen:
            prepared = _prepare(mediator, "chat", turns, session=session)
        return prepared.body, seen
    finally:
        mediator.close()


def test_an_added_entry_found_in_a_text_reads_it_whole():
    """The model said `pending` (a word of the conversation's alone, marked) before the conversation was shown it: a
    later tool's result of the same request holds it, with an address the vault learns there, so the request's texts
    are masked again. The model's text read before wrote nothing; the word it holds is now the conversation's, so it is
    read whole and leaves as its fake, as a whole read leaves it; the call's arguments, which hold none of it, stand."""
    turns: list[tuple[str, Any]] = [
        ("user", "Look up the batch."),
        ("said", "The batch is pending."),
        ("call", ("lookup", json.dumps({"ref": "batch"}))),
        ("result", json.dumps({"state": "pending", "contact": "emily.carter@acme.com"})),
    ]
    body, seen = _settled(turns, whole=False)
    whole, _ = _settled(turns, whole=True)
    assert body == whole
    said = json.loads(body)["messages"][1]["content"]
    assert said == "The batch is qorvex."
    assert seen["settle"].count("The batch is pending.") == 1  # read whole again
    assert not any("batch" in text and "ref" in text for text in seen["settle"])  # the call's arguments stood


# --- the step runs once for each text of a long history ----------------------------------------------------------


def _history(calls: int, shown_at: tuple[int, ...], codes: list[str]) -> list[dict[str, Any]]:
    """The bench's history (``scripts/bench_agent_path.py``): a person's text, then ``calls`` calls, each the model's
    call and a tool's result of an invoice, its amount, its customer and its state; at ``shown_at``, the invoice is a
    marked code of ``codes``, which the conversation is shown there."""
    rng = random.Random(11)
    history: list[dict[str, Any]] = [{"role": "user", "content": "Go through the open invoices and pay the due ones."}]
    for i in range(calls):
        invoice = f"{rng.choice(['AFT', 'INV'])}-{rng.randrange(1000, 9999)}-{rng.randrange(1000, 9999)}"
        if i in shown_at:
            invoice = codes[shown_at.index(i)]
        doc = {"invoice": invoice, "amount": float(f"{rng.randrange(1000, 99999)}.{rng.randrange(1, 9)}1")}
        doc |= {"customer": f"Customer {i}", "status": "open"}
        asked = {"name": "invoice", "arguments": json.dumps({"n": i})}
        history.append({"role": "assistant", "content": None, "tool_calls": [{"id": f"call_{i}", "type": "function",
                                                                               "function": asked}]})  # fmt: skip
        history.append({"role": "tool", "tool_call_id": f"call_{i}", "content": json.dumps(doc)})
    return history


def _marked_mediator(codes: list[str]) -> Mediator:
    """A daemon in strict data mode whose vault marked ``codes``, amounts, integers and phrases (the bench's kinds of
    marks, fewer), their readings compiled as at a start."""
    rng = random.Random(13)

    def fake(value: str) -> str:
        return "".join(rng.choice("KXBQZ") if c.isalpha() else rng.choice("0123456789") if c.isdigit() else c
                       for c in value)  # fmt: skip

    values = [
        *codes, *(f"{rng.randrange(1000, 99999)}.{rng.randrange(10, 99)}" for _ in range(40)),
        *(f"{rng.randrange(1000, 9999)}{n}" for n in range(20)), *(f"north warehouse contract {n}" for n in range(20)),
    ]  # fmt: skip
    entities = [Entity(f"{n:032x}", "DATA", EntityClass.STRUCT, v, fake(v), 0, 0.0) for n, v in enumerate(values)]
    vault = Vault(ROOT_KEY, entities=entities, marked=[entity.id for entity in entities])
    vault.compile_marks()
    built = build(Config(profile=Profile.MAX, ner="off", identity=IdentityConfig(enabled=False)), vault)
    return Mediator(built.engine, built.verifier)


def _long_request(whole: bool) -> tuple[bytes, dict[str, list[str]], Mediator]:
    codes = [f"ORD-{4410 + n}-2981-{n}" for n in range(4)]
    mediator = _marked_mediator(codes)
    history = _history(1_400, (300, 700, 1_100, 1_350), codes)
    body = json.dumps({"model": "gpt-4.1-mini", "messages": history, "stream": True}).encode()
    headers = {"session-id": "bench", "authorization": "Bearer sk-test"}
    with engine_oracles.read_whole(whole), _readings() as seen:
        done = mediator.prepare(OPENAI, "POST", "/openai/v1/chat/completions", headers, body)
    assert done.block_reason is None, done.block_reason
    return done.body, seen, mediator


def test_settle_steps_each_text_once_when_nothing_added_stands():
    """The bench's 1,400-call history (``_history``), strict data mode on: each tool's result teaches the vault its
    invoice, so the request's texts are masked again at its end, and the conversation is shown a marked code four
    times on the way, its name moving each time. The step reads each of the 2,800 texts once (and the person's text):
    none of the codes shown since stands in a text read before, so each stands as it was read, where 0.19.0 read the
    texts read before the last code was shown a second time (5,423 steps on the bench). The bytes are a whole read's."""
    body, seen, mediator = _long_request(whole=False)
    try:
        session = mediator.engine.session("session-id:bench")
        shown = int(mediator.engine.last_step.step_conversation(session).split(":")[0])
    finally:
        mediator.close()
    assert shown >= 4  # the four codes shown: its name moved each time
    assert (len(seen["first"]), len(seen["settle"])) == (2_801, 0)
    whole, read_whole, other = _long_request(whole=True)
    other.close()
    assert body == whole
    assert len(read_whole["settle"]) > 2_000  # 0.19.0's: read again


# --- a reading kept by one conversation never stands for another (ruling R-c) ----------------------------------------


def test_a_reading_of_another_conversation_never_stands():
    """Ruling R-c: what the step read of a text is kept by the conversation's key with what it was counted at
    (``Counted.key``). Two conversations send the same texts, each shown a code of the vault on the way and taught an
    address of its own, so their texts are masked again: the second reads each of its texts in its first pass and
    stands where the first stood, none of the first's readings standing for it, and both send the bytes of a whole
    read. ``LastStep.found_since`` asked of another conversation's count reads whole, whatever else is the same."""
    said = "The batch is open, 12 rows."

    def turns(address: str) -> list[tuple[str, Any]]:
        return [
            ("user", "Look up the batch."),
            ("said", said),
            ("call", ("lookup", json.dumps({"ref": "batch"}))),
            ("result", json.dumps({"invoice": "BKR-4410-2981", "contact": address})),
        ]

    def both(whole: bool) -> tuple[list[bytes], list[dict[str, list[str]]]]:
        mediator = _mediator(strict=True)
        bodies, seen = [], []
        try:
            for name, address in (("first", "emily.carter@acme.com"), ("second", "daniel.okafor@acme.com")):
                with engine_oracles.read_whole(whole), _readings() as read:
                    bodies.append(_prepare(mediator, "chat", turns(address), session=name).body)
                seen.append(read)
        finally:
            mediator.close()
        return bodies, seen

    bodies, seen = both(whole=False)
    assert bodies == both(whole=True)[0]
    assert said in seen[0]["first"] and said in seen[1]["first"]  # each read it, none taken from the other's
    assert seen[0]["settle"] == seen[1]["settle"]  # and read it again, or not, alike
    mediator = _mediator(strict=True)
    try:
        engine = mediator.engine
        one, other = engine.session("one"), engine.session("other")
        since = engine.last_step.step_counted(one)
        assert since.key == "one"
        vault = engine.vault
        told = last_step.StepRead(read=True, placed=False, count=vault.marks_count, rest=False)
        read = last_step.ReadBefore.of(vault.marks_count, since, told)
        assert read is not None
        assert not engine.last_step.found_since(one, ["The batch is open."], read)  # its own: stands
        assert engine.last_step.found_since(other, ["The batch is open."], read)  # another's: read whole
    finally:
        mediator.close()


def test_a_text_read_with_other_marks_or_after_a_forget_reads_whole():
    """A reading kept stands only at the marks' count it was read at, in the same epoch of the conversation's ids: once
    the conversation was shown a code the text does not hold, it stands; a mark made since, or a Forget that took
    entries out, has the text read whole."""
    mediator = _mediator(strict=True)
    text = "The batch is open."
    try:
        engine = mediator.engine
        vault = engine.vault
        codes = [vault.in_memory(vault.entity_id("DATA", value)) for value in ("BKR-4410-2981", "LNV-3307-1164")]
        assert None not in codes

        def read(key: str) -> last_step.ReadBefore:
            """The text read in the conversation ``key``, then the conversation shown a code: what is kept of the
            reading, with what the conversation was counted at before."""
            session = engine.session(key)
            told = last_step.StepRead()
            engine.last_step.given_back(
                SlotResult(text, [], False), SlotKind.ASSISTANT_TEXT, session, from_model=True,
                field=None, number=False, typed=frozenset(), numbers_back=False, told=told,
            )  # fmt: skip
            assert told.read and not told.placed and told.count == vault.marks_count
            since = engine.last_step.step_counted(session)
            engine.show(session, [code.id for code in codes if code is not None][:1])
            assert engine.last_step.step_counted(session).name != since.name
            kept = last_step.ReadBefore.of(told.count, since, told)
            assert kept is not None
            return kept

        kept = read("marked")
        assert not engine.last_step.found_since(engine.session("marked"), [text], kept)  # nothing of it in the text
        learnt = vault.intern("DATA", EntityClass.STRUCT, "ZZQ-1180-0001", rule="strict:data")
        assert vault.mark([learnt.id]) == [learnt.id]
        assert engine.last_step.found_since(engine.session("marked"), [text], kept)  # another count of the marks
        kept = read("forgotten")
        session = engine.session("forgotten")
        assert not engine.last_step.found_since(session, [text], kept)
        session.drop([codes[0].id if codes[0] is not None else ""])  # a Forget: another epoch of its ids
        assert engine.last_step.found_since(session, [text], kept)
    finally:
        mediator.close()


# --- what is kept by the key without the name is weighed ----------------------------------------------------------


def _held(entry: object) -> list[object]:
    """What ``entry`` keeps alive: each object it reaches once, however deep, but the conversation's key (that of the
    count it holds: the conversation's own, held by it and by every memory of it) and what no entry keeps alive alone
    (types, None, the booleans, the small ints, the empty tuple and string)."""
    shared = (None, True, False, (), "")
    seen: set[int] = set()
    held: list[object] = []
    todo = [entry]
    while todo:
        o = todo.pop()
        if id(o) in seen or isinstance(o, type) or any(o is s for s in shared):
            continue
        if type(o) is int and -5 <= o <= 256:
            continue
        if isinstance(o, last_step.Counted):
            seen.add(id(o.key))
        seen.add(id(o))
        held.append(o)
        todo.extend(gc.get_referents(o))
    return held


def test_what_the_step_keeps_without_the_name_is_weighed():
    """Each reading kept by its key without the conversation's name (``Mediator._read_before``) is weighed at no less
    than the bytes it keeps alive (``sys.getsizeof`` of each object it reaches: its record, the conversation's count it
    was read at with its name and numbers, the ids it found; its key and weight), counted as if no other entry shared
    any of them, as an entry of a request whose log grows between its texts shares none. A request of four calls, the
    first result showing the conversation a code of the vault (its count's digest a large number), each teaching the
    vault an address, the model's texts holding an integer the conversation was not shown (its id found); then the
    memory filled as a busy space's, each entry with a count of its own past the small numbers, and weighed whole with
    the memory's own links."""
    turns: list[tuple[str, Any]] = [("user", "Look up the batches.")]
    for n in range(4):
        shown = {"invoice": "BKR-4410-2981"} if n == 0 else {}
        turns += [
            ("said", f"Batch {n} has 2048 rows."),
            ("call", ("lookup", json.dumps({"ref": f"batch-{n}"}))),
            ("result", json.dumps({**shown, "contact": f"person{n}@acme{n}.com"})),
        ]
    mediator = _mediator(strict=True)
    try:
        _prepare(mediator, "chat", turns, session="weighed")
        kept = mediator._read_before
        entries = list(kept._data.items())
        assert len(entries) >= 8
        assert any(entry.found for _, entry in entries)  # some found an id
        assert any(entry.since.digest >= 1 << 64 for _, entry in entries)  # counted with the code shown
        for key, entry in entries:
            parts = _held(entry)
            assert kept._weights[key] >= sys.getsizeof(key) + sum(sys.getsizeof(o) for o in parts), parts
        for n in range(20_000):  # as full as a busy space's: keys of 32 bytes, each number its own past the small ones
            entry = entries[n % len(entries)][1]
            found, digest = 1_000 + n, (1 << 127) | n
            numbers = {"size": 2_000 + n, "epoch": 3_000 + n, "count": 100_000 + n, "rules": 4_000 + n}
            name = f"{found}:{digest:032x}"
            since = dataclasses.replace(
                entry.since, **numbers, found=found, digest=digest, name=name, entries=5_000 + n
            )
            kept.put(n.to_bytes(32, "big"), last_step.ReadBefore(100_000 + n, since, entry.found, entry.rest))
        memory, weights = kept._data, kept._weights
        taken = sys.getsizeof(memory) + sys.getsizeof(weights)
        for key, entry in memory.items():
            taken += sys.getsizeof(key) + sys.getsizeof(weights[key]) + sum(sys.getsizeof(o) for o in _held(entry))
        assert kept.weight == sum(weights.values())
        assert kept.weight >= taken, (kept.weight, taken)
    finally:
        mediator.close()
