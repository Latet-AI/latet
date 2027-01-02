"""Records by line, with their entities (0.19.0's Task 8; design section 5): a model's text is recorded only where
something was restored in it, with the ids of the entities restored in it; each of its lines of ``KNOWN_LINE_CHARS``
characters or more that holds a given value (one that marks) is recorded too, by its keyed hash, with the ids restored
in it, never its text. A known line in a person's text or a system prompt (a compaction's summary, a sub-agent's
prompt) has the last step of masking look for the line's values in it, words and dates included; its numbers stay
(the line's amounts and integers wait for Task 12). The detectors read the whole text as ever. A recalled text shows
its entities to the conversation that sends it, but for an entry forgotten since. The probes were
``probe_r2_records`` and ``probe_r3_lines``."""

from __future__ import annotations

import json
from typing import Any, cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from latet.config import Config, IdentityConfig, Profile
from latet.engine import pipeline
from latet.engine.last_step import KNOWN_LINE_CHARS, long_lines
from latet.engine.masker import MaskReport
from latet.engine.pipeline import LINES_OF_A_TEXT, Engine, _placed, placed_once
from latet.engine.types import EntityClass, SlotKind
from latet.engine.vault import Entity
from latet.gateway.approvals import Decision
from latet.gateway.mediate import LiveItem, Mediator
from latet.gateway.prepared import Prepared

from ..conftest import ROOT_KEY
from .test_conversation_loose import PROTOCOLS, _streamed_answer, _whole_answer
from .test_given_back import (
    AMOUNT,
    AMOUNT_FAKE,
    CODE,
    CODE_FAKE,
    DOC,
    Turn,
    _clear,
    _engine_learnt,
    _first_answer,
    _given,
    _mediator,
    _prepare,
)

CITY, CITY_FAKE = "Pordenone", "Valbruna"  # a word: the rest
DAY, DAY_FAKE = "2024-03-15", "2027-09-08"  # a date: the rest
ROWS, ROWS_FAKE = "750", "318"  # a number under four digits: the rest, a number
SHIPPED = json.dumps({"invoice": CODE, "city": CITY, "day": DAY, "rows": ROWS})  # a tool's result: strict data mode
ASKED: list[Turn] = [("user", "Where did it go?"), ("call", ("shipment", "{}")), ("result", SHIPPED)]
LINE = f"Shipped to {CITY} on {DAY}, invoice {CODE}, {ROWS} rows."
SAID = f"Shipped to {CITY_FAKE} on {DAY_FAKE}, invoice {CODE_FAKE}, {ROWS_FAKE} rows."


def _shipped(protocol: str = "chat", session: str = "one", stream: bool = False) -> tuple[Mediator, list[Entity]]:
    """A mediator whose vault gave back the code, the city, the day and the rows (marked), and whose model's answer in
    ``session`` wrote them in one line of its text (its fakes, restored): (the mediator, the four entities)."""
    mediator = _mediator()
    given = _given(mediator, (CODE, CODE_FAKE), (CITY, CITY_FAKE), (DAY, DAY_FAKE), (ROWS, ROWS_FAKE))
    first = _prepare(mediator, protocol, ASKED, session=session, stream=stream)
    assert _clear(first, CODE, CITY, DAY) == []
    answer = _streamed_answer if stream else _whole_answer
    said, _ = answer(mediator, first, protocol, f"{SAID}\nAnything else?", "{}")
    assert said == f"{LINE}\nAnything else?"
    return mediator, given


def _ids(engine: Engine, restored: str) -> set[str]:
    """The ids the record of a model's text keeps (``Conversations.recall_ids``), by its restored form."""
    return set(engine.conversations.recall_ids(engine._key("R", restored)))


def _line(engine: Engine, line: str) -> set[str] | None:
    """The ids a known line's record keeps (``Conversations.recall_lines``); None where the line is no known one."""
    [found] = engine.conversations.recall_lines([engine._key("L", line)])
    return None if found is None else set(found)


def _lose_records(engine: Engine) -> None:
    """What the model wrote forgotten by the conversations, as a restart, an hour on a server of 0.18 or an eviction
    forgets it: its records, their ids and its lines."""
    conversations: Any = engine.conversations
    for kept in (conversations._reverse, conversations._ids, conversations._lines):
        kept.discard_if()


def _sent(prepared: Prepared) -> str:
    return prepared.body.decode()


def _counted(engine: Engine) -> list[int]:
    """How many keys each ``recall_lines`` of ``engine``'s conversations asked for, from now on."""
    asked: list[int] = []
    conversations: Any = engine.conversations
    recall = conversations.recall_lines

    def counted(keys):
        asked.append(len(keys))
        return recall(keys)

    conversations.recall_lines = counted
    return asked


def _placed_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """From now on, a text remembered without where its restore put each id fails the test: every restore of the
    gateway says it (``Restored.spans``), whole or streamed, in a text, a call's arguments as a text or as an object."""

    def never(*args: Any) -> Any:
        raise AssertionError("a text remembered without where its restore put each id")

    monkeypatch.setattr(pipeline, "_found_in_lines", never)


def _places(restored: str, values: list[str]) -> list[tuple[int, int]]:
    """Where each of ``values`` is in ``restored``, in order, each after the one before: as a restore says where it put
    each value (``Restored.spans``)."""
    out, at = [], 0
    for value in values:
        at = restored.index(value, at)
        out.append((at, at + len(value)))
        at += len(value)
    return out


# --- the record of a text ------------------------------------------------------------------------------------------


def test_no_record_for_a_text_with_nothing_restored():
    """A model's text with nothing restored in it (the model wrote the values itself) keeps no record, nor ids, nor
    lines: one would speak for a given value of the same form once the real record is gone (``probe_r2_records``, the
    second review's C1); where none is, the marks decide."""
    mediator = _mediator()
    _given(mediator, (CODE, CODE_FAKE), (AMOUNT, AMOUNT_FAKE))
    engine = mediator.engine
    first = _prepare(mediator, "chat", [("user", "Pay it."), ("call", ("invoice", "{}")), ("result", DOC)])
    said = f"I pay {AMOUNT} for {CODE}, as you asked me to."
    assert _whole_answer(mediator, first, "chat", said, json.dumps({"invoice": CODE}))[0] == said
    assert engine.conversations.recall(engine._key("R", said)) is None
    assert _ids(engine, said) == set() and _line(engine, said) is None and _line(engine, CODE) is None
    engine.remember_model_output(said, said, [])
    assert engine.conversations.recall(engine._key("R", said)) is None
    again = _prepare(mediator, "chat", [("user", "Pay it."), ("said", said), ("user", "And then?")])
    assert _clear(again, CODE, AMOUNT) == []


@pytest.mark.parametrize("order", ["both hidden first", "the code alone first"])
@pytest.mark.parametrize("record", ["kept", "lost"])
def test_the_second_reviews_c1_two_outputs_in_every_order_kept_and_lost(order, record):
    """Two restored outputs with one restored form, one hiding the amount and the code, the other the code alone (the
    model wrote the amount as it is): whichever came last, its record kept or lost, the text sent back leaves nothing
    real. A record gives the model's exact bytes, which the last step reads for the marks as it reads any other text
    (the second review's C1); where it is lost, the marks decide."""
    mediator = _mediator()
    _given(mediator, (CODE, CODE_FAKE), (AMOUNT, AMOUNT_FAKE))
    engine = mediator.engine
    asked: list[Turn] = [("user", "Pay it."), ("call", ("invoice", "{}")), ("result", DOC)]
    restored = f"I pay {AMOUNT} for {CODE}."
    outputs = [f"I pay {AMOUNT_FAKE} for {CODE_FAKE}.", f"I pay {AMOUNT} for {CODE_FAKE}."]
    for said in outputs if order == "both hidden first" else outputs[::-1]:
        first = _prepare(mediator, "chat", asked)
        assert _whole_answer(mediator, first, "chat", said, "{}")[0] == restored
    assert engine.conversations.recall(engine._key("R", restored)) is not None
    if record == "lost":
        _lose_records(engine)
    for session in ("one", "another"):
        again = _prepare(mediator, "chat", [*asked, ("said", restored), ("user", "Thanks.")], session=session)
        assert _clear(again, CODE, AMOUNT) == [], session


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_recalled_text_shows_its_entities_to_a_new_conversation(protocol, monkeypatch):
    """A model's text sent back in another conversation (a client that starts one anew with the history: a session
    resumed, a sub-agent's copy) leaves as the model wrote it (its record) and shows that conversation the entities
    restored in it: its fakes are restored in the answer there, where the agent would have paid the fake."""
    _placed_alone(monkeypatch)
    mediator = _engine_learnt(protocol)
    said, _ = _first_answer(mediator, protocol, stream=False)
    engine = mediator.engine
    assert len(_ids(engine, said)) == 2
    again = _prepare(mediator, protocol, [("user", "Pay the invoice, please."), ("said", said)], session="two")
    assert _clear(again, CODE, AMOUNT) == [] and CODE_FAKE in _sent(again)
    assert again.session is not None and again.session.entity_ids >= _ids(engine, said)
    back = _whole_answer(mediator, again, protocol, f"Paying {CODE_FAKE} again.", json.dumps({"invoice": CODE_FAKE}))
    assert back == (f"Paying {CODE} again.", {"invoice": CODE})


def _shipped_on_a_runtime(tmp_path: Any) -> tuple[Any, Mediator, list[Entity], str]:
    """A computer's runtime whose vault keeps the code, the city, the day and the rows (strict data mode's), marked,
    and whose model's answer wrote them in one line of its text: (the runtime, its mediator, the four entities, the
    text as the client got it)."""
    from latet.runtime import make_runtime

    config = Config(profile=Profile.MAX, ner="off", identity=IdentityConfig(enabled=False))
    rt = make_runtime(config, data=tmp_path / "data", config_file=tmp_path / "config.yaml", root_key=ROOT_KEY)
    mediator = Mediator(rt.built.engine, rt.built.verifier)
    vault = mediator.engine.vault
    given = [vault.intern("DATA", EntityClass.STRUCT, value, rule="strict:data") for value in (CODE, CITY, DAY, ROWS)]
    assert vault.mark([e.id for e in given]) == [e.id for e in given]
    code, city, day, rows = given
    first = _prepare(mediator, "chat", ASKED)
    said = f"{LINE}\nAnything else?"
    fakes = f"Shipped to {city.surrogate} on {day.surrogate}, invoice {code.surrogate}, {rows.surrogate} rows."
    assert _whole_answer(mediator, first, "chat", f"{fakes}\nAnything else?", "{}")[0] == said
    assert _ids(mediator.engine, said) == {e.id for e in given} and _line(mediator.engine, LINE) == {
        e.id for e in given
    }
    return rt, mediator, given, said


def test_a_record_naming_a_forgotten_entry_answers_without_it(tmp_path):
    """A record of a model's text and a known line that still name an entry forgotten since (an instance of a Latet
    server that has not heard of the Forget yet: here, the engine told and the conversations not) are read past it: a
    new conversation that sends the text back is shown the others alone, and the known line reads the others alone."""
    rt, mediator, (code, city, day, _), said = _shipped_on_a_runtime(tmp_path)
    try:
        engine = mediator.engine
        engine.vault.forget(city.id)
        engine.forgotten([city.id])
        again = _prepare(mediator, "chat", [("user", "Go on."), ("said", said)], session="two")
        assert again.session is not None
        assert city.id not in again.session.entity_ids and {code.id, day.id} <= again.session.entity_ids
        assert code.surrogate in _sent(again)
        summary = _prepare(mediator, "chat", [("user", f"Summary so far:\n{LINE}\nGo on.")], session="three")
        assert summary.session is not None and city.id not in summary.session.entity_ids
        assert _clear(summary, CODE, DAY) == []
    finally:
        rt.close()


@pytest.mark.parametrize("many", [False, True], ids=["one", "all"])
def test_a_forget_drops_every_record_and_line_that_named_the_entry(many, tmp_path):
    """After a Forget nothing is kept of the value (the owner's decision 10.3): every record of a model's text and
    every known line that named the entry go whole, with the others they named, which lose that help (0.18's way for
    them); a record and a line that never named it stay (``LocalConversations.forgotten``, through ``Runtime.forget``
    and ``forget_all``)."""
    rt, mediator, (code, city, _, _), said = _shipped_on_a_runtime(tmp_path)
    try:
        engine = mediator.engine
        other = f"Invoice {code.surrogate} is paid in full."
        engine.remember_model_output(other, f"Invoice {CODE} is paid in full.", [code.id])
        if many:
            rt.forget_all([city.id])
        else:
            rt.forget(city.id)
        assert engine.conversations.recall(engine._key("R", said)) is None and _ids(engine, said) == set()
        assert _line(engine, LINE) is None
        assert engine.conversations.recall(engine._key("R", f"Invoice {CODE} is paid in full.")) == other
        assert _line(engine, f"Invoice {CODE} is paid in full.") == {code.id}
        again = _prepare(mediator, "chat", [("user", "Go on."), ("said", said)], session="two")
        assert _clear(again, CODE) == [] and CITY in _sent(again)  # masked anew: the city is no value of yours
        # The day, a date, is read by a known line alone (design section 4): its line went with the city's, as the
        # ruling has it, and the text is read as 0.18 reads one without its record.
        assert DAY in _sent(again)
    finally:
        rt.close()


def test_an_answer_in_flight_at_the_forget_keeps_no_record_that_names_the_entry(tmp_path):
    """Carried 290: an answer that restored the value before its Forget ends after it, and its text is remembered then.
    It names the entry forgotten: nothing of it is kept, neither the text's record nor its line, for an hour after the
    Forget (``ForgottenLately``); a text that names another entry is kept. The conversations keep the ids, so that an
    engine made again over them (the settings saved during the answer) reads them too. Past the hour (the value met
    again since, the same id) one that names it is kept again."""
    rt, mediator, (code, city, _, _), _ = _shipped_on_a_runtime(tmp_path)
    try:
        engine = mediator.engine
        assert engine.forgotten_lately is getattr(engine.conversations, "forgotten_lately", None)
        now = [1000.0]
        lately = pipeline.ForgottenLately(lambda: now[0])
        cast(Any, engine.conversations).forgotten_lately = engine.forgotten_lately = lately
        masked = LINE.replace(CODE, code.surrogate).replace(CITY, city.surrogate)
        rt.forget(city.id)
        engine.remember_model_output(masked, LINE, [code.id, city.id])
        assert engine.conversations.recall(engine._key("R", LINE)) is None and _ids(engine, LINE) == set()
        assert _line(engine, LINE) is None
        # Made again, its settings saved during the answer.
        again = Engine(engine.vault, engine.masker, conversations=engine.conversations)
        assert again.forgotten_lately is lately
        again.remember_model_output(masked, LINE, [code.id, city.id])
        assert engine.conversations.recall(engine._key("R", LINE)) is None
        other = f"Invoice {code.surrogate} is paid in full."
        engine.remember_model_output(other, f"Invoice {CODE} is paid in full.", [code.id])
        assert engine.conversations.recall(engine._key("R", f"Invoice {CODE} is paid in full.")) == other
        now[0] += pipeline.FORGOTTEN_LATELY_SECONDS + 1
        engine.remember_model_output(masked, LINE, [code.id, city.id])
        assert engine.conversations.recall(engine._key("R", LINE)) == masked
    finally:
        rt.close()


def test_a_forget_past_the_number_refuses_every_record_that_names_an_entry_for_the_hour():
    """0.19.0's final re-review, N-1: a Forget of more entries than ``ForgottenLately`` holds (``forget_all``, a server's
    ``forget_entities``) lets the first of them go before their hour, and an answer in flight that restored one would
    keep its record. It fails closed: until that hour would have been up, a record of the model's text that names any
    entry is not kept, the one let go above all; one that names none still is. Past the hour one that names an entry
    is kept again. The set keeps its number: memory stays bounded. The Forget's ids are a set (``Engine.forgotten``):
    the one let go is the first it gave."""
    mediator = _mediator()
    engine = mediator.engine
    now = [1000.0]
    lately = pipeline.ForgottenLately(lambda: now[0])
    cast(Any, engine.conversations).forgotten_lately = engine.forgotten_lately = lately
    ids = [f"forgotten-{n}" for n in range(pipeline.FORGOTTEN_LATELY + 1)]
    # A computer's Forget (``Runtime._forget_typed``), of them all at once.
    engine.forgotten(ids)
    engine.conversations.forgotten(ids)
    held = cast(Any, lately)._at
    assert len(held) == pipeline.FORGOTTEN_LATELY
    [first] = [entity_id for entity_id in ids if entity_id not in held]

    def kept(restored: str, masked: str, named: list[str]) -> bool:
        engine.remember_model_output(masked, restored, named)
        return engine.conversations.recall(engine._key("R", restored)) == masked

    assert not kept(f"Paid in {CITY}.", f"Paid in {CITY_FAKE}.", [first]) and _ids(engine, f"Paid in {CITY}.") == set()
    assert not kept(f"Invoice {CODE}.", f"Invoice {CODE_FAKE}.", ["another"])  # any entry: it may be the one let go
    assert kept(f"Sent on {DAY}.", f"Sent on {DAY_FAKE}.", [])  # one that names none
    now[0] += pipeline.FORGOTTEN_LATELY_SECONDS / 2
    assert not kept(f"Rows: {ROWS}.", f"Rows: {ROWS_FAKE}.", ["another"])
    now[0] += pipeline.FORGOTTEN_LATELY_SECONDS / 2
    assert kept(f"Invoice {CODE}.", f"Invoice {CODE_FAKE}.", ["another"])
    assert _ids(engine, f"Invoice {CODE}.") == {"another"}


def test_a_json_leafs_ids_are_its_own(monkeypatch):
    """A call's arguments are remembered leaf by leaf (P15): each leaf's record keeps the ids restored inside its own
    place in the document, never another leaf's, and each line of it the ids put back in that line, whether the
    arguments come as a text (restored as a document) or as an object (restored leaf by leaf), whole or streamed."""
    _placed_alone(monkeypatch)
    for protocol, stream in (("chat", False), ("chat", True), ("anthropic", False), ("anthropic", True),
                             ("responses", True), ("gemini", False)):  # fmt: skip
        mediator = _mediator()
        code, city, day, _ = _given(mediator, (CODE, CODE_FAKE), (CITY, CITY_FAKE), (DAY, DAY_FAKE), (ROWS, ROWS_FAKE))
        engine = mediator.engine
        first = _prepare(mediator, protocol, ASKED, stream=stream)
        args = json.dumps({"invoice": CODE_FAKE, "note": f"Ship to {CITY_FAKE} on {DAY_FAKE}", "city": CITY_FAKE})
        answer = _streamed_answer if stream else _whole_answer
        _, called = answer(mediator, first, protocol, "Paying.", args)
        assert called == {"invoice": CODE, "note": f"Ship to {CITY} on {DAY}", "city": CITY}, protocol
        assert _ids(engine, CODE) == {code.id}, (protocol, stream)
        assert _ids(engine, f"Ship to {CITY} on {DAY}") == {city.id, day.id}, (protocol, stream)
        assert _ids(engine, CITY) == {city.id}, (protocol, stream)
        assert _line(engine, f"Ship to {CITY} on {DAY}") == {city.id, day.id}, (protocol, stream)


@pytest.mark.parametrize("stream", [False, True], ids=["whole", "streamed"])
@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_json_leafs_ids_are_its_own_by_a_loose_match_too(protocol, stream, monkeypatch):
    """A leaf that holds a fake the model regrouped (a loose match, put back in the model's layout) keeps the id it
    restored, as an exact match's: every restore of a document says where each value went (``Restored.sources``) and
    where it wrote it (``Restored.spans``)."""
    _placed_alone(monkeypatch)
    mediator = _mediator()
    code, city, _, _ = _given(mediator, (CODE, CODE_FAKE), (CITY, CITY_FAKE), (DAY, DAY_FAKE), (ROWS, ROWS_FAKE))
    engine = mediator.engine
    first = _prepare(mediator, protocol, ASKED, stream=stream)
    loose = CODE_FAKE.replace("-", " ")
    args = json.dumps({"note": f"Paid {loose} for {CITY_FAKE}", "ref": loose})
    _, called = (_streamed_answer if stream else _whole_answer)(mediator, first, protocol, "Paying.", args)
    note = f"Paid {CODE.replace('-', ' ')} for {CITY}"
    assert called == {"note": note, "ref": CODE.replace("-", " ")}
    assert _ids(engine, note) == {code.id, city.id} and _line(engine, note) == {code.id, city.id}
    assert _ids(engine, CODE.replace("-", " ")) == {code.id}


# --- what remembering a text costs ----------------------------------------------------------------------------------


def _rows(engine: Engine, count: int, lines: int) -> tuple[str, str, list[str], list[tuple[int, int]]]:
    """``count`` values given back (strict data mode's, marked) and a model's text of ``lines`` lines, each holding one
    of them (``probe_lines_cost``): the text as the model wrote it, as restored, the ids restored in order and where."""
    vault = engine.vault
    given = [
        vault.intern("DATA", EntityClass.STRUCT, f"Customer{n:05d} Rossi", rule="strict:data") for n in range(count)
    ]
    assert len(vault.mark([e.id for e in given])) == count
    row = [given[k % count] for k in range(lines)]
    masked = "\n".join(f"row {k}: {e.surrogate} paid the invoice today" for k, e in enumerate(row))
    restored = "\n".join(f"row {k}: {e.original} paid the invoice today" for k, e in enumerate(row))
    return masked, restored, [e.id for e in row], _places(restored, [e.original for e in row])


def test_an_id_is_named_by_the_line_the_restore_put_it_in(monkeypatch):
    """Remembering a text places each id by where its restore put it (``Restored.spans``): each line names the ids
    restored in it alone, its text read once, no id looked for line by line; ``LINES_OF_A_TEXT`` lines at most, the
    first. A long answer is remembered on the event loop (a whole one) or on the engine's one thread (a stream)."""
    engine = _mediator().engine
    masked, restored, ids, places = _rows(engine, 100, 1000)
    keyed: list[str] = []
    loose_key = pipeline.loose_key
    monkeypatch.setattr(pipeline, "loose_key", lambda text: keyed.append(text) or loose_key(text))
    engine.remember_model_output(masked, restored, ids, places)
    assert keyed == []
    lines = restored.split("\n")
    assert [_line(engine, line) for line in lines[:LINES_OF_A_TEXT]] == [{i} for i in ids[:LINES_OF_A_TEXT]]
    assert _line(engine, lines[LINES_OF_A_TEXT]) is None
    assert _ids(engine, restored) == set(ids)


def test_without_where_the_restore_put_them_each_line_is_read_once(monkeypatch):
    """A caller that does not say where the restore put each id (``remember_model_output`` without ``places``) has
    each line read once, ``LINES_OF_A_TEXT`` lines at most, each id's value and fake keyed once: a line names the ids
    found in it alone, never one found nowhere."""
    engine = _mediator().engine
    masked, restored, ids, _ = _rows(engine, 100, 1000)
    keyed: list[str] = []
    loose_key = pipeline.loose_key
    monkeypatch.setattr(pipeline, "loose_key", lambda text: keyed.append(text) or loose_key(text))
    engine.remember_model_output(masked, restored, ids)
    assert len(keyed) <= LINES_OF_A_TEXT + 100
    lines = restored.split("\n")
    assert [_line(engine, line) for line in lines[:LINES_OF_A_TEXT]] == [{i} for i in ids[:LINES_OF_A_TEXT]]
    stray = engine.vault.intern("DATA", EntityClass.STRUCT, "Nowhere00001 Verdi", rule="strict:data")
    engine.remember_model_output("row 1: a fake row of the model", "row 1: a fake row of the user", [stray.id])
    assert _line(engine, "row 1: a fake row of the user") is None  # found in no line: named by none


@st.composite
def _restored_with_places(draw: st.DrawFn) -> tuple[str, list[str], list[tuple[int, int]]]:
    """A restored text of a few lines, long and short, with values put back in it (three ids, each value a few
    characters, one holding a line's end now and then), and where each was put, in order or not."""
    parts: list[str] = []
    ids: list[str] = []
    places: list[tuple[int, int]] = []
    at = 0
    for _ in range(draw(st.integers(0, 40))):
        gap = draw(st.text("ab \n", max_size=12))
        value = draw(st.sampled_from(["Rossi", "4500.05", "Via\nRoma", "AFT-8659-3438"]))
        parts += [gap, value]
        start = at + len(gap)
        at = start + len(value)
        ids.append(draw(st.sampled_from(["id-a", "id-b", "id-c"])))
        places.append((start, at))
    parts.append(draw(st.text("ab \n", max_size=12)))
    if draw(st.booleans()):  # in another order than the text's
        order = draw(st.permutations(range(len(ids))))
        ids, places = [ids[k] for k in order], [places[k] for k in order]
    return "".join(parts), ids, places


@settings(max_examples=300, deadline=None)
@given(found=_restored_with_places())
def test_a_text_waiting_to_be_remembered_holds_each_id_once_on_each_line_it_names(found):
    """Task 16A's fix round 1: a stream's text waits to be remembered with the ids restored in it and where, and a
    value put back again and again held a place for each time (a stream's event of megabytes repeating one value went
    past what a stream may hold, and was stopped). It holds them as the records read them (``placed_once``): each id
    once for each run of lines its places touch, at its first place there. The records read the same lines with the
    same ids in the same order from them (``_placed``), and the text the same ids (``remember_model_output``)."""
    restored, ids, places = found
    kept_ids, kept = placed_once(restored, ids, places)
    lines = long_lines(restored)
    assert _placed(restored, lines, kept_ids, kept) == _placed(restored, lines, ids, places)
    assert list(dict.fromkeys(kept_ids)) == list(dict.fromkeys(ids))
    assert len(kept) == len(kept_ids) <= len(places)
    assert all(place in places for place in kept)


def test_a_value_put_back_again_and_again_on_a_line_is_held_there_once():
    """The test of megabytes' case (``test_restore_off_the_loop``), small: one line repeating one value holds one
    place; a line each, a place each; places that are not one for each id, or outside the text, are read by none
    (``_lines_restored``), and none is held, each id once."""
    restored = " ".join(["Customer00001 Rossi"] * 10_000)
    places = _places(restored, ["Customer00001 Rossi"] * 10_000)
    assert placed_once(restored, ["id-a"] * 10_000, places) == (("id-a",), ((0, 19),))
    restored = "\n".join(["row: Customer00001 Rossi paid"] * 100)
    places = _places(restored, ["Customer00001 Rossi"] * 100)
    assert placed_once(restored, ["id-a"] * 100, places) == (("id-a",) * 100, tuple(places))
    assert placed_once(restored, ["id-a", "id-b", "id-a"], places[:2]) == (("id-a", "id-b"), ())
    assert placed_once(restored, ["id-a"], [(0, len(restored) + 1)]) == (("id-a",), ())


# --- known lines ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_a_known_line_in_a_compactions_summary_hides_its_words_and_dates(protocol):
    """A compaction's summary that repeats a line of the model's answer, as a person's text of a new conversation, and
    a sub-agent's prompt that holds it: the line is known (its record), and the last step looks for its values in it,
    words and dates included, which a person's text is otherwise read for the vault's codes and phrases alone; its
    numbers stay (a number under four digits is the rest; the line's amounts and integers wait for Task 12)."""
    mediator, _ = _shipped(protocol)
    summary = _prepare(mediator, protocol, [("user", f"Summary so far:\n{LINE}\nGo on.")], session="compacted")
    assert _clear(summary, CODE, CITY, DAY) == []
    assert f"Shipped to {CITY_FAKE} on {DAY_FAKE}, invoice {CODE_FAKE}, {ROWS} rows." in _sent(summary)
    agent = _prepare(mediator, protocol, [("user", "Go on.")], session="sub", system=f"Context:\n  {LINE}\n")
    assert _clear(agent, CODE, CITY, DAY) == []
    unknown = _prepare(mediator, protocol, [("user", f"Shipped to {CITY} on {DAY}.")], session="other")
    assert CITY in _sent(unknown) and DAY in _sent(unknown)  # no known line: a person's words and dates are theirs


def test_a_line_shorter_than_the_known_lines_is_none():
    """A line of fewer than ``KNOWN_LINE_CHARS`` characters is never recorded, whatever it holds: so short a line is a
    common one. The text's record keeps its ids all the same."""
    mediator = _mediator()
    city, rows = _given(mediator, (CITY, CITY_FAKE), (ROWS, ROWS_FAKE))
    engine = mediator.engine
    short, longer = f"{CITY}, {ROWS}", f"{CITY}, {ROWS} rows"
    assert len(short) < KNOWN_LINE_CHARS <= len(longer)
    engine.remember_model_output(f"{CITY_FAKE}, {ROWS_FAKE}", short, [city.id, rows.id])
    assert _line(engine, short) is None and _ids(engine, short) == {city.id, rows.id}
    engine.remember_model_output(f"{CITY_FAKE}, {ROWS_FAKE} rows", longer, [city.id, rows.id])
    assert _line(engine, longer) == {city.id, rows.id}


def test_a_known_line_that_holds_a_name_and_a_password_learnt_since_masks_both(monkeypatch):
    """The detectors read a known line whole, as ever (``probe_r3_lines``): a name and a password the model wrote in
    clear beside a given code, which the vault learns after, are masked in the line known; were the line kept as the
    model wrote it, both would leave."""
    _placed_alone(monkeypatch)  # a streamed text says where its restore put each value too
    mediator = _mediator()
    _given(mediator, (CODE, CODE_FAKE), (CITY, CITY_FAKE))
    engine = mediator.engine
    first = _prepare(mediator, "chat", ASKED)
    told = f"Told Giulia Bianchi, password hunter2horse9, about {CODE_FAKE} in {CITY_FAKE}."
    said, _ = _streamed_answer(mediator, first, "chat", told, "{}")
    assert said == f"Told Giulia Bianchi, password hunter2horse9, about {CODE} in {CITY}."
    assert _line(engine, said) is not None
    engine.vault.intern("TERM", EntityClass.CUSTOM, "Giulia Bianchi")  # learnt since
    engine.vault.intern("PASSWORD", EntityClass.SECRET, "hunter2horse9")
    summary = _prepare(mediator, "chat", [("user", f"Summary so far:\n{said}\nGo on.")], session="compacted")
    assert _clear(summary, CODE, CITY, "Giulia Bianchi", "hunter2horse9") == []


def test_a_reading_kept_before_a_line_was_known_is_read_again_after():
    """What the last step read of a person's text is kept (``Mediator._stepped``), and so is that the text leaves as it
    left (``_as_it_left``): both by the text's known lines too, so that a line recorded since has the text read
    again. A reading kept from before would leave the line's words and dates in clear."""
    mediator = _mediator()
    code, city, day, rows = _given(mediator, (CODE, CODE_FAKE), (CITY, CITY_FAKE), (DAY, DAY_FAKE), (ROWS, ROWS_FAKE))
    engine = mediator.engine
    text = f"Summary so far:\n{LINE}\nGo on."

    def masked() -> str:
        session = engine.session("session-id:cells")
        return mediator.mask_value(text, SlotKind.USER_TEXT, session, MaskReport()).text

    before = f"Summary so far:\nShipped to {CITY} on {DAY}, invoice {CODE_FAKE}, {ROWS} rows.\nGo on."
    assert masked() == before and masked() == before  # read new, then as it left
    engine.remember_model_output(SAID, LINE, [code.id, city.id, day.id, rows.id])
    assert masked() == f"Summary so far:\n{SAID.replace(ROWS_FAKE, ROWS)}\nGo on."


def test_a_requests_lines_are_asked_once():
    """The known lines of a request's texts are asked of the conversations once, in one call (one round trip on a
    server: ``Conversations.recall_lines``), whatever its count of texts and lines."""
    mediator, _ = _shipped()
    asked = _counted(mediator.engine)
    turns: list[Turn] = [
        (role, f"{LINE}\nline {n} of the request, long enough") for n in range(20) for role in ("user", "said")
    ]
    summary = _prepare(mediator, "chat", [*turns, ("user", "Go on.")], session="many", system=f"Context:\n{LINE}")
    assert len(asked) == 1 and asked[0] >= 20
    assert _clear(summary, CODE, CITY, DAY) == []


def test_no_line_is_asked_where_the_gate_is_shut():
    """Where the step's gate is shut (strict data mode off, the conversation shown no strict value), a request asks no
    known line, hashes none, whatever marks the vault holds (a phone given back): the step adds nothing there (design
    section 8). Where it opens, its lines are asked once."""
    from .test_unmask_checked import PHONE, _learn

    mediator = _mediator("balanced")
    engine = mediator.engine
    phone = _learn(engine, "PHONE", EntityClass.PII, PHONE, "+39 348 8641092")
    assert engine.vault.mark([phone.id]) == [phone.id]
    asked = _counted(engine)
    keyed: list[str] = []
    key = engine._key
    engine._key = lambda tag, text: keyed.append(tag) or key(tag, text)  # type: ignore[method-assign]
    turns: list[Turn] = [("user", f"{LINE}\nline {n} of the request, long enough") for n in range(5)]
    shut = _prepare(mediator, "chat", [*turns, ("said", f"{LINE}\nAnything else?")], system=f"Context:\n{LINE}")
    assert shut.session is not None and not engine.last_step.step_open(shut.session)
    assert asked == [] and "L" not in keyed


def test_the_reviewers_texts_ask_their_lines_once():
    """Texts masked again outside a request's masking (the Live Reviewer's approval, ``apply_live``; the local
    reviewer's findings, ``remask``) ask their known lines once for all of them, not once a text."""
    mediator, _ = _shipped()
    session = mediator.engine.session("session-id:live")
    items = [
        LiveItem(n, f"Summary {n}:\n{LINE}\nline {n} of the text, long enough", SlotKind.USER_TEXT, None, None, False,
                 f"waiting {n}")
        for n in range(3)
    ]  # fmt: skip
    asked = _counted(mediator.engine)
    done = mediator.apply_live(session, items, Decision(True), keep=False)
    assert len(asked) == 1
    assert all(CITY not in d.text and DAY not in d.text for d in done)
