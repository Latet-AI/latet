"""A conversation's restores made ahead (plan 2's Task 10d): made with their tries where the request is prepared, off the
event loop, after its judgment and its guard's tables (``Engine.ready_restores``), so that its answer's restore on the
loop finds them made; a change between the two (a value shown or kept since, a verdict moved) has them made again as
before, never served stale, the tries of one list never read for another (``rehydrate.Tries``). Each cut of the same
work gives what the whole work gave: the patterns two entities claim (``restores_for``), a loose key (``loose_key``),
the loose patterns made once for both modes."""

from __future__ import annotations

import asyncio
import json
import random
import string
from dataclasses import replace
from typing import Any

import pytest

from latet.bridge.api import Bridge
from latet.config import Config, Profile
from latet.engine import pipeline, rehydrate
from latet.engine.anchors import _folded
from latet.engine.build import build_masker
from latet.engine.loose import loose_key
from latet.engine.pipeline import SPACE_BLOCK_BYTES, SPACE_CACHE_BYTES, Engine
from latet.engine.rehydrate import Restore, Tries, restore_checked, restores_for
from latet.engine.session import Session
from latet.engine.stored import on_a_loop
from latet.engine.types import EntityClass, SlotKind
from latet.engine.vault import Entity, Vault, fake_restored_whole, restored_whole
from latet.protocols.sse import serialize

from ..conftest import ROOT_KEY
from .test_conversation_loose import COMPACT, IBAN, _events, _fake, _mediator, _prepared, _read_stream, _stream
from .test_unmask_checked import CARD, PHONE

# --- made where the request is prepared, read on the event loop ------------------------------------------------------


@pytest.fixture
def watched(monkeypatch) -> dict[str, list[tuple[bool, bool]]]:
    """Each restores made (``restores_for``) and each exact trie made (``_Trie``), as (its mode or None, on a loop)."""
    seen: dict[str, list[tuple[bool, bool]]] = {"restores": [], "tries": []}
    made, trie = pipeline.restores_for, rehydrate._Trie.__init__

    def restores(entities: Any, json_mode: bool = False, *args: Any, **kwargs: Any) -> list[Restore]:
        seen["restores"].append((json_mode, on_a_loop()))
        return made(entities, json_mode, *args, **kwargs)

    def tries(self: Any, restores: Any) -> None:
        seen["tries"].append((False, on_a_loop()))
        trie(self, restores)

    monkeypatch.setattr(pipeline, "restores_for", restores)
    monkeypatch.setattr(rehydrate._Trie, "__init__", tries)
    return seen


def _answered(mediator, prepared, said: str, args: str) -> tuple[str, Any]:
    """The answer streamed on an event loop, as the gateway restores it; what the client read."""

    async def answer() -> bytes:
        transform = mediator.response_transform(prepared, "text/event-stream", None)
        assert transform is not None
        wire = b""
        for kind, event in _stream("anthropic", said, args):
            async for piece in transform.restored(serialize(kind, json.dumps(event))):
                wire += piece
        return wire + await transform.restored_end()

    return _read_stream("anthropic", _events(asyncio.run(answer())))


def test_a_conversations_restores_are_made_where_its_request_is_prepared(watched):
    """Both modes' restores and their tries made off the loop as the request is prepared, after its judgment; its
    answer, restored on the loop, makes none: a regrouped fake comes back as before."""
    mediator = _mediator()
    prepared = _prepared(mediator, "anthropic", stream=True)
    assert sorted(watched["restores"]) == [(False, False), (True, False)]
    assert watched["tries"] == [(False, False), (False, False)]  # one for each mode
    regrouped = _fake(mediator, IBAN).replace(" ", "")
    said, args = _answered(mediator, prepared, f"Paid to {regrouped}.", json.dumps({"to": regrouped}))
    assert said == f"Paid to {COMPACT}." and args == {"to": COMPACT}
    assert sorted(watched["restores"]) == [(False, False), (True, False)]  # nothing made on the loop
    assert watched["tries"] == [(False, False), (False, False)]


@pytest.mark.parametrize("moved", ["shown", "vault"])
def test_a_change_after_the_request_has_them_made_again_never_served_stale(watched, moved):
    """A value shown to the conversation after its request was prepared (or one kept for another conversation: the
    vault moved) has its answer's restores made again on the loop, as before the move off it, and their tries with
    them: the new value comes back; the tries made ahead are never read for the lists made since."""
    mediator = _mediator()
    prepared = _prepared(mediator, "anthropic", stream=True)
    engine, session = mediator.engine, prepared.session
    assert session is not None
    if moved == "shown":
        engine.mask_text(f"Call {PHONE}.", SlotKind.USER_TEXT, session)
    else:
        engine.mask_text(f"Call {PHONE}.", SlotKind.USER_TEXT, Session("another conversation", kept=False))
    phone = _fake(mediator, PHONE)
    iban = _fake(mediator, IBAN)
    said, _ = _answered(mediator, prepared, f"Call {phone} about {iban}.", json.dumps({"to": iban}))
    assert said == (f"Call {PHONE} about {IBAN}." if moved == "shown" else f"Call {phone} about {IBAN}.")
    on_loop = sorted(mode for mode, loop in watched["restores"] if loop)
    assert on_loop == [False, True]  # made again on the loop, as before
    assert [loop for _, loop in watched["tries"]][2:] == [True, True]  # and their tries, once for each mode


def test_the_engine_gives_tries_only_for_the_very_list_they_were_made_of():
    engine = _engine()
    session = _shown(engine, f"Pay {IBAN} with {CARD}, call {PHONE}.")
    engine.judge_loose(session)
    engine.ready_restores(session)
    text = engine.restores(session, json_mode=False)
    tries = engine.tries(session, False, text)
    assert tries is not None and tries.restores is text
    assert engine.tries(session, False, list(text)) is None  # an equal list is not the one: none given
    assert engine.tries(session, True, text) is None
    engine.vault.intern("EMAIL", EntityClass.PII, "someone.else@acme-corporation.example")  # the vault moved
    again = engine.restores(session, json_mode=False)
    assert again is not text and engine.tries(session, False, again) is None  # never made on the loop's asking


def test_ready_restores_makes_what_restores_finds_and_renews_nothing(monkeypatch):
    """What ``ready_restores`` makes is what ``restores`` gives next (the same list), and it renews nothing: the renews
    of a conversation's values stay those of its restores' readers."""
    engine = _engine()
    session = _shown(engine, f"Pay {IBAN}.")
    engine.judge_loose(session)
    renewed: list[str] = []
    monkeypatch.setattr(engine.vault, "renew", renewed.append, raising=False)
    engine.ready_restores(session)
    assert renewed == []
    text, json_ = engine.restores(session, json_mode=False), engine.restores(session, json_mode=True)
    assert renewed == [session.key, session.key]
    for json_mode, made in ((False, text), (True, json_)):
        tries = engine.tries(session, json_mode, made)
        assert tries is not None and tries.restores is made


def test_the_plugins_restores_make_their_tries_once(watched):
    """The plugin's bridge restores each item in its own thread: the tries of the conversation's restores made once
    for a mode, read again at its next call while nothing moved."""
    mediator = _mediator()
    bridge = Bridge(mediator, "token")
    bridge._mask({"session": "s", "items": [{"text": f"Pay to {IBAN}, please.", "kind": "user_text"}]})
    regrouped = _fake(mediator, IBAN).replace(" ", "")
    for _ in range(2):
        out, total, _ = bridge._rehydrate({"session": "s", "items": [f"Paid to {regrouped}."]})
        assert out == [f"Paid to {COMPACT}."] and total == 1
    assert len(watched["tries"]) == 1


def test_a_space_keeps_no_tries_heavier_than_its_limit(monkeypatch):
    engine = _engine()
    session = _shown(engine, f"Pay {IBAN} with {CARD}, call {PHONE}.")
    monkeypatch.setattr(pipeline, "SPACE_TRIES_LARGEST", 64)
    engine.bound(SPACE_CACHE_BYTES, SPACE_BLOCK_BYTES)
    engine.ready_restores(session)
    assert engine.tries(session, False, engine.restores(session, False)) is None  # heavier than the limit: not kept
    assert len(engine._tries) == 0 and engine._tries.weight == 0


# --- the tries of a list --------------------------------------------------------------------------------------------


def _engine() -> Engine:
    vault = Vault(ROOT_KEY)
    masker, _ = build_masker(Config(profile=Profile.BALANCED, ner="off"), vault)
    return Engine(vault, masker)


def _shown(engine: Engine, text: str) -> Session:
    session = Session("conversation", kept=False)
    engine.mask_text(text, SlotKind.USER_TEXT, session)
    return session


def _texts(engine: Engine) -> list[str]:
    """Texts that hold the conversation's fakes as written, regrouped, glued to a longer run, and in JSON."""
    out = []
    for e in engine.vault.entities():
        fake = e.surrogate
        out += [
            f"a {fake} b",
            f"x{fake.replace(' ', '')}y {fake.replace(' ', '-')}",
            f"9 {fake.replace(' ', '')} 9",
            json.dumps({"k": f"{fake} and {fake.lower()}"}),
        ]
    return out


def test_restored_with_tries_made_ahead_as_without():
    engine = _engine()
    session = _shown(engine, f"Pay {IBAN} with {CARD}, call {PHONE}.")
    engine.judge_loose(session)
    for json_mode in (False, True):
        restores = engine.restores(session, json_mode=json_mode)
        tries = Tries.of(restores)
        for text in _texts(engine):
            assert restore_checked(text, restores, tries=tries) == restore_checked(text, list(restores)), text
            stream = rehydrate.StreamRehydrator(restores, tries=tries)
            streamed = "".join(stream.feed(c) for c in text) + stream.flush()
            assert streamed == restore_checked(text, restores).text


def test_the_tries_of_one_list_are_never_read_for_another(watched):
    engine = _engine()
    session = _shown(engine, f"Pay {IBAN}.")
    engine.judge_loose(session)
    restores = engine.restores(session, json_mode=False)
    tries = Tries.of(restores)
    built = len(watched["tries"])
    rehydrate.StreamRehydrator(restores, tries=tries)
    assert len(watched["tries"]) == built  # its own list: read as made
    other = [*restores, Restore("zz-unrelated", "value", "e9", False)]
    stream = rehydrate.StreamRehydrator(other, tries=tries)
    assert len(watched["tries"]) == built + 1  # another list: its own made
    assert stream.feed("zz-unrelated") + stream.flush() == "value"


def test_loose_patterns_are_made_once_for_both_modes():
    """The loose patterns are the same in either mode (a loose key holds no character JSON escapes): made once, the
    same restores in both lists, and the same loose trie in both modes' tries."""
    engine = _engine()
    session = _shown(engine, f"Pay {IBAN} with {CARD}, call {PHONE}.")
    engine.judge_loose(session)
    engine.ready_restores(session)
    text, json_ = engine.restores(session, False), engine.restores(session, True)
    loose_text, loose_json = [r for r in text if r.loose], [r for r in json_ if r.loose]
    assert loose_text and len(loose_text) == len(loose_json)
    assert all(a is b for a, b in zip(loose_text, loose_json, strict=True))
    text_tries, json_tries = engine.tries(session, False, text), engine.tries(session, True, json_)
    assert text_tries is not None and json_tries is not None and text_tries.loose is json_tries.loose
    # Made apart, as the whole work made them: the same patterns.
    engine._restores = type(engine._restores)(1_000, pipeline._restores_weight)
    fresh = engine.restores(session, True)
    assert fresh == json_ and fresh is not json_


# --- the cuts give what the whole work gave ---------------------------------------------------------------------------


def _claimed_before(entities: list[Entity], json_mode: bool, parts: bool, whole_vault: bool) -> list[Restore]:
    """``restores_for`` as Task 10c's tree wrote it: each later claim of a pattern made as a restore and given to
    ``_claimed``, its first form of the pattern its claim."""
    out: dict[str, Restore] = {}
    others: dict[str, set[str]] = {}

    def add(pattern: str, replacement: str, e: Entity, word: bool, part: bool) -> None:
        if not pattern or pattern == replacement:
            return
        kept = out.get(pattern)
        if kept is None:
            out[pattern] = Restore(pattern, replacement, e.id, word, part=part)
            return
        if kept.entity_id == e.id:
            return
        claimed = others.setdefault(pattern, set())
        if e.id not in claimed:
            claimed.add(e.id)
            out[pattern] = rehydrate._claimed(kept, Restore(pattern, replacement, e.id, word, part=part))

    def add_all(forms: list[tuple[str, str]], e: Entity, word: bool, part: bool = False) -> None:
        for s_form, o_form in forms:
            if json_mode:
                add(rehydrate._json_inner(s_form), rehydrate._json_inner(o_form), e, word, part)
            else:
                add(s_form, o_form, e, word, part)

    for e in entities:
        cased_too, word = restored_whole(e.etype, e.eclass), fake_restored_whole(e, whole_vault)
        add_all(rehydrate._forms(e.etype, e.surrogate, e.original, cased_too, parts), e, word)
        if parts and cased_too and e.etype == "PERSON" and " " in e.surrogate:
            add_all(rehydrate._part_forms(e.surrogate, e.original), e, word, part=True)
    return list(out.values())


def test_the_patterns_two_entities_claim_are_refused_as_before():
    rng = random.Random(20261211)
    first, last = ["Paolo", "Anna", "Luca", "Marco"], ["Rizzo", "Greco", "Conti", "Gentile"]
    for round_ in range(60):
        entities: list[Entity] = []
        for n in range(rng.randrange(2, 14)):
            etype, eclass = rng.choice(
                [("PERSON", EntityClass.NER), ("EMAIL", EntityClass.PII), ("CITY", EntityClass.NER)]
            )
            fake = (
                f"{rng.choice(first)} {rng.choice(last)}"
                if etype == "PERSON"
                else rng.choice(["Roma", "a@b.example", "Pisa"])
            )
            value = rng.choice(["Mario Rossi", "Laura Bianchi", "Siena", "x@y.example", fake])
            entities.append(Entity(f"e{round_}.{n}", etype, eclass, value, fake, 0, 0.0, "test", False))
        for json_mode in (False, True):
            for parts in (True, False):
                got = restores_for(entities, json_mode=json_mode, parts=parts)
                assert got == _claimed_before(entities, json_mode, parts, False), (round_, json_mode, parts)


def _loose_key_before(text: str) -> str:
    return _folded("".join(c for c in text if c.isascii() and c.isalnum()))


def test_a_loose_key_is_read_as_before():
    rng = random.Random(7)
    alphabet = string.printable + "\N{LATIN SMALL LETTER SHARP S}\N{LATIN CAPITAL LETTER I WITH DOT ABOVE}"
    alphabet += "\N{LATIN SMALL LETTER DOTLESS I}\N{LATIN SMALL LETTER E WITH ACUTE}\N{ARABIC-INDIC DIGIT THREE}"
    alphabet += "\N{FULLWIDTH DIGIT FOUR}\N{FULLWIDTH LATIN CAPITAL LETTER A}\N{SUPERSCRIPT TWO}"
    alphabet += "\N{ROMAN NUMERAL EIGHT}\N{LATIN SMALL LIGATURE FI}-\N{EN DASH}\N{KELVIN SIGN}"
    texts = ["", "IT60 X054 2811", "+39 347-555-1234", "\N{LATIN SMALL LETTER SHARP S}4"]
    texts += ["\N{LATIN SMALL LETTER DOTLESS I}9", "\N{ARABIC-INDIC DIGIT THREE}\N{ARABIC-INDIC DIGIT FOUR}"]
    texts += ["\N{FULLWIDTH DIGIT FOUR}\N{FULLWIDTH DIGIT FIVE}", "\N{FULLWIDTH LATIN CAPITAL LETTER A}1"]
    texts += ["".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 40))) for _ in range(2000)]
    for text in texts:
        assert loose_key(text) == _loose_key_before(text), repr(text)


def test_a_text_is_written_in_json_as_before():
    rng = random.Random(11)
    alphabet = string.printable + '"\\\x00\x01\x1f\x7f\N{LINE SEPARATOR}\N{PARAGRAPH SEPARATOR}'
    alphabet += "\N{LATIN SMALL LETTER E WITH ACUTE}\N{CJK UNIFIED IDEOGRAPH-6F22}\ud800\N{SLIGHTLY SMILING FACE}"
    texts = ["", "plain", 'a "quoted" one', "back\\slash", "tab\tand\nline", "\x7f", "\N{LINE SEPARATOR}"]
    texts += ["\ud800"]
    texts += ["".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 30))) for _ in range(2000)]
    for text in texts:
        assert rehydrate._json_inner(text) == json.dumps(text, ensure_ascii=False)[1:-1], repr(text)


def test_a_restore_kept_refused_stays_refused_whoever_claims_it_next():
    a = Entity("a", "PERSON", EntityClass.NER, "Mario Rossi", "Paolo Rizzo", 0, 0.0, "test", False)
    b = Entity("b", "PERSON", EntityClass.NER, "Luca Bianchi", "Paolo Greco", 0, 0.0, "test", False)
    c = Entity("c", "PERSON", EntityClass.NER, "Mario Verdi", "Paolo Conti", 0, 0.0, "test", False)
    got = {r.pattern: r for r in restores_for([a, b, c])}
    assert got["Paolo"].refused and got["Paolo"].entity_id == "a"
    assert got["Paolo"] == replace(got["Paolo"], refused=True)
