"""The restorer's loose patterns (a fake's letters and digits, regrouped by the model, put back in the model's layout),
the patterns two entities claim with different replacements (refused, left as written), and the matches it refused,
reported with their places in the output (design §1, "Separators skipped", "One pass, conflicts refused", "Written in
the model's layout")."""

import unicodedata

import pytest

from latet.engine.rehydrate import (
    Annotator,
    Refusal,
    Restore,
    StreamRehydrator,
    restore_checked,
    restore_text,
    restores_for,
)
from latet.engine.surrogates.data.names import ORDINARY_WORDS, ordinary
from latet.engine.types import EntityClass
from latet.engine.vault import Entity

PHONE = Restore("3475551234", "3331234567", "e1", False, loose=True)


def _entity(etype: str, original: str, surrogate: str) -> Entity:
    return Entity(
        id=f"{etype}:{original}",
        etype=etype,
        eclass=EntityClass.NER if etype == "PERSON" else EntityClass.PII,
        original=original,
        surrogate=surrogate,
        counter=0,
        created=0.0,
    )


def _streamed(text: str, restores: list[Restore], size: int = 1) -> str:
    stream = StreamRehydrator(restores)
    return "".join(stream.feed(text[at : at + size]) for at in range(0, len(text), size)) + stream.flush()


def test_a_regrouped_fake_comes_back_in_the_models_layout():
    assert restore_checked("call 347 555 1234 now", [PHONE]).text == "call 333 123 4567 now"
    assert restore_checked("call 347-555-1234", [PHONE]).loose_ids == ["e1"]


def test_three_separators_and_glued_runs_are_left():
    for text in ("347 - - 555 1234", "x3475551234", "347 555 1234 99", "12 347 555 1234"):
        assert restore_checked(text, [PHONE]).text == text


GLUED = (  # Ruling R15: a fake's whole loose key glued to a longer run, with the run's place in the output
    ("12 347 555 1234", Refusal(3, 15, "e1")),
    ("347 555 1234 99", Refusal(0, 12, "e1")),
    ("0039 347 555 1234", Refusal(5, 17, "e1")),
    ("x3475551234", Refusal(1, 11, "e1")),
    ("12 -347 555 1234- 99", Refusal(4, 16, "e1")),
)


def test_a_glued_run_is_left_as_written_and_reported():
    for text, refusal in GLUED:
        out = restore_checked(text, [PHONE], admit_loose=lambda run: pytest.fail("asked"))
        assert (out.text, out.refused, out.ids, out.spans) == (text, [refusal], [], []), text


def test_a_glued_run_is_reported_alike_wherever_a_stream_is_split():
    for text, refusal in GLUED:
        for cut in range(len(text) + 1):
            stream = StreamRehydrator([PHONE])
            assert stream.feed(text[:cut]) + stream.feed(text[cut:]) + stream.flush() == text
            assert stream.refused == [refusal] and stream.restored == [], (text, cut)
        stream = StreamRehydrator([PHONE])
        assert "".join(stream.feed(c) for c in text) + stream.flush() == text and stream.refused == [refusal]


def test_no_match_is_no_refusal():
    for text in ("347 - - 555 1234", "347\n555 1234", "347 555 123", "3475551233"):
        assert restore_checked(text, [PHONE]).refused == [], text


def test_an_exact_pattern_inside_a_word_is_still_no_refusal():
    restores = restores_for([_entity("PERSON", "Mario Rossi", "Paolo Rizzo")])
    out = restore_checked("Paolone, Rizzone and xPaolo", restores)
    assert out.text == "Paolone, Rizzone and xPaolo" and out.refused == []


def test_a_free_shorter_end_is_taken_where_the_longest_is_glued():
    # Review minor 2: a key that goes on as another's (`3475551234ab`), glued to a digit after it, and the shorter one,
    # free, put back.
    longer = Restore("3475551234ab", "999999999999", "e7", False, loose=True)
    out = restore_checked("347 555 1234 ab9", [PHONE, longer])
    assert out.text == "333 123 4567 ab9" and out.ids == ["e1"] and out.refused == []
    out = restore_checked("347 555 1234 ab x", [PHONE, longer])  # the longer one free too: the longer one wins
    assert out.text == "999 999 9999 99 x" and out.ids == ["e7"]


def test_a_refused_pattern_is_reported_not_restored():
    out = restore_checked("call 347 555 1234", [Restore("3475551234", "3331234567", "e1", False, True, True)])
    assert out.text == "call 347 555 1234" and out.refused == [Refusal(5, 17, "e1")]


def test_admit_loose_can_refuse_a_run():
    out = restore_checked("347 555 1234", [PHONE], admit_loose=lambda run: False)
    assert out.text == "347 555 1234" and len(out.refused) == 1


def test_two_entities_claiming_one_part_refuse_it():
    a = _entity("PERSON", "Mario Rossi", "Paolo Rizzo")
    b = _entity("PERSON", "Luca Bianchi", "Paolo Zorzi")
    paolo = [r for r in restores_for([a, b]) if r.pattern == "Paolo"]
    assert len(paolo) == 1 and paolo[0].refused
    assert restore_checked("Dear Paolo,", restores_for([a, b])).text == "Dear Paolo,"


def test_an_ordinary_part_is_restored_only_inside_the_whole_fake():
    """Design revision item 13: a part of a fake that is an ordinary word (`Gentile`, `Green`) is no pattern alone, in
    a conversation's restore as in a scope's; the whole fake is restored as before, and a part that is no ordinary word
    alone too."""
    gentile = _entity("PERSON", "Marco Rossi", "Luca Gentile")
    for json_mode in (False, True):
        patterns = {r.pattern for r in restores_for([gentile], json_mode=json_mode)}
        assert {"Luca Gentile", "LUCA GENTILE", "luca gentile", "Luca"} <= patterns
        assert "Gentile" not in patterns
    restores = restores_for([gentile])
    text = "Gentile cliente, la pratica di Luca Gentile. Grazie, Luca"
    assert restore_text(text, restores)[0] == "Gentile cliente, la pratica di Marco Rossi. Grazie, Marco"
    green = _entity("PERSON", "John Smith", "Oliver Green")
    assert restore_text("Click the Green button, Oliver", restores_for([green]))[0] == "Click the Green button, John"


def test_ordinary_words_are_casefolded_and_hold_the_salutations():
    assert all(word == unicodedata.normalize("NFC", word).casefold() for word in ORDINARY_WORDS)
    for word in ("gentile", "caro", "costa", "villa", "conte", "green", "white", "young", "grace"):
        assert word in ORDINARY_WORDS, word
    for word in ("dear", "gentile", "caro", "egregio", "querido", "estimado", "cher", "chère", "lieber", "geehrter"):
        assert word in ORDINARY_WORDS, word
    # Names that are no ordinary word stay out: their parts are restored alone.
    assert not {"luca", "oliver", "laura", "santoro", "john"} & ORDINARY_WORDS
    # A word is read whatever its case, its marks composed or not.
    composed, decomposed = "Ch\N{LATIN SMALL LETTER E WITH GRAVE}re", "Che\N{COMBINING GRAVE ACCENT}re"
    for word in ("Gentile", "GENTILE", "gentile", composed, decomposed):
        assert ordinary(word), word
    assert not ordinary("Luca") and not ordinary("Santoro")


def test_exact_and_regrouped_in_one_text():  # Review Focus 4
    exact = Restore("+39 347 555 1234", "+39 333 1234567", "e1", False)
    out = restore_checked("+39 347 555 1234 or 347-555-1234", [exact, PHONE])
    assert out.text == "+39 333 1234567 or 333-123-4567"


def test_one_or_two_separators_of_any_kind_between_two_characters():
    for text, restored in (
        ("(347) 555-1234", "(333) 123-4567"),
        ("347.555.1234", "333.123.4567"),
        ("347 -555- 1234", "333 -123- 4567"),
        ("347/555/1234", "333/123/4567"),
        ("347\N{NO-BREAK SPACE}555\N{EN DASH}1234", "333\N{NO-BREAK SPACE}123\N{EN DASH}4567"),
        ("3 4 7 5 5 5 1 2 3 4", "3 3 3 1 2 3 4 5 6 7"),
        ("-347 555 1234-", "-333 123 4567-"),  # never a separator at the start or the end of a match
        ("347 555 1234.", "333 123 4567."),
        ("347 555 1234, 99", "333 123 4567, 99"),  # a comma is no separator: another number
    ):
        assert restore_checked(text, [PHONE]).text == restored


def test_a_line_break_is_never_a_separator():
    for text in ("347\n555 1234", "347 \n555 1234", "347\r\n555 1234"):
        assert restore_checked(text, [PHONE]).text == text


def test_a_digit_across_one_or_two_separators_glues_but_a_letter_does_not():
    # Ruling R14: a digit joined to the run as a match and ``loose.windows`` join two runs (one or two separators, no
    # line break) makes one longer number of them, on either side; a letter, a line break or three separators do not.
    for text in (
        "347 555 1234.5",
        "0-347 555 1234",
        "347 555 1234-9",
        "12 -347 555 1234",
        "12  347 555 1234",
        "(02) 347 555 1234",
        "347 555 1234- 99",
        "347 555 1234  99",
        "347 555 1234 (99)",
    ):
        assert restore_checked(text, [PHONE]).text == text, text
    for text, restored in (
        ("tel 347 555 1234 ok", "tel 333 123 4567 ok"),
        ("12 - 347 555 1234", "12 - 333 123 4567"),  # three separators: two numbers
        ("347 555 1234 - 99", "333 123 4567 - 99"),
        ("12 -- x 347 555 1234", "12 -- x 333 123 4567"),  # a letter between
        ("347 555 1234 x -- 99", "333 123 4567 x -- 99"),
        ("12\n347 555 1234", "12\n333 123 4567"),  # a line break between
        ("12 \n347 555 1234", "12 \n333 123 4567"),
        ("347 555 1234\n99", "333 123 4567\n99"),
        ("347 555 1234 \n 99", "333 123 4567 \n 99"),
    ):
        assert restore_checked(text, [PHONE]).text == restored, text


def test_a_stream_waits_for_two_separators_past_a_match():
    for text in ("347 555 1234 -99", "347 555 1234 - 99", "12 -347 555 1234", "347 555 1234 \n9"):
        for size in (1, 2, 3):
            assert _streamed(text, [PHONE], size) == restore_checked(text, [PHONE]).text, (text, size)
    stream = StreamRehydrator([PHONE])
    assert stream.feed("347 555 1234 -") == ""  # a digit next would make it a longer number
    assert stream.feed(" x") == "333 123 4567 - x"


def test_letters_match_in_either_case_and_come_back_in_the_runs():
    iban = Restore("it60x0542811101000000123456", "it02l1234512345123456789012", "e2", False, loose=True)
    out = restore_checked("IBAN: it60 X054 2811 1010 0000 0123 456.", [iban])
    assert out.text == "IBAN: it02 L123 4512 3451 2345 6789 012."
    assert out.ids == ["e2"] and out.loose_ids == ["e2"]


def test_the_longer_match_wins_and_on_a_tie_the_exact_one():
    short = Restore("347", "999", "e3", False)
    assert restore_checked("347 555 1234", [short, PHONE]).text == "333 123 4567"
    tie = Restore("3475551234", "1112223333", "e4", False)
    out = restore_checked("3475551234 ok", [PHONE, tie])
    assert out.text == "1112223333 ok" and out.ids == ["e4"] and out.loose_ids == []
    out = restore_checked("x3475551234", [PHONE, tie])  # an exact one needing no boundary, the loose one glued
    assert out.text == "x1112223333" and out.ids == ["e4"] and out.refused == []


def test_spans_and_refusals_are_places_in_the_output():
    exact = Restore("Marco Ferri", "Mario Rossi Bianchi", "e5", True)
    refused = Restore("Marco", "Mario", "e5", True, refused=True)
    out = restore_checked("Marco Ferri: 347 555 1234, Marco", [exact, refused, PHONE])
    assert out.text == "Mario Rossi Bianchi: 333 123 4567, Marco"
    assert out.ids == ["e5", "e1"] and out.loose_ids == ["e1"]
    assert [out.text[a:b] for a, b in out.spans] == ["Mario Rossi Bianchi", "333 123 4567"]
    assert [(out.text[r.start : r.end], r.entity_id) for r in out.refused] == [("Marco", "e5")]


def test_admit_loose_is_asked_of_the_run_as_written_once():
    asked: list[str] = []
    out = restore_checked("a 347-555-1234 b", [PHONE], admit_loose=lambda run: asked.append(run) or True)
    assert out.text == "a 333-123-4567 b" and asked == ["347-555-1234"]


def test_a_refused_pattern_is_never_asked_of_admit_loose():
    refused = Restore("3475551234", "3331234567", "e1", False, True, True)
    restore_checked("347 555 1234", [refused], admit_loose=lambda run: pytest.fail("asked"))


def test_a_stream_holds_back_a_loose_path_only():
    stream = StreamRehydrator([PHONE])
    assert stream.feed("call 347 555 12") == "call "
    assert stream.feed("34 now") == "333 123 4567 now"
    assert stream.flush() == ""
    assert stream.restored == ["e1"] and stream.loose_ids == ["e1"] and stream.refused == []


def test_a_stream_restores_as_the_whole_text_whatever_the_chunks():
    exact = Restore("+39 347 555 1234", "+39 333 1234567", "e1", False)
    restores = [exact, PHONE]
    for text in (
        "+39 347 555 1234 or 347-555-1234",
        "347 555 1234 99",
        "12 347 555 1234",
        "347 - 555 1234 and 347  555 1234",
        "x 347 555 1234",
    ):
        for size in (1, 2, 3, 5):
            assert _streamed(text, restores, size) == restore_checked(text, restores).text


def test_restore_text_is_the_checked_restores_text_and_ids():
    text = "347 555 1234 and Marco Ferri"
    restores = [PHONE, Restore("Marco Ferri", "Mario Rossi", "e5", True)]
    checked = restore_checked(text, restores)
    assert restore_text(text, restores) == (checked.text, checked.ids)


def test_one_pattern_with_one_replacement_is_one_restore_whoever_claims_it():
    a = _entity("PERSON", "Mario Rossi", "Paolo Rizzo")
    b = _entity("PERSON", "Mario Bianchi", "Paolo Zorzi")
    paolo = [r for r in restores_for([a, b]) if r.pattern == "Paolo"]
    assert paolo == [Restore("Paolo", "Mario", a.id, True, part=True)]  # a part alone (plan 2's Task 5)


def test_one_pattern_claimed_with_and_without_word_boundaries_is_refused():
    person = _entity("PERSON", "Mario Rossi", "Paolo Rizzo")
    secret = Entity("secret", "PASSWORD", EntityClass.SECRET, "Mario", "Paolo", 0, 0.0)  # a fake of no word
    paolo = [r for r in restores_for([person, secret]) if r.pattern == "Paolo"]
    assert paolo == [Restore("Paolo", "Mario", person.id, True, refused=True, part=True)]


def test_an_entitys_own_forms_of_one_pattern_keep_its_first():
    # An address whose fake is in small letters already: its form in small letters is the fake itself, for the value in
    # small letters. Its first form stands, as before; one entity never refuses its own pattern.
    e = _entity("EMAIL", "Mario.Rossi@Acme.it", "luca.ferri@nord.it")
    found = [r for r in restores_for([e]) if r.pattern == e.surrogate]
    assert found == [Restore(e.surrogate, e.original, e.id, False)]


def test_an_entity_agreeing_first_keeps_agreeing():
    # Each entity's first form of a pattern is its claim: B's agrees with A's, and B's later form of it (the value in
    # small letters) stands for nothing, as A's does not.
    a = Entity("a", "EMAIL", EntityClass.PII, "Mario.Rossi@acme.it", "luca.ferri@nord.it", 0, 0.0)
    b = Entity("b", "EMAIL", EntityClass.PII, "Mario.Rossi@acme.it", "luca.ferri@nord.it", 0, 0.0)
    found = [r for r in restores_for([a, b]) if r.pattern == "luca.ferri@nord.it"]
    assert found == [Restore("luca.ferri@nord.it", "Mario.Rossi@acme.it", "a", False)]


def test_two_fakes_with_one_loose_key_are_refused_in_the_trie():
    other = Restore("347 555 1234", "3209876543", "e6", False, loose=True)
    out = restore_checked("347-555-1234", [PHONE, other])
    assert out.text == "347-555-1234" and out.refused == [Refusal(0, 12, "e1")]
    same = Restore("347 555 1234", "3331234567", "e6", True, loose=True)  # word is not read for a loose pattern
    assert restore_checked("347-555-1234", [PHONE, same]).ids == ["e1"]


def test_the_annotator_leaves_a_refused_pattern_as_the_stream_does():
    a = _entity("PERSON", "Mario Rossi", "Paolo Rizzo")
    b = _entity("PERSON", "Luca Bianchi", "Paolo Zorzi")
    restores = restores_for([a, b])
    text = "Paolo Rizzo and Paolo Zorzi; Paolo alone"
    restored, found = Annotator(restores).annotate(text)
    assert restored == restore_text(text, restores)[0] == "Mario Rossi and Luca Bianchi; Paolo alone"
    assert [f.restore.entity_id for f in found] == [a.id, b.id]


def test_the_annotator_takes_loose_patterns():
    """Plan 2's Task 9a (the fellow's B1): a conversation's restores hold loose patterns, and the recorder's
    ``Annotator`` restores them as the stream does."""
    text = "call 347 555 1234, not 12 347 555 1234"
    restored, found = Annotator([PHONE]).annotate(text)
    assert restored == restore_text(text, [PHONE])[0] == "call 333 123 4567, not 12 347 555 1234"
    assert [(f.start, f.end, f.run, f.restored_start, f.restored_end) for f in found] == [
        (5, 17, "347 555 1234", 5, 17)
    ]


def test_a_run_holding_a_known_value_is_left_as_written():
    """A loose pattern's ``known`` values (a conversation's that its key holds): a run that holds one as written is
    left as written and reported, never asked of ``admit_loose``; another layout of the run is restored."""
    held = Restore("3475551234", "3331234567", "e1", False, loose=True, known=("555 1234",))
    out = restore_checked("call 347 555 1234", [held], admit_loose=lambda run: pytest.fail("asked"))
    assert out.text == "call 347 555 1234" and out.refused == [Refusal(5, 17, "e1")]
    assert restore_checked("call 347-555-1234", [held]).text == "call 333-123-4567"
    assert _streamed("call 347 555 1234", [held]) == "call 347 555 1234"
