"""The conversation's log (0.19.1's Task 1, the survey's R2): a conversation's ids in the order it was shown them
(``Session.entity_log``), rebuilt where entries leave it (``Session.drop``), and what the last step of masking reads of
it (``LastStep._conversation_reads``, ``step.Fakes``) appended to as it grows, each reading a view of it below a length,
in place of a copy of the whole conversation at each call. The bytes that leave are those of a whole read
(``read_whole``, 0.19.0's): over random histories, after a Forget, for a conversation loaded in another order,
and with two requests of one conversation at once."""

from __future__ import annotations

import json
import sys
import threading
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from latet.config import Config, IdentityConfig, Profile
from latet.engine import step
from latet.engine.build import build
from latet.engine.last_step import LastStep
from latet.engine.masker import MaskReport
from latet.engine.pipeline import Engine
from latet.engine.session import Session, SlotResult
from latet.engine.types import EntityClass, SlotKind
from latet.engine.vault import Entity, Vault, as_read, fake_reading
from latet.gateway.mediate import Mediator

from .. import engine_oracles
from ..conftest import ROOT_KEY
from . import test_request_coverage
from .test_given_back import AMOUNT, AMOUNT_FAKE, CODE, CODE_FAKE, _body
from .test_unmask_checked import _learn

# --- a view of the conversation's fakes holds what a copy held ---------------------------------------------------------

_FAKE_PIECES = [*"AQKZ09-", "\N{LATIN SMALL LETTER E WITH ACUTE}", "e\N{COMBINING ACUTE ACCENT}", "\N{KELVIN SIGN}"]
_WORD = st.lists(st.sampled_from(_FAKE_PIECES), min_size=1, max_size=6).map("".join)
_FAKE = st.tuples(
    _WORD, st.sampled_from(["DATA", "API_KEY"]), st.sampled_from([EntityClass.STRUCT, EntityClass.SECRET])
)


def _by_fake(fakes: step.Fakes, held: list[Any]) -> list[dict[str, frozenset[step.Fake]]]:
    """What ``holding_each`` answered, each fake by itself rather than by its index (which another order moves)."""
    every = fakes._fakes
    return [{reading: frozenset(every[at] for at in found) for reading, found in each.items()} for each in held]


def _spans(within: step.Within) -> tuple[list[int], list[int]]:
    return within._starts, within._reach


def _places(text: str, readings: list[str]) -> list[tuple[int, int, str]]:
    """Each place of ``readings`` in ``text``, as ``Fakes.within`` is asked about them."""
    out = []
    for reading in dict.fromkeys(readings):
        at = text.find(reading)
        while at >= 0:
            out.append((at, at + len(reading), reading))
            at = text.find(reading, at + 1)
    return sorted(out)


@settings(max_examples=200, deadline=None, derandomize=True, database=None,
          suppress_health_check=[HealthCheck.too_slow])  # fmt: skip
@given(
    st.lists(st.tuples(st.integers(0, 12), st.lists(_FAKE, max_size=4), st.lists(_WORD, max_size=2)), max_size=8),
    st.lists(st.lists(_WORD, max_size=4), min_size=1, max_size=4),
    st.lists(st.one_of(_WORD, st.sampled_from([" ", "\\u00e9", "_", "%C3%A9"])), max_size=12).map("".join),
    st.randoms(use_true_random=False),
)
def test_a_view_holds_what_a_copy_held(batches: list[Any], groups: list[list[str]], text: str, shuffle: Any):
    """Views of a conversation's fakes, each grown from a random one before it (``Fakes.plus``: appended to its log
    where it is the newest view, else to a copy), hold what a ``Fakes`` made whole of the same fakes holds: the same
    fakes in the same order, the same ``holding``, ``holding_each`` and ``within``; and, made whole of them in another
    order (a set's, as 0.19.0 read them), the same fakes for each reading and the same places ``within`` finds."""
    views: list[tuple[step.Fakes, list[step.Fake], frozenset[str]]] = [(step.Fakes(), [], frozenset())]
    for base, fakes, whole in batches:
        view, items, held = views[base % len(views)]
        views.append((view.plus(fakes, whole), [*items, *fakes], held | set(whole)))
    readings = [set(group) for group in groups]
    for view, items, whole in views:
        copy = step.Fakes(items, whole)
        mixed = list(items)
        shuffle.shuffle(mixed)
        other = step.Fakes(mixed, whole)
        assert view._fakes == copy._fakes and view.whole == copy.whole and view.bytes == copy.bytes
        assert set(view._fakes) == set(other._fakes)
        for group in readings:
            assert view.holding(group) == copy.holding(group)
        held = view.holding_each(readings)
        assert held == copy.holding_each(readings)
        assert _by_fake(view, held) == _by_fake(other, other.holding_each(readings))
        places = _places(text, [reading for group in groups for reading in group if reading])
        for wins in (lambda _: False, lambda forms: any("Q" in form for form in forms)):
            inside = _spans(view.within(text, places, wins))
            assert inside == _spans(copy.within(text, places, wins)) == _spans(other.within(text, places, wins))


# --- the same bytes leave with the log as with whole reads -------------------------------------------------------------

# Values given back before (marked), as the last step of masking reads them: a code and an amount of the vault, an
# integer and a word of the conversation's alone, and two values whose fakes are other marked values' codes (a place
# inside a fake of the conversation is read past).
_SHOWN = (("BKR-4410-2981", "QTP-9921-0047"), ("LNV-3307-1164", "MRX-5521-7730"))
_INSIDE = (("QTP-9921-0047", "ZZW-1180-5523"), ("MRX-5521-7730", "WPC-6630-0418"))
_VALUES = ((CODE, CODE_FAKE), (AMOUNT, AMOUNT_FAKE), ("2048", "7319"), ("pending", "qorvex"), *_SHOWN, *_INSIDE)
# Those the conversation's reads decide weigh more: a value whose fake holds another value's code, that code, the
# conversation's integer and word.
_DECIDED = [*(value for pair in _SHOWN for value in pair), "2048", "pending"]
_PIECES = [
    *(value for pair in _VALUES for value in pair), *_DECIDED, *_DECIDED, "emily.carter@acme.com",
    "inv_QTP-9921-0047_v2", "ref", "rows", "\n", ",",
]  # fmt: skip
_TEXT = st.lists(st.sampled_from(_PIECES), min_size=1, max_size=6).map(" ".join)
_UNIT = st.one_of(
    st.tuples(st.just("user"), _TEXT),
    st.tuples(st.just("said"), _TEXT),
    st.tuples(
        st.just("call"),
        st.tuples(_TEXT, st.sampled_from([4500.0, 2048, 7319, 12])).map(lambda a: json.dumps({"ref": a[0], "n": a[1]})),
        st.one_of(_TEXT, st.lists(_TEXT, max_size=3).map(lambda rows: json.dumps({"rows": rows, "total": 4500.0}))),
    ),
)
SESSION = "5f0c1a2b-3c4d-4e5f-8a6b-7c8d9e0f1a2b"  # a session header of its form (a UUID): the envelope reads it


def _mediator(strict: bool) -> Mediator:
    """A mediator whose vault gave back ``_VALUES`` before (each known with its fake, and marked): strict data mode on or
    off (where it is off, the step's gate opens once the conversation is shown a strict value)."""
    config = Config(
        profile=Profile.MAX if strict else Profile.BALANCED, ner="off", data="strict" if strict else "normal",
        identity=IdentityConfig(enabled=False),
    )  # fmt: skip
    built = build(config, Vault(ROOT_KEY))
    mediator = Mediator(built.engine, built.verifier)
    learnt = [_learn(mediator.engine, "DATA", EntityClass.STRUCT, value, fake) for value, fake in _VALUES]
    mediator.engine.vault.mark([entity.id for entity in learnt])
    return mediator


def _turns(units: list[Any]) -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []
    for unit in units:
        if unit[0] == "call":
            out += [("call", ("lookup", unit[1])), ("result", unit[2])]
        else:
            out.append(unit)
    return out


def _sent(units: list[Any], strict: bool, whole: bool) -> list[tuple[int, bytes]]:
    """Each request of a conversation that grows by ``units``, one more each time, through the gateway of
    ``test_request_coverage``: its status, and the body sent to the provider."""
    headers = {"session-id": SESSION, "authorization": "Bearer sk-test", "content-type": "application/json"}
    out: list[tuple[int, bytes]] = []
    with (
        engine_oracles.read_whole(whole),
        pytest.MonkeyPatch.context() as patch,
    ):
        patch.setattr(test_request_coverage, "_mediator", lambda: _mediator(strict))
        with test_request_coverage.gateway() as (client, transport, _, _):
            for n in range(1, len(units) + 1):
                body = json.dumps(_body("chat", _turns(units[:n]))).encode()
                before = len(transport.sent)
                response = client.post("/openai/v1/chat/completions", headers=headers, content=body)
                sent = transport.sent[before:]
                out.append((response.status_code, sent[0].content if sent else b""))
    return out


@pytest.mark.parametrize("strict", [True, False], ids=["strict", "normal"])
def test_the_same_bytes_leave_with_the_log_as_with_whole_reads(monkeypatch, strict):
    """Over random histories (a person's texts, the model's, its calls and their results, holding the values given back,
    their fakes, a fake that holds another value), each request of a conversation that grows through the gateway gets
    the answer and sends the provider the bytes it does where the step reads the conversation whole each time
    (``read_whole``), strict data mode on and off; the conversation's log was read past a length read before."""
    real = LastStep._conversation_reads
    partial: list[int] = []

    def counted(self: LastStep, session: Session, *args: Any) -> Any:
        kept = self._step_reads.get(session.key)
        if not engine_oracles.reading_whole() and kept is not None and 0 < kept.size < len(session.entity_log):
            partial.append(kept.size)
        return real(self, session, *args)

    monkeypatch.setattr(LastStep, "_conversation_reads", counted)
    sent: list[int] = []

    @settings(max_examples=60, deadline=None, derandomize=True, database=None,
              suppress_health_check=[HealthCheck.too_slow])  # fmt: skip
    @given(st.lists(_UNIT, min_size=1, max_size=7))
    def check(units: list[Any]) -> None:
        logged = _sent(units, strict, whole=False)
        assert logged == _sent(units, strict, whole=True)
        sent.extend(status for status, body in logged if status == 200 and body)

    check()
    assert len(sent) > 60 and partial


# --- a Forget reads the conversation whole -------------------------------------------------------------------------


def _step(engine: Engine, session: Session, text: str) -> str:
    """``text``, a tool's result as masked with nothing in it, through the last step of masking alone."""
    result = SlotResult(text, [], False)
    return engine.last_step.given_back(
        result, SlotKind.TOOL_RESULT, session, from_model=False, field=None, number=False,
        typed=frozenset(), numbers_back=False,
    ).text  # fmt: skip


def _shown(engine: Engine) -> tuple[Session, list[Entity]]:
    """A conversation shown the two values whose fakes are the codes of ``_INSIDE`` (all four marked: ``_mediator``)."""
    vault = engine.vault
    shown = [vault.in_memory(vault.entity_id("DATA", value)) for value, _ in _SHOWN]
    assert None not in shown
    session = engine.session("drop")
    engine.show(session, [entity.id for entity in shown if entity is not None])
    return session, [entity for entity in shown if entity is not None]


def _dropped(whole: bool) -> tuple[str, str]:
    mediator = _mediator(strict=True)
    engine = mediator.engine
    try:
        with engine_oracles.read_whole(whole):
            session, shown = _shown(engine)
            text = f"ref {_INSIDE[0][0]}, {_INSIDE[1][0]}"
            before = _step(engine, session, text)  # both inside a fake of the conversation: read past
            view = engine.last_step._step_reads.get(session.key)
            assert view is not None and view.epoch == session.ids_epoch
            epoch, fakes = view.epoch, view.fakes
            asked: list[frozenset[str]] = []
            get_many = engine.vault.get_many

            def counted(ids: Any) -> dict[str, Entity]:
                ids = list(ids)
                asked.append(frozenset(ids))
                return get_many(ids)

            engine.vault.get_many = counted  # type: ignore[method-assign]
            # As a Forget heard from another instance takes it out (``ValkeyConversations.forgotten``).
            session.drop([shown[0].id])
            left = frozenset(session.entity_ids)
            after = _step(engine, session, f"{text}.")
            read = engine.last_step._step_reads.get(session.key)
            assert read is not None and read.epoch == session.ids_epoch != epoch
            assert asked[0] == left and shown[1].id in left  # every entry left, read whole
            assert shown[0].surrogate not in {fake[0] for fake in read.fakes._fakes}
            assert shown[0].surrogate in {fake[0] for fake in fakes._fakes}  # the view taken before, as it was
            assert shown[0].id not in read.ids and shown[0].id in view.ids
            return before, after
    finally:
        mediator.close()


def test_a_drop_reads_the_conversation_whole():
    """A view of a conversation's reads taken, then an entry taken out of it (``Session.drop``, a Forget): the next
    reading reads it whole (its epoch moved, every entry asked of the vault), never the view, which still holds the fake
    of the entry taken out; a place inside that fake is read past no more. The bytes are a whole read's."""
    before, after = _dropped(whole=False)
    assert before == f"ref {_INSIDE[0][0]}, {_INSIDE[1][0]}"
    assert after == f"ref {_INSIDE[0][1]}, {_INSIDE[1][0]}."
    assert (before, after) == _dropped(whole=True)


def _one_out_one_in(whole: bool) -> tuple[str, str]:
    """A conversation shown the first value of ``_SHOWN`` and read with a text that holds the code its fake is; then
    that value taken out of it and the second shown, with no reading between the two, and a text that holds both codes."""
    mediator = _mediator(strict=True)
    engine = mediator.engine
    try:
        with engine_oracles.read_whole(whole):
            first, second = [engine.vault.entity_id("DATA", value) for value, _ in _SHOWN]
            session = engine.session("one out, one in")
            engine.show(session, [first])
            before = _step(engine, session, f"ref {_INSIDE[0][0]}")
            kept = engine.last_step._step_reads.get(session.key)
            session.drop([first])
            engine.show(session, [second])
            assert kept is not None and kept.size == len(session.entity_log)  # its length says nothing of the change
            return before, _step(engine, session, f"ref {_INSIDE[0][0]}, {_INSIDE[1][0]}")
    finally:
        mediator.close()


def test_a_drop_then_a_value_shown_before_the_next_reading_reads_the_conversation_whole():
    """A Forget takes one entry out of a conversation and a request shows it another before it is read again: it is as
    long as its last reading, which still holds the forgotten fake. Read whole, the value written as that fake is
    hidden, and the one written as the new value's fake is read past. The bytes are a whole read's."""
    before, after = _one_out_one_in(whole=False)
    assert before == f"ref {_INSIDE[0][0]}"
    assert after == f"ref {_INSIDE[0][1]}, {_INSIDE[1][0]}"
    assert (before, after) == _one_out_one_in(whole=True)


# --- a conversation loaded in another order --------------------------------------------------------------------------

_LOADED_TEXTS = [
    (f"ref {_INSIDE[0][0]}, {_INSIDE[1][0]} and {CODE}: 2048 rows pending", SlotKind.TOOL_RESULT, False),
    (json.dumps({"ref": _SHOWN[0][1], "n": 2048, "state": "pending", "code": CODE}), SlotKind.TOOL_INPUT, True),
    (f"Paid {AMOUNT} for {CODE}, 2048 rows, inv_{_INSIDE[0][0]}_v2 pending.", SlotKind.ASSISTANT_TEXT, True),
]


def _loaded(order: list[int] | None, made: bool) -> list[str]:
    """``_LOADED_TEXTS`` masked in a conversation shown the values of ``_VALUES`` in their order (``order`` None), or
    loaded with them in ``order`` (``Session.add``, as a server's conversation is read from Valkey), or made with them
    (``made``: its log built from its set of ids)."""
    mediator = _mediator(strict=True)
    engine = mediator.engine
    try:
        ids = [engine.vault.entity_id("DATA", value) for value, _ in _VALUES]
        if order is None:
            session = Session("loaded")
            for entity_id in ids:
                session.add([entity_id])
        elif made:
            session = Session("loaded", entity_ids={ids[at] for at in order})
        else:
            session = Session("loaded")
            session.add(ids[at] for at in order)
        out = []
        for text, kind, from_model in _LOADED_TEXTS:
            options: dict[str, Any] = {"json_mode": True} if kind is SlotKind.TOOL_INPUT else {}
            masked = mediator.mask_value(text, kind, session, MaskReport(), from_model=from_model, **options)
            out.append(masked.text)
        return out
    finally:
        mediator.close()


@settings(max_examples=20, deadline=None, derandomize=True, database=None,
          suppress_health_check=[HealthCheck.too_slow])  # fmt: skip
@given(st.permutations(range(len(_VALUES))), st.booleans())
def test_a_loaded_session_builds_its_log_from_its_entries(order: list[int], made: bool):
    """A conversation loaded after a restart holds its entries in another order than it was shown them (a set's, as
    Valkey's fields come): its log is built in that order, and the texts masked in it leave with the bytes they leave
    with in the conversation that was shown them one by one."""
    assert _loaded(order, made) == _loaded(None, False)


# --- two requests of one conversation at once ------------------------------------------------------------------------


def _read_as(entities: dict[str, Entity], ids: list[str], rest: set[str]) -> tuple[set[step.Fake], set[str], set[str]]:
    """The fakes, their numbers and the entries marked as the rest a conversation of ``ids`` is read with, made of its
    entities (``rest``: the ids of those marked so)."""
    fakes: set[step.Fake] = set()
    numbers: set[str] = set()
    for entity_id in ids:
        entity = entities[entity_id]
        fakes.add((entity.surrogate, entity.etype, entity.eclass))
        if (reading := fake_reading(entity)) is not None:
            fakes.add((reading, entity.etype, entity.eclass))
        numbers |= step.number_values(as_read(entity)[0])
    return fakes, numbers, rest.intersection(ids)


class _Recorded(Session):
    """A conversation that tells, on each thread, the length of its log the last reading of it there took."""

    taken = threading.local()

    def log_read(self) -> tuple[int, list[str], int]:
        found = super().log_read()
        _Recorded.taken.size = found[2]
        return found


def _first_behind(engine: Engine, made: list[Entity]) -> tuple[Any, Any, list[str]]:
    """Two requests of one conversation read it from the same reading before: one after showing it one value more, the
    other after showing it three more, which appends to the reading's log first; the first grows a copy of what it
    holds below its length. Each reading, and the log."""
    vault = engine.vault
    session = _Recorded("behind")
    session.add(entity.id for entity in made[:6])
    engine.last_step._conversation_reads(session, vault.marks, vault.marks_count)
    asked, second = threading.Event(), threading.Event()
    get_many = vault.get_many
    out: dict[str, Any] = {}

    def held(ids: Any) -> dict[str, Entity]:
        found = get_many(ids)
        if threading.current_thread().name == "first":
            asked.set()
            assert second.wait(30)
        return found

    def first() -> None:
        session.add([made[6].id])
        out["first"] = (
            engine.last_step._conversation_reads(session, vault.marks, vault.marks_count),
            _Recorded.taken.size,
        )

    def then() -> None:
        assert asked.wait(30)
        session.add(entity.id for entity in made[7:9])
        out["second"] = (
            engine.last_step._conversation_reads(session, vault.marks, vault.marks_count),
            _Recorded.taken.size,
        )
        second.set()

    vault.get_many = held  # type: ignore[method-assign]
    try:
        threads = [threading.Thread(target=first, name="first"), threading.Thread(target=then, name="second")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
    finally:
        vault.get_many = get_many  # type: ignore[method-assign]
    return out["first"], out["second"], session.entity_log


def test_two_requests_appending_at_once_read_below_their_length():
    """Two threads show one conversation values (codes, and words marked as the rest) and read it at once: each reading
    holds exactly the entries of the conversation's log below the length it took, their fakes, their numbers and those
    of the rest, none past it (an entry another thread added after is in none of them), never half of another's append;
    no reading raises. Once with the one that read further appending first (the other grows a copy), then with the
    interpreter switching between the two as often as it can."""
    mediator = _mediator(strict=True)
    engine = mediator.engine
    vault = engine.vault
    made = [
        vault.intern("DATA", EntityClass.STRUCT, f"AFT-{n:04d}-{n % 97:04d}", rule="strict:data")
        if n % 3
        else vault.intern("DATA", EntityClass.STRUCT, f"word{'abcdefghij'[n % 10]}{'klmnopqrst'[n // 10 % 10]}")
        for n in range(240)
    ]
    words = {entity.id for n, entity in enumerate(made) if not n % 3}
    vault.mark(words)
    rest = {entity_id for entity_id in words if vault.marks.kind(entity_id) == "other"}
    assert rest
    entities = {entity.id: entity for entity in made}
    every = {number for entity in made for number in step.number_values(as_read(entity)[0])}
    behind, ahead, log = _first_behind(engine, made)
    for (ids, others, numbers, fakes), size in (behind, ahead):
        held, figures, marked = _read_as(entities, log[:size], rest)
        assert len(ids) == size and set(ids) == set(log[:size])
        assert all((entity_id in ids) == (entity_id in log[:size]) for entity_id in log)
        assert set(fakes._fakes) == held and set(numbers) == figures and set(others) == marked
        assert all((number in numbers) == (number in figures) for number in every)
    session = _Recorded("both")
    start = threading.Barrier(2)
    wrong: list[Any] = []

    def run(mine: list[Entity]) -> None:
        try:
            start.wait()
            for at in range(0, len(mine), 3):
                session.add(entity.id for entity in mine[at : at + 3])
                ids, others, numbers, fakes = engine.last_step._conversation_reads(
                    session, vault.marks, vault.marks_count
                )
                size = _Recorded.taken.size
                below = session.entity_log[:size]
                held, figures, marked = _read_as(entities, below, rest)
                now = session.entity_log[:]
                if (
                    len(ids) != size
                    or set(ids) != set(below)
                    or any((entity_id in ids) != (entity_id in below) for entity_id in now)
                    or set(others) != marked
                    or any((entity_id in others) != (entity_id in marked) for entity_id in now)
                    or set(fakes._fakes) != held
                    or set(numbers) != figures
                    or any((number in numbers) != (number in figures) for number in every)
                ):
                    wrong.append((size, len(ids), len(fakes._fakes), len(numbers), len(others)))
        except Exception as error:  # reported below
            wrong.append(repr(error))

    switch = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        threads = [threading.Thread(target=run, args=(made[half::2],)) for half in (0, 1)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
    finally:
        sys.setswitchinterval(switch)
        mediator.close()
    assert not any(thread.is_alive() for thread in threads)
    assert wrong == []
    assert len(session.entity_log) == len(session.entity_ids) == len(made)
