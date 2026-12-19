"""The marks' readings (design section 4): what kind of value each marked entry is, and where a text holds one again,
as written, regrouped, in another layout or in its escapes, read the same by the engine's thread while the marks'
thread replaces them."""

import threading
import time

import pytest

from latet.engine import marks as marks_module
from latet.engine.marks import Hit, Marked, Marks, Wanted, mark_kind, marked
from latet.engine.types import EntityClass
from latet.engine.vault import Entity, Vault
from latet.storage.db import Store

from ..conftest import ROOT_KEY

EVERY = Wanted(frozenset({"code", "phrase", "amount", "integer", "digits"}), None)


def _entry(value: str, etype: str = "DATA", eclass: EntityClass = EntityClass.STRUCT, fake: str = "") -> Entity:
    return Entity(f"id:{etype}:{value}", etype, eclass, value, fake or f"fake-{value}", 0, 0.0)


def _reading(entry: Entity) -> Marked:
    found = marked(entry)
    assert found is not None
    return found


def _marks(*entries: Entity) -> Marks:
    readings = [found for entry in entries if (found := marked(entry)) is not None]
    return Marks().plus(readings).compiled()


def _found(marks: Marks, text: str, wanted: Wanted = EVERY) -> list[tuple[str, str, str]]:
    """Each hit as what the text holds there, its kind and its entry's value (the test's ids name it)."""
    return [(text[hit.start : hit.end], hit.kind, hit.entity_id.split(":", 2)[2]) for hit in marks.find(text, wanted)]


# --- kinds -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["AFT-8659-3438", "INV-1042", "00123"])
def test_a_code(value):
    assert mark_kind(_entry(value)) == "code"


@pytest.mark.parametrize("value", ["HIV positive, refused the treatment", "north warehouse bay"])
def test_a_phrase(value):
    assert mark_kind(_entry(value)) == "phrase"


@pytest.mark.parametrize("value", ["base64", "sha256", "dsm450", "127.0.0.1", "2024-05-01", "4500.0", "4,500"])
def test_no_code(value):
    assert mark_kind(_entry(value)) != "code"


@pytest.mark.parametrize("value", ["4500.0", "12345", "2000.00"])
def test_an_amount(value):
    assert mark_kind(_entry(value)) == "amount"


@pytest.mark.parametrize("value", ["4500", "2000"])
def test_an_integer_of_four_digits(value):
    assert mark_kind(_entry(value)) == "integer"


@pytest.mark.parametrize("value", ["active", "200", "AB12"])
def test_the_rest(value):
    assert mark_kind(_entry(value)) == "other"


@pytest.mark.parametrize(("etype", "value"), [("PHONE", "+39 338 914 0233"), ("CREDIT_CARD", "4111 1111 1111 1111")])
def test_a_phone_and_a_card_are_digits_in_every_project(etype, value):
    # Found by a detector, in a project with no strict data mode: no `STRUCT` entry.
    assert mark_kind(_entry(value, etype, EntityClass.PII)) == "digits"


def test_a_field_rules_value_is_marked_as_strict_data_modes():
    assert mark_kind(_entry("AFT-8659-3438", "INVOICE", EntityClass.STRUCT)) == "code"


@pytest.mark.parametrize(
    ("etype", "eclass", "value"),
    [
        ("API_KEY", EntityClass.SECRET, "AFT-8659-3438"),
        ("PHONE", EntityClass.SECRET, "+39 338 914 0233"),
        ("EMAIL", EntityClass.PII, "luca.neri@example.com"),
        ("PERSON", EntityClass.NER, "Luca Neri"),
        ("CUSTOM", EntityClass.CUSTOM, "AFT-8659-3438"),
    ],
)
def test_never_marked(etype, eclass, value):
    assert mark_kind(_entry(value, etype, eclass)) is None


def test_a_reading_holds_what_the_step_needs_never_the_entry():
    reading = marked(_entry("4,500.00", fake="9,974.76"))
    assert reading == Marked("id:DATA:4,500.00", "amount", "9,974.76", ("4500",))


# --- finding ---------------------------------------------------------------------------------------------------------


def test_a_code_is_found_as_written_whatever_its_case():
    marks = _marks(_entry("AFT-8659-3438"))
    assert _found(marks, "Invoice aft-8659-3438 is due") == [("aft-8659-3438", "code", "AFT-8659-3438")]


def test_a_code_is_never_found_inside_a_longer_word():
    marks = _marks(_entry("AFT-8659-3438"))
    assert _found(marks, "inv_AFT-8659-3438_v2") == [("AFT-8659-3438", "code", "AFT-8659-3438")]
    assert _found(marks, "XAFT-8659-3438") == []
    assert _found(marks, "AFT-8659-34389") == []


def test_a_code_is_found_by_its_loose_key():
    marks = _marks(_entry("AFT-8659-3438"))
    assert _found(marks, "ref AFT86593438.") == [("AFT86593438", "code", "AFT-8659-3438")]
    assert _found(marks, "ref aft 8659 3438") == [("aft 8659 3438", "code", "AFT-8659-3438")]


def test_a_code_of_too_few_characters_drawn_is_not_found_loosely():
    marks = _marks(_entry("INV-1042"))
    assert _found(marks, "INV-1042 and INV1042") == [("INV-1042", "code", "INV-1042")]


def test_a_code_of_digits_found_with_no_run_of_four():
    marks = _marks(_entry("A1B2C3D4E5"))
    assert _found(marks, "see a1b2c3d4e5, not xa1b2c3d4e5") == [("a1b2c3d4e5", "code", "A1B2C3D4E5")]


@pytest.mark.parametrize(
    ("text", "kind"),
    [("4,500.00", "amount"), ("4.500,00", "amount"), ("4500", "integer"), ("4 500,00", "amount"), ("4500.0", "amount")],
)
def test_an_amount_is_found_in_any_layout(text, kind):
    marks = _marks(_entry("4500.00", fake="9974.76"))
    assert _found(marks, f"paid {text} today") == [(text, kind, "4500.00")]


def test_both_readings_of_a_lone_point():
    marks = _marks(_entry("1.234"), _entry("1234"))
    found = _found(marks, "total 1,234 now")
    assert sorted(found) == [("1,234", "amount", "1.234"), ("1,234", "amount", "1234")]


def test_an_amount_is_never_found_inside_a_date():
    marks = _marks(_entry("2024"))
    assert _found(marks, "on 2024-05-01, on 05/01/2024, on 2024/05/01") == []
    assert _found(marks, "in 2024") == [("2024", "integer", "2024")]


def test_an_amount_glued_to_a_word_is_left():
    marks = _marks(_entry("4500.00"))
    assert _found(marks, "4500.00EUR and x4500.00") == []


def test_a_phrase_is_found_whatever_its_case_before_and_after_its_compile():
    entry = _entry("HIV positive, refused the treatment")
    text = "Notes: hiv POSITIVE, refused the treatment."
    pending = Marks().plus([_reading(entry)])
    assert pending.pending == 1
    for marks in (pending, pending.compiled()):
        assert _found(marks, text) == [("hiv POSITIVE, refused the treatment", "phrase", entry.original)]
    assert pending.compiled().pending == 0


def test_the_automata_take_past_the_ordinary_budget_within_their_room():
    """Every text is read for the phrases: their automata may take ``SCALED_PER_BYTE``, within the room a server's
    vault gives them (``extra_most``, weighed as ``Marks.extra``); one given none keeps the ordinary budget and finds
    the same, more slowly."""
    entries = [_entry(f"north warehouse contract {n} signed") for n in range(300)]
    marks = Marks().plus(found for entry in entries if (found := marked(entry)) is not None)
    free, bounded = marks.compiled(), marks.compiled(extra_most=0)
    assert free.extra > 0 and bounded.extra == 0
    text = "the north warehouse contract 7 signed today"
    for compiled in (free, bounded):
        assert _found(compiled, text) == [("north warehouse contract 7 signed", "phrase", entries[7].original)]


@pytest.mark.timing
def test_a_value_repeated_thousands_of_times_is_read_in_linear_time():
    """A result that names one marked value in each of its rows: each place is settled against the others of its entry
    by one sort, never each against every other (8,000 rows took 3 s so, the review's probe)."""
    marks = _marks(_entry("CUS-0012-3456"))
    text = "".join(f"row {n}, customer CUS-0012-3456, status ok\n" for n in range(8_000))
    began = time.perf_counter()
    hits = marks.find(text, EVERY)
    assert time.perf_counter() - began < 1.0
    assert len(hits) == 8_000 and len({hit.start for hit in hits}) == 8_000


def test_a_reading_and_a_hit_show_no_value():
    """A reading's fake and keys and a hit's text are never in their repr, as a span's value is not."""
    reading = Marked("m1", "code", "KXB-1234-5678", ("AFT-8659-3438", "aft86593438"))
    hit = Hit(0, 13, "m1", "code", "AFT-8659-3438")
    assert (repr(reading), repr(hit)) == (
        "Marked(entity_id='m1', kind='code')",
        "Hit(start=0, end=13, entity_id='m1', kind='code')",
    )


def test_a_phrase_inside_a_longer_word_is_not_found():
    marks = _marks(_entry("north warehouse bay"))
    assert _found(marks, "the north warehouse bays") == []
    assert _found(marks, "the North Warehouse Bay.") == [("North Warehouse Bay", "phrase", "north warehouse bay")]


def test_the_escaped_forms_known_in_reads():
    marks = _marks(_entry("4500.00"), _entry("AFT-8659-3438"))
    html = "paid &#52;500.00 for AFT&#45;8659-3438"
    hits = marks.find(html, EVERY)
    assert [(html[h.start : h.end], h.kind, h.written) for h in hits] == [
        ("&#52;500.00", "amount", "4500.00"),
        ("AFT&#45;8659-3438", "code", "AFT-8659-3438"),
    ]
    json = '{"total": "\\u0034500", "note": "line\\n4500.00"}'
    assert [(json[h.start : h.end], h.written) for h in marks.find(json, EVERY)] == [
        ("\\u0034500", "4500"),
        ("4500.00", "4500.00"),
    ]


def test_escapes_are_read_line_by_line_but_where_a_value_holds_a_lines_end():
    """A text's escapes are read in the lines that hold one alone (0.19.0's Task 7 measure: a megabyte with a few
    escapes read once, not three times), each hit where it stands in the whole text; where a value of the marks holds a
    line's end, in the whole text, so that one written across lines with an escape in one of them is found."""
    marks = _marks(_entry("4500.00"), _entry("AFT-8659-3438"))
    text = "first line\nsecond paid &#52;500.00\nthird\nref AFT&#45;8659-3438\nlast"
    assert [(text[h.start : h.end], h.written) for h in marks.find(text, EVERY)] == [
        ("&#52;500.00", "4500.00"),
        ("AFT&#45;8659-3438", "AFT-8659-3438"),
    ]
    lined = _marks(_entry("north warehouse\nbay B ref"))
    text = "Sent to north warehouse\nbay B r&#101;f today."
    assert [(text[h.start : h.end], h.kind) for h in lined.find(text, EVERY)] == [
        ("north warehouse\nbay B r&#101;f", "phrase")
    ]


def test_codes_first_then_amounts_outside_them():
    marks = _marks(_entry("INV-45000"), _entry("45000"))
    assert _found(marks, "INV-45000") == [("INV-45000", "code", "INV-45000")]
    assert _found(marks, "INV-45000", Wanted(frozenset({"amount"}), None)) == []
    assert _found(marks, "paid 45000") == [("45000", "amount", "45000")]


def test_a_phone_and_a_card_are_found_by_their_digits():
    phone = _entry("+39 338 914 0233", "PHONE", EntityClass.PII)
    card = _entry("4111 1111 1111 1111", "CREDIT_CARD", EntityClass.PII)
    marks = _marks(phone, card)
    assert _found(marks, '{"to": 393389140233}') == [("393389140233", "digits", phone.original)]
    assert _found(marks, "call 338 914 0233 now") == [("338 914 0233", "digits", phone.original)]
    assert _found(marks, "call +39 338-914-0233") == [("39 338-914-0233", "digits", phone.original)]
    assert _found(marks, "card 4111111111111111.") == [("4111111111111111", "digits", card.original)]
    assert _found(marks, "card 41111111111111112") == []


def test_wanted_narrows_by_kind_and_by_ids():
    code, amount = _entry("AFT-8659-3438"), _entry("4500.00")
    marks = _marks(code, amount)
    text = "AFT-8659-3438 costs 4,500.00"
    assert [kind for _, kind, _ in _found(marks, text)] == ["code", "amount"]
    assert _found(marks, text, Wanted(frozenset({"amount"}), None)) == [("4,500.00", "amount", "4500.00")]
    only = Wanted(frozenset({"code", "amount"}), frozenset({code.id}))
    assert _found(marks, text, only) == [("AFT-8659-3438", "code", "AFT-8659-3438")]


def test_the_rest_is_found_for_a_conversations_ids_alone():
    active, low = _entry("active"), _entry("200")
    marks = _marks(active, low)
    text = "status: active, inactive, code 200, 1 200, 200.5"
    assert _found(marks, text) == []
    assert _found(marks, text, Wanted(frozenset({"other"}), None)) == []
    ours = Wanted(frozenset({"other"}), frozenset({active.id, low.id}))
    assert _found(marks, text, ours) == [("active", "other", "active"), ("200", "other", "200")]


def test_at_one_place_the_entries_in_the_order_they_were_marked():
    first, second = _entry("4500.00", fake="1111.11"), _entry("4500.0", fake="2222.22")
    marks = Marks().plus([_reading(first)]).plus([_reading(second)])
    assert [hit.entity_id for hit in marks.find("4,500", EVERY)] == [first.id, second.id]


def test_minus_and_plus_again():
    code = _entry("AFT-8659-3438")
    marks = _marks(code)
    gone = marks.minus([code.id])
    assert gone.find("AFT-8659-3438", EVERY) == [] and code.id not in gone and len(gone) == 0
    assert marks.find("AFT-8659-3438", EVERY) != []  # the older one is as it was
    again = gone.plus([_reading(code)])
    assert [hit.entity_id for hit in again.find("AFT-8659-3438", EVERY)] == [code.id]


def test_a_reading_replaced_finds_the_new_value_alone():
    before = _entry("AFT-8659-3438")
    after = Entity(before.id, "DATA", EntityClass.STRUCT, "ORD-2291-7740", "fake", 0, 0.0)
    marks = _marks(before).plus([_reading(after)])
    assert marks.find("AFT-8659-3438", EVERY) == []
    assert [hit.entity_id for hit in marks.find("ORD-2291-7740", EVERY)] == [before.id]
    assert marks.get(before.id) == marked(after)


def test_bytes_grow_with_the_marks():
    one = _marks(_entry("AFT-8659-3438"))
    two = one.plus([_reading(_entry("north warehouse bay"))]).compiled()
    assert 0 == Marks().bytes < one.bytes < two.bytes
    assert two.minus([_entry("north warehouse bay").id]).compiled().bytes < two.bytes


def test_a_hit_says_where_and_what():
    hit = _marks(_entry("AFT-8659-3438")).find("x AFT-8659-3438", EVERY)[0]
    assert hit == Hit(2, 15, "id:DATA:AFT-8659-3438", "code", "AFT-8659-3438")


# --- the vault's -----------------------------------------------------------------------------------------------------


@pytest.fixture
def kept(tmp_path):
    store = Store(tmp_path / "latet.db", ROOT_KEY)
    vault = Vault(ROOT_KEY, on_insert=store.save_entity, on_mark=store.save_marks)
    yield store, vault
    store.close()


def test_a_vaults_marks_are_read_from_its_marked_entries(kept):
    store, vault = kept
    code = vault.intern("DATA", EntityClass.STRUCT, "AFT-8659-3438", rule="strict:data")
    phrase = vault.intern("DATA", EntityClass.STRUCT, "north warehouse bay", rule="strict:data")
    vault.intern("DATA", EntityClass.STRUCT, "ORD-2291-7740", rule="strict:data")  # never marked
    text = "AFT-8659-3438 to the north warehouse bay, not ORD-2291-7740"
    assert vault.marks.find(text, EVERY) == []
    vault.mark([code.id, phrase.id])
    assert [hit.entity_id for hit in vault.marks.find(text, EVERY)] == [code.id, phrase.id]
    assert vault.marks.pending == 1  # the mark does not compile: the phrase is found by str.find meanwhile
    vault.compile_marks()  # on the marks' thread, after the answer goes on (Task 4)
    assert vault.marks.pending == 0
    assert [hit.entity_id for hit in vault.marks.find(text, EVERY)] == [code.id, phrase.id]
    assert vault.marks.get(code.id) == marked(code)

    again = Vault(ROOT_KEY, store.load_entities(), on_mark=store.save_marks, marked=store.load_marks())
    assert [hit.entity_id for hit in again.marks.find(text, EVERY)] == [code.id, phrase.id]
    assert again.marks.pending == 0


def test_a_forget_takes_its_reading(kept):
    _, vault = kept
    code = vault.intern("DATA", EntityClass.STRUCT, "AFT-8659-3438", rule="strict:data")
    other = vault.intern("DATA", EntityClass.STRUCT, "ORD-2291-7740", rule="strict:data")
    vault.mark([code.id, other.id])
    vault.forget(code.id)
    assert [hit.entity_id for hit in vault.marks.find("AFT-8659-3438 ORD-2291-7740", EVERY)] == [other.id]
    with vault.forgetting():
        vault.forget(other.id)
    # A forget moves the count once its reading is dropped; in a Forget of many, at the forget and at the Forget's end,
    # where its reading is dropped (0.19.0's Task 16, fix round 2).
    assert len(vault.marks) == 0 and vault.marks_count == 4


def _terms(vault: Vault) -> tuple[set[str], set[str], set[str]]:
    """The terms of ``vault``'s marks: in the table of terms, waiting for a part, and in the parts compiled."""
    marks = vault.marks
    return set(marks._words), set(marks._pending), {term for part in marks._automata() for term in part.terms}


def test_a_forgotten_phrase_leaves_the_table_and_the_automata(kept):
    """After a Forget nothing of the value is kept (the owner's rule): its term leaves the table of terms and the terms
    waiting for a part at once, and the part that held it is compiled again at the Forget's end; one that another
    entry's value folds to as well stays, found for that one."""
    _, vault = kept
    dock = vault.intern("DATA", EntityClass.STRUCT, "south loading dock area", rule="strict:data")
    gate = vault.intern("DATA", EntityClass.STRUCT, "east gate number seven", rule="strict:data")
    bay = vault.intern("DATA", EntityClass.STRUCT, "north warehouse bay", rule="strict:data")
    bays = vault.intern("DATA", EntityClass.STRUCT, "North Warehouse Bay", rule="strict:data")  # one folded term
    vault.mark([dock.id, bay.id, bays.id])
    vault.compile_marks()
    vault.mark([gate.id])  # not compiled: waiting for a part
    assert _terms(vault) == (
        {"south loading dock area", "north warehouse bay", "east gate number seven"},
        {"east gate number seven"},
        {"south loading dock area", "north warehouse bay"},
    )
    with vault.forgetting():
        vault.forget(dock.id)
        vault.forget(gate.id)
        vault.forget(bays.id)
    assert _terms(vault) == ({"north warehouse bay"}, set(), {"north warehouse bay"})
    text = "the south loading dock area, the east gate number seven, the North Warehouse Bay"
    assert [hit.entity_id for hit in vault.marks.find(text, EVERY)] == [bay.id]

    vault.forget(bay.id)  # a Forget that does not wait (another process's): its part at the next compile
    assert _terms(vault) == (set(), set(), {"north warehouse bay"}) and vault.marks.find(text, EVERY) == []
    vault.compile_marks()
    assert _terms(vault) == (set(), set(), set())


def test_a_compile_with_nothing_to_do_costs_nothing(kept, monkeypatch):
    """Task 4 compiles the marks after each answer's mark (``Vault.compile_marks``): with no term waiting and none dead
    it reads nothing. Marks counted with dead terms none of which is (a reading made anew with the same terms) are read
    once, and their count cleared."""
    _, vault = kept
    bay = vault.intern("DATA", EntityClass.STRUCT, "north warehouse bay", rule="strict:data")
    vault.mark([bay.id])
    vault.compile_marks()
    vault.learn(Entity(bay.id, bay.etype, bay.eclass, bay.original, "west storage room", bay.counter, bay.created))
    assert vault.marks._dead > 0  # its old reading's term, which its new one holds too
    vault.compile_marks()
    assert vault.marks._dead == 0 and vault.marks.pending == 0
    read: list[Marked] = []
    lookups = marks_module._lookups

    def counted(found):
        read.append(found)
        return lookups(found)

    monkeypatch.setattr(marks_module, "_lookups", counted)
    before = vault.marks
    vault.compile_marks()
    assert read == [] and vault.marks is before


def test_a_compile_that_loses_a_race_is_made_again(kept, monkeypatch):
    """A compile whose marks moved while it ran (a value marked, a Forget that does not wait, another instance's marks
    read) is made again on the marks as they are now, a few times at most: the forgotten value's term is in no part
    once it is done, and the term marked meanwhile in one."""
    _, vault = kept
    dock = vault.intern("DATA", EntityClass.STRUCT, "south loading dock area", rule="strict:data")
    bay = vault.intern("DATA", EntityClass.STRUCT, "north warehouse bay", rule="strict:data")
    gate = vault.intern("DATA", EntityClass.STRUCT, "east gate number seven", rule="strict:data")
    vault.mark([dock.id, bay.id])
    vault.compile_marks()
    vault.forget(dock.id)  # a Forget that does not wait: its part is compiled again at the next compile
    compiled = Marks.compiled
    raced: list[bool] = []

    def racing(self, extra_most=None):
        made = compiled(self, extra_most)
        if not raced:
            raced.append(True)
            vault.mark([gate.id])  # the marks move while the compile runs
        return made

    monkeypatch.setattr(Marks, "compiled", racing)
    vault.compile_marks()
    terms = {"north warehouse bay", "east gate number seven"}
    assert raced and _terms(vault) == (terms, set(), terms)


def test_of_several_entries_of_one_number_the_first_marked_is_first_after_a_reopen(kept):
    """Of several entries of one number the one marked first is found first (design section 4), also once the vault
    is opened again: the store reads the marks in the order they were written, and the vault keeps it."""
    store, vault = kept
    values = ["4500.00", "4,500.00", "4500.0", "4500.000", "4 500.00", "4.500,00"]
    entries = [vault.intern("DATA", EntityClass.STRUCT, value, rule="strict:data") for value in values]
    order = sorted(entries, key=lambda entry: entry.id, reverse=True)  # neither the ids' order nor a set's
    for entry in order:
        vault.mark([entry.id])  # one write each
    wanted = [entry.id for entry in order]
    assert [hit.entity_id for hit in vault.marks.find("paid 4500.00", EVERY)] == wanted
    again = Vault(ROOT_KEY, store.load_entities(), on_mark=store.save_marks, marked=store.load_marks())
    assert [hit.entity_id for hit in again.marks.find("paid 4500.00", EVERY)] == wanted

    later = [vault.intern("DATA", EntityClass.STRUCT, value, rule="strict:data") for value in ["4500", "4,500"]]
    vault.mark([entry.id for entry in sorted(later, key=lambda entry: entry.id, reverse=True)])  # one write
    wanted += sorted(entry.id for entry in later)  # those of one write by their ids, here and once opened again
    assert [hit.entity_id for hit in vault.marks.find("paid 4500.00", EVERY)] == wanted
    again = Vault(ROOT_KEY, store.load_entities(), on_mark=store.save_marks, marked=store.load_marks())
    assert [hit.entity_id for hit in again.marks.find("paid 4500.00", EVERY)] == wanted


def test_a_value_learnt_again_under_its_id_is_read_again(kept):
    _, vault = kept
    code = vault.intern("DATA", EntityClass.STRUCT, "AFT-8659-3438", rule="strict:data")
    vault.mark([code.id])
    moved = Entity(code.id, code.etype, code.eclass, code.original, "ZQX-1111-2222", code.counter, code.created)
    vault.learn(moved)
    assert vault.marks.get(code.id).fake == "ZQX-1111-2222"


def test_a_vault_with_marks_off_reads_none(kept):
    store, _ = kept
    vault = Vault(ROOT_KEY, on_mark=store.save_marks, marks_on=False)
    code = vault.intern("DATA", EntityClass.STRUCT, "AFT-8659-3438", rule="strict:data")
    vault.mark([code.id])
    assert len(vault.marks) == 0


def test_marks_are_read_while_they_change(kept):
    """The engine's thread reads one ``Marks`` whole while the marks' thread marks and forgets: each reading finds the
    marks of the one it read, no fewer and no other."""
    _, vault = kept
    entries = [
        vault.intern("DATA", EntityClass.STRUCT, value, rule="strict:data")
        for value in [f"AFT-{1000 + i}-{2000 + i}" for i in range(40)]
        + [f"north bay number {i} east" for i in range(10)]
    ]
    text = " ".join(entry.original for entry in entries)
    stop = threading.Event()
    failures: list[str] = []

    def marking() -> None:
        while not stop.is_set():
            for at in range(0, len(entries), 5):
                vault.mark([entry.id for entry in entries[at : at + 5]])
            for entry in entries[::3]:
                vault.forget(entry.id)
                vault.learn(entry)

    def reading() -> None:
        while not stop.is_set():
            marks = vault.marks
            ids = {hit.entity_id for hit in marks.find(text, EVERY)}
            if ids != set(marks):
                failures.append(f"{len(ids)} found of {len(marks)}")

    threads = [threading.Thread(target=marking), threading.Thread(target=reading)]
    for thread in threads:
        thread.start()
    time.sleep(1.0)
    stop.set()
    for thread in threads:
        thread.join()
    assert failures == []


# --- what is asked for alone (0.19.0's Task 16B: the speed gate) -----------------------------------------------------

_KINDS_ASKED = ("code", "phrase", "amount", "integer", "digits", "other")
# Values of every kind, some inside others (a phone's digits inside a code, an amount inside a phrase, a code of digits
# with no run of four, a code the automata alone find whose escape `&#1633;` holds an integer), and text pieces that
# write them as they are, regrouped, in capitals, in escapes, inside dates.
_VALUES = (
    "AFT-8659-3438", "ACC-3389140233", "A1B2C3D4E5", "12-34-56-78", "00123", "4500.05", "4500.00", "2145.10", "7319",
    "north bay 1204", "refused treatment positive", "pending", "+39 338 914 0233", "4111 1111 1111 1111", "1633",
    "Q\N{ARABIC-INDIC DIGIT ONE}R2S3T4",
)  # fmt: skip
_PIECES = (
    *_VALUES, "aft 8659 3438", "AFT86593438", "3389140233", "338 914 0233", "4,500.05", "4.500,05", "4500", "4500.0",
    "2024-03-15", "&#52;500.05", "\\u0041FT-8659-3438", "ACC-338-914-0233", "NORTH BAY 1204", "4111111111111111", " ",
    "\n", ", ", "-", "x", "%20", "&amp;", "\\n", "Q&#1633;R2S3T4",
)  # fmt: skip


def _kind_of_entry(value: str) -> tuple[str, EntityClass]:
    if value.startswith("+39"):
        return "PHONE", EntityClass.PII
    if value.startswith("4111"):
        return "CREDIT_CARD", EntityClass.PII
    return "DATA", EntityClass.STRUCT


def test_what_is_asked_for_alone_is_what_reading_every_kind_finds(monkeypatch):
    """``find`` asked for some kinds reads only what they need (no automaton where no code nor phrase is asked for and
    no number is found, no number of a kind not asked for, nothing where the vault holds no entry of what is asked):
    its hits are exactly those of reading every kind and keeping what is asked for (``_READ_ALL``), over random texts
    of values of every kind, some inside others, and random marks, kinds asked and ids."""
    from hypothesis import HealthCheck, example, given, settings
    from hypothesis import strategies as st

    @settings(max_examples=600, deadline=None, derandomize=True, database=None,
              suppress_health_check=[HealthCheck.function_scoped_fixture])  # fmt: skip
    # A code the automata alone find, an integer inside its escape: asked for integers, the automata are read after all.
    @example(["Q\N{ARABIC-INDIC DIGIT ONE}R2S3T4", "1633"], ["Q&#1633;R2S3T4"], frozenset({"integer"}), False, 0)
    # A code the dictionary of digits finds, a phone's digits inside it: asked for digits, the code is read too.
    @example(["ACC-3389140233", "+39 338 914 0233"], ["ACC-3389140233"], frozenset({"digits"}), False, 0)
    @example(["AFT-8659-3438", "8659"], ["AFT-8659-3438"], frozenset({"integer"}), False, 0)
    # The same of codes held with no loose key (of fewer than 8 characters, of more than 34).
    @example(["AB-7319", "7319"], ["AB-7319"], frozenset({"integer"}), False, 0)
    @example(["REF-3389140233-ZZ9Q-88XA-K2P4-77QW-0MMN", "+39 338 914 0233"], ["REF-3389140233-ZZ9Q-88XA-K2P4-77QW-0MMN"],
             frozenset({"digits"}), False, 0)  # fmt: skip
    # An amount's hit written with no point is an integer, an integer's with one an amount.
    @example(["4500.00"], ["paid", "4500"], frozenset({"integer"}), False, 0)
    @example(["7319"], ["paid", "7319.00"], frozenset({"amount"}), False, 0)
    @given(
        st.lists(st.sampled_from(_VALUES), unique=True, max_size=8),
        st.lists(st.sampled_from(_PIECES), max_size=14),
        st.frozensets(st.sampled_from(_KINDS_ASKED)),
        st.booleans(),
        st.integers(0, 3),
    )
    def check(values, pieces, kinds, by_ids, cut):
        entries = [_entry(v, *_kind_of_entry(v)) for v in values]
        marks = _marks(*entries[: len(entries) - cut] if cut < len(entries) else entries)
        text = " ".join(pieces)
        ids = frozenset(e.id for e in entries[::2]) if by_ids else None
        wanted = Wanted(kinds, ids)
        asked = marks.find(text, wanted)
        monkeypatch.setattr(marks_module, "_READ_ALL", True)
        try:
            everything = marks.find(text, wanted)
        finally:
            monkeypatch.setattr(marks_module, "_READ_ALL", False)
        assert asked == everything

    check()


def test_a_kind_the_vault_holds_no_entry_of_is_read_nowhere(monkeypatch):
    """Asked for the digits of a phone or a card where no phone nor card is marked (an open project's step, its gate
    shut, beside a strict project's codes), ``find`` reads nothing of the text: neither the dictionary of digits nor
    the automata. Asked for them once a phone is marked, it finds it; the counts follow ``plus`` and ``minus``."""
    marks = _marks(_entry("AFT-8659-3438"), _entry("north bay 1204"), _entry("4500.05"))
    read: list[str] = []
    monkeypatch.setattr(Marks, "_candidates", lambda self, view: read.append(view) or [])
    digits = Wanted(frozenset({"digits"}), None)
    assert marks.find("AFT-8659-3438, north bay 1204 and 4500.05", digits) == []
    assert read == []
    assert not marks.holds({"digits"}) and marks.holds({"integer"})  # an amount's hit may be an integer by its token
    phone = _entry("+39 338 914 0233", "PHONE", EntityClass.PII)
    with_phone = marks.plus([_reading(phone)])
    assert with_phone.holds({"digits"}) and not with_phone.minus([phone.id]).holds({"digits"})
    monkeypatch.undo()
    assert _found(with_phone, "call 3389140233 now", digits) == [("3389140233", "digits", "+39 338 914 0233")]


def test_a_card_written_in_escapes_with_no_digit_of_its_own_may_hold_its_digits():
    """A text read for a phone's or a card's digits alone is passed over where it holds fewer than 10 digits and no
    escape (``may_hold_digits``): a card whose digits are written as Gujarati entities (`&#xaea;`) holds no digit of its
    own, and is found."""
    marks = _marks(_entry("4567 8945 6789 4567", "CREDIT_CARD", EntityClass.PII))
    text = "card " + "".join(f"&#x{0xAE6 + int(d):x};" for d in "4567894567894567")
    assert not any(c.isdigit() for c in text)
    assert marks_module.may_hold_digits(text)
    assert [kind for _, kind, _ in _found(marks, text, Wanted(frozenset({"digits"}), None))] == ["digits"]
    assert not marks_module.may_hold_digits("call 338 914 023 at noon")  # nine digits, no escape
    assert marks_module.may_hold_digits("call 338 914 0233 at noon")


# --- the tables, a base and what came since (0.19.0's Task 16C: the speed gate) -------------------------------------


def _tables(marks: Marks) -> tuple[object, ...]:
    """All a ``Marks`` holds but its automata, each table as one dict in its order."""
    return (
        list(marks._records.whole().items()),
        list(marks._digits.whole().items()),
        list(marks._words.whole().items()),
        {kind: count for kind, count in marks._kinds.items() if count},
        list(marks),
        len(marks),
        marks._pending,
        marks._stale,
        marks._dead,
        marks._lined,
        marks.bytes,
        sorted(term for part in marks._automata() for term in part.terms),
    )


def test_marks_beside_their_base_read_and_change_as_the_marks_made_whole():
    """``plus`` copies what came since a table's base alone (``_Layered``), ``compiled`` makes the tables whole: over
    random marks, readings made anew under their ids (another fake), entries gone and compiles, each ``Marks`` holds
    what the same steps hold where every ``plus`` makes its tables whole (``_OVERLAY_MOST`` below zero), in the same
    order, and finds the same hits in random texts, every kind asked and by the ids; ``held_of`` counts the ids ``kind``
    reads a kind of, ``held_in`` lists them."""
    from hypothesis import HealthCheck, example, given, settings
    from hypothesis import strategies as st

    step = st.one_of(
        st.tuples(st.just("plus"), st.lists(st.tuples(st.sampled_from(_VALUES), st.integers(0, 2)), max_size=5)),
        st.tuples(st.just("minus"), st.lists(st.sampled_from(_VALUES), max_size=3)),
        st.tuples(st.just("compiled"), st.just([])),
    )

    @settings(max_examples=300, deadline=None, derandomize=True, database=None,
              suppress_health_check=[HealthCheck.function_scoped_fixture])  # fmt: skip
    # A key of the base's that came again since: a code's digits, a phone's national number held before it.
    @example([("plus", [("+39 338 914 0233", 0)]), ("compiled", []), ("plus", [("ACC-3389140233", 0)])], 4096,
             [["ACC-3389140233"]], frozenset({"code"}))  # fmt: skip
    @given(
        st.lists(step, min_size=1, max_size=10),
        st.sampled_from([0, 2, 4096]),
        st.lists(st.lists(st.sampled_from(_PIECES), max_size=10), min_size=1, max_size=3),
        st.frozensets(st.sampled_from(_KINDS_ASKED), min_size=1),
    )
    def check(steps, most, texts, kinds):
        def entry(value: str, fake: int) -> Entity:
            return _entry(value, *_kind_of_entry(value), fake=f"fake-{fake}-{value}")

        def done(marks: Marks, what: str, args: list) -> Marks:
            if what == "plus":
                return marks.plus([found for value, fake in args if (found := marked(entry(value, fake))) is not None])
            if what == "minus":
                return marks.minus([entry(value, 0).id for value in args])
            return marks.compiled()

        layered, whole = Marks(), Marks()
        for what, args in steps:
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(marks_module, "_OVERLAY_MOST", most)
                layered = done(layered, what, args)
                patch.setattr(marks_module, "_OVERLAY_MOST", -1)
                whole = done(whole, what, args)
            assert not whole._records.more and not whole._digits.more and not whole._words.more
            assert _tables(layered) == _tables(whole)
            ids = frozenset(entry(value, 0).id for value in _VALUES)
            for pieces in texts:
                text = " ".join(pieces)
                for wanted in (Wanted(kinds, None), Wanted(kinds | {"other"}, ids)):
                    assert layered.find(text, wanted) == whole.find(text, wanted)
            for value in _VALUES:
                entity_id = entry(value, 0).id
                assert (layered.get(entity_id), layered.kind(entity_id), entity_id in layered) == (
                    whole.get(entity_id),
                    whole.kind(entity_id),
                    entity_id in whole,
                )
            asked = [entry(value, 0).id for value in _VALUES[::2]] + ["id:DATA:none"]
            counted = sum(1 for entity_id in asked if whole.kind(entity_id) is not None)
            assert layered.held_of(asked) == whole.held_of(asked) == counted
            held = [entity_id for entity_id in asked if whole.kind(entity_id) is not None]
            assert layered.held_in(asked) == whole.held_in(asked) == held

    check()


def test_a_plus_copies_what_came_since_the_compile_alone():
    """Marks of many entries, compiled: a ``plus`` of one more shares their tables (its own holds the one alone), and
    the next compile makes them one again, the marks before it unchanged; past ``_OVERLAY_MOST`` keys a ``plus`` makes
    them whole itself."""
    entries = [_entry(f"AFT-{i:04d}-{i * 7 % 9973:04d}") for i in range(3000)]
    held = Marks().plus(map(_reading, entries)).compiled()
    assert not held._records.more and len(held) == 3000
    one = held.plus([_reading(_entry("ORD-2291-7740"))])
    assert one._records.base is held._records.base and list(one._records.more) == ["id:DATA:ORD-2291-7740"]
    assert one._digits.base is held._digits.base and len(one._digits.more) == 1
    assert len(held) == 3000 and "id:DATA:ORD-2291-7740" not in held
    folded = one.compiled()
    assert not folded._records.more and not folded._digits.more and len(folded) == 3001
    assert one._records.more and held.compiled() is held  # what was made before is as it was
    many = held.plus(_reading(_entry(f"INV-{i:04d}-{i * 3 % 9973:04d}")) for i in range(marks_module._OVERLAY_MOST + 1))
    assert not many._records.more and len(many) == 3000 + marks_module._OVERLAY_MOST + 1
