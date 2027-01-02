"""The guard in conversations (plan 2's Task 10a; design section 6, revision items 11, 15 and 16): at the end of each
block of an answer (a text, a tool call's arguments) the places where a fake of the conversation may still be, with
rules sized for a conversation (``guard.conversation_leftovers``): a restore refused (a first name two people share), a
part of a person's fake in another case, an ordinary word only where its person is in the request's own entities
(``current``), nothing from outside the conversation, a run of 4 digits only for a fake of ``current`` and of 6 always
(``loose.CONVERSATION_DIGITS``), a city translated or written with other accents, a `DATA` number written otherwise in
prose. The places of each block go on its request (``Prepared.checked``, ``rewrite.Checked``), each block once, for
the report (Task 10b); a block the guard could not check whole says so (`not-checked`), never clean."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from starlette.testclient import TestClient

from latet.bridge.api import Bridge
from latet.engine import guard as guard_module
from latet.engine import pipeline
from latet.engine.guard import ConversationScope, Place, conversation_leftovers
from latet.engine.loose import CONVERSATION_DIGITS, DATA_NUMBER_DIGITS, loose_key
from latet.engine.rehydrate import restore_checked, restores_for
from latet.engine.stored import on_a_loop
from latet.engine.surrogates.data.names import ordinary
from latet.engine.types import EntityClass
from latet.engine.vault import Entity, Vault
from latet.gateway.app import GatewayConfig, create_app
from latet.gateway.prepared import Prepared
from latet.gateway.response_transforms import WSResponseRewriter
from latet.protocols import rewrite
from latet.protocols.sse import serialize

from .. import engine_oracles
from ..conftest import ROOT_KEY
from .test_conversation_loose import (
    AMOUNT,
    AMOUNT_FAKE,
    BEARER,
    IBAN,
    OPENAI,
    PROMPT,
    PROTOCOLS,
    SESSION,
    _events,
    _fake,
    _invoice,
    _mediator,
    _prepared,
    _stream,
    _whole,
)
from .test_unmask_checked import _learn

# --- the rules, on a text restored -------------------------------------------------------------------------------------


def _entity(n: int, etype: str, original: str, surrogate: str, eclass: EntityClass = EntityClass.NER) -> Entity:
    return Entity(f"e{n}", etype, eclass, original, surrogate, 0, 0.0, "test", False)


MARIO = _entity(1, "PERSON", "Mario Rossi", "Ettore Zanardi")
LUCA = _entity(2, "PERSON", "Luca Bianchi", "Ettore Brambilla")  # shares the first name of MARIO's fake
ANNA = _entity(3, "PERSON", "Anna Conti", "Gualtiero Gentile")  # `Gentile` is an ordinary word
ACCOUNT = _entity(4, "IBAN", "IT60X0542811101000000123456", "IT17F0306909606100000847291", EntityClass.PII)
TOWN = _entity(5, "CITY", "Siena", "Lucca")
OTHER_TOWN = _entity(6, "CITY", "Pisa", "Forlì")
NUMBER = _entity(7, "DATA", AMOUNT, AMOUNT_FAKE, EntityClass.STRUCT)
OUTSIDE = _entity(8, "PERSON", "Carla Neri", "Gualtiero Brambilla")  # in the vault, not in the conversation

VAULT = Vault(ROOT_KEY)


def _guarded(
    text: str, scope: list[Entity], current: frozenset[str] = frozenset(), vault: Vault = VAULT, *, tables: bool
) -> tuple[str, list[tuple[str, str, str]]]:
    """``text`` restored as a conversation restores it (its fakes' exact forms, parts too), and the guard's places on
    it, each as (reason, the text there, type); ``tables``: the scope a conversation keeps (``ConversationScope``)."""
    restored = restore_checked(text, restores_for(scope))
    places = conversation_leftovers(
        restored.text,
        scope=ConversationScope(scope) if tables else scope,
        current=current,
        vault=vault,
        refused=restored.refused,
        spans=restored.spans,
    )
    return restored.text, [(p.reason, restored.text[p.start : p.end], p.type) for p in places]


@pytest.fixture(params=[True, False], ids=["kept-tables", "plain-scope"])
def tables(request) -> bool:
    return request.param


def test_the_constant():
    assert (CONVERSATION_DIGITS, DATA_NUMBER_DIGITS) == (6, 4)
    assert not any(ordinary(word) for word in ("Ettore", "Zanardi", "Brambilla", "Gualtiero")) and ordinary("Gentile")


def test_a_first_name_two_people_share_is_reported(tables):
    text, places = _guarded("Ettore wrote to Zanardi and Brambilla.", [MARIO, LUCA], tables=tables)
    assert text == "Ettore wrote to Rossi and Bianchi."  # the shared first name left as written
    assert places == [("ambiguous", "Ettore", "PERSON")]


def test_another_case_of_a_part_is_reported(tables):
    text, places = _guarded("ZANARDI, zanardi and Zanardi; ETTORE ZANARDI.", [MARIO], tables=tables)
    assert text == "ZANARDI, zanardi and Rossi; MARIO ROSSI."
    assert places == [("name-part", "ZANARDI", "PERSON"), ("name-part", "zanardi", "PERSON")]


def test_an_ordinary_word_only_where_its_person_is_in_the_request(tables):
    said = "Gentile cliente, Gualtiero Gentile le scrive."
    text, places = _guarded(said, [ANNA, MARIO], tables=tables)
    assert text == "Gentile cliente, Anna Conti le scrive." and places == []
    assert _guarded(said, [ANNA, MARIO], frozenset({MARIO.id}), tables=tables)[1] == []
    assert _guarded(said, [ANNA, MARIO], frozenset({ANNA.id}), tables=tables)[1] == [("name-part", "Gentile", "PERSON")]


def test_a_one_word_fake_that_is_an_ordinary_word_keeps_its_other_cases(tables):
    """A person's fake of one word that is an ordinary word (`Serena`, from the old lists) comes back as written, but
    its small-letter and capital forms are the word (`una giornata serena`): left as the model wrote them, never the
    real first name, and reported where its person is in the request (final review, engine I1)."""
    giulia = _entity(9, "PERSON", "Giulia", "Serena")
    said = "Ciao Serena, una giornata serena. SERENA!"
    text, places = _guarded(said, [giulia], tables=tables)
    assert text == "Ciao Giulia, una giornata serena. SERENA!" and places == []
    assert _guarded(said, [giulia], frozenset({giulia.id}), tables=tables)[1] == [
        ("name-part", "serena", "PERSON"),
        ("name-part", "SERENA", "PERSON"),
    ]


def test_nothing_from_outside_the_conversation(tables):
    vault = Vault(ROOT_KEY)
    vault.learn(OUTSIDE)
    assert vault.fake_part("Brambilla") and vault.fake_part("Gualtiero")  # a check of the whole vault would see them
    assert _guarded("BRAMBILLA and Gualtiero called.", [MARIO], vault=vault, tables=tables)[1] == []


def test_four_digits_only_for_a_fake_of_the_request_six_always(tables):
    said = "The account ending 7291, or 847291."
    assert loose_key(ACCOUNT.surrogate).endswith("847291")
    assert _guarded(said, [ACCOUNT], tables=tables)[1] == [("digits", "847291", "IBAN")]
    assert _guarded(said, [ACCOUNT], frozenset({ACCOUNT.id}), tables=tables)[1] == [
        ("digits", "7291", "IBAN"),
        ("digits", "847291", "IBAN"),
    ]
    assert _guarded("ending 47291 then", [ACCOUNT], tables=tables)[1] == []  # five digits: not in the request


def test_a_regrouped_fake_with_no_loose_restore_is_reported(tables):
    """A fake the restores carry no loose form of (not judged, or not safe) is found in the text itself, its letters and
    digits squeezed (design revision item 6)."""
    fake = ACCOUNT.surrogate
    said = f"IBAN {fake[:4]} {fake[4:8]} {fake[8:]}."
    text, places = _guarded(said, [ACCOUNT], tables=tables)
    assert text == said and places == [("ambiguous", said[5:-1], "IBAN")]


def test_a_translated_city_and_other_accents_are_reported(tables):
    text, places = _guarded("From Lucques to Lucca, then Forli and Forlì.", [TOWN, OTHER_TOWN], tables=tables)
    assert text == "From Lucques to Siena, then Forli and Pisa."
    assert places == [("translated", "Lucques", "CITY"), ("accents", "Forli", "CITY")]
    person = _entity(9, "PERSON", "Marco Ferri", "Nicolò Zanardi")
    assert _guarded("Nicolo said so.", [person], tables=tables)[1] == [("accents", "Nicolo", "PERSON")]


def test_a_data_number_written_otherwise_in_prose(tables):
    said = f"Total 9,974.76, about 9,975, exactly {AMOUNT_FAKE}."
    text, places = _guarded(said, [NUMBER], tables=tables)
    assert text == f"Total 9,974.76, about 9,975, exactly {AMOUNT}."  # prose: never put back by its value
    assert places == [("number", "9,974.76", "DATA")]  # 9,975 has 4 digits: only for a fake of the request
    assert _guarded(said, [NUMBER], frozenset({NUMBER.id}), tables=tables)[1] == [
        ("number", "9,974.76", "DATA"),
        ("number", "9,975", "DATA"),
    ]


def test_a_short_data_number_of_an_earlier_request_written_otherwise_is_reported(tables):
    """Ruling P2-22: the very number of a `DATA` fake, written with other separators, is reported from 4 digits whatever
    the request; its cut and rounded forms only from 6, or for a fake of the request. `1234.50` is the value `1234.5`,
    5 digits once its decimals' last zero is not read."""
    cents = _entity(10, "DATA", "3311.20", "1234.50", EntityClass.STRUCT)
    said = "Total 1.234,50 EUR, about 1.235 EUR."
    text, places = _guarded(said, [cents], tables=tables)
    assert text == said and places == [("number", "1.234,50", "DATA")]
    assert _guarded(said, [cents], frozenset({cents.id}), tables=tables)[1] == [
        ("number", "1.234,50", "DATA"),
        ("number", "1.235", "DATA"),
    ]


def test_four_digits_of_the_request_only_for_a_card_an_iban_a_phone(tables):
    """Ruling P2-23: four digits of a fake of the request are reported for a type whose last digits people name alone;
    any other's need six, as an earlier request's do."""
    code = _entity(11, "DATA", "QRZ-1111-2222", "AFT-8659-3438", EntityClass.STRUCT)
    mine = frozenset({code.id, ACCOUNT.id})
    assert _guarded("code ending 3438, account ending 7291", [code, ACCOUNT], mine, tables=tables)[1] == [
        ("digits", "7291", "IBAN")
    ]
    assert _guarded("code ending 593438", [code], tables=tables)[1] == [("digits", "593438", "DATA")]


CARD = _entity(12, "CREDIT_CARD", "4111 1111 1111 1111", "4929 1234 5678 9012", EntityClass.PII)


@pytest.mark.parametrize(
    "said",
    ["the card ending in 9012", "la carta che termina con 9012", "card **** 9012", "card xxxx-9012", "ÚLTIMOS 4: 9012"],
)
def test_four_digits_of_the_request_are_reported_where_said_to_be_its_last(tables, said):
    """Ruling P2-24: four digits of a card of the request are reported where a cue says they are its last digits (a
    word of the five languages a few words before them, or a mask right before them)."""
    at = said.index("9012")
    assert _guarded(said, [CARD], frozenset({CARD.id}), tables=tables)[1] == [
        ("digits", said[at : at + 4], "CREDIT_CARD")
    ]


def test_four_digits_of_the_request_alone_in_a_log_line_are_not(tables):
    said = "2026-12-10T09:14:03Z INFO 127.0.0.1:9012 POST /v1/mask 200 pid=9012"
    assert _guarded(said, [CARD], frozenset({CARD.id}), tables=tables)[1] == []
    assert (
        _guarded(
            "the card ending in the digits after the dash, then 9012", [CARD], frozenset({CARD.id}), tables=tables
        )[1]
        == []
    )
    assert _guarded("total 789012 units", [CARD], tables=tables)[1] == [("digits", "789012", "CREDIT_CARD")]


def test_values_put_back_and_a_clean_text_have_no_place(tables):
    said = "Ettore Zanardi pays IT17F0306909606100000847291 in Lucca: 9974.76."
    text, places = _guarded(said, [MARIO, ACCOUNT, TOWN, NUMBER], frozenset({MARIO.id, ACCOUNT.id}), tables=tables)
    assert text == f"Mario Rossi pays {ACCOUNT.original} in Siena: {AMOUNT}."
    assert places == []
    assert _guarded("def main() -> int:\n    return 0\n", [MARIO, ACCOUNT, NUMBER], tables=tables)[1] == []


def test_the_tables_are_made_once_for_a_scope_kept():
    scope = ConversationScope([MARIO, ACCOUNT, TOWN, NUMBER])
    made = scope.tables(VAULT.phone_regions)
    for said in ("ZANARDI", "ending 847291", "Forli"):
        conversation_leftovers(said, scope=scope, current=frozenset(), vault=VAULT, refused=[])
    assert scope.tables(VAULT.phone_regions) is made
    assert list(scope) == [MARIO, ACCOUNT, TOWN, NUMBER] and len(scope) == 4 and scope[1] is ACCOUNT


# --- on the request: each block of an answer, once ------------------------------------------------------------------


def test_current_holds_only_the_entities_masked_for_the_first_time():
    """``Prepared.current``: the entities of the texts new to the conversation; a request repeating the history has
    none, and one that adds a text has its own alone (design revision item 15)."""
    mediator = _mediator()
    history = [{"role": "user", "content": PROMPT}]

    def asked(messages: list[dict[str, Any]]) -> Prepared:
        body = json.dumps({"model": "gpt-4.1-mini", "messages": messages}).encode()
        prepared = mediator.prepare(OPENAI, "POST", "/openai/v1/chat/completions", BEARER, body)
        assert prepared.block_reason is None, prepared.block_reason
        return prepared

    first = asked(history)
    iban = mediator.engine.vault.by_original(IBAN)
    assert iban is not None and first.current == frozenset({iban.id})
    assert asked(history).current == frozenset()
    history += [{"role": "assistant", "content": "Done."}, {"role": "user", "content": "And call +39 347 5551234."}]
    phone = asked(history)
    found = mediator.engine.vault.by_original("+39 347 5551234")
    assert found is not None and phone.current == frozenset({found.id}) and phone.session is first.session


def _blocks(prepared: Prepared) -> list[tuple[bool, list[str]]]:
    return [(block.tool, [p.reason for p in block.places]) for block in prepared.checked]


def _tail(mediator, value: str = IBAN) -> str:
    """The last six digits of the fake of ``value`` (an IBAN of the prompt): a `digits` place wherever written alone."""
    return loose_key(_fake(mediator, value))[-CONVERSATION_DIGITS:]


def _answer(mediator, prepared: Prepared, protocol: str, said: str, args: str, stream: bool) -> None:
    if stream:
        transform = mediator.response_transform(prepared, "text/event-stream", None)
        assert transform is not None
        for kind, event in _stream(protocol, said, args):
            transform.feed(serialize(kind, json.dumps(event)))
        transform.end()
    else:
        transform = mediator.response_transform(prepared, "application/json", None)
        assert transform is not None
        transform.feed(json.dumps(_whole(protocol, said, args)).encode())
        transform.end()


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
def test_each_block_of_each_protocols_answer_is_checked_once(protocol, stream):
    """The text and the tool call of an answer, streamed and whole, each one block with its places: a Responses stream
    restores a tool call's arguments again at its later events, a Gemini call and an Anthropic whole message give them
    as an object; each is checked once, at the end of its block."""
    mediator = _mediator()
    prepared = _prepared(mediator, protocol, stream=stream)
    tail = _tail(mediator)
    said, args = f"The account ending {tail} is paid.", json.dumps({"note": f"ending {tail}"})
    _answer(mediator, prepared, protocol, said, args, stream)
    assert _blocks(prepared) == [(False, ["digits"]), (True, ["digits"])]
    text, tool = prepared.checked
    at = said.index(tail)
    assert [(p.start, p.end, p.type) for p in text.places] == [(at, at + len(tail), "IBAN")]
    # A tool input given as an object is read as the history reads it: written compactly (``json.dumps``).
    shaped = protocol == "gemini" or (protocol == "anthropic" and not stream)
    written = json.dumps(json.loads(args), ensure_ascii=False, separators=(",", ":")) if shaped else args
    [place] = tool.as_written()
    assert written[place.start : place.end] == tail


def test_a_websocket_turn_checks_its_blocks_on_its_own_request():
    mediator = _mediator()
    session = mediator.engine.session("ws:guard")
    rewriter = WSResponseRewriter(mediator, session)
    tail = ""
    turns: list[Prepared] = []
    for _ in range(2):
        frame = json.dumps({"type": "response.create", "model": "gpt-4.1-mini", "input": PROMPT})
        _, prepared = mediator.mask_ws_frame(frame, session, OPENAI)
        assert prepared is not None and prepared.block_reason is None
        tail = tail or _tail(mediator)
        rewriter.observe(prepared)
        for _, event in _stream("responses", f"ending {tail}", json.dumps({"to": tail})):
            rewriter.on_frame(json.dumps(event))
        turns.append(prepared)
    assert [_blocks(turn) for turn in turns] == [[(False, ["digits"]), (True, ["digits"])]] * 2


def test_a_data_number_in_streamed_prose_is_reported_number():
    mediator = _mediator("max")
    _learn(mediator.engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE)
    prepared = mediator.prepare(OPENAI, "POST", "/openai/v1/chat/completions", BEARER, _invoice(mediator, True))
    assert prepared.block_reason is None
    _answer(mediator, prepared, "chat", "Total 9,974.76.", '{"amount":"9,974.76"}', stream=True)
    [text, tool] = prepared.checked
    assert [(p.reason, p.type, p.start, p.end) for p in text.places] == [("number", "DATA", 6, 14)]
    assert tool.places == []  # put back by its value in the tool call's string: no place


def test_a_block_is_not_checked_where_the_judgment_could_not_decide():
    mediator = _mediator()
    prepared = _prepared(mediator, "chat", stream=True)
    assert prepared.session is not None
    prepared.session.loose_undecided = True
    _answer(mediator, prepared, "chat", "nothing here", '{"a":"b"}', stream=True)
    for block in prepared.checked:
        assert block.not_checked
        assert [(p.reason, p.start) for p in block.places] == [("not-checked", 0)]


def test_a_block_the_guard_fails_on_is_not_checked(monkeypatch):
    mediator = _mediator()
    prepared = _prepared(mediator, "anthropic", stream=False)

    def broken(*args: Any, **kwargs: Any) -> list[Place]:
        raise RuntimeError("a bug")

    monkeypatch.setattr(rewrite, "conversation_leftovers", broken)
    _answer(mediator, prepared, "anthropic", "hello", '{"a":"b"}', stream=False)
    assert [block.not_checked for block in prepared.checked] == [True, True]


def test_a_large_block_is_checked_off_the_event_loop(monkeypatch):
    mediator = _mediator()
    prepared = _prepared(mediator, "anthropic", stream=True)
    tail = _tail(mediator)
    seen: list[tuple[int, bool]] = []
    real = guard_module.conversation_leftovers

    def watched(text: str, **kwargs: Any) -> list[Place]:
        seen.append((len(text), on_a_loop()))
        return real(text, **kwargs)

    monkeypatch.setattr(rewrite, "conversation_leftovers", watched)
    small, large = f"ending {tail}", "word " * (rewrite.GUARD_ON_LOOP // 5) + f"ending {tail}"
    transform = mediator.response_transform(prepared, "text/event-stream", None)
    assert transform is not None

    async def answer() -> None:
        for kind, event in _stream("anthropic", large, json.dumps({"to": small}), at=1):
            async for _ in transform.restored(serialize(kind, json.dumps(event))):
                pass
        await transform.restored_end()

    asyncio.run(answer())
    assert sorted(seen) == [(len(json.dumps({"to": small})), True), (len(large), False)]
    assert _blocks(prepared) == [(False, ["digits"]), (True, ["digits"])]


def test_a_truncated_anthropic_stream_puts_back_what_it_held_and_checks_it():
    """A stream that ends with no ``message_stop`` (the connection cut): what a text block held back goes out, and the
    block is checked (9b's review, minor M4)."""
    mediator = _mediator()
    prepared = _prepared(mediator, "anthropic", stream=True)
    fake = _fake(mediator, IBAN).replace(" ", "")
    tail = _tail(mediator)
    events = [
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": f"ending {tail}, pay "}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": fake}},
    ]
    transform = mediator.response_transform(prepared, "text/event-stream", None)
    assert transform is not None
    wire = b"".join(transform.feed(serialize(e["type"], json.dumps(e))) for e in events) + transform.end()
    said = "".join((e.get("delta") or {}).get("text", "") for e in _events(wire))
    assert said == f"ending {tail}, pay {IBAN.replace(' ', '')}"
    assert _blocks(prepared) == [(False, ["digits"])]


@pytest.mark.parametrize("small", [False, True], ids=["over-the-bound", "small"])
def test_the_guards_tables_are_made_on_the_event_loop_only_for_a_small_conversation(monkeypatch, small):
    """Review 1's I1: the tables, made of every entity of the conversation, are made where the request is prepared
    (``Engine.ready_guard``, off the loop); a scope made afresh on the loop (its entities changed since) of more than
    ``guard.TABLED_ON_LOOP`` entities has its blocks checked on the engine's thread, where its tables are made, never
    on the loop. One of that many at most (``guard.light``) has them made on the loop, its blocks checked there, none
    sent to the engine's thread: a block sent there for so little waited for that thread's turn while another
    identity's answers were restored on the loop (the public CI of 0.18.0, ``test_response_bound``'s light answer held
    19 steps)."""
    made: list[bool] = []
    real = guard_module._tables

    def watched(*args: Any) -> Any:
        made.append(on_a_loop())
        return real(*args)

    monkeypatch.setattr(guard_module, "_tables", watched)
    mediator = _mediator()
    prepared = _prepared(mediator, "anthropic", stream=True)
    assert made == [False]  # made as the request was prepared
    entities = len(prepared.session.entity_ids) if prepared.session is not None else 0
    assert 0 < entities <= guard_module.TABLED_ON_LOOP
    if not small:
        monkeypatch.setattr(guard_module, "TABLED_ON_LOOP", entities - 1)
    mediator.engine._guard_scopes = type(mediator.engine._guard_scopes)(1_000, lambda kept: 1)  # forgotten since
    tail = _tail(mediator)
    sent: list[str] = []
    run = mediator.run

    async def watched_run(fn: Any, *args: Any, **kwargs: Any) -> Any:
        sent.append(getattr(fn, "__name__", ""))
        return await run(fn, *args, **kwargs)

    monkeypatch.setattr(mediator, "run", watched_run)

    async def answer() -> None:
        transform = mediator.response_transform(prepared, "text/event-stream", None)  # its scope made on the loop
        assert transform is not None
        for kind, event in _stream("anthropic", f"ending {tail}", json.dumps({"to": tail})):
            async for _ in transform.restored(serialize(kind, json.dumps(event))):
                pass
        await transform.restored_end()

    asyncio.run(answer())
    assert made == ([False, True] if small else [False, False])
    assert ("run_pending" in sent) is not small
    assert _blocks(prepared) == [(False, ["digits"]), (True, ["digits"])]


def _checked_on_a_loop(guard: rewrite.Guard, texts: list[str]) -> None:
    """Each of ``texts`` checked by ``guard`` as a block met on the event loop is."""

    async def check() -> None:
        for text in texts:
            guard.check(restore_checked(text, []), False, frozenset())

    asyncio.run(check())


def _person(n: int, fake: str) -> Entity:
    return _entity(100 + n, "PERSON", f"Person{n} Real", fake)


def _number(n: int, decimals: int) -> Entity:
    """A `DATA` number of strict data mode of ``decimals`` decimals, its fake of as many."""
    return _entity(
        200 + n, "DATA", f"{4500 + n}." + "1" * decimals, f"{9974 + n}." + "7" * decimals, EntityClass.STRUCT
    )


@pytest.mark.parametrize(
    "scope",
    [
        # `DATA` numbers of as many decimals as have their rounded and cut forms made (``LONG_NUMBER_DECIMALS``): they
        # cost by them (one of more decimals costs by its characters alone, ``test_guard_long_numbers``)
        [MARIO, *(_number(n, 64) for n in range(3))],
        [MARIO, *(_number(n, 30) for n in range(16))],  # `DATA` numbers whose forms are more than one search holds
        [_person(0, "Ettore " + "Zanardi " * 300)],  # past the characters a scope tabled on the loop holds
        [_person(n, f"Ettore Zanardi{n}") for n in range(33)],  # past the entities
    ],
    ids=["data-number-decimals", "data-numbers", "long-values", "many-entities"],
)
def test_a_small_conversation_whose_tables_cost_more_has_them_made_off_the_event_loop(monkeypatch, scope):
    """Fix round 1 of the fairness fix (its review's I1): what may be tabled on the loop is bounded by what the making
    costs, not by the entities alone: 32 `DATA` numbers of 100 decimals took 73 ms there. A scope whose `DATA` numbers
    weigh more than ``guard.light`` allows by their digits and decimals (0.18.1's Task 5), or of more characters or
    entities, has its blocks kept for the engine's thread, `not-checked` until they are checked there."""
    made: list[bool] = []
    real = guard_module._tables

    def watched(*args: Any) -> Any:
        made.append(on_a_loop())
        return real(*args)

    monkeypatch.setattr(guard_module, "_tables", watched)
    guard = rewrite.Guard(ConversationScope(scope), VAULT)
    _checked_on_a_loop(guard, ["Ettore wrote"])
    assert made == [] and len(guard.pending) == 1 and guard.blocks[0].not_checked
    guard.run_pending()
    assert made == [False] and not guard.pending and not guard.blocks[0].not_checked


def test_a_small_conversations_tables_are_made_on_the_event_loop():
    guard = rewrite.Guard(ConversationScope([MARIO, LUCA, ACCOUNT, TOWN]), VAULT)
    _checked_on_a_loop(guard, ["Ettore wrote"])
    assert not guard.pending and [p.reason for p in guard.blocks[0].places] == ["name-part"]


def test_a_small_conversation_holding_data_numbers_has_its_tables_made_on_the_event_loop(monkeypatch):
    """0.18.1's Task 5: a conversation holding a few `DATA` numbers of a few decimals is weighed by what their rounded
    and cut forms cost, not refused for holding one: its tables are made on the loop, its blocks checked there, a
    number rounded reported (`9,975.78` for `9975.777777`), none sent to the engine's thread to wait its turn there."""
    made: list[bool] = []
    real = guard_module._tables

    def watched(*args: Any) -> Any:
        made.append(on_a_loop())
        return real(*args)

    monkeypatch.setattr(guard_module, "_tables", watched)
    guard = rewrite.Guard(ConversationScope([MARIO, NUMBER, _number(0, 2), _number(1, 6), ACCOUNT]), VAULT)
    _checked_on_a_loop(guard, ["Ettore wrote about 9,975.78", "and 9975.7778"])
    assert made == [True] and not guard.pending
    assert [[p.reason for p in block.places] for block in guard.blocks] == [["name-part", "number"], ["number"]]


def test_tables_that_failed_to_be_made_are_not_made_again_on_the_event_loop(monkeypatch):
    """Fix round 1 (its review's M2): a making that fails leaves each block `not-checked` (fail closed), and the loop
    does not try again block after block (16 ms each for the case the review found): the engine's thread does."""
    made: list[bool] = []

    def failing(*args: Any) -> Any:
        made.append(on_a_loop())
        raise RuntimeError("the tables could not be made")

    monkeypatch.setattr(guard_module, "_tables", failing)
    guard = rewrite.Guard(ConversationScope([MARIO, LUCA]), VAULT)
    _checked_on_a_loop(guard, ["Ettore wrote", "Zanardi wrote", "Brambilla wrote"])
    assert made == [True]  # tried once on the loop, where the first block was met
    assert len(guard.pending) == 2 and all(block.not_checked for block in guard.blocks)
    guard.run_pending()
    assert made == [True, False, False] and all(block.not_checked for block in guard.blocks)


# A `DATA` number of strict data mode with hundreds of decimals, as a tool's answer may hold one.
LONG_VALUE, LONG_FAKE = "4500." + "1" * 400, "9974." + "7" * 400


def _long_invoice(stream: bool) -> bytes:
    call = {"id": "call_1", "type": "function", "function": {"name": "invoice", "arguments": "{}"}}
    messages = [
        {"role": "user", "content": "check the invoice"},
        {"role": "assistant", "content": None, "tool_calls": [call]},
        {"role": "tool", "tool_call_id": "call_1", "content": json.dumps({"customer": "ACME", "amount": LONG_VALUE})},
    ]
    return json.dumps({"model": "gpt-4.1-mini", "messages": messages, "stream": stream}).encode()


def test_a_data_number_of_hundreds_of_decimals_fails_no_request_through_the_gateway():
    """Fix round 1 (its review's M2): the guard's tables of a conversation holding a `DATA` number of 400 decimals
    compiled one search of its rounded and cut forms, each the beginning of the next, nested past what Python's `re`
    reads: a RecursionError where each request of the conversation was prepared (``Engine.ready_guard``), a 500 the
    agent got, nothing sent to the provider. Its forms longer than ``guard.ONE_PASS_LONGEST`` are looked up alone."""
    mediator = _mediator("max")
    _learn(mediator.engine, "DATA", EntityClass.STRUCT, LONG_VALUE, LONG_FAKE)
    sent: list[str] = []

    def provider(request: httpx.Request) -> httpx.Response:
        sent.append(request.content.decode())
        message = {"role": "assistant", "content": "Total 9974.78."}
        whole = {"id": "c", "object": "chat.completion", "choices": [{"index": 0, "message": message}]}
        return httpx.Response(200, headers={"content-type": "application/json"}, stream=httpx.ByteStream(json.dumps(whole).encode()))  # fmt: skip

    config = GatewayConfig(
        mediator=mediator,
        fixed_routes=[OPENAI],
        client=lambda: httpx.AsyncClient(transport=httpx.MockTransport(provider), trust_env=False),
    )
    with TestClient(create_app(config), base_url="http://127.0.0.1:5283") as client:
        headers = {**BEARER, "content-type": "application/json", "host": "127.0.0.1:5283"}
        answer = client.post("/openai/v1/chat/completions", headers=headers, content=_long_invoice(False))
    assert answer.status_code == 200, answer.text
    assert answer.json()["choices"][0]["message"]["content"] == "Total 9974.78."
    assert len(sent) == 1 and LONG_FAKE in sent[0] and LONG_VALUE not in sent[0]


def test_a_data_number_of_hundreds_of_decimals_written_rounded_is_reported():
    """The same number rounded in the answer (`9974.78`) is reported `number`, in prose streamed and by the plugin,
    whose check of a tool call's numbers failed on it as well."""
    mediator = _mediator("max")
    _learn(mediator.engine, "DATA", EntityClass.STRUCT, LONG_VALUE, LONG_FAKE)
    prepared = mediator.prepare(OPENAI, "POST", "/openai/v1/chat/completions", BEARER, _long_invoice(True))
    assert prepared.block_reason is None and LONG_FAKE in prepared.body.decode()
    _answer(mediator, prepared, "chat", "Total 9974.78.", '{"amount":"x"}', stream=True)
    assert _blocks(prepared) == [(False, ["number"]), (True, [])]
    bridge = Bridge(mediator, "token")
    bridge._mask({"session": SESSION, "items": [{"text": json.dumps({"amount": LONG_VALUE}), "kind": "tool_result"}]})
    _, _, checked = bridge._rehydrate(
        {"session": SESSION, "items": ["Total 9974.78"], "model": True, "numbers": ["9974.78"], "exact": [True]}
    )
    assert [[p.reason for p in block.places] for block in checked if block is not None] == [["number"], ["number"]]


def test_a_conversations_scope_is_kept_while_its_entities_are_the_same():
    """Fix round 1 (its review's M1): the vault moved (a value kept for another conversation), the conversation's
    entities are the same: its scope and its tables are kept, and its answer is checked on the loop whatever its size.
    A value of its own, and its scope is made again."""
    mediator = _mediator()
    prepared = _prepared(mediator, "anthropic", stream=True)
    session, engine = prepared.session, mediator.engine
    assert session is not None
    scope = engine.guard_scope(session)
    assert scope.tabled(engine.vault.phone_regions)
    version = engine.vault.version
    _learn(engine, "PERSON", EntityClass.NER, "Carla Neri", "Gualtiero Brambilla")  # another conversation's
    assert engine.vault.version != version
    assert engine.guard_scope(session) is scope
    engine.show(session, [_learn(engine, "PERSON", EntityClass.NER, "Paola Verdi", "Ettore Gentile").id])
    assert engine.guard_scope(session) is not scope


def test_a_truncated_chat_stream_puts_back_what_it_held_and_checks_it():
    """Review 1's I4: a chat completion stream cut short (no `finish_reason`, no `[DONE]`): what its text held back
    goes out, and the text the client got has its block."""
    mediator = _mediator()
    prepared = _prepared(mediator, "chat", stream=True)
    fake = _fake(mediator, IBAN).replace(" ", "")
    tail = _tail(mediator)
    base = {"id": "chatcmpl-1", "object": "chat.completion.chunk", "model": "gpt-4.1-mini"}
    chunks = [{**base, "choices": [{"index": 0, "delta": {"content": p}}]} for p in (f"ending {tail}, pay ", fake)]
    transform = mediator.response_transform(prepared, "text/event-stream", None)
    assert transform is not None
    wire = b"".join(transform.feed(serialize(None, json.dumps(c))) for c in chunks) + transform.end()
    said = "".join(c["choices"][0]["delta"].get("content", "") for c in _events(wire) if c.get("choices"))
    assert said == f"ending {tail}, pay {IBAN.replace(' ', '')}"
    assert _blocks(prepared) == [(False, ["digits"])]


def test_a_chat_stream_ended_by_an_error_still_checks_its_text():
    mediator = _mediator()
    prepared = _prepared(mediator, "chat", stream=True)
    tail = _tail(mediator)
    base = {"id": "chatcmpl-1", "object": "chat.completion.chunk", "model": "gpt-4.1-mini"}
    transform = mediator.response_transform(prepared, "text/event-stream", None)
    assert transform is not None
    transform.feed(
        serialize(None, json.dumps({**base, "choices": [{"index": 0, "delta": {"content": f"ending {tail}"}}]}))
    )
    transform.feed(serialize(None, json.dumps({"error": {"message": "overloaded"}})))
    transform.end()
    assert _blocks(prepared) == [(False, ["digits"])]


def test_the_plugins_rehydrate_checks_each_item():
    mediator = _mediator("max")
    _learn(mediator.engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE)
    bridge = Bridge(mediator, "token")
    items = [{"text": PROMPT, "kind": "user_text"}, {"text": json.dumps({"amount": AMOUNT}), "kind": "tool_result"}]
    bridge._mask({"session": SESSION, "items": items})
    tail = _tail(mediator)
    out, total, checked = bridge._rehydrate(
        {"session": SESSION, "items": [f"ending {tail}", "clean", 7, "Total 9,975"], "model": True}
    )
    assert out == [f"ending {tail}", "clean", 7, "Total 9,975"] and total == 0
    assert [None if block is None else [(p.reason, p.start) for p in block.places] for block in checked] == [
        [("digits", 7)],
        [],
        None,
        [("number", 6)],  # a fake of its request: four digits are enough
    ]


def test_show_reads_no_strict_value_once_the_gate_is_open(monkeypatch):
    """0.19.1's Task 3 (survey R3): a conversation's strict values are counted (``Session.strict_shown``) for the gate
    of the last step of masking alone, which asks whether there is any (``LastStep.step_open``): once one is counted,
    ``show`` reads no more of them, and 1,000 values shown after it are each kept with the conversation, none read for
    its kind. The count stays at its first value, the gate open. Read whole (``read_whole``), each is read and
    counted, as 0.19.0 did."""
    read: list[str] = []
    strict = pipeline._strict

    def counted(entity):
        read.append(entity.id)
        return strict(entity)

    monkeypatch.setattr(pipeline, "_strict", counted)
    engine = _mediator().engine
    codes = [
        _learn(engine, "DATA", EntityClass.STRUCT, f"AFT-{n:04d}-3438", f"EES-{n:04d}-6009").id for n in range(1001)
    ]
    session = engine.session("cc:s1")
    engine.show(session, codes[:1])
    assert (session.strict_shown, read) == (1, codes[:1])
    engine.show(session, codes[1:])
    assert (session.strict_shown, read) == (1, codes[:1])  # none of the 1,000 read
    assert session.entity_ids == set(codes)
    with engine_oracles.read_whole():
        whole = engine.session("cc:s2")
        engine.show(whole, codes[:1])
        engine.show(whole, codes[1:])
    assert whole.strict_shown == 1001 and sorted(read) == sorted([codes[0], *codes])
