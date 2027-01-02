"""Engine.unmask_checked: a text unmasked from every fake of the vault, with the fakes the model regrouped put back in
its layout where that is safe, and the places where a fake may still be reported (design §1, "In scope or not",
"Restored only when safe"; §3, "What `shown` does", "A `shown` that does not match")."""

import json
from dataclasses import replace

import pytest

from latet.config import Config, Profile
from latet.engine import pipeline
from latet.engine.build import build_masker
from latet.engine.guard import Place, Reason, Unmasked
from latet.engine.loose import NO_CLAIMS, LooseClaims, drawn, loose_key, national_key
from latet.engine.pipeline import Engine
from latet.engine.rehydrate import Annotator, Restore, merged
from latet.engine.session import Session
from latet.engine.types import EntityClass, SlotKind
from latet.engine.vault import Entity, Vault

from ..conftest import ROOT_KEY
from .test_find_and_unmask import _engine, _Narrowing

IBAN = "IT60 X054 2811 1010 0000 0123 456"
PHONE = "+39 347 5551234"
CARD = "4539 1488 0343 6467"
FISCAL_CODE = "RSSMRA85T10A562S"


@pytest.fixture
def engine() -> Engine:
    return _engine()


def _on(vault: Vault) -> Engine:
    """An engine as ``_engine`` builds one, on ``vault``."""
    masker, _ = build_masker(Config(profile=Profile.BALANCED, ner="off"), vault)
    return Engine(vault, masker)


def _mask(engine: Engine, text: str) -> str:
    return engine.mask_text(text, SlotKind.USER_TEXT, Session("a", kept=False)).text


def _entity(engine: Engine, value: str) -> Entity:
    return next(e for e in engine.vault.entities() if e.original == value)


def _learn(engine: Engine, etype: str, eclass: EntityClass, original: str, surrogate: str) -> Entity:
    """``original`` known with ``surrogate`` for its fake, as another process keeps a value (``Vault.learn``), found as
    it is written (``decoded``: a `+` in it is no escape)."""
    entity = Entity(
        id=engine.vault.entity_id(etype, original),
        etype=etype,
        eclass=eclass,
        original=original,
        surrogate=surrogate,
        counter=0,
        created=0.0,
        rule="test",
        decoded=False,
    )
    engine.vault.learn(entity)
    return entity


def _person(engine: Engine, original: str, surrogate: str) -> Entity:
    return _learn(engine, "PERSON", EntityClass.NER, original, surrogate)


def _national(engine: Engine, entity: Entity) -> str:
    national = national_key(entity.surrogate, engine.vault.phone_regions)
    assert national is not None
    return national


def _regrouped(key: str) -> str:
    """A phone's national number of ten digits as a model may write it: `347 555 1234`."""
    return f"{key[:3]} {key[3:6]} {key[6:]}"


def _ambiguous(etype: str, eclass: str, text: str, run: str) -> Place:
    at = text.index(run)
    return Place(etype, eclass, at, at + len(run), "ambiguous")


def test_without_shown_an_iban_regrouped_is_restored(engine):
    _mask(engine, f"Pay to {IBAN} by Friday")
    iban = _entity(engine, IBAN)
    assert drawn(iban) == 23  # out of scope, 12 at least
    compact = iban.surrogate.replace(" ", "")
    assert engine.unmask_checked(f"IBAN: {compact}.") == Unmasked(f"IBAN: {IBAN.replace(' ', '')}.", 1, 1, 0, [], False)
    # In small letters, its groups joined by dashes: the value in the model's layout and case.
    dashed = "-".join(iban.surrogate.lower().split())
    assert engine.unmask_checked(dashed) == Unmasked("-".join(IBAN.lower().split()), 1, 1, 0, [], False)
    # As it was given and regrouped, in one text: one value, put back twice, once by its loose key.
    assert engine.unmask_checked(f"{iban.surrogate} or {compact}") == Unmasked(
        f"{IBAN} or {IBAN.replace(' ', '')}", 1, 1, 0, [], False
    )


def test_without_shown_a_phone_regrouped_is_flagged(engine):
    _mask(engine, f"Call {PHONE}")
    phone = _entity(engine, PHONE)
    run = _regrouped(_national(engine, phone))
    text = f"Call {run} today"
    assert engine.unmask_checked(text) == Unmasked(text, 0, 0, 0, [_ambiguous("PHONE", "PII", text, run)], False)
    # By its full key too: a phone is never restored loosely out of scope.
    full = loose_key(phone.surrogate)
    run = f"{full[:2]} {full[2:5]}-{full[5:8]}-{full[8:]}"
    text = f"Call +{run}"
    assert engine.unmask_checked(text) == Unmasked(text, 0, 0, 0, [_ambiguous("PHONE", "PII", text, run)], False)


def test_with_shown_a_phone_regrouped_is_restored(engine):
    shown = _mask(engine, f"Customer phone: {PHONE}")
    phone = _entity(engine, PHONE)
    text = f"Call {_regrouped(_national(engine, phone))} today"
    assert engine.unmask_checked(text, shown) == Unmasked("Call 347 555 1234 today", 1, 1, 0, [], False)
    full = loose_key(phone.surrogate)
    text = f"Call +{full[:2]} {full[2:5]}-{full[5:8]}-{full[8:]}"
    assert engine.unmask_checked(text, shown) == Unmasked("Call +39 347-555-1234", 1, 1, 0, [], False)


def test_with_shown_name_parts_come_back(engine):
    _person(engine, "Mario Rossi", "Fabio Rizzo")
    shown = "Ticket from Fabio Rizzo: the order is late."
    text = "Dear Fabio, Rizzo's order ships today."
    assert engine.unmask_checked(text, shown) == Unmasked("Dear Mario, Rossi's order ships today.", 1, 0, 2, [], False)
    # Without it, a part is left as written and flagged.
    assert engine.unmask_checked(text) == Unmasked(
        text, 0, 0, 0, [Place("PERSON", "NER", 5, 10, "name-part"), Place("PERSON", "NER", 12, 17, "name-part")], False
    )


def test_ordinary_word_never_restored_as_a_name(engine):
    """Review Focus 1 (design revision item 13): an ordinary reply whose first word is a part of the fake of a person in
    scope keeps the word as written, and no real surname lands there; the whole fake comes back, and the word alone is
    reported. Without ``shown`` it is not reported: an ordinary word out of scope never is."""
    _person(engine, "Marco Rossi", "Luca Gentile")
    shown = "Rispondi a Luca Gentile sulla pratica."
    text = "Gentile cliente, la pratica di Luca Gentile"
    assert engine.unmask_checked(text, shown) == Unmasked(
        "Gentile cliente, la pratica di Marco Rossi", 1, 0, 0, [Place("PERSON", "NER", 0, 7, "name-part")], False
    )
    assert engine.unmask_checked(text) == Unmasked("Gentile cliente, la pratica di Marco Rossi", 1, 0, 0, [], False)
    _person(engine, "John Smith", "Oliver Green")
    shown = "Ticket from Oliver Green: the page has no button."
    assert engine.unmask_checked("Click the Green button, Oliver.", shown) == Unmasked(
        "Click the Green button, John.", 1, 0, 1, [Place("PERSON", "NER", 10, 15, "name-part")], False
    )
    assert engine.unmask_checked("Click the Green button.") == Unmasked("Click the Green button.", 0, 0, 0, [], False)


def test_a_one_word_fake_that_is_an_ordinary_word_keeps_its_other_cases(engine):
    """A person's fake of one word that is an ordinary word (`Serena`, `Chiara`: the old lists' first names) comes back
    as written; in small letters or capitals it is the word (`una giornata serena`) and stays as the model wrote it,
    never the real first name, reported in scope (final review, engine I1). The unchecked unmask is 0.17's."""
    _person(engine, "Giulia", "Serena")
    shown = "Ciao Serena, come va?"
    text = "Ciao Serena, una giornata serena."
    assert engine.unmask_checked(text, shown) == Unmasked(
        "Ciao Giulia, una giornata serena.", 1, 0, 0, [Place("PERSON", "NER", 26, 32, "name-part")], False
    )
    assert engine.unmask(text) == ("Ciao Giulia, una giornata serena.", 1)


def test_a_part_shown_in_clear_is_not_flagged(engine):
    _person(engine, "Mario Rossi", "Fabio Rizzo")
    _person(engine, "Anna Verdi", "Luca Neri")  # another customer, whose fake's first name is the agent's
    shown = "You are Luca, a support agent. Ticket from Fabio Rizzo: where is my order?"
    text = "Hi Fabio, Luca here: your order ships today."
    assert engine.unmask_checked(text, shown) == Unmasked(
        "Hi Mario, Luca here: your order ships today.", 1, 0, 1, [], False
    )
    assert engine.unmask_checked(text).unrestored == [
        Place("PERSON", "NER", 3, 8, "name-part"),
        Place("PERSON", "NER", 10, 14, "name-part"),
    ]
    # A word inside a fake that the masked text holds is not in clear there: `fabio` of an address's fake.
    address = _learn(engine, "EMAIL", EntityClass.PII, "anna.verdi@acme.it", "fabio.galli@example.org")
    shown = f"You are Luca, a support agent. Write to {address.surrogate}."
    assert engine.unmask_checked("Dear Fabio,", shown) == Unmasked(
        "Dear Fabio,", 0, 0, 0, [Place("PERSON", "NER", 5, 10, "name-part")], False
    )


def test_a_run_holding_a_known_value_is_not_restored(engine):
    shown = _mask(engine, f"Customer phone: {PHONE}")
    run = _regrouped(_national(engine, _entity(engine, PHONE)))
    text = f"Call {run} today"
    assert engine.unmask_checked(text, shown).loose == 1
    # A custom rule's account number with the same digits, as the model wrote them: the run holds a value.
    _learn(engine, "ACCOUNT_NUMBER", EntityClass.CUSTOM, run, "ACC-0000-1111")
    assert engine.unmask_checked(text, shown) == Unmasked(text, 0, 0, 0, [_ambiguous("PHONE", "PII", text, run)], False)


def test_shown_mismatch_with_another_items_text(engine):
    _person(engine, "Mario Rossi", "Fabio Rizzo")
    _person(engine, "Luca Bianchi", "Paolo Zorzi")
    _mask(engine, f"phone {PHONE}")
    phone = _entity(engine, PHONE)
    run = _regrouped(_national(engine, phone))
    first = f"Ticket from Fabio Rizzo, phone {phone.surrogate}: the order is late."
    # Its own answer: the parts and the phone of its fakes come back.
    assert engine.unmask_checked(f"Dear Fabio, we will call {run}.", first) == Unmasked(
        "Dear Mario, we will call 347 555 1234.", 2, 1, 1, [], False
    )
    # Another item's answer, which holds that item's fake whole, given the first item's masked text: a mismatch, and
    # nothing of the first item's fakes comes back in it but by the whole vault's rules.
    text = f"Dear Fabio, Paolo Zorzi will call {run}."
    restored = f"Dear Fabio, Luca Bianchi will call {run}."
    assert engine.unmask_checked(text, first) == Unmasked(
        restored,
        1,
        0,
        0,
        [Place("PERSON", "NER", 5, 10, "name-part"), _ambiguous("PHONE", "PII", restored, run)],
        True,
    )


def test_shown_in_clear_is_a_mismatch_only_if_the_answer_holds_a_fake(engine):
    clear = f"Customer IBAN {IBAN}, phone {PHONE}."
    _mask(engine, clear)
    iban, phone = _entity(engine, IBAN), _entity(engine, PHONE)
    assert engine.unmask_checked(f"We received {iban.surrogate}.", clear) == Unmasked(
        f"We received {IBAN}.", 1, 0, 0, [], True
    )
    assert engine.unmask_checked("We will check and reply.", clear) == Unmasked(
        "We will check and reply.", 0, 0, 0, [], False
    )
    # A fake regrouped is no whole fake: no mismatch, and no scope either (the text in clear holds no fake).
    national = _national(engine, phone)
    text = f"Call {national}."
    assert engine.unmask_checked(text, clear) == Unmasked(
        text, 0, 0, 0, [_ambiguous("PHONE", "PII", text, national)], False
    )


def test_invoice_without_shown_unchanged(engine):
    _mask(engine, f"IBAN {IBAN}, phone {PHONE}, card {CARD}, code {FISCAL_CODE}")
    invoice = (
        "Invoice 2026-00451 of 08/12/2026\n"
        "Order 7781 2290 4431 (3 items), shipped 2026-12-01\n"
        "Total: 1,234.50 EUR, VAT 22%: 222.53\n"
        "Customer code 0042-7731-9920-1180, card ending in 6467\n"
        "Questions? Call 800 123 456 or +39 02 8765 4321.\n"
    )
    assert engine.unmask_checked(invoice) == Unmasked(invoice, 0, 0, 0, [], False)
    # A number that is a phone fake's national number really is one: flagged, never restored.
    national = _national(engine, _entity(engine, PHONE))
    text = f"{invoice}Ref. {national}\n"
    assert engine.unmask_checked(text) == Unmasked(text, 0, 0, 0, [_ambiguous("PHONE", "PII", text, national)], False)


def test_shown_edges(engine):
    clear = f"Customer IBAN {IBAN}, phone {PHONE}."
    masked = _mask(engine, clear)
    iban = _entity(engine, IBAN)
    # Equal to the text: the model gave the masked text back.
    assert engine.unmask_checked(masked, masked) == Unmasked(clear, 2, 0, 0, [], False)
    # Longer than the text.
    text = f"IBAN {iban.surrogate}"
    assert engine.unmask_checked(text, masked + " More words." * 200) == Unmasked(f"IBAN {IBAN}", 1, 0, 0, [], False)
    # Empty: an answer that holds a fake is a mismatch, one that holds none is not.
    assert engine.unmask_checked(text, "") == Unmasked(f"IBAN {IBAN}", 1, 0, 0, [], True)
    assert engine.unmask_checked("Nothing to restore.", "") == Unmasked("Nothing to restore.", 0, 0, 0, [], False)
    # An empty text.
    assert engine.unmask_checked("", masked) == Unmasked("", 0, 0, 0, [], False)
    assert engine.unmask_checked("") == Unmasked("", 0, 0, 0, [], False)


def test_last_years_text_after_forget(engine, monkeypatch):
    _mask(engine, f"Pay to {IBAN}")
    old = _entity(engine, IBAN)
    compact = old.surrogate.replace(" ", "")
    last_year = f"Paid to {compact}."
    assert engine.unmask_checked(last_year).loose == 1  # restored while its value is kept
    engine.vault.forget(old.id)
    assert not engine.vault.retired_as_written(compact)  # in memory: its loose keys are retired, not its string
    # A value drawn after it: the vault gives it no fake on the old one's loose key, and the old fake stays as written.
    free = "IT88 B000 1111 2222 3333 4444 555"
    monkeypatch.setattr(engine.vault, "_draws", lambda *args: iter(enumerate([compact, free])))
    assert engine.vault.intern("IBAN", EntityClass.PII, "IT02 L123 4512 3451 2345 6789 012").surrogate == free
    assert engine.unmask_checked(last_year) == Unmasked(last_year, 0, 0, 0, [], False)
    # A value whose fake has it all the same (kept by another process): flagged, never restored to that value.
    _learn(engine, "IBAN", EntityClass.PII, "IT31 C000 0000 0000 0000 0000 001", "-".join(old.surrogate.split()))
    assert engine.unmask_checked(last_year) == Unmasked(
        last_year, 0, 0, 0, [_ambiguous("IBAN", "PII", last_year, compact)], False
    )


def test_unmask_is_unchanged(engine):
    masked = _mask(engine, f"Pay to {IBAN}, call {PHONE}.")
    iban = _entity(engine, IBAN)
    compact = iban.surrogate.replace(" ", "")
    text = f"{masked} Again: {compact}."
    assert engine.unmask_checked(text, masked) == Unmasked(
        f"Pay to {IBAN}, call {PHONE}. Again: {IBAN.replace(' ', '')}.", 2, 1, 0, [], False
    )
    # Exact forms alone, as before: the fake regrouped stays.
    assert engine.unmask(text) == (f"Pay to {IBAN}, call {PHONE}. Again: {compact}.", 2)
    # No loose pattern is kept for a later unmask or a conversation (one has them once it is judged, plan 2's Task 9a).
    assert not any(r.loose for *_, restores in engine._restores.values() for r in restores)
    session = Session("s", kept=False)
    engine.show(session, [iban.id])
    Annotator(engine.restores(session, False))


def test_an_id_is_restored_loosely_in_scope_only(engine):
    shown = _mask(engine, f"Codice fiscale {FISCAL_CODE}")
    code = _entity(engine, FISCAL_CODE)
    assert drawn(code) == 11
    run = f"{code.surrogate[:6]} {code.surrogate[6:11]} {code.surrogate[11:]}"
    text = f"CF: {run}"
    assert engine.unmask_checked(text, shown) == Unmasked("CF: RSSMRA 85T10 A562S", 1, 1, 0, [], False)
    assert engine.unmask_checked(text) == Unmasked(text, 0, 0, 0, [_ambiguous(code.etype, "PII", text, run)], False)


def test_a_phone_is_never_restored_out_of_scope(engine):
    # Fifteen digits, twelve of them drawn: as many as an IBAN out of scope needs, but a phone.
    phone = _learn(engine, "PHONE", EntityClass.PII, "+49 1512 3456 78901", "+49 1598 7654 32109")
    assert drawn(phone) == 12
    run = "49 159-8765-432109"
    text = f"Call +{run}"
    assert engine.unmask_checked(text) == Unmasked(text, 0, 0, 0, [_ambiguous("PHONE", "PII", text, run)], False)
    assert engine.unmask_checked(text, f"Call {phone.surrogate}") == Unmasked(
        "Call +49 151-2345-678901", 1, 1, 0, [], False
    )


def test_a_fake_of_few_drawn_characters_is_flagged_in_scope(engine):
    phone = _learn(engine, "PHONE", EntityClass.PII, "+39 06 12345", "+39 06 98765")
    assert drawn(phone) == 6
    run = "39 0698-765"
    text = f"Call +{run}"
    assert engine.unmask_checked(text, f"Call {phone.surrogate}") == Unmasked(
        text, 0, 0, 0, [_ambiguous("PHONE", "PII", text, run)], False
    )


def test_in_scope_the_floor_is_eight_drawn_characters(engine):
    """``DRAWN_IN_SCOPE`` at its value: a phone shown with seven digits drawn is flagged, one with eight is restored
    (phase 1's Task 12, applied by plan 2's Task 13)."""
    seven = _learn(engine, "PHONE", EntityClass.PII, "+39 06 123456", "+39 06 987654")
    eight = _learn(engine, "PHONE", EntityClass.PII, "+39 06 1234567", "+39 06 9876543")
    assert (drawn(seven), drawn(eight)) == (7, 8)
    run = "39 0698-7654"
    text = f"Call +{run}"
    assert engine.unmask_checked(text, f"Call {seven.surrogate}") == Unmasked(
        text, 0, 0, 0, [_ambiguous("PHONE", "PII", text, run)], False
    )
    assert engine.unmask_checked("Call +39 0698-76543", f"Call {eight.surrogate}") == Unmasked(
        "Call +39 0612-34567", 1, 1, 0, [], False
    )


def test_out_of_scope_the_floor_is_twelve_drawn_characters(engine):
    """``DRAWN_OUT_OF_SCOPE`` at its value: out of scope, a card of fourteen digits (twelve drawn) is restored by its
    full key, one of thirteen (eleven drawn) and an IBAN of fifteen characters (eleven drawn) are flagged; shown, the
    card of eleven comes back, above the floor in scope."""
    twelve = _learn(engine, "CREDIT_CARD", EntityClass.PII, "3056 9309 0259 04", "3087 6512 9843 71")
    eleven = _learn(engine, "CREDIT_CARD", EntityClass.PII, "4929 1234 5678 1", "4716 5839 2047 3")
    iban = _learn(engine, "IBAN", EntityClass.PII, "NO93 8601 1117 947", "NO41 5207 3398 216")
    assert (drawn(twelve), drawn(eleven), drawn(iban)) == (12, 11, 11)
    assert engine.unmask_checked("Card: 30876-51298-4371.") == Unmasked("Card: 30569-30902-5904.", 1, 1, 0, [], False)
    run = "4716-583920-473"
    text = f"Card: {run}."
    assert engine.unmask_checked(text) == Unmasked(text, 0, 0, 0, [_ambiguous("CREDIT_CARD", "PII", text, run)], False)
    assert engine.unmask_checked(text, f"Card {eleven.surrogate}") == Unmasked(
        "Card: 4929-123456-781.", 1, 1, 0, [], False
    )
    run = "NO41-5207-3398-216"
    text = f"IBAN: {run}."
    assert engine.unmask_checked(text) == Unmasked(text, 0, 0, 0, [_ambiguous("IBAN", "PII", text, run)], False)


def test_out_of_scope_a_key_restores_by_the_full_key_alone(engine):
    """Design section 1: out of scope, a fake restores loosely by its full key only, never by a national number, as a
    rule of its own beside the phone's. Only a phone has a national key today (``vault.loose_keys``), and a phone is
    never restored out of scope: the claim here is a stand-in's, a card's fake of fifteen digits written as a phone,
    whose national number is as long as its value's."""
    card = _learn(engine, "CREDIT_CARD", EntityClass.PII, "+49 1512 3456 78901", "+49 1598 7654 32109")
    key = national_key(card.surrogate, engine.vault.phone_regions)
    value = national_key(card.original, engine.vault.phone_regions)
    assert drawn(card) == 13 and key is not None and value is not None and len(key) == len(value)
    claims = LooseClaims(((card, "national"),), value_taken=False, retired=False)
    assert engine._loose_restore(key, claims, set(), {}, True) == Restore(key, value, card.id, False, True, True)
    assert engine._loose_restore(key, claims, {card.id}, {}, True) == Restore(key, value, card.id, False, True, False)
    full = loose_key(card.surrogate)
    claims = LooseClaims(((card, "full"),), value_taken=False, retired=False)
    assert not engine._loose_restore(full, claims, set(), {}, True).refused


def test_one_value_in_two_layouts_is_restored(engine):
    shown_first = _mask(engine, f"Call {PHONE}")
    shown_second = _mask(engine, "Call +39 347 555 1234")  # the same number in another layout: the same digits
    first, second = _entity(engine, PHONE), _entity(engine, "+39 347 555 1234")
    assert loose_key(first.surrogate) == loose_key(second.surrogate) and first.surrogate != second.surrogate
    text = f"Call {_regrouped(_national(engine, first))}"
    # Restored under the fake in scope, whichever of the two the masked text holds.
    assert engine.unmask_checked(text, shown_first) == Unmasked("Call 347 555 1234", 1, 1, 0, [], False)
    assert engine.unmask_checked(text, shown_second) == Unmasked("Call 347 555 1234", 1, 1, 0, [], False)
    assert engine.unmask_checked(text).unrestored == [_ambiguous("PHONE", "PII", text, text[5:])]


def test_merged_keeps_an_entitys_first_claim_and_refuses_anothers():
    # One list from several (the whole vault's, the parts shown, the loose keys), a pattern one restore.
    first = Restore("Marco", "Mario", "a", True)
    assert merged([first], [Restore("Marco", "Rossi", "a", True)]) == [first]  # an entity never refuses its own
    assert merged([first], [first, Restore("Marco", "Luca", "b", True)]) == [replace(first, refused=True)]
    assert merged([first], [Restore("Marco", "Mario", "b", True)]) == [first]  # the same text: no conflict
    refused = Restore("Marco", "Mario", "a", True, refused=True)
    assert merged([first], [refused]) == [refused]
    # Exact and loose patterns apart, a loose one by its key.
    loose = Restore("3475551234", "3331234567", "c", False, loose=True)
    assert merged([Restore("3475551234", "x", "d", False)], [loose]) == [Restore("3475551234", "x", "d", False), loose]
    other = replace(loose, pattern="347-555-1234", replacement="3337654321", entity_id="e")
    assert merged([loose], [other]) == [replace(loose, refused=True)]


def test_two_values_on_one_key_are_flagged(engine):
    # Two values whose fakes share their digits (another process's, kept before the vault refused that): neither.
    first = _learn(engine, "PHONE", EntityClass.PII, "+39 333 1112223", "+39 345 6789012")
    _learn(engine, "PHONE", EntityClass.PII, "+39 333 4445556", "+39 3456 789012")
    text = "Call 345 678 9012"
    assert engine.unmask_checked(text, f"Call {first.surrogate}") == Unmasked(
        text, 0, 0, 0, [_ambiguous("PHONE", "PII", text, "345 678 9012")], False
    )


def test_a_key_a_value_has_is_flagged(engine):
    shown = _mask(engine, f"Call {PHONE}")
    national = _national(engine, _entity(engine, PHONE))
    # A number the vault knows, whose digits are the fake's national number, in another layout than the model's.
    _learn(engine, "PHONE", EntityClass.PII, f"{national[:3]} {national[3:7]} {national[7:]}", "309 8765 432")
    run = f"{national[:3]}-{national[3:6]}-{national[6:]}"
    text = f"Call {run}"
    assert engine.unmask_checked(text, shown) == Unmasked(text, 0, 0, 0, [_ambiguous("PHONE", "PII", text, run)], False)


def test_a_key_of_another_length_than_the_values_is_flagged(engine):
    # A fake with another country code than its value's: its national number is longer than the value's.
    phone = _learn(engine, "PHONE", EntityClass.PII, "+39 347 5551234", "+44 7700 900123")
    shown = f"Call {phone.surrogate}"
    national = _national(engine, phone)
    assert len(national) == 11 and national_key(phone.original, engine.vault.phone_regions) == "3475551234"
    run = f"{national[:5]} {national[5:8]} {national[8:]}"
    text = f"Call {run}"
    assert engine.unmask_checked(text, shown) == Unmasked(text, 0, 0, 0, [_ambiguous("PHONE", "PII", text, run)], False)
    # By its full key, of the value's length: restored.
    assert engine.unmask_checked("Call +44 7700-900-123", shown) == Unmasked(
        "Call +39 3475-551-234", 1, 1, 0, [], False
    )


def test_a_part_two_entities_claim_is_flagged(engine):
    _person(engine, "Mario Rossi", "Fabio Rizzo")
    _person(engine, "Luca Bianchi", "Fabio Zorzi")
    # Two persons shown whose fakes share their first name: neither.
    assert engine.unmask_checked("Dear Fabio,", "From Fabio Rizzo and Fabio Zorzi.") == Unmasked(
        "Dear Fabio,", 0, 0, 0, [Place("PERSON", "NER", 5, 10, "ambiguous")], False
    )
    # A fake of one word, restored whole across the vault, and a part of a person's fake shown with it: neither.
    _learn(engine, "PROJECT", EntityClass.CUSTOM, "Orion", "Fabio")
    assert engine.unmask_checked("Dear Fabio,") == Unmasked("Dear Orion,", 1, 0, 0, [], False)
    assert engine.unmask_checked("Dear Fabio,", "From Fabio Zorzi about Fabio.") == Unmasked(
        "Dear Fabio,", 0, 0, 0, [Place("PROJECT", "CUSTOM", 5, 10, "ambiguous")], False
    )
    # The masked text holds that fake's form inside the person's (design revision item 8(a)): held, and neither.
    assert engine.unmask_checked("Dear Fabio,", "From Fabio Zorzi.") == Unmasked(
        "Dear Fabio,", 0, 0, 0, [Place("PROJECT", "CUSTOM", 5, 10, "ambiguous")], False
    )
    # The answer holds that fake whole, the masked text given with it does not (`Fabiola` holds no word `Fabio`): a
    # mismatch, and the whole vault's.
    assert engine.unmask_checked("Dear Fabio,", "From Fabiola Zorzi.") == Unmasked("Dear Orion,", 1, 0, 0, [], True)


class _Uncovered(Vault):
    """A vault whose lookups could not read a text that holds `[cut]` whole (a server's past its budget)."""

    def covered(self, text: str) -> bool:
        return "[cut]" not in text


def test_a_text_not_covered_is_not_checked():
    engine = _on(_Uncovered(ROOT_KEY))
    _person(engine, "Mario Rossi", "Fabio Rizzo")
    text = "[cut] Dear Fabio,"
    assert engine.unmask_checked(text) == Unmasked(
        text,
        0,
        0,
        0,
        [Place("", "", 0, len(text), "not-checked"), Place("PERSON", "NER", 11, 16, "name-part")],
        False,
    )
    # The masked text given with it is read for its fakes: one it could not cover makes the answer not checked too.
    assert engine.unmask_checked("Dear Fabio,", "[cut] From Fabio Rizzo.") == Unmasked(
        "Dear Mario,", 1, 0, 1, [Place("", "", 0, 11, "not-checked")], False
    )
    assert engine.unmask_checked("Dear Fabio,", "From Fabio Rizzo.") == Unmasked("Dear Mario,", 1, 0, 1, [], False)


class _EmptyUnread(Vault):
    """A vault that reads whole only a text it was asked about, never an empty one (a server's: ``prefetch_fakes``
    keeps no empty text with its call)."""

    def covered(self, text: str) -> bool:
        return bool(text)


def test_an_empty_shown_has_nothing_to_read():
    """An empty entry of ``shown`` is an entry like any other (design section 3): it holds no fake and nothing to read,
    so it never makes the answer not checked; an answer that holds a fake is still a mismatch with it."""
    engine = _on(_EmptyUnread(ROOT_KEY))
    _person(engine, "Mario Rossi", "Fabio Rizzo")
    assert engine.unmask_checked("Nothing to restore.", "") == Unmasked("Nothing to restore.", 0, 0, 0, [], False)
    assert engine.unmask_checked("Dear Fabio Rizzo,", "") == Unmasked("Dear Mario Rossi,", 1, 0, 0, [], True)


def test_no_loose_restore_in_a_text_not_covered():
    """Ruling R18: where the vault could not read the text, or the masked text given with it, whole, the claims of its
    keys may be incomplete: a fake regrouped there is left as written and reported beside the `not-checked` place."""
    engine = _on(_Uncovered(ROOT_KEY))
    _mask(engine, f"Pay to {IBAN}")
    iban = _entity(engine, IBAN)
    compact = iban.surrogate.replace(" ", "")
    assert engine.unmask_checked(f"IBAN: {compact}.").loose == 1  # read whole: restored
    text = f"[cut] IBAN: {compact}."
    assert engine.unmask_checked(text) == Unmasked(
        text, 0, 0, 0, [Place("", "", 0, len(text), "not-checked"), _ambiguous("IBAN", "PII", text, compact)], False
    )
    text = f"IBAN: {compact}."
    assert engine.unmask_checked(text, f"[cut] Pay to {iban.surrogate}") == Unmasked(
        text, 0, 0, 0, [Place("", "", 0, len(text), "not-checked"), _ambiguous("IBAN", "PII", text, compact)], False
    )
    # The fake as it was given is restored as always.
    text = f"[cut] IBAN: {iban.surrogate}."
    restored = f"[cut] IBAN: {IBAN}."
    assert engine.unmask_checked(text) == Unmasked(
        restored, 1, 0, 0, [Place("", "", 0, len(restored), "not-checked")], False
    )


class _RetiredRuns(Vault):
    """A vault that holds, as written, fakes retired before loose keys were kept (``runs``), as a server's store
    does."""

    runs: frozenset[str] = frozenset()

    def retired_as_written(self, run: str) -> bool:
        return run in self.runs


def test_a_run_retired_as_written_is_not_restored():
    """Ruling R19: a loose run that is, as written, a fake retired before its loose keys could be, is left as written
    and reported, whatever its claims say."""
    vault = _RetiredRuns(ROOT_KEY)
    engine = _on(vault)
    _mask(engine, f"Pay to {IBAN}")
    compact = _entity(engine, IBAN).surrogate.replace(" ", "")
    text = f"IBAN: {compact}."
    assert engine.unmask_checked(text).loose == 1
    vault.runs = frozenset({compact})
    assert engine.unmask_checked(text) == Unmasked(text, 0, 0, 0, [_ambiguous("IBAN", "PII", text, compact)], False)


class _RunsOut(Vault):
    """A vault whose lookups run out once more than ``allowed`` runs were asked of it (``retired_as_written``), as a
    server's past its budget in the middle of a restore."""

    allowed = 0
    asked = 0

    def retired_as_written(self, run: str) -> bool:
        self.asked += 1
        return False

    def covered(self, text: str) -> bool:
        return self.asked <= self.allowed


def test_a_run_whose_lookups_ran_out_is_not_restored():
    """Ruling R18 inside the restore: the lookups made of a run (``known_in``, ``retired_as_written``) may run out; the
    run is then refused, and every later one, without asking again, and the text is not checked."""
    vault = _RunsOut(ROOT_KEY)
    engine = _on(vault)
    _mask(engine, f"Pay to {IBAN}")
    iban = _entity(engine, IBAN)
    compact = iban.surrogate.replace(" ", "")
    text = f"IBAN: {compact}."
    assert engine.unmask_checked(text) == Unmasked(
        text, 0, 0, 0, [Place("", "", 0, len(text), "not-checked"), _ambiguous("IBAN", "PII", text, compact)], False
    )
    assert vault.asked == 1
    # One run read whole, the next one's lookups run out: the first restored, the others left as written.
    vault = _RunsOut(ROOT_KEY)
    vault.allowed = 1
    engine = _on(vault)
    _mask(engine, f"Pay to {IBAN}")
    iban = _entity(engine, IBAN)
    compact = iban.surrogate.replace(" ", "")
    dashed = "-".join(iban.surrogate.split())
    text = f"IBAN: {compact}, or {dashed}, or {compact}."
    restored = f"IBAN: {IBAN.replace(' ', '')}, or {dashed}, or {compact}."
    assert engine.unmask_checked(text) == Unmasked(
        restored,
        1,
        1,
        0,
        [
            Place("", "", 0, len(restored), "not-checked"),
            _ambiguous("IBAN", "PII", restored, dashed),
            _ambiguous("IBAN", "PII", restored, compact),
        ],
        False,
    )
    assert vault.asked == 2  # the third run was not asked of


def test_a_fake_of_letters_alone_has_no_loose_form(engine):
    """Ruling R30: a value without a digit in a field a rule types as an IBAN (`{name: iban, type: IBAN}` on a column
    that says so) gets a fake of letters alone, drawn in its shape. A loose key holds a digit (``loose.may_be_key``),
    so it has none: its exact form comes back, and in another layout it is left as written, nothing claimed for it and
    no place listed, as before loose keys were kept."""
    vault = engine.vault
    entity = vault.intern("IBAN", EntityClass.STRUCT, "DEFERRED PAYMENT ACCOUNT HOLDER")
    fake = entity.surrogate
    assert not any(c.isdigit() for c in fake) and len(loose_key(fake)) == 28
    exact = engine.unmask_checked(f"The account is {fake}.")
    assert (exact.text, exact.restored, exact.unrestored) == ("The account is DEFERRED PAYMENT ACCOUNT HOLDER.", 1, [])
    key = loose_key(fake)
    regrouped = " ".join(key[at : at + 4] for at in range(0, len(key), 4))
    answer = f"The account is {regrouped}."
    assert engine.unmask_checked(answer) == Unmasked(answer, 0, 0, 0, [], False)
    assert vault.loose_claims(key) == NO_CLAIMS and vault.loose_windows(answer) == []


def test_a_vault_that_narrows_for_each_text():
    engine = _on(_Narrowing(ROOT_KEY))
    _person(engine, "Mario Rossi", "Fabio Rizzo")
    _person(engine, "Luca Bianchi", "Paolo Zorzi")
    shown = "Ticket from Fabio Rizzo."
    assert engine.unmask_checked("Dear Fabio,", shown) == Unmasked("Dear Mario,", 1, 0, 1, [], False)
    assert engine.unmask_checked("Dear Fabio, Paolo Zorzi here.", shown) == Unmasked(
        "Dear Fabio, Luca Bianchi here.", 1, 0, 0, [Place("PERSON", "NER", 5, 10, "name-part")], True
    )


def test_no_annotator_pass_without_shown(engine, monkeypatch):
    """The exact restores' ``Annotator`` passes over a text only to find the fakes it holds that ``shown`` does not
    (``shown_mismatch``): without shown, none, and the text is still restored and checked; with shown, one over the text
    and one over shown."""
    _mask(engine, f"Pay to {IBAN} by Friday")
    iban = _entity(engine, IBAN)
    passes: list[str] = []

    class Counted(Annotator):
        def annotate(self, text: str):  # type: ignore[override]
            passes.append(text)
            return super().annotate(text)

    monkeypatch.setattr(pipeline, "Annotator", Counted)
    text = f"Pay to {iban.surrogate} or {iban.surrogate.replace(' ', '')}."
    plain = IBAN.replace(" ", "")
    assert engine.unmask_checked(text) == Unmasked(f"Pay to {IBAN} or {plain}.", 1, 1, 0, [], False)
    assert passes == []
    shown = f"IBAN {iban.surrogate}"
    assert engine.unmask_checked(text, shown) == Unmasked(f"Pay to {IBAN} or {plain}.", 1, 1, 0, [], False)
    assert passes == [text, shown]


def _phone_case(engine: Engine) -> tuple[str, str, str]:
    """A phone masked in a prompt: the prompt as the model was shown it, and its fake's full and national keys."""
    shown = _mask(engine, f"Customer phone: {PHONE}")
    phone = _entity(engine, PHONE)
    return shown, loose_key(phone.surrogate), _national(engine, phone)


@pytest.mark.parametrize(
    "layout", ["0039", "trunk", "url", "url-spaces", "line", "markup", "href", "autolink", "prose-lt", "styled"]
)
def test_a_phone_of_the_scope_written_otherwise_is_ambiguous(engine, layout):
    """Plan 2's Task 5 (design revision item 6): with ``shown``, the loose keys of its fakes are searched in the text
    itself, its letters and digits squeezed together (digits alone for a key of digits). A fake no window reads (a
    `00` before the country code, a trunk `0`, URL-encoded, split across a line or markup, inside a tag's attribute or
    an autolink, in prose that only looks like a tag) is reported `ambiguous`, the place bounded to the run found;
    nothing is restored."""
    shown, full, national = _phone_case(engine)
    run, text = {
        "0039": (full, "Call 00{run} today"),
        "trunk": (f"{national[:3]} {national[3:6]} {national[6:]}", "Call 0{run} today"),
        "url": (full, "tel:%2B{run}"),
        "url-spaces": (f"{full[:2]}%20{national[:3]}%20{national[3:]}", "tel:%2B{run}"),
        "line": (f"{national[:3]} {national[3:6]}\n{national[6:]}", "Call {run} today"),
        "markup": (f"{national[:3]}</b> {national[3:6]} {national[6:]}", "Call <b>{run} today"),
        # Fix round 1 (review 1, Important 1): inside a tag, and between a `<` and a `>` that make no tag.
        "href": (full, '<a href="tel:00{run}">call us</a>'),
        "autolink": (full, "Call <tel:00{run}>"),
        "prose-lt": (f"{national[:3]} {national[3:6]} {national[6:]}", "if a<b then call 0{run} now, else c>d"),
        # Minor 2: a cell with an inline style, longer than the gap's limit, between two groups.
        "styled": (
            f'{national[:3]}</td><td style="text-align:right;padding:4px">{national[3:]}',
            "<td>{run}</td>",
        ),
    }[layout]
    text = text.format(run=run)
    assert engine.unmask_checked(text, shown) == Unmasked(text, 0, 0, 0, [_ambiguous("PHONE", "PII", text, run)], False)


@pytest.mark.parametrize("layout", ["glued", "markup"])
def test_an_iban_of_the_scope_written_otherwise_is_ambiguous(engine, layout):
    """The same for a key of letters and digits: glued to a word (`IBANIT60...`), or split by a tag (`<br>`)."""
    shown = _mask(engine, f"Pay to {IBAN}")
    groups = _entity(engine, IBAN).surrogate.split()
    if layout == "glued":
        run = "".join(groups)
        text = f"Pay to IBAN{run} now"
    else:
        run = f"{groups[0]} {groups[1]}<br>{' '.join(groups[2:])}"
        text = f"IBAN: {run}"
    assert engine.unmask_checked(text, shown) == Unmasked(text, 0, 0, 0, [_ambiguous("IBAN", "PII", text, run)], False)
    assert engine.unmask_checked(text).unrestored == []  # without shown: no scope, no search


def test_two_numbers_far_apart_never_make_one_place(engine):
    """Two unrelated numbers whose digits make a fake's key together only once the text between them is squeezed out:
    prose between them, or a long blank, parts them."""
    shown, _, national = _phone_case(engine)
    for text in (
        f"Order {national[:7]} shipped.\n" + "We will write again soon. " * 4 + f"Ref {national[7:]}.",
        f"Order {national[:7]}" + " " * 200 + f"{national[7:]} pieces",
        f"Order {national[:7]} is for Luca, {national[7:]} pieces",
        # Fix round 1 (review 1, minor 1): a letter of any script parts them.
        f"Ordine {national[:7]} {chr(0xE8)} {national[7:]} pezzi",
        f"{national[:7]}{chr(0x865F)}{national[7:]}",
    ):
        assert engine.unmask_checked(text, shown) == Unmasked(text, 0, 0, 0, [], False), text


def test_nested_fake_is_held_by_shown(engine):
    """Design revision item 8(a): a fake the answer holds is held by ``shown`` when one of its exact forms occurs in it
    anywhere, inside a longer fake too (the domain of an address): no mismatch, and the fake is in scope."""
    address = _learn(engine, "EMAIL", EntityClass.PII, "anna.verdi@acme.it", "nicola.zorzi@contoso.example")
    _learn(engine, "DOMAIN", EntityClass.PII, "acme.it", "contoso.example")
    shown = f"Write to {address.surrogate} about the order."
    assert engine.unmask_checked("See contoso.example for the order.", shown) == Unmasked(
        "See acme.it for the order.", 1, 0, 0, [], False
    )
    assert engine.unmask_checked("See CONTOSO.EXAMPLE.", shown) == Unmasked("See ACME.IT.", 1, 0, 0, [], False)
    # A fake shown does not hold at all is still a mismatch.
    _learn(engine, "DOMAIN", EntityClass.PII, "globex.it", "fabrikam.example")
    assert engine.unmask_checked("See fabrikam.example.", shown).shown_mismatch


def test_loose_restore_of_an_unheld_fake_is_a_mismatch(engine):
    """Design revision item 8(b): an answer that holds, in another layout, a fake ``shown`` does not hold is another
    item's: a mismatch, and the answer checked as without ``shown``, so that no part of a person shown lands in it."""
    _person(engine, "Mario Rossi", "Fabio Rizzo")
    _mask(engine, f"Pay to {IBAN}")
    iban = _entity(engine, IBAN)
    compact = iban.surrogate.replace(" ", "")
    shown = "Ticket from Fabio Rizzo: refund please."
    text = f"Dear Fabio, the refund goes to {compact}."
    assert engine.unmask_checked(text, shown) == Unmasked(
        f"Dear Fabio, the refund goes to {IBAN.replace(' ', '')}.",
        1,
        1,
        0,
        [Place("PERSON", "NER", 5, 10, "name-part")],
        True,
    )
    # Its own answer, the fake shown: no mismatch.
    shown = f"Ticket from Fabio Rizzo: refund to {iban.surrogate}."
    assert engine.unmask_checked(text, shown) == Unmasked(
        f"Dear Mario, the refund goes to {IBAN.replace(' ', '')}.", 2, 1, 1, [], False
    )


def test_email_local_part_used_as_a_name(engine):
    """Design revision item 10 (architect's change 6): in scope, a word of the local part of a fake e-mail address used
    as a name (`Dear Nicola,` from `nicola.zorzi@...`) is reported `name-part`, with the address's type and class."""
    address = _learn(engine, "EMAIL", EntityClass.PII, "anna.verdi@acme.it", "nicola.zorzi84@contoso.example")
    shown = f"Write to {address.surrogate} about the order."
    text = "Dear Nicola, your order ships. Regards to Mrs. Zorzi."
    assert engine.unmask_checked(text, shown) == Unmasked(
        text, 0, 0, 0, [Place("EMAIL", "PII", 5, 11, "name-part"), Place("EMAIL", "PII", 47, 52, "name-part")], False
    )
    assert engine.unmask_checked(text) == Unmasked(text, 0, 0, 0, [], False)  # out of scope: not read
    # The address written whole comes back, its words with it; a word the prompt holds in clear is not reported.
    whole = f"We wrote to {address.surrogate}."
    assert engine.unmask_checked(whole, shown) == Unmasked("We wrote to anna.verdi@acme.it.", 1, 0, 0, [], False)
    assert engine.unmask_checked("Dear Nicola,", f"{shown} Signed: Nicola, the agent.").unrestored == []


def test_initial_is_restored(engine):
    """Design revision item 20 (fellow's I3): a single letter with a dot before a part restored alone, the initial of
    the same person's fake, comes back as the value's initial; a translated first name is not guessed."""
    _person(engine, "Mario Rossi", "Luca Rizzo")
    shown = "Ticket from Luca Rizzo: the order is late."
    assert engine.unmask_checked("Dear L. Rizzo, sorry.", shown) == Unmasked(
        "Dear M. Rossi, sorry.", 1, 0, 1, [], False
    )
    # Out of scope: nothing comes back, the surname is reported.
    assert engine.unmask_checked("Dear L. Rizzo, sorry.") == Unmasked(
        "Dear L. Rizzo, sorry.", 0, 0, 0, [Place("PERSON", "NER", 8, 13, "name-part")], False
    )
    # Luke is no guess of Luca's: left as written, the surname restored.
    assert engine.unmask_checked("Dear Luke Rizzo,", shown) == Unmasked("Dear Luke Rossi,", 1, 0, 1, [], False)
    # An initial before an ordinary surname, which is not restored alone, is not restored either.
    _person(engine, "Marco Bianchi", "Paolo Gentile")
    assert engine.unmask_checked("Dear P. Gentile,", "Ticket from Paolo Gentile.") == Unmasked(
        "Dear P. Gentile,", 0, 0, 0, [Place("PERSON", "NER", 8, 15, "name-part")], False
    )


@pytest.mark.parametrize(
    "title",
    [
        "Mr.", "Mrs.", "Dear",  # English
        "Sig.", "Sig.ra", "Dott.", "Egregio",  # Italian
        "Herr", "Frau", "Dr.",  # German
        "M.", "Mme", "Cher",  # French: `M.` for Monsieur, not the fake's initial `L.`
        "Sr.", "Sra.", "Estimado",  # Spanish
    ],
)  # fmt: skip
def test_titles_are_never_reported(engine, title):
    """Fellow's I3: a title or a salutation before a part restored alone is no part of the fake, and never reported."""
    _person(engine, "Mario Rossi", "Luca Rizzo")
    shown = "Ticket from Luca Rizzo: the order is late."
    text = f"{title} Rizzo, your order ships."
    assert engine.unmask_checked(text, shown) == Unmasked(f"{title} Rossi, your order ships.", 1, 0, 1, [], False)


def test_monsieur_before_a_fake_whose_initial_is_m_becomes_the_values_initial(engine):
    """Review 1's minor 4, the behaviour chosen: `M.` before a fake whose first name begins with M is read as that
    fake's initial, whether the model meant Monsieur or the initial, and comes back as the value's initial. The value's
    initial is never wrong about the person (`A. Rossi` for Anna Rossi), where `M.` left as written would read as
    Monsieur for her, or as an initial that is not hers; and the rule stays the same in every language."""
    _person(engine, "Anna Rossi", "Marco Rizzo")
    shown = "Ticket from Marco Rizzo: the order is late."
    assert engine.unmask_checked("Bonjour M. Rizzo,", shown) == Unmasked("Bonjour A. Rossi,", 1, 0, 1, [], False)


def test_restored_parts_counts_every_part_restored_alone(engine):
    """Design revision items 9(b) and 20: ``restored_parts`` counts every part restored alone (an initial and its
    surname as one), never the whole fake."""
    _person(engine, "Mario Rossi", "Luca Rizzo")
    shown = "Ticket from Luca Rizzo."
    text = "Luca Rizzo wrote. Dear Luca, Rizzo's order: L. Rizzo, thanks Luca."
    assert engine.unmask_checked(text, shown) == Unmasked(
        "Mario Rossi wrote. Dear Mario, Rossi's order: M. Rossi, thanks Mario.", 1, 0, 4, [], False
    )
    assert engine.unmask_checked("Luca Rizzo wrote.", shown).restored_parts == 0


# --- strict data mode: numbers and codes (plan 2's Task 6, design revision item 7) ---------------------------------


def _strict() -> Engine:
    """An engine of the profile `max`, whose strict data mode masks every value of a JSON tool output as `DATA`."""
    vault = Vault(ROOT_KEY)
    masker, _ = build_masker(Config(profile=Profile.MAX, ner="off"), vault)
    return Engine(vault, masker)


def _data(engine: Engine, original: str, surrogate: str) -> Entity:
    return _learn(engine, "DATA", EntityClass.STRUCT, original, surrogate)


def _tool_output(engine: Engine, document: object) -> str:
    """``document`` as a tool's JSON output, masked as the model was shown it."""
    return engine.mask_text(json.dumps(document), SlotKind.TOOL_RESULT, Session("a", kept=False)).text


def _data_place(text: str, run: str, reason: Reason = "number") -> Place:
    at = text.index(run)
    return Place("DATA", "STRUCT", at, at + len(run), reason)


def _full_width(text: str) -> str:
    return "".join(chr(0xFF10 + int(c)) if c.isdigit() else c for c in text)


def test_a_data_number_written_otherwise_comes_back_in_scope():
    engine = _strict()
    _data(engine, "4500.00", "9974.76")
    shown = _tool_output(engine, {"customer": "ACME", "amount": "4500.00"})
    assert '"amount": "9974.76"' in shown
    for written, real in [
        ("9,974.76", "4,500.00"),
        ("9.974,76", "4.500,00"),
        ("9974,76", "4500,00"),
        ("9 974,76", "4 500,00"),
        ("9'974.76", "4'500.00"),
        ("9" + chr(0x202F) + "974,76", "4" + chr(0x202F) + "500,00"),
        ("9,974.760", "4,500.000"),  # the same number, its decimals as the model wrote them
    ]:
        text = f"The total is {written} EUR."
        assert engine.unmask_checked(text, shown) == Unmasked(f"The total is {real} EUR.", 1, 1, 0, [], False)
    assert engine.unmask_checked("Totale: € 9.974,76.", shown).text == "Totale: € 4.500,00."
    # Two numbers a blank apart are two numbers.
    _data(engine, "1200.50", "1204.31")
    shown = _tool_output(engine, {"customer": "ACME", "amount": "4500.00", "paid": "1200.50"})
    assert engine.unmask_checked("Totals: 9.974,76 1.204,31", shown) == Unmasked(
        "Totals: 4.500,00 1.200,50", 2, 2, 0, [], False
    )
    # As it was shown: the exact restore, as before.
    assert engine.unmask_checked("Total 9974.76", shown) == Unmasked("Total 4500.00", 1, 0, 0, [], False)
    # Out of scope it is never restored nor reported, and an unmask that checks nothing is as it was.
    text = "The total is 9,974.76 EUR."
    assert engine.unmask_checked(text) == Unmasked(text, 0, 0, 0, [], False)
    assert engine.unmask(text) == (text, 0)


def test_a_json_number_written_as_an_amount_comes_back():
    """A JSON number of a tool's output (`4500.0`, its fake drawn in its shape) written by the model as an amount, with
    two decimals and grouped: the value as the model wrote the fake, its zeros added."""
    engine = _strict()
    shown = _tool_output(engine, [{"amount": 4500.00, "n": 3}])
    fake = _entity(engine, "4500.0").surrogate
    assert f'"amount": {fake}' in shown and len(fake) == 6
    text = f"You paid ${float(fake):,.2f} in total."
    assert engine.unmask_checked(text, shown) == Unmasked("You paid $4,500.00 in total.", 1, 1, 0, [], False)


def test_a_data_number_rounded_or_cut_is_reported():
    engine = _strict()
    _data(engine, "4500.00", "9974.76")
    shown = _tool_output(engine, {"amount": "4500.00"})
    for written in ("9,975", "9974.8", "9974", "9975", "9.974,8", "9974.7", "9,974"):
        text = f"About {written} EUR in total."
        assert engine.unmask_checked(text, shown) == Unmasked(text, 0, 0, 0, [_data_place(text, written)], False)
        assert engine.unmask_checked(text) == Unmasked(text, 0, 0, 0, [], False)  # out of scope: not read
    # Neither another number nor one of more digits.
    for text in ("About 9,976 EUR.", "Order 99747 shipped.", "About 9973 EUR."):
        assert engine.unmask_checked(text, shown) == Unmasked(text, 0, 0, 0, [], False)


def test_a_negative_data_number_and_its_forms():
    engine = _strict()
    _data(engine, "-4500.00", "-9974.76")
    shown = _tool_output(engine, {"refund": "-4500.00"})
    assert '"refund": "-9974.76"' in shown
    minus = chr(0x2212)
    for written, real in [("-9,974.76", "-4,500.00"), (f"{minus}9.974,76", f"{minus}4.500,00"), ("9974,76", "4500,00")]:
        assert engine.unmask_checked(f"Refund: {written}", shown).text == f"Refund: {real}"
    text = "Refund: -9975"
    assert engine.unmask_checked(text, shown).unrestored == [_data_place(text, "9975")]


def test_a_data_number_of_three_digits_is_never_restored_or_reported():
    engine = _strict()
    _data(engine, "45.0", "99.7")
    _data(engine, "450", "997")
    _data(engine, "45.00", "99.76")
    shown = _tool_output(engine, {"a": "45.0", "b": "450", "c": "45.00"})
    for text in ("Rate 99,7 today.", "Rate 99.8 today.", "Rate 100.", "Count 1000 units."):
        assert engine.unmask_checked(text, shown) == Unmasked(text, 0, 0, 0, [], False)
    # Four digits: restored.
    assert engine.unmask_checked("Rate 99,76 today.", shown).text == "Rate 45,00 today."


def test_two_fakes_of_one_value_are_ambiguous():
    engine = _strict()
    _data(engine, "4500.00", "9974.76")
    _data(engine, "1,200.50", "9,974.76")
    shown = _tool_output(engine, {"a": "4500.00", "b": "1,200.50"})
    text = "Either 9.974,76 or 9974,76."
    assert engine.unmask_checked(text, shown) == Unmasked(
        text, 0, 0, 0, [_data_place(text, "9.974,76", "ambiguous"), _data_place(text, "9974,76", "ambiguous")], False
    )
    # Each written as it was shown comes back.
    assert engine.unmask_checked("9974.76 and 9,974.76", shown).text == "4500.00 and 1,200.50"


def test_a_data_number_in_full_width_digits_comes_back_in_scope():
    engine = _strict()
    _data(engine, "4500.00", "9974.76")
    shown = _tool_output(engine, {"amount": "4500.00"})
    assert engine.unmask_checked(f"Total {_full_width('9,974.76')}", shown) == Unmasked(
        f"Total {_full_width('4,500.00')}", 1, 1, 0, [], False
    )


def test_a_data_code_regrouped_comes_back_in_scope_only():
    engine = _strict()
    _data(engine, "INV-2024-0042", "AFT-8659-3438")
    shown = _tool_output(engine, {"invoice": "INV-2024-0042", "amount": "4500.00"})
    assert '"AFT-8659-3438"' in shown
    for written, real in [("AFT86593438", "INV20240042"), ("aft 8659 3438", "inv 2024 0042")]:
        text = f"Your code is {written}."
        assert engine.unmask_checked(text, shown) == Unmasked(f"Your code is {real}.", 1, 1, 0, [], False)
        # Out of scope: never restored, nor reported.
        assert engine.unmask_checked(text) == Unmasked(text, 0, 0, 0, [], False)
    # Glued to a word, no window reads it: in scope, reported (the scope's keys searched in the text itself).
    text = "Code: CodeAFT86593438 sent."
    assert engine.unmask_checked(text, shown) == Unmasked(
        text, 0, 0, 0, [_data_place(text, "AFT86593438", "ambiguous")], False
    )


def test_a_data_code_another_fake_of_the_scope_shares_is_ambiguous():
    engine = _strict()
    _data(engine, "INV-2024-0042", "AFT-8659-3438")
    _data(engine, "INV-2024-0043", "AFT8659-3438")
    _data(engine, "AB-12-34-5", "XY-98-76-5")  # seven letters and digits: no loose form
    shown = _tool_output(engine, {"a": "INV-2024-0042", "b": "INV-2024-0043", "c": "AB-12-34-5"})
    text = "Your code is AFT 8659 3438."
    assert engine.unmask_checked(text, shown) == Unmasked(
        text, 0, 0, 0, [_data_place(text, "AFT 8659 3438", "ambiguous")], False
    )
    text = "Your code is XY98765."
    assert engine.unmask_checked(text, shown) == Unmasked(text, 0, 0, 0, [], False)


def test_a_data_code_whose_key_a_loose_fake_has_is_ambiguous():
    """Plan 2's Task 13, a mutation check of Task 6's rule: a `DATA` code of the scope whose loose key a fake of the
    loose types has too, anywhere in the vault (a VAT number's, out of scope), is left as written and reported: the run
    may be that fake."""
    engine = _strict()
    _data(engine, "INV-2024-0042", "AFT-8659-3438")
    _learn(engine, "VAT_NUMBER", EntityClass.PII, "IT12345678901", "AFT86593438")
    shown = _tool_output(engine, {"invoice": "INV-2024-0042"})
    text = "Your code is AFT 8659 3438."
    assert engine.unmask_checked(text, shown) == Unmasked(
        text, 0, 0, 0, [_data_place(text, "AFT 8659 3438", "ambiguous")], False
    )


def test_a_data_code_whose_key_a_value_of_the_scope_has_is_ambiguous():
    """The same where a value of the scope has the code's key (a VAT number's value): the run may be that value as the
    model read it, never a fake to put back."""
    engine = _strict()
    _data(engine, "INV-2024-0042", "AFT-8659-3438")
    vat = _learn(engine, "VAT_NUMBER", EntityClass.PII, "AFT86593438", "IT12345678901")
    shown = _tool_output(engine, {"invoice": "INV-2024-0042", "vat": vat.original})
    assert vat.surrogate in shown
    text = "Your code is AFT 8659 3438."
    assert engine.unmask_checked(text, shown) == Unmasked(
        text, 0, 0, 0, [_data_place(text, "AFT 8659 3438", "ambiguous")], False
    )


# --- fix round 1 of plan 2's Task 6 ---------------------------------------------------------------------------------


def test_a_data_number_of_35_digits_is_read_and_its_rounding_reported():
    """Review 1's Important 1: a number past the default decimal context's 28 digits is rounded without raising."""
    engine = _strict()
    _data(engine, "1234567890123.1234567890123456789012", "9876543210987.6543210987654321098765")
    shown = _tool_output(engine, {"measure": "1234567890123.1234567890123456789012"})
    text = "Measured 9,876,543,210,987.6543210987654321098765 units."
    assert engine.unmask_checked(text, shown) == Unmasked(
        "Measured 1,234,567,890,123.1234567890123456789012 units.", 1, 1, 0, [], False
    )
    text = "Measured 9876543210987.65 units."
    assert engine.unmask_checked(text, shown) == Unmasked(text, 0, 0, 0, [_data_place(text, "9876543210987.65")], False)


def test_a_value_no_number_whose_fake_reads_as_one_is_a_code():
    """Review 1's Important 2: `0042113377` is no number (a whole part that begins with 0), its fake `5042113377` reads
    as one: a code, regrouped and restored in scope, never out of it."""
    engine = _strict()
    _data(engine, "0042113377", "5042113377")
    shown = _tool_output(engine, {"account": "0042113377"})
    text = "Account 504 211 3377 is open."
    assert engine.unmask_checked(text, shown) == Unmasked("Account 004 211 3377 is open.", 1, 1, 0, [], False)
    assert engine.unmask_checked(text) == Unmasked(text, 0, 0, 0, [], False)


def test_a_whole_number_of_eight_digits_or_more_is_a_code_too():
    """Ruling P2-11: a whole `DATA` number of 8 digits or more (an id) takes the loose path as well as the number's, its
    sign not read (`+812846102937`); each in scope only."""
    engine = _strict()
    _data(engine, "12345678", "91736652")
    _data(engine, "+819012345678", "+812846102937")
    shown = _tool_output(engine, {"id": "12345678", "phone": "+819012345678"})
    for written, real in [
        ("9173 6652", "1234 5678"),
        ("9173-6652", "1234-5678"),
        ("91,736,652", "12,345,678"),
        ("+81 2846 102937", "+81 9012 345678"),
    ]:
        text = f"Ref {written} done."
        assert engine.unmask_checked(text, shown) == Unmasked(f"Ref {real} done.", 1, 1, 0, [], False)
        assert engine.unmask_checked(text) == Unmasked(text, 0, 0, 0, [], False)


def test_a_number_shown_holds_in_clear_is_not_restored():
    """Review 1's minor 3: a number the masked text holds in clear, outside its fakes, equal to a fake of the scope (a
    prose amount): the model's form of it may be either, left as written and reported."""
    engine = _strict()
    _data(engine, "4500.00", "9974.76")
    shown = _tool_output(engine, {"amount": "4500.00"}) + "\nBudget of last year: 9.974,76 EUR."
    text = "The total is 9,974.76 EUR."
    assert engine.unmask_checked(text, shown) == Unmasked(
        text, 0, 0, 0, [_data_place(text, "9,974.76", "ambiguous")], False
    )


def test_an_id_shown_holds_in_clear_is_not_restored_as_a_code_either():
    """Engine review M4: an id (Ruling P2-11) the masked text also holds in clear, outside its fakes, is refused on the
    code's path as on the number's: the model's `9173 6652` may be either, left as written and reported."""
    engine = _strict()
    _data(engine, "12345678", "91736652")
    shown = _tool_output(engine, {"id": "12345678"}) + "\nLast year's reference: 91,736,652."
    for written in ("9173 6652", "91,736,652"):
        text = f"Ref {written} done."
        unmasked = engine.unmask_checked(text, shown)
        assert unmasked.text == text and unmasked.restored == 0
        assert [p.reason for p in unmasked.unrestored] == ["ambiguous"]


def test_a_number_or_a_code_shown_does_not_hold_is_out_of_scope():
    """Review 1's minor 6: with a scope (shown holds another fake), a number's or a code's entity outside it is never
    restored nor reported."""
    engine = _strict()
    _data(engine, "4500.00", "9974.76")
    _data(engine, "INV-2024-0042", "AFT-8659-3438")
    _data(engine, "12345678", "91736652")
    shown = _tool_output(engine, {"customer": "ACME"})
    for text in ("The total is 9,974.76 EUR.", "About 9,975 EUR.", "Your code is AFT86593438.", "Ref 9173 6652."):
        assert engine.unmask_checked(text, shown) == Unmasked(text, 0, 0, 0, [], False)
