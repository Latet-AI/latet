"""Loose restore in conversations (plan 2's Task 9a; design section 6, revision items 11 and 18): the fakes a
conversation was shown that the model regrouped come back in its layout, streamed as statically, where their safety
was judged (``Engine.judge_loose``, off the event loop, from memory or from the store) and holds; never where a loose
key is a value's, a retired fake's or two values', where the run holds a value of the conversation, or where the fake
is retired as written. A verdict that changes moves the conversation's restores (``Session.loose_epoch``); another
instance judges the conversation at its next request; a forget drops the pattern."""

import asyncio
import json

from latet.config import Config, Profile
from latet.engine.build import build_masker
from latet.engine.loose import loose_key, national_key
from latet.engine.pipeline import Engine
from latet.engine.rehydrate import Annotator, Restore, StreamRehydrator, restore_text
from latet.engine.session import Session
from latet.engine.stored import StoredVault, on_a_loop
from latet.engine.surrogates.layout import fill_like
from latet.engine.types import EntityClass, SlotKind
from latet.engine.vault import Entity, Vault

from ..conftest import ROOT_KEY
from .test_stored_vault import _Store
from .test_unmask_checked import CARD, IBAN, PHONE, _learn, _RetiredRuns

INVOICE, INVOICE_FAKE = "INV-2024-0042", "AFT-8659-3438"


def _on(vault: Vault, profile: Profile = Profile.BALANCED) -> Engine:
    masker, _ = build_masker(Config(profile=profile, ner="off"), vault)
    return Engine(vault, masker)


def _shown(engine: Engine, session: Session, text: str, kind: SlotKind = SlotKind.USER_TEXT) -> str:
    """``text`` masked in ``session``, as a request of the conversation masks it: shown to the conversation."""
    return engine.mask_text(text, kind, session).text


def _of(engine: Engine, value: str) -> Entity:
    return next(e for e in engine.vault.entities() if e.original == value)


def _streamed(text: str, restores: list[Restore]) -> str:
    """``text`` restored a character at a time, as a stream of the conversation's answer is."""
    stream = StreamRehydrator(restores)
    return "".join(stream.feed(c) for c in text) + stream.flush()


def _both(engine: Engine, session: Session, text: str, json_mode: bool = False) -> str:
    """``text`` restored with the conversation's restores, statically and streamed, which agree."""
    restores = engine.restores(session, json_mode=json_mode)
    static = restore_text(text, restores)[0]
    assert _streamed(text, restores) == static
    assert Annotator(restores).annotate(text)[0] == static
    return static


def _national(entity: Entity, text: str | None = None) -> str:
    """A phone's national number (its fake's, or ``text``'s), regrouped as a model writes it: `347 555 1234`."""
    key = national_key(entity.surrogate if text is None else text, ["IT"])
    assert key is not None
    return f"{key[:3]} {key[3:6]} {key[6:]}"


def _conversation(engine: Engine) -> tuple[Session, Entity, Entity, Entity]:
    """A conversation shown an IBAN, a card and a phone; their entities."""
    session = Session("conversation", kept=False)
    _shown(engine, session, f"Pay to {IBAN} with {CARD}, then call {PHONE}.")
    return session, _of(engine, IBAN), _of(engine, CARD), _of(engine, PHONE)


def test_regrouped_fakes_of_the_session_come_back_streamed_and_static():
    engine = _on(Vault(ROOT_KEY))
    session, iban, card, phone = _conversation(engine)
    compact = iban.surrogate.replace(" ", "")
    dashed = card.surrogate.replace(" ", "-")
    text = f"IBAN {compact}, card {dashed}, phone {_national(phone)}."
    assert _both(engine, session, text) == text  # not judged yet: no loose pattern
    engine.judge_loose(session)
    assert session.loose_safe == {iban.id: True, card.id: True, phone.id: True}
    want = f"IBAN {IBAN.replace(' ', '')}, card {CARD.replace(' ', '-')}, phone 347 555 1234."
    assert _both(engine, session, text) == want
    # In JSON mode too (a tool call's arguments), and in small letters: the value in the model's layout and case.
    lowered = json.dumps({"iban": compact.lower(), "phone": _national(phone)})[1:-1]
    restored = _both(engine, session, lowered, json_mode=True)
    assert json.loads("{" + restored + "}") == {"iban": IBAN.replace(" ", "").lower(), "phone": "347 555 1234"}


def test_a_data_code_of_the_session_comes_back_streamed_and_static():
    engine = _on(Vault(ROOT_KEY), Profile.MAX)
    session = Session("conversation", kept=False)
    code = _learn(engine, "DATA", EntityClass.STRUCT, INVOICE, INVOICE_FAKE)
    shown = _shown(engine, session, json.dumps({"invoice": INVOICE}), SlotKind.TOOL_RESULT)
    assert INVOICE_FAKE in shown
    text = "Your code is aft 8659 3438."
    assert _both(engine, session, text) == text
    engine.judge_loose(session)
    assert session.loose_safe == {code.id: True}
    assert _both(engine, session, text) == "Your code is inv 2024 0042."


def test_a_key_a_value_has_is_never_restored():
    engine = _on(Vault(ROOT_KEY))
    session, _, _, phone = _conversation(engine)
    # Another customer's real number with the very digits of the fake: a regrouped fake may be either.
    _learn(engine, "PHONE", EntityClass.PII, _national(phone), "+39 320 0000001")
    engine.judge_loose(session)
    assert session.loose_safe[phone.id] is False
    text = f"call {_national(phone)}"
    assert _both(engine, session, text) == text


def test_a_key_of_a_retired_fake_or_of_two_values_is_never_restored():
    engine = _on(Vault(ROOT_KEY))
    session = Session("conversation", kept=False)
    gone = _learn(engine, "PHONE", EntityClass.PII, "+39 333 1112222", "+39 347 5550001")
    engine.vault.forget(gone.id)  # its fake's keys retired
    regrouped = _learn(engine, "PHONE", EntityClass.PII, "+39 333 3334444", "+39 3475550001")
    first = _learn(engine, "PHONE", EntityClass.PII, "+39 333 5556666", "+39 348 5550002")
    _learn(engine, "PHONE", EntityClass.PII, "+39 333 7778888", "+39 3485550002")  # another value, one key
    engine.show(session, [regrouped.id, first.id])
    engine.judge_loose(session)
    assert session.loose_safe == {regrouped.id: False, first.id: False}
    text = "call 347 555 0001 or 348 555 0002"
    assert _both(engine, session, text) == text


def test_a_run_holding_a_value_of_the_session_is_left_as_written():
    """The fellow's I1: a loose run that holds a value the conversation holds, of any kind (a custom rule's account
    number with the digits as the model wrote them), is left as written, as a checked unmask leaves it."""
    engine = _on(Vault(ROOT_KEY))
    session, _, _, phone = _conversation(engine)
    run = _national(phone)
    account = _learn(engine, "ACCOUNT_NUMBER", EntityClass.CUSTOM, run.replace(" ", "", 1), "ACC-0000-1111")
    engine.show(session, [account.id])
    engine.judge_loose(session)
    assert session.loose_safe[phone.id] is True
    held = f"call {run.replace(' ', '', 1)} now"  # `3475551234`'s run written as the account number is
    assert _both(engine, session, held) == held
    assert _both(engine, session, f"call {run} now") == "call 347 555 1234 now"  # another layout: no value in it


def test_a_fake_retired_as_written_is_refused():
    vault = _RetiredRuns(ROOT_KEY)
    engine = _on(vault)
    session = Session("conversation", kept=False)
    _shown(engine, session, f"Pay to {IBAN}")
    iban = _of(engine, IBAN)
    vault.runs = frozenset({iban.surrogate})
    engine.judge_loose(session)
    assert session.loose_safe == {iban.id: False}
    compact = iban.surrogate.replace(" ", "")
    assert _both(engine, session, compact) == compact


def test_a_value_that_takes_the_key_later_refuses_it_at_the_next_request():
    engine = _on(Vault(ROOT_KEY))
    session, _, _, phone = _conversation(engine)
    engine.judge_loose(session)
    text = f"call {_national(phone)}"
    assert _both(engine, session, text) == "call 347 555 1234"
    epoch = session.loose_epoch
    _learn(engine, "PHONE", EntityClass.PII, _national(phone), "+39 320 0000001")
    engine.judge_loose(session)  # the next request
    assert session.loose_safe[phone.id] is False and session.loose_epoch > epoch
    assert _both(engine, session, text) == text


def _stored_engine(store: _Store) -> Engine:
    vault = StoredVault(ROOT_KEY, store, working=100, on_insert=store.save_entity, on_rule=store.save_rule)  # type: ignore[arg-type]
    return _on(vault)


def test_the_epoch_moves_the_restores_where_the_vault_did_not_move():
    """A value another instance keeps after the verdict, with the fake's digits: this instance's vault does not move
    (it never heard of it), its re-check at the next request finds it in the store, and the verdict that changes moves
    the conversation's restores (``loose_epoch``)."""
    store = _Store()
    engine = _stored_engine(store)
    session = Session("conversation", kept=False)
    _shown(engine, session, f"call {PHONE}")
    engine.hold(session)
    engine.judge_loose(session)
    phone = _of(engine, PHONE)
    text = f"call {_national(phone)}"
    assert _both(engine, session, text) == "call 347 555 1234"
    version, epoch = engine.vault.version, session.loose_epoch
    other = Vault(ROOT_KEY)
    taker = Entity(
        other.entity_id("PHONE", _national(phone)),
        "PHONE",
        EntityClass.PII,
        _national(phone),
        "+39 320 0000001",
        0,
        0.0,
    )
    assert store.save_entity(taker) is None  # kept by another instance
    engine.judge_loose(session)
    assert engine.vault.version == version and session.loose_epoch > epoch
    assert session.loose_safe == {phone.id: False}
    assert _both(engine, session, text) == text


def test_loose_survives_another_instance():
    """Review Focus 4: a conversation continued on a second engine (another instance, a restart) has no verdict there
    until its next request judges it; then its fakes come back loosely there too."""
    store = _Store()
    first = _stored_engine(store)
    session = Session("conversation", kept=False)
    _shown(first, session, f"Pay to {IBAN}")
    iban = _of(first, IBAN)
    second = _stored_engine(store)
    again = Session("conversation", kept=False)
    again.add(session.entity_ids)  # what the conversation was shown, as the second instance reads it
    second.hold(again)
    compact = iban.surrogate.replace(" ", "")
    assert _both(second, again, compact) == compact  # no verdict in this process yet
    second.judge_loose(again)
    assert again.loose_safe == {iban.id: True}
    assert _both(second, again, compact) == IBAN.replace(" ", "")


def test_forget_drops_loose():
    """Review Focus 4: a value forgotten mid-conversation drops its loose pattern at the next request; the others stay.
    The same value met again gets a new fake, which no verdict covers until it is judged."""
    engine = _on(Vault(ROOT_KEY))
    session, iban, _, phone = _conversation(engine)
    engine.judge_loose(session)
    compact = iban.surrogate.replace(" ", "")
    text = f"{compact}, {_national(phone)}"
    assert _both(engine, session, text) == f"{IBAN.replace(' ', '')}, 347 555 1234"
    engine.vault.forget(phone.id)
    engine.judge_loose(session)
    assert phone.id not in session.loose_safe and session.loose_safe[iban.id] is True
    assert _both(engine, session, text) == f"{IBAN.replace(' ', '')}, {_national(phone)}"
    # Forgotten and met again before the next request: the same id, a new fake, which the verdict kept for the old one
    # does not cover (fail closed until it is judged).
    engine.vault.forget(iban.id)
    _shown(engine, session, f"Pay to {IBAN}")
    again = _of(engine, IBAN)
    assert again.id == iban.id and again.surrogate != iban.surrogate and session.loose_safe[iban.id] is True
    regrouped = again.surrogate.replace(" ", "")
    assert _both(engine, session, regrouped) == regrouped
    engine.judge_loose(session)
    assert _both(engine, session, regrouped) == IBAN.replace(" ", "")


def test_a_verdict_is_never_read_for_another_fake():
    """A verdict holds for the fake it was made for (``Session.loose_safe``'s fakes): a value forgotten and met again in
    another conversation, which judges its new fake, is restored loosely there; in a conversation whose verdict was
    made for the old fake, not until its own next request judges it."""
    engine = _on(Vault(ROOT_KEY))
    first, other = Session("first", kept=False), Session("other", kept=False)
    _shown(engine, first, f"Pay to {IBAN}")
    _shown(engine, other, f"Send it to {IBAN}")
    iban = _of(engine, IBAN)
    engine.judge_loose(first)
    engine.judge_loose(other)
    engine.vault.forget(iban.id)
    _shown(engine, other, f"Pay again to {IBAN}")
    again = _of(engine, IBAN)
    engine.judge_loose(other)
    compact = again.surrogate.replace(" ", "")
    assert _both(engine, other, compact) == IBAN.replace(" ", "")
    assert first.loose_safe[iban.id] is True  # made for the old fake
    assert _both(engine, first, compact) == compact
    engine.judge_loose(first)
    assert _both(engine, first, compact) == IBAN.replace(" ", "")


class _NeverOnTheLoop(_Store):
    """A store a read of which, on the event loop, fails the test."""

    def _asked(self, name: str) -> None:
        assert not on_a_loop(), f"the store was asked {name} on the event loop"
        super()._asked(name)


def test_judge_loose_never_reads_the_store_on_the_event_loop():
    store = _NeverOnTheLoop()
    engine = _stored_engine(store)
    session = Session("conversation", kept=False)
    _shown(engine, session, f"Pay to {IBAN}")
    engine.hold(session)
    iban = _of(engine, IBAN)

    async def judged_there() -> dict[str, bool]:
        engine.judge_loose(session)
        return dict(session.loose_safe)

    assert asyncio.run(judged_there()) == {}  # nothing judged there
    engine.judge_loose(session)  # in the thread that masks
    assert session.loose_safe == {iban.id: True}
    compact = iban.surrogate.replace(" ", "")
    calls = list(store.calls)

    async def restored_there() -> str:
        return _both(engine, session, compact)

    assert asyncio.run(restored_there()) == IBAN.replace(" ", "")
    assert store.calls == calls
    # Judged again there: nothing asked, and none is safe until a judgment off the loop (fail closed).
    epoch = session.loose_epoch
    assert asyncio.run(judged_there()) == {iban.id: False} and session.loose_epoch > epoch
    assert store.calls == calls
    assert asyncio.run(restored_there()) == compact
    engine.judge_loose(session)
    assert asyncio.run(restored_there()) == IBAN.replace(" ", "")


def test_the_annotator_matches_loose_patterns_with_the_streams_rules():
    """The fellow's B1: the recorder's ``Annotator`` takes a conversation's loose patterns, restores as the stream
    does, and each ``Found`` carries the run as written, where the value is laid out (``fill_like``)."""
    phone = Restore("3475551234", "3331234567", "e1", False, loose=True)
    held = Restore("3485550002", "3339876543", "e2", False, loose=True, known=("5550002",))
    exact = Restore("Fabio Rizzo", "Mario Rossi", "e3", True)
    restores = [phone, held, exact]
    text = "Fabio Rizzo: call 347-555-1234, not 348 5550002, nor x3475551234."
    restored, found = Annotator(restores).annotate(text)
    assert restored == restore_text(text, restores)[0] == _streamed(text, restores)
    assert restored == "Mario Rossi: call 333-123-4567, not 348 5550002, nor x3475551234."
    assert [(f.run, f.restore.entity_id) for f in found] == [("Fabio Rizzo", "e3"), ("347-555-1234", "e1")]
    for f in found:
        assert text[f.start : f.end] == f.run
        laid = fill_like(f.run, f.restore.replacement) if f.restore.loose else f.restore.replacement
        assert restored[f.restored_start : f.restored_end] == laid


def test_the_conversations_restores_hold_the_values_a_run_may_hold():
    """Each loose pattern carries the conversation's values its key holds, as written (``Restore.known``), and no
    other: a value of no key's letters, or a name, is in none."""
    engine = _on(Vault(ROOT_KEY))
    session, _, _, phone = _conversation(engine)
    national = loose_key(_national(phone))
    tail = f"{national[3:6]} {national[6:]}"  # the last seven digits of the fake, as an account number writes them
    account = _learn(engine, "ACCOUNT_NUMBER", EntityClass.CUSTOM, tail, "ACC-0000-1111")
    person = _learn(engine, "PERSON", EntityClass.NER, "Mario Rossi", "Fabio Rizzo")
    engine.show(session, [account.id, person.id])
    engine.judge_loose(session)
    loose = {r.pattern: r for r in engine.restores(session, json_mode=False) if r.loose}
    assert loose[national].known == (tail,)
    assert all("Mario Rossi" not in r.known for r in loose.values())


# --- fix round 1 of Task 9a --------------------------------------------------------------------------------------------


class _Printed(_Store):
    """A store with an index of prints (``PgVaultStore.loose_values_present``): which of some keys a value's row has,
    so that a key judged before is asked again only where one has, as on a server."""

    def loose_values_present(self, keys) -> set[str]:
        asked = set(keys)
        return {k for e in self._all() for k, kind in self._loose_of(e) if kind.startswith("value-") and k in asked}


def _printed_conversation() -> tuple[_Printed, Engine, Session, Entity]:
    store = _Printed()
    engine = _stored_engine(store)
    session = Session("conversation", kept=False)
    _shown(engine, session, f"call {PHONE}")
    engine.hold(session)
    return store, engine, session, _of(engine, PHONE)


def _another_value(value: str, fake: str) -> Entity:
    """``value`` with ``fake``, as another instance keeps it."""
    return Entity(Vault(ROOT_KEY).entity_id("PHONE", value), "PHONE", EntityClass.PII, value, fake, 0, 0.0)


def test_a_key_another_values_fake_has_stays_refused_through_the_prints():
    """Review 1's Important 1: a key the store refused at the first judgment (another instance's value whose fake has
    the conversation's fake's key: its row fills a fake's prints alone, and this instance's memory does not hold it)
    stays refused at every later request; it is asked whole again, never answered by memory and the prints alone."""
    store, engine, session, phone = _printed_conversation()
    assert store.save_entity(_another_value("+39 333 9998888", phone.surrogate.replace(" ", ""))) is None
    text = f"call {_national(phone)}"
    for _ in range(3):
        engine.judge_loose(session)
        assert session.loose_safe == {phone.id: False}
        assert _both(engine, session, text) == text


def test_a_retired_key_stays_refused_through_the_prints_until_it_is_not():
    """Review 1's Important 1, a retired row: refused at each request while the store keeps it, asked whole each time;
    once the store has no such row, the next request finds the fake safe, then checks it through the prints alone."""
    store, engine, session, phone = _printed_conversation()
    store.retired_loose.add((loose_key(_national(phone)), "retired-national"))
    text = f"call {_national(phone)}"
    for _ in range(3):
        engine.judge_loose(session)
        assert session.loose_safe == {phone.id: False}
        assert _both(engine, session, text) == text
    store.retired_loose.clear()
    engine.judge_loose(session)
    assert session.loose_safe == {phone.id: True}
    assert _both(engine, session, text) == "call 347 555 1234"
    calls = len(store.calls)
    engine.judge_loose(session)
    assert session.loose_safe == {phone.id: True} and len(store.calls) == calls


def test_a_conversation_made_again_never_meets_the_restores_of_the_one_before():
    """Review 1's Important 2: a conversation whose Session object is made again (let go from memory, too heavy to
    keep) is judged anew; its epoch is the engine's, never one the object before had, so restores kept for other
    verdicts are never served to it."""
    store = _Store()
    engine = _stored_engine(store)
    first = Session("conversation", kept=False)
    _shown(engine, first, f"call {PHONE}")
    engine.hold(first)
    engine.judge_loose(first)
    phone = _of(engine, PHONE)
    text = f"call {_national(phone)}"
    assert _both(engine, first, text) == "call 347 555 1234"
    version = engine.vault.version
    assert store.save_entity(_another_value(_national(phone), "+39 320 0000001")) is None  # the fake's own number
    again = Session("conversation", kept=False)
    again.add(first.entity_ids)
    engine.hold(again)
    engine.judge_loose(again)
    assert again.loose_safe == {phone.id: False} and engine.vault.version == version
    assert again.loose_epoch != first.loose_epoch
    assert _both(engine, again, text) == text


def test_loose_undecided_tells_unsafe_from_undecided():
    """Ruling P2-16: ``loose_undecided`` is True when the last judgment got no whole answer from the vault (a store
    that does not answer, the event loop), every verdict False then; False once one does, whatever the verdicts."""
    engine = _on(Vault(ROOT_KEY))
    session, _, _, phone = _conversation(engine)
    engine.judge_loose(session)
    assert session.loose_undecided is False and session.loose_safe[phone.id] is True
    _learn(engine, "PHONE", EntityClass.PII, _national(phone), "+39 320 0000001")
    engine.judge_loose(session)
    assert session.loose_undecided is False and session.loose_safe[phone.id] is False  # unsafe, and decided
    store = _Store()
    stored = _stored_engine(store)
    talk = Session("conversation", kept=False)
    _shown(stored, talk, f"Pay to {IBAN}")
    stored.hold(talk)
    iban = _of(stored, IBAN)
    stored.judge_loose(talk)
    assert talk.loose_undecided is False and talk.loose_safe == {iban.id: True}
    store.down = True
    stored.judge_loose(talk)
    assert talk.loose_undecided is True and talk.loose_safe == {iban.id: False}
    store.down = False
    stored.judge_loose(talk)
    assert talk.loose_undecided is False and talk.loose_safe == {iban.id: True}

    async def on_the_loop() -> bool:
        stored.judge_loose(talk)
        return talk.loose_undecided

    assert asyncio.run(on_the_loop()) is True and talk.loose_safe == {iban.id: False}
