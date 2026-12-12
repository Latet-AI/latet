"""The guard: the places of a restored text where a fake of the vault may still be, each with its type, class and one
reason, never its text (design §2): a match the restorer refused (`ambiguous`), a part of a person's fake
(`name-part`), and, for the fakes in scope, the last digits of one (`digits`), a word of one with other accents
(`accents`) and a city in another language (`translated`)."""

import random

from latet.engine.guard import ONE_PASS_KEYS, SQUEEZED_GAP, Place, Unmasked, _occurrences, leftovers
from latet.engine.loose import loose_key, national_key, passed, squeezed
from latet.engine.rehydrate import Refusal, Restore, Restored, restore_checked, restores_for
from latet.engine.surrogates.data.exonyms import EXONYMS
from latet.engine.surrogates.data.names import CITIES
from latet.engine.types import EntityClass
from latet.engine.vault import Entity, Vault


def _fake(vault: Vault, etype: str, eclass: EntityClass, value: str, fake: str) -> Entity:
    """``value`` interned with ``fake`` for its fake."""
    entity = vault.intern(etype, eclass, value, generate=lambda original, rng: fake)
    assert entity.surrogate == fake
    return entity


def _guard(vault: Vault, text: str, restores=(), *, scope=(), shown_clear=None, entities=None) -> list[Place]:
    restored = restore_checked(text, list(restores))
    known = {e.id: e for e in vault.entities()} if entities is None else entities
    return leftovers(restored, vault=vault, scope=list(scope), shown_clear=shown_clear, entities=known)


def test_refusals_are_ambiguous(vault):
    phone = vault.intern("PHONE", EntityClass.PII, "+39 333 1234567")
    national = national_key(phone.surrogate, ["IT"])
    assert national is not None and len(national) == 10
    text = f"Call {national[:3]} {national[3:6]} {national[6:]} now"
    refused = Restore(national, "3331234567", phone.id, False, loose=True, refused=True)
    restored = restore_checked(text, [refused])
    assert restored.refused == [Refusal(5, 17, phone.id)]
    places = leftovers(restored, vault=vault, scope=[], shown_clear=None, entities={phone.id: phone})
    assert places == [Place("PHONE", "PII", 5, 17, "ambiguous")]


def test_a_refusal_of_an_unknown_entity_is_kept_without_type(vault):
    restored = Restored("Call 347 555 1234 now", [], [], [], [Refusal(5, 17, "gone")])
    places = leftovers(restored, vault=vault, scope=[], shown_clear=None, entities={})
    assert places == [Place("", "", 5, 17, "ambiguous")]


def test_a_fake_part_left_is_name_part(vault):
    _fake(vault, "PERSON", EntityClass.NER, "Mario Rossi", "Paolo Rizzo")
    assert _guard(vault, "Dear Paolo,") == [Place("PERSON", "NER", 5, 10, "name-part")]
    assert _guard(vault, "DEAR PAOLO, from Rizzo") == [
        Place("PERSON", "NER", 5, 10, "name-part"),
        Place("PERSON", "NER", 17, 22, "name-part"),
    ]


def test_a_part_shown_in_clear_is_not_flagged(vault):
    _fake(vault, "PERSON", EntityClass.NER, "Mario Rossi", "Paolo Rizzo")
    assert _guard(vault, "Dear Paolo,", shown_clear=frozenset({"paolo"})) == []
    assert _guard(vault, "Dear Paolo,", shown_clear=frozenset({"Paolo"})) == []  # compared casefolded
    assert _guard(vault, "Dear Paolo Rizzo,", shown_clear=frozenset({"paolo"})) == [
        Place("PERSON", "NER", 11, 16, "name-part")
    ]


def test_a_word_glued_to_digits_or_an_underscore_is_still_read(vault):
    _fake(vault, "PERSON", EntityClass.NER, "Mario Rossi", "Paolo Rizzo")
    assert _guard(vault, "user_Paolo42") == [Place("PERSON", "NER", 5, 10, "name-part")]
    assert _guard(vault, "Paolos and Rizzoli") == []  # longer words: not a part


def test_an_ordinary_word_of_a_fake_in_scope_is_name_part(vault):
    """Design revision items 5 and 13: the lone ordinary word of a person's fake in scope is not restored and is
    reported, in any case; the same words out of scope are never reported."""
    gentile = _fake(vault, "PERSON", EntityClass.NER, "Marco Rossi", "Luca Gentile")
    text = "Gentile cliente, gentile signora"
    assert _guard(vault, text, restores_for([gentile]), scope=[gentile]) == [
        Place("PERSON", "NER", 0, 7, "name-part"),
        Place("PERSON", "NER", 17, 24, "name-part"),
    ]
    assert _guard(vault, text) == []


def test_small_letters_flag_only_people_in_scope(vault):
    """Design revision item 5(a): a word all in small letters is a `name-part` place only for a person in scope."""
    rizzo = _fake(vault, "PERSON", EntityClass.NER, "Mario Rossi", "Luca Rizzo")
    other = _fake(vault, "PERSON", EntityClass.NER, "Anna Verdi", "Paolo Neri")
    text = "grazie luca, da rizzo"
    assert _guard(vault, text) == []
    assert _guard(vault, text, scope=[other]) == []  # another person in scope: not theirs
    assert _guard(vault, text, scope=[rizzo]) == [
        Place("PERSON", "NER", 7, 11, "name-part"),
        Place("PERSON", "NER", 16, 21, "name-part"),
    ]
    assert _guard(vault, "user_luca42", scope=[rizzo]) == [Place("PERSON", "NER", 5, 9, "name-part")]
    # In capitals, or with a capital first, a part out of scope is still reported.
    assert _guard(vault, "Grazie Luca, da RIZZO") == [
        Place("PERSON", "NER", 7, 11, "name-part"),
        Place("PERSON", "NER", 16, 21, "name-part"),
    ]


def test_ordinary_words_out_of_scope_are_never_flagged(vault):
    _fake(vault, "PERSON", EntityClass.NER, "Marco Rossi", "Luca Gentile")
    _fake(vault, "PERSON", EntityClass.NER, "John Smith", "Oliver Green")
    _fake(vault, "PERSON", EntityClass.NER, "Anna Verdi", "Grace Costa")
    other = _fake(vault, "PERSON", EntityClass.NER, "Paul Jones", "James Taylor")
    for text in ("Gentile cliente", "GENTILE CLIENTE", "Click the Green button", "Grace, Costa Rica"):
        assert _guard(vault, text) == [], text
        assert _guard(vault, text, scope=[other]) == [], text  # another person in scope: still not theirs
    # A part that is no ordinary word is still reported out of scope.
    assert _guard(vault, "Dear James,") == [Place("PERSON", "NER", 5, 10, "name-part")]


def test_digits_ending_a_fake_in_scope(vault):
    card = vault.intern("CREDIT_CARD", EntityClass.PII, "4539 1488 0343 6467")
    tail = loose_key(card.surrogate)[-4:]
    text = f"card ending in {tail}."
    assert _guard(vault, text, scope=[card]) == [Place("CREDIT_CARD", "PII", 15, 19, "digits")]
    longer = loose_key(card.surrogate)[-6:]
    assert _guard(vault, f"ending {longer}", scope=[card]) == [Place("CREDIT_CARD", "PII", 7, 13, "digits")]


def test_digits_out_of_scope_are_not_read(vault):
    card = vault.intern("CREDIT_CARD", EntityClass.PII, "4539 1488 0343 6467")
    assert _guard(vault, f"card ending in {loose_key(card.surrogate)[-4:]}.") == []


def test_digits_are_a_whole_number_of_four_or_more(vault):
    card = vault.intern("CREDIT_CARD", EntityClass.PII, "4539 1488 0343 6467")
    key = loose_key(card.surrogate)
    other = str((int(key[-5]) + 1) % 10)  # a digit before the tail that is not the fake's
    for text in (f"ending in {key[-3:]}", f"ending in {other}{key[-4:]}", f"ending in {key[-4:]}0"):
        assert _guard(vault, text, scope=[card]) == [], text


def test_digits_of_a_fake_written_whole_are_not_read(vault):
    card = vault.intern("CREDIT_CARD", EntityClass.PII, "4539 1488 0343 6467")
    key = loose_key(card.surrogate)
    # The whole fake in the text (no restore given here), its last group a run of its tail: not a `digits` place. The
    # fake left as written is found by its key in the text (plan 2's Task 5): `ambiguous`.
    text = f"card {card.surrogate}, ending {key[-4:]}"
    assert _guard(vault, text, scope=[card]) == [Place("CREDIT_CARD", "PII", 5, 5 + len(card.surrogate), "ambiguous")]


def test_digits_of_a_phone_by_its_national_number(vault):
    phone = vault.intern("PHONE", EntityClass.PII, "+39 333 1234567")
    national = national_key(phone.surrogate, ["IT"])
    assert national is not None
    assert _guard(vault, f"the number ending {national[-4:]}", scope=[phone]) == [
        Place("PHONE", "PII", 18, 22, "digits")
    ]
    # Its national number written whole: the fake is there (`ambiguous`, found by its key), its tail not read apart.
    assert _guard(vault, f"call {national}, ending {national[-4:]}", scope=[phone]) == [
        Place("PHONE", "PII", 5, 5 + len(national), "ambiguous")
    ]


def test_accents_in_scope(vault):
    nicolo = _fake(vault, "PERSON", EntityClass.NER, "Mario Rossi", "Nicolò Greco")
    assert _guard(vault, "Grazie, Nicolo.", scope=[nicolo]) == [Place("PERSON", "NER", 8, 14, "accents")]
    assert _guard(vault, "Grazie, NICOLO.", scope=[nicolo]) == [Place("PERSON", "NER", 8, 14, "accents")]
    decomposed = "Nicolo\N{COMBINING GRAVE ACCENT}"
    assert _guard(vault, f"Grazie, {decomposed}.", scope=[nicolo]) == [Place("PERSON", "NER", 8, 15, "name-part")]
    assert _guard(vault, "Grazie, Nicolo.") == []  # out of scope: not read


def test_accents_of_a_city_and_not_of_case_alone(vault):
    street = _fake(vault, "STREET_ADDRESS", EntityClass.PII, "via Garibaldi 12", "via Città 48")
    assert _guard(vault, "in Citta", scope=[street]) == [Place("STREET_ADDRESS", "PII", 3, 8, "accents")]
    assert _guard(vault, "Via Roma, VIA Milano", scope=[street]) == []  # the same word in other cases: no accents


def test_translated_city_in_scope(vault):
    lucca = _fake(vault, "CITY", EntityClass.NER, "Milano", "Lucca")
    assert _guard(vault, "Visit Lucques", scope=[lucca]) == [Place("CITY", "NER", 6, 13, "translated")]
    assert _guard(vault, "VISIT LUCQUES", scope=[lucca]) == [Place("CITY", "NER", 6, 13, "translated")]
    assert _guard(vault, "Visit Lucques") == []  # out of scope: not read
    pavia = _fake(vault, "CITY", EntityClass.NER, "Torino", "Pavia")
    # Pavía is a name of Pavia in Spanish, and written with an accent: `accents` comes first.
    assert _guard(vault, "Pavie, Pavía", scope=[pavia]) == [
        Place("CITY", "NER", 0, 5, "translated"),
        Place("CITY", "NER", 7, 12, "accents"),
    ]


def test_words_inside_a_restored_value_are_not_read(vault):
    _fake(vault, "PERSON", EntityClass.NER, "Mario Rossi", "Paolo Rizzo")
    other = _fake(vault, "PERSON", EntityClass.NER, "Paolo Bianchi", "Luca Neri")
    restores = restores_for([other], parts=False, whole_vault=True)
    restored = restore_checked("Hello Luca Neri", restores)
    assert restored.text == "Hello Paolo Bianchi" and restored.spans == [(6, 19)]
    known = {e.id: e for e in vault.entities()}
    assert leftovers(restored, vault=vault, scope=[other], shown_clear=None, entities=known) == []


def test_one_place_per_span_the_first_reason_wins(vault):
    phone = vault.intern("PHONE", EntityClass.PII, "+39 333 1234567")
    national = national_key(phone.surrogate, ["IT"])
    assert national is not None
    _fake(vault, "PERSON", EntityClass.NER, "Mario Rossi", "Paolo Rizzo")
    text = f"ref {national[-7:]}, Paolo"
    known = {phone.id: phone}
    # The phone's last seven digits, in scope: `digits`; and where a refusal covers them, `ambiguous` alone.
    plain = Restored(text, [], [], [], [])
    assert leftovers(plain, vault=vault, scope=[phone], shown_clear=None, entities=known) == [
        Place("PHONE", "PII", 4, 11, "digits"),
        Place("PERSON", "NER", 13, 18, "name-part"),
    ]
    refused = Restored(text, [], [], [], [Refusal(4, 11, phone.id)])
    assert leftovers(refused, vault=vault, scope=[phone], shown_clear=None, entities=known) == [
        Place("PHONE", "PII", 4, 11, "ambiguous"),
        Place("PERSON", "NER", 13, 18, "name-part"),
    ]
    # A part of a person's fake in scope written with other accents: `name-part` before `accents`.
    paolo = _fake(vault, "PERSON", EntityClass.NER, "Luigi Verdi", "Pàolo Gallo")
    assert _guard(vault, "Ciao Paolo", scope=[paolo]) == [Place("PERSON", "NER", 5, 10, "name-part")]


def test_places_are_sorted_by_start(vault):
    lucca = _fake(vault, "CITY", EntityClass.NER, "Milano", "Lucca")
    _fake(vault, "PERSON", EntityClass.NER, "Mario Rossi", "Paolo Rizzo")
    places = _guard(vault, "Lucques for Paolo", scope=[lucca])
    assert [p.start for p in places] == [0, 12]
    assert [p.reason for p in places] == ["translated", "name-part"]


def test_places_carry_no_text():
    place = Place("PERSON", "NER", 5, 10, "name-part")
    assert place.as_json() == {"type": "PERSON", "class": "NER", "start": 5, "end": 10, "reason": "name-part"}


def test_unmasked_holds_the_result():
    result = Unmasked("Dear Mario", restored=1, loose=0, restored_parts=1, unrestored=[], shown_mismatch=False)
    assert result == Unmasked("Dear Mario", 1, 0, 1, [], False)  # ``restored_parts`` after ``loose`` (Task 5)
    assert (result.text, result.restored, result.loose, result.restored_parts, result.unrestored) == (
        "Dear Mario",
        1,
        0,
        1,
        [],
    )
    assert not result.shown_mismatch


def test_exonyms_are_cities_of_the_lists():
    cities = {city.casefold() for city in CITIES}
    assert EXONYMS and set(EXONYMS) <= cities
    for city, names in EXONYMS.items():
        assert city == city.casefold() and names and city not in names
        for name in names:
            assert name == name.casefold() and name.isalpha(), name  # one word, casefolded


def test_squeezed_reads_letters_and_digits_with_their_places():
    """``loose.squeezed``: the text's ASCII letters and digits in one case (its digits alone, ``digits_only``), each
    with where it is, past what is no text of its own: a markup tag, a character reference and a percent escape."""
    assert squeezed("Call +39 347-555", True) == ("39347555", [6, 7, 9, 10, 11, 13, 14, 15])
    assert squeezed("IBAN: It60 x0", False) == ("ibanit60x0", [0, 1, 2, 3, 6, 7, 8, 9, 11, 12])
    assert squeezed("<b>34</b>&nbsp;5%2B6&#160;7", True) == ("34567", [3, 4, 15, 19, 26])
    assert squeezed("a < 3 and b1 > 2", True) == ("312", [4, 11, 15])  # no tag: `<` before a blank
    assert squeezed("", False) == ("", [])
    # Fix round 1: without ``tags``, a tag's letters and digits are read as text; references and escapes still passed.
    tagged = '<a href="t:12">3</a>&amp;4'
    assert squeezed(tagged, True) == ("34", [15, 25])
    assert squeezed(tagged, True, tags=False) == ("1234", [11, 12, 15, 25])
    assert (passed(tagged), passed(tagged, tags=False)) == ("34", '<a href="t:12">3</a>4')


def test_scope_keys_in_the_text_are_ambiguous(vault):
    """Plan 2's Task 5: in scope, a fake's loose key found in the text squeezed, outside the values put back and the
    places taken before, is `ambiguous`; a gap of prose, or longer than ``guard.SQUEEZED_GAP``, parts two runs."""
    card = vault.intern("CREDIT_CARD", EntityClass.PII, "4539 1488 0343 6467")
    key = loose_key(card.surrogate)
    run = f"{key[:8]}\n\n{key[8:]}"
    assert _guard(vault, f"Card {run}.", scope=[card]) == [Place("CREDIT_CARD", "PII", 5, 5 + len(run), "ambiguous")]
    assert _guard(vault, f"Card {run}.") == []  # out of scope: not searched
    assert _guard(vault, f"Card {key[:8]} and {key[8:13]}x{key[13:]}.", scope=[card]) == []
    gap = " " * (SQUEEZED_GAP + 1)
    assert _guard(vault, f"Card {key[:13]}{gap}{key[13:]}.", scope=[card]) == []  # 3 digits: no tail
    assert _guard(vault, f"Card {key[:13]}{gap[1:]}{key[13:]}.", scope=[card]) != []
    # Fix round 1 (review 1, minors 1 and 2): a letter of any script parts two numbers; the limit is counted once the
    # tags are taken out, so that one cell with an inline style (longer than the limit) joins two groups.
    for letter in (chr(0xE8), chr(0x865F), chr(0x3B1), chr(0x434)):  # Italian, Chinese, Greek, Cyrillic
        assert _guard(vault, f"Card {key[:13]} {letter} {key[13:]}.", scope=[card]) == [], letter
    styled = '</td><td style="text-align:right;padding:4px">'
    assert len(styled) > SQUEEZED_GAP
    run = f"{key[:8]}{styled}{key[8:]}"
    text = f"<td>{run}</td>"
    assert _guard(vault, text, scope=[card]) == [Place("CREDIT_CARD", "PII", 4, 4 + len(run), "ambiguous")]


def test_a_fake_inside_a_tag_is_searched_too(vault):
    """Fix round 1 (review 1, Important 1): a text that holds a `<` is also read with its tags as text, so that a fake
    inside a tag (an attribute, an autolink) or in prose that only looks like a tag is found."""
    card = vault.intern("CREDIT_CARD", EntityClass.PII, "4539 1488 0343 6467")
    key = loose_key(card.surrogate)
    for text, run in (
        (f'<a href="pay:{key}">pay</a>', key),
        (f"Pay at <pay:{key}>", key),
        (f"if a<b then {key[:8]} {key[8:]} else c>d", f"{key[:8]} {key[8:]}"),
    ):
        at = text.index(run)
        assert _guard(vault, text, scope=[card]) == [Place("CREDIT_CARD", "PII", at, at + len(run), "ambiguous")], text


def test_one_pass_finds_what_one_find_a_key_finds():
    """Past ``guard.ONE_PASS_KEYS`` keys, one compiled search finds every place where a key begins, overlapping ones and
    a key inside a longer one too, as one ``str.find`` a key does."""
    rng = random.Random(11)
    squeeze = "".join(rng.choice("0123") for _ in range(20_000))
    keys = sorted({squeeze[at : at + rng.randint(8, 12)] for at in rng.sample(range(19_000), 100)} | {"01230123"})
    keys += [keys[0][:-1] + "9", keys[1] + "0123"]  # one found nowhere, one a longer one
    assert len(keys) > ONE_PASS_KEYS
    one_find = sorted(
        found
        for k in range(0, len(keys), ONE_PASS_KEYS)
        for found in _occurrences(squeeze, keys[k : k + ONE_PASS_KEYS])
    )
    assert sorted(_occurrences(squeeze, keys)) == one_find
    assert one_find  # and there are some


def test_a_short_text_finds_what_one_find_a_key_finds():
    """Final review, agent I2: a text with fewer runs than there are keys (a tool input's number) has each run looked
    up, not a search over every key: the same places, overlapping ones and a key inside a longer one too."""
    rng = random.Random(12)
    keys = {"".join(rng.choice("0123456789") for _ in range(rng.randint(8, 12))) for _ in range(2_000)}
    inside = sorted(keys)[:3]
    squeeze = inside[0] + inside[1][:4] + inside[1] + inside[0][-5:] + inside[2]
    keys |= {squeeze[2:12], squeeze[3:11]}  # one inside another, overlapping
    assert len(squeeze) * (len(squeeze) + 1) // 2 <= len(keys)
    one_find = sorted(
        found
        for chunk in (sorted(keys)[k : k + ONE_PASS_KEYS] for k in range(0, len(keys), ONE_PASS_KEYS))
        for found in _occurrences(squeeze, chunk)
    )
    assert sorted(_occurrences(squeeze, keys)) == one_find and len(one_find) >= 5


def test_a_large_scope_is_searched_in_one_pass(vault):
    """A scope of more keys than ``guard.ONE_PASS_KEYS``: the same places as a small one."""
    cards = [vault.intern("CREDIT_CARD", EntityClass.PII, f"4539 1488 0343 {6400 + n:04d}") for n in range(70)]
    target = cards[7]
    key = loose_key(target.surrogate)
    run = f"{key[:8]}\n{key[8:]}"
    expected = [Place("CREDIT_CARD", "PII", 5, 5 + len(run), "ambiguous")]
    assert _guard(vault, f"Card {run}.", scope=cards) == expected
    assert _guard(vault, f"Card {run}.", scope=[target]) == expected
