"""An API key's vault on a server keeps the loose keys of its fakes and values (``vault_loose``, migration 020): each a
keyed hash under a label of its own family (a fake's full key, a fake's national number, a value's, a part of a
person's fake) with the print of its family (``prints.loose_prints``, ``part_print``) and the count of the change that
wrote it, written with its entry, retired when its fake leaves the entry (forgotten, or given anew), answered by key,
and made once for the entries kept before (``backfill_loose``). The keys are those the vault in memory reads
(``engine.vault``), and a reader of the database finds none of them in clear."""

import hashlib
import threading
import time
from dataclasses import replace

import pytest

from latet.engine.loose import LOOSE_VERSION, loose_key
from latet.engine.stored import StoredVault
from latet.engine.types import EntityClass
from latet.engine.vault import Entity
from latet.server import spaces
from latet.server import vault as vault_module
from latet.server.master import root_key
from latet.server.prints import loose_prints, part_print, print_key
from latet.server.vault import LooseRow, PgVaultStore

from ..conftest import ROOT_KEY
from ..waiting import until_async
from .support import listening

pytestmark = pytest.mark.server

OTHER_KEY = b"\x08" * 32
PHONE, PHONE_FAKE = "+39 333 1234567", "+39 347 555 1234"
FULL, NATIONAL = "393475551234", "3475551234"  # the fake's keys
VALUE_FULL, VALUE_NATIONAL = "393331234567", "3331234567"  # the value's
IBAN, IBAN_FAKE = "IT60X0542811101000000123456", "IT84W7093766632581800787511"
FAMILIES = ("fake-full", "fake-national", "value-full", "value-national", "fake-part")


def _entity(n: int, etype: str, value: str, fake: str, eclass: EntityClass = EntityClass.PII) -> Entity:
    return Entity(f"e{n:019d}", etype, eclass, value, fake, 0, time.time(), None)


def _phone(n: int = 1) -> Entity:
    return _entity(n, "PHONE", PHONE, PHONE_FAKE)


def _person(n: int, value: str, fake: str) -> Entity:
    return _entity(n, "PERSON", value, fake, EntityClass.NER)


def _rows(store: PgVaultStore) -> set[tuple[str | None, str, bytes, bytes | None, int]]:
    """Every row of ``vault_loose`` of the store's identity: its entry, kind, key, value's key and version."""
    with store.db.connection() as conn:
        found = conn.execute(
            "SELECT entity_id, kind, key, value_key, version FROM vault_loose WHERE identity_id = %s",
            (store.identity,),
        ).fetchall()
    return {
        (entity_id, kind, bytes(key), bytes(value) if value is not None else None, version)
        for entity_id, kind, key, value, version in found
    }


def _execute(store: PgVaultStore, query: str, *args) -> None:
    with store.db.connection() as conn:
        conn.execute(query, args)


@pytest.fixture
def store(server):
    key, _ = server.identities.add_key("Billing CI")
    return PgVaultStore(server.db, key.id, ROOT_KEY)


def test_rows_written_with_an_entry(store):
    """A phone written with its country code: its fake's full key and national number, its value's two, each fake row
    with the keyed hash of its value's full key. A phone written without one has its full keys alone (its national
    number is its full key), an IBAN its full keys, an address none."""
    phone, iban = _phone(1), _entity(2, "IBAN", IBAN, IBAN_FAKE)
    local = _entity(3, "PHONE", "333 7654321", "347 1112233")
    mail = _entity(4, "EMAIL", "laura.bianchi@nordest.it", "g.rossi@posta.it")
    for e in (phone, iban, local, mail):
        assert store.save_entity(e) is None
    h = store.loose_hash
    value, iban_value, local_value = (
        h(VALUE_FULL, "value-full"),
        h(loose_key(IBAN), "value-full"),
        h("3337654321", "value-full"),
    )
    assert _rows(store) == {
        (phone.id, "fake-full", h(FULL, "fake-full"), value, LOOSE_VERSION),
        (phone.id, "fake-national", h(NATIONAL, "fake-national"), value, LOOSE_VERSION),
        (phone.id, "value-full", value, None, LOOSE_VERSION),
        (phone.id, "value-national", h(VALUE_NATIONAL, "value-national"), None, LOOSE_VERSION),
        (iban.id, "fake-full", h(loose_key(IBAN_FAKE), "fake-full"), iban_value, LOOSE_VERSION),
        (iban.id, "value-full", iban_value, None, LOOSE_VERSION),
        (local.id, "fake-full", h("3471112233", "fake-full"), local_value, LOOSE_VERSION),
        (local.id, "value-full", local_value, None, LOOSE_VERSION),
    }


def test_a_key_without_a_digit_is_no_loose_key(store):
    """Ruling R30: a loose key holds a digit (``loose.may_be_key``), the vault in memory's rule too. A field typed as an
    IBAN whose value holds no digit, its fake drawn in its shape (letters alone): no row of either, but the one that
    says its keys are made (``_unkeyed``), so the vault's count stays whole; one whose fake holds digits (an IBAN's
    check digits) keeps its fake's key, with its value's key's hash, and no value row."""
    letters = _entity(
        1, "IBAN", "DEFERRED PAYMENT ACCOUNT HOLDER", "OOCGDNMF XJENVAX FPGMSVZ ZMIMEA", EntityClass.STRUCT
    )
    checked = _entity(2, "IBAN", "PENDING VERIFICATION", "PE40VEV YPMOCHTVGBEI", EntityClass.STRUCT)
    for e in (letters, checked):
        assert store.save_entity(e) is None
    h = store.loose_hash
    rows = _rows(store)
    (marker,) = [row for row in rows if row[0] == letters.id]
    assert marker[1] == "fake-part" and marker[2] != h(loose_key(letters.surrogate), "fake-part")
    assert {row for row in rows if row[0] == checked.id} == {
        (
            checked.id,
            "fake-full",
            h("pe40vevypmochtvgbei", "fake-full"),
            h("pendingverification", "value-full"),
            LOOSE_VERSION,
        )
    }
    assert store.loose_rows([loose_key(letters.surrogate), loose_key(letters.original)]) == {}
    assert store.loose_complete() and store.backfill_loose() == 0


def test_keys_are_those_the_vault_reads_in_memory(store, vault):
    """Every kind of loose key, as ``engine.vault`` makes it (its ``_loose`` index, Task 2): a phone written with `+`,
    with `00`, and without either; one kept as written in escapes, whose keys are its readings (`%20` is no `20` a
    model writes); an IBAN, a card, an id; the parts of persons' fakes."""
    made = [
        vault.intern("PHONE", EntityClass.PII, "+39 333 1234567"),
        vault.intern("PHONE", EntityClass.PII, "333 7654321"),
        vault.intern("PHONE", EntityClass.PII, "0039 06 1234567"),
        vault.intern("PHONE", EntityClass.PII, "333%201234567", reads="333 1234567"),
        vault.intern("IBAN", EntityClass.PII, IBAN),
        vault.intern("CREDIT_CARD", EntityClass.PII, "4111 1111 1111 1111"),
        vault.intern("US_SSN", EntityClass.PII, "123-45-6789"),
        vault.intern("PERSON", EntityClass.NER, "Giulia Martini"),
        vault.intern("PERSON", EntityClass.NER, "Wang Li"),
        vault.intern("EMAIL", EntityClass.PII, "laura.bianchi@nordest.it"),
    ]
    for e in made:
        assert store.save_entity(e) is None
    index = vault._loose()
    found = store.loose_rows([*index.fakes, *index.values])
    fakes = 0
    for key, claims in index.fakes.items():
        rows = [row for row in found[key] if row.kind.startswith("fake-")]
        assert sorted((row.entity_id, row.kind) for row in rows) == sorted(
            (e.id, f"fake-{kind}") for e, kind, _ in claims
        )
        own = {e.id: value for e, _, value in claims}
        assert all(row.value_hash == store.loose_hash(own[str(row.entity_id)], "value-full") for row in rows)
        fakes += len(rows)
    values = [[row for row in found[key] if row.kind.startswith("value-")] for key in index.values]
    assert all(values)
    escaped = made[3]
    assert "333201234567" not in index.values and store.loose_rows([loose_key(escaped.original)]) == {}
    # No row the vault in memory does not read: each fake row and each value row is one a key of it finds.
    kinds = [kind for _, kind, *_ in _rows(store)]
    assert sum(kind.startswith("fake-") and kind != "fake-part" for kind in kinds) == fakes
    assert sum(kind.startswith("value-") for kind in kinds) == sum(map(len, values))
    assert store.part_words(index.parts | {"giulia", "martini", "laura"}) == index.parts
    assert sum(kind == "fake-part" for kind in kinds) == len(index.parts)


def test_rows_of_a_person_are_its_fake_parts(store):
    """A person's fake's words of 3 letters or more, casefolded, each a row of its own; none of its value. A fake with
    no such word (`Li Wu`) has one row that no word finds, so that the backfill does not read it again."""
    person, short = _person(1, "Giulia Martini", "Luca De Ferri"), _person(2, "Wang Fang", "Li Wu")
    assert store.save_entity(person) is None and store.save_entity(short) is None
    h = store.loose_hash
    rows = _rows(store)
    assert {row for row in rows if row[0] == person.id} == {
        (person.id, "fake-part", h("luca", "fake-part"), None, LOOSE_VERSION),
        (person.id, "fake-part", h("ferri", "fake-part"), None, LOOSE_VERSION),
    }
    (marker,) = [row for row in rows if row[0] == short.id]
    assert marker[1] == "fake-part" and marker[2] not in {h(word, "fake-part") for word in ("li", "wu", "", "liwu")}
    asked = ["Luca", "FERRI", "luca", "De", "de", "Giulia", "martini", "ferr", "Li", "Wu", ""]
    assert store.part_words(asked) == {"Luca", "FERRI", "luca"}
    assert store.loose_rows(["luca", "ferri"]) == {}  # a part is no loose key
    assert store.backfill_loose() == 0


def test_loose_rows_answer_by_key(store, server):
    """Each key asked, by the rows that name it: two entries of one value in two layouts share their fake's keys, with
    one value's hash; a key nobody has is not answered. Another key's vault, with the same root key, finds nothing."""
    phone, twin = _phone(1), _entity(2, "PHONE", "+393331234567", "+393475551234")
    assert store.save_entity(phone) is None and store.save_entity(twin) is None
    value = store.loose_hash(VALUE_FULL, "value-full")
    assert store.loose_rows([FULL, NATIONAL, VALUE_FULL, VALUE_NATIONAL, "393209876543", FULL]) == {
        FULL: [LooseRow(phone.id, "fake-full", value), LooseRow(twin.id, "fake-full", value)],
        NATIONAL: [LooseRow(phone.id, "fake-national", value), LooseRow(twin.id, "fake-national", value)],
        VALUE_FULL: [LooseRow(phone.id, "value-full", None), LooseRow(twin.id, "value-full", None)],
        VALUE_NATIONAL: [LooseRow(phone.id, "value-national", None), LooseRow(twin.id, "value-national", None)],
    }
    assert store.loose_rows([]) == {} and store.part_words([]) == set()
    other, _ = server.identities.add_key("Support bot")
    assert PgVaultStore(server.db, other.id, ROOT_KEY).loose_rows([FULL, VALUE_FULL]) == {}
    # Each family under a label of its own: one key's five hashes differ.
    assert len({store.loose_hash(FULL, family) for family in FAMILIES}) == len(FAMILIES)
    with pytest.raises(ValueError, match="kind"):
        store.loose_hash(FULL, "retired-full")


def test_loose_rows_are_written_in_the_entrys_transaction(store, server):
    """A value a call keeps together (``together``) has its rows in the call's transaction: its own lookups find them,
    another connection's do not, and none are left when it rolls back."""
    together = store.together()
    try:
        assert store.save_entity(_phone(1)) is None
        assert FULL in store.loose_rows([FULL])
        assert PgVaultStore(server.db, store.identity, ROOT_KEY).loose_rows([FULL]) == {}
    finally:
        together.rollback()
    assert store.loose_rows([FULL]) == {} and _rows(store) == set()


def test_forget_retires_fake_keys(store):
    """A forgotten fake's keys stay, of no entry (`retired-full`, `retired-national`, its fake row's hash and version),
    its value's go with the entry. Two entries of one value in two layouts, forgotten, retire their shared keys once.
    A forget of values by themselves retires theirs as a forget of an entry does. A person's parts go with it, none
    retired."""
    phone, twin = _phone(1), _entity(2, "PHONE", "+393331234567", "+393475551234")
    person, iban = _person(3, "Giulia Martini", "Luca De Ferri"), _entity(4, "IBAN", IBAN, IBAN_FAKE)
    for e in (phone, twin, person, iban):
        assert store.save_entity(e) is None
    assert store.forget_values([IBAN]).ids == [iban.id]
    assert store.loose_rows([loose_key(IBAN_FAKE), loose_key(IBAN)]) == {
        loose_key(IBAN_FAKE): [LooseRow(None, "retired-full", None)]
    }
    _execute(store, "DELETE FROM vault_loose WHERE identity_id = %s AND entity_id IS NULL", store.identity)
    value = store.loose_hash(VALUE_FULL, "value-full")
    store.forget_entity(phone.id)
    assert store.loose_rows([FULL, NATIONAL, VALUE_FULL]) == {
        FULL: [LooseRow(twin.id, "fake-full", value), LooseRow(None, "retired-full", None)],
        NATIONAL: [LooseRow(twin.id, "fake-national", value), LooseRow(None, "retired-national", None)],
        VALUE_FULL: [LooseRow(twin.id, "value-full", None)],
    }
    assert store.forget_values([twin.original]).ids == [twin.id]
    assert store.loose_rows([FULL, NATIONAL, VALUE_FULL, VALUE_NATIONAL]) == {
        FULL: [LooseRow(None, "retired-full", None)],
        NATIONAL: [LooseRow(None, "retired-national", None)],
    }
    h = store.loose_hash
    assert {row for row in _rows(store) if row[0] is None} == {
        (None, "retired-full", h(FULL, "fake-full"), None, LOOSE_VERSION),
        (None, "retired-national", h(NATIONAL, "fake-national"), None, LOOSE_VERSION),
    }
    # Retired once more (a forget of what has no row left): nothing changes.
    store.forget_entity(phone.id)
    assert len(_rows(store)) == 4
    store.forget_entity(person.id)
    assert store.part_words(["luca", "ferri"]) == set() and len(_rows(store)) == 2


def _waiting_to_hold(store: PgVaultStore, seconds: float = 10.0) -> None:
    """Until a statement that holds an entry for its forget (``... FOR UPDATE``) waits on a lock."""
    query = (
        "SELECT COUNT(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"
        " AND state = 'active' AND query LIKE %s"
    )
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        with store.db.connection() as conn:
            row = conn.execute(query, ("%FROM vault_entities%FOR UPDATE%",)).fetchone()
        if row is not None and row[0]:
            return
        time.sleep(0.02)
    raise AssertionError("no forget waited to hold its entry")


def test_a_forget_waits_for_rows_written_meanwhile_and_retires_them(store, monkeypatch):
    """Review fix 1: a forget of an entry whose rows a backfill is writing (its part held FOR SHARE, the rows not yet
    committed) holds the entry first (FOR UPDATE), so that it waits for them and retires them, where it would have
    retired none it could not see and its entry's cascade would then have deleted them unretired."""
    phone = _phone(1)
    assert store.save_entity(phone) is None
    _execute(store, "DELETE FROM vault_loose WHERE identity_id = %s", store.identity)
    args, forgets = PgVaultStore._loose_args, []

    def meanwhile(self, rows):
        if not forgets:  # inside the backfill's transaction, its part held
            other = PgVaultStore(store.db, store.identity, ROOT_KEY)
            forgets.append(threading.Thread(target=other.forget_entity, args=(phone.id,)))
            forgets[0].start()
            _waiting_to_hold(store)
        return args(self, rows)

    monkeypatch.setattr(PgVaultStore, "_loose_args", meanwhile)
    store.backfill_loose()
    forgets[0].join(30)
    assert not forgets[0].is_alive()
    assert store.load_entity(phone.id) is None
    assert store.loose_rows([FULL, NATIONAL, VALUE_FULL, VALUE_NATIONAL]) == {
        FULL: [LooseRow(None, "retired-full", None)],
        NATIONAL: [LooseRow(None, "retired-national", None)],
    }


def test_a_forget_retires_the_keys_of_an_entry_without_rows(store):
    """Review fix 2: an entry with no row of its fake's keys (kept before the table was, the backfill not run on it
    yet, or by an instance of an older Latet) has them retired all the same when it is forgotten, by itself or by its
    value, as its entry makes them; one that does not open is forgotten with none retired."""
    phone, iban = _phone(1), _entity(2, "IBAN", IBAN, IBAN_FAKE)
    unread = _entity(3, "PHONE", "+39 320 7654321", "+39 351 2223344")
    for e in (phone, iban):
        assert store.save_entity(e) is None
    assert PgVaultStore(store.db, store.identity, OTHER_KEY).save_entity(unread) is None
    _execute(store, "DELETE FROM vault_loose WHERE identity_id = %s", store.identity)
    store.forget_entity(phone.id)
    assert store.loose_rows([FULL, NATIONAL, VALUE_FULL]) == {
        FULL: [LooseRow(None, "retired-full", None)],
        NATIONAL: [LooseRow(None, "retired-national", None)],
    }
    assert store.forget_values([IBAN]).ids == [iban.id]
    assert store.loose_rows([loose_key(IBAN_FAKE)]) == {loose_key(IBAN_FAKE): [LooseRow(None, "retired-full", None)]}
    store.forget_entity(unread.id)
    assert store.load_entity(unread.id) is None and store.loose_rows(["393512223344", "3512223344"]) == {}
    assert {row[1] for row in _rows(store)} == {"retired-full", "retired-national"} and len(_rows(store)) == 3


def test_replace_fake_retires_the_old_keys(store):
    """A fake given anew: the old one's keys retired, the new one's written, the value's kept. A person's new fake's
    parts take the old one's place, none retired. An entry kept before its rows were retires its old fake's keys all
    the same, and gets its rows whole. A new fake that shares a key with the old one (one value's digits in another
    layout) keeps it its own, as the vault in memory keeps it."""
    phone = _phone(1)
    assert store.save_entity(phone) is None
    drawn = replace(phone, surrogate="+39 348 999 0001", counter=1)
    assert store.replace_fake(phone, drawn) is None
    value = store.loose_hash(VALUE_FULL, "value-full")
    assert store.loose_rows([FULL, NATIONAL, "393489990001", "3489990001", VALUE_FULL]) == {
        FULL: [LooseRow(None, "retired-full", None)],
        NATIONAL: [LooseRow(None, "retired-national", None)],
        "393489990001": [LooseRow(phone.id, "fake-full", value)],
        "3489990001": [LooseRow(phone.id, "fake-national", value)],
        VALUE_FULL: [LooseRow(phone.id, "value-full", None)],
    }
    assert sum(row[0] == phone.id for row in _rows(store)) == 4

    person = _person(2, "Giulia Martini", "Luca De Ferri")
    assert store.save_entity(person) is None
    assert store.replace_fake(person, replace(person, surrogate="Marco Galli", counter=1)) is None
    assert store.part_words(["luca", "ferri", "marco", "galli"]) == {"marco", "galli"}
    assert not any(row[0] is None and row[2] == store.loose_hash("luca", "fake-part") for row in _rows(store))

    iban = _entity(3, "IBAN", IBAN, IBAN_FAKE)
    assert store.save_entity(iban) is None
    _execute(store, "DELETE FROM vault_loose WHERE identity_id = %s AND entity_id = %s", store.identity, iban.id)
    new_iban = "IT02L1234512345123456789012"
    assert store.replace_fake(iban, replace(iban, surrogate=new_iban, counter=1)) is None
    iban_value = store.loose_hash(loose_key(IBAN), "value-full")
    assert store.loose_rows([loose_key(IBAN_FAKE), loose_key(new_iban), loose_key(IBAN)]) == {
        loose_key(IBAN_FAKE): [LooseRow(None, "retired-full", None)],
        loose_key(new_iban): [LooseRow(iban.id, "fake-full", iban_value)],
        loose_key(IBAN): [LooseRow(iban.id, "value-full", None)],
    }

    card = _entity(4, "CREDIT_CARD", "4111 1111 1111 1111", "4022 5841 1017 2854")
    assert store.save_entity(card) is None
    assert store.replace_fake(card, replace(card, surrogate="4022-5841-1017-2854", counter=1)) is None
    card_value = store.loose_hash("4111111111111111", "value-full")
    assert store.loose_rows(["4022584110172854"]) == {"4022584110172854": [LooseRow(card.id, "fake-full", card_value)]}


def test_backfill_writes_rows_of_old_entries(store, monkeypatch):
    """The entries kept before their rows were (the rows deleted) get them, a part at a time, as they would have been
    written: how many got a key; once (a second run makes none). Rows of an older version are made again; a retired
    row of one stays as it is. An entry that does not open is counted and gets the row that no lookup finds (Ruling
    R22), so that the vault's count says its keys are all made and no later build reads it again."""
    kept = [
        _phone(1),
        _entity(2, "IBAN", IBAN, IBAN_FAKE),
        _person(3, "Giulia Martini", "Luca De Ferri"),
        _person(4, "Wang Fang", "Li Wu"),
        _entity(5, "EMAIL", "laura.bianchi@nordest.it", "g.rossi@posta.it"),
        _entity(6, "CREDIT_CARD", "4111 1111 1111 1111", "4022 5841 1017 2854"),
    ]
    for e in kept:
        assert store.save_entity(e) is None
    written = _rows(store)
    _execute(store, "DELETE FROM vault_loose WHERE identity_id = %s", store.identity)
    monkeypatch.setattr(vault_module, "ROWS_AT_ONCE", 2)
    assert store.backfill_loose() == 4  # the phone, the IBAN, the person with parts, the card
    assert _rows(store) == written
    assert store.backfill_loose() == 0 and _rows(store) == written

    store.forget_entity(kept[5].id)  # a retired row, then the rows made by an older version
    _execute(store, "UPDATE vault_loose SET version = 0 WHERE identity_id = %s", store.identity)
    assert store.backfill_loose() == 3
    now = _rows(store)
    assert {row for row in now if row[0] is not None} == {row for row in written if row[0] != kept[5].id}
    assert [row[4] for row in now if row[0] is None] == [0]  # the card's retired key, as it was

    other = _entity(7, "PHONE", "+39 320 7654321", "+39 351 2223344")
    assert PgVaultStore(store.db, store.identity, OTHER_KEY).save_entity(other) is None
    _execute(store, "DELETE FROM vault_loose WHERE identity_id = %s AND entity_id = %s", store.identity, other.id)
    assert not store.loose_complete()
    assert store.backfill_loose() == 0 and store.unreadable == 1
    assert [row[1] for row in _rows(store) if row[0] == other.id] == ["fake-part"]  # found by no key nor word
    assert store.loose_complete() and store.loose_ready
    read = []
    monkeypatch.setattr(store, "_opened", lambda row: read.append(row[0]) or PgVaultStore._opened(store, row))
    assert store.backfill_loose() == 0 and read == []


def test_backfill_leaves_a_fake_given_anew_meanwhile(store, monkeypatch):
    """An entry whose fake is given anew between the reading of its part and the writing of its rows is left to the
    change, which wrote its rows: the old fake's keys retired, the new one's live."""
    phone = _phone(1)
    assert store.save_entity(phone) is None
    _execute(store, "DELETE FROM vault_loose WHERE identity_id = %s", store.identity)
    drawn = replace(phone, surrogate="+39 348 999 0001", counter=1)
    made, given = PgVaultStore._loose_of, []

    def meanwhile(self, e):
        if e.surrogate == PHONE_FAKE and not given:  # once: the change reads the old fake's keys too
            given.append(drawn)
            assert PgVaultStore(store.db, store.identity, ROOT_KEY).replace_fake(phone, drawn) is None
        return made(self, e)

    monkeypatch.setattr(PgVaultStore, "_loose_of", meanwhile)
    assert store.backfill_loose() == 0 and given == [drawn]
    value = store.loose_hash(VALUE_FULL, "value-full")
    assert store.loose_rows([FULL, "393489990001", VALUE_FULL]) == {
        FULL: [LooseRow(None, "retired-full", None)],
        "393489990001": [LooseRow(phone.id, "fake-full", value)],
        VALUE_FULL: [LooseRow(phone.id, "value-full", None)],
    }


def test_a_database_reader_sees_no_key(store):
    """What the table holds is keyed hashes and keyed prints alone: no key in clear, nor its plain SHA-256, nor a print
    made without the identity's key."""
    for e in (_phone(1), _entity(2, "IBAN", IBAN, IBAN_FAKE), _person(3, "Giulia Martini", "Luca De Ferri")):
        assert store.save_entity(e) is None
    plain = [FULL, NATIONAL, VALUE_FULL, VALUE_NATIONAL, loose_key(IBAN), loose_key(IBAN_FAKE), "luca", "ferri"]
    with store.db.connection() as conn:
        rows = conn.execute("SELECT * FROM vault_loose WHERE identity_id = %s", (store.identity,))
        assert rows.description is not None
        columns = [column.name for column in rows.description]
        found = rows.fetchall()
    stored = [bytes(value) for row in found for value in row if isinstance(value, bytes | memoryview)]
    printed = {row[columns.index("print")] for row in found}
    assert columns == ["identity_id", "entity_id", "kind", "key", "value_key", "version", "print", "counted"]
    assert stored and len(printed) == len(found)
    for key in plain:
        for form in (key.encode(), key.upper().encode(), hashlib.sha256(key.encode()).digest()):
            assert not any(form in value for value in stored)
        assert not printed & {*loose_prints(b"", key), part_print(b"", key)}  # unkeyed, as anyone could make them


def _printed(store: PgVaultStore) -> set[tuple[str | None, str, bytes, int, int]]:
    """Every row of ``vault_loose`` of the store's identity: its entry, kind, key, print and count."""
    with store.db.connection() as conn:
        found = conn.execute(
            "SELECT entity_id, kind, key, print, counted FROM vault_loose WHERE identity_id = %s", (store.identity,)
        ).fetchall()
    return {(entity_id, kind, bytes(key), printed, counted) for entity_id, kind, key, printed, counted in found}


def test_each_row_keeps_the_print_of_its_family(store):
    """Each row keeps one print of its key (``prints.loose_prints``, under the key of the words' prints): the slot of
    its family (a fake's full key and national number, a value's two), a word of a person's fake one of its own
    (``part_print``), a retired key its fake row's; and the count of the change that wrote it (``counted``), as a word
    row has, by which another instance's index catches up. The row of an entry with no key has a print no word gives."""
    key = print_key(ROOT_KEY)
    phone, person, short = _phone(1), _person(2, "Giulia Martini", "Luca De Ferri"), _person(3, "Wang Fang", "Li Wu")
    for e in (phone, person, short):
        assert store.save_entity(e) is None  # counts 1, 2 and 3
    h = store.loose_hash
    rows = _printed(store)
    full, national = loose_prints(key, FULL), loose_prints(key, NATIONAL)
    value, value_national = loose_prints(key, VALUE_FULL), loose_prints(key, VALUE_NATIONAL)
    assert {row for row in rows if row[0] == phone.id} == {
        (phone.id, "fake-full", h(FULL, "fake-full"), full[0], 1),
        (phone.id, "fake-national", h(NATIONAL, "fake-national"), national[1], 1),
        (phone.id, "value-full", h(VALUE_FULL, "value-full"), value[2], 1),
        (phone.id, "value-national", h(VALUE_NATIONAL, "value-national"), value_national[3], 1),
    }
    assert {row for row in rows if row[0] == person.id} == {
        (person.id, "fake-part", h("luca", "fake-part"), part_print(key, "luca"), 2),
        (person.id, "fake-part", h("ferri", "fake-part"), part_print(key, "ferri"), 2),
    }
    (marker,) = [row for row in rows if row[0] == short.id]
    assert marker[4] == 3 and marker[3] not in {part_print(key, word) for word in ("li", "wu", "liwu", "")}
    store.forget_entity(phone.id)  # count 4
    assert {row for row in _printed(store) if row[0] is None} == {
        (None, "retired-full", h(FULL, "fake-full"), full[0], 4),
        (None, "retired-national", h(NATIONAL, "fake-national"), national[1], 4),
    }


def test_retired_strings_are_the_fakes_retired_as_written(store):
    """The runs that are, as written, a fake the vault retired (``vault_strings``' role `retired`): one forgotten, one
    given anew. A live fake, a value, another layout of a retired fake are none."""
    phone, iban = _phone(1), _entity(2, "IBAN", IBAN, IBAN_FAKE)
    assert store.save_entity(phone) is None and store.save_entity(iban) is None
    store.forget_entity(phone.id)
    assert store.replace_fake(iban, replace(iban, surrogate="IT02L1234512345123456789012", counter=1)) is None
    runs = [PHONE_FAKE, "+39 3475551234", PHONE, IBAN_FAKE, "IT02L1234512345123456789012", IBAN, "anything"]
    assert store.retired_strings(runs) == {PHONE_FAKE, IBAN_FAKE}
    assert store.retired_strings([]) == set()


def test_a_vaults_loose_keys_are_judged_by_a_count_and_never_walked_at_its_build(store, server, monkeypatch):
    """Review fix 4 (Ruling R22): whether a vault's loose keys are all made is one count (``loose_complete``: its
    entries of a loose kind or persons against those with a row of the current version), as ``backfill_words`` judges
    its words. A complete vault's build reads no entry for them, nor does the fills' job (``spaces._make_loose``); an
    incomplete one's build walks nothing either, and says its keys not ready (``loose_ready``) until the fills' job has
    made them, in the background."""
    from latet.runtime import NewValues, _key_vault

    phone = _phone(1)
    kept = [phone, _person(2, "Giulia Martini", "Luca De Ferri"), _person(3, "Wang Fang", "Li Wu")]
    for e in [*kept, _entity(4, "EMAIL", "laura.bianchi@nordest.it", "g.rossi@posta.it")]:
        assert store.save_entity(e) is None
    assert not store.loose_ready  # not judged yet
    with monkeypatch.context() as walkless:
        walkless.setattr(vault_module, "_LOOSELESS", "SELECT 1 / 0")  # the walk: it fails, should it run
        _key_vault(ROOT_KEY, store, NewValues(store), 100, 10, 0)
        assert store.loose_ready
        assert spaces._make_loose(store, server.bus) == 0
        _execute(store, "DELETE FROM vault_loose WHERE identity_id = %s AND entity_id = %s", store.identity, phone.id)
        fresh = PgVaultStore(server.db, store.identity, ROOT_KEY)
        _key_vault(ROOT_KEY, fresh, NewValues(fresh), 100, 10, 0)
        assert not fresh.loose_ready and fresh.loose_rows([FULL]) == {}
    assert spaces._make_loose(fresh, server.bus) == 1
    assert fresh.loose_ready and FULL in fresh.loose_rows([FULL])


async def test_a_spaces_loose_keys_are_made_by_the_fills(server):
    """Review fix 3 (Ruling R21): an API key's space and a person's whose words are all made (its vault on its store,
    ``runtime._person_vault``), each kept before its loose keys were, get them from the fills' thread once the space
    is open, on a lease of their own (``loose:<identity>``), never at the build."""
    person, _ = server.identities.add_person("Ada Lovelace")
    key, _ = server.identities.add_key("Billing CI")
    for identity in (person, key):
        writer = PgVaultStore(server.db, identity.id, root_key(server.db, server.master, identity.id))
        assert writer.save_entity(_phone(1)) is None
        _execute(writer, "DELETE FROM vault_loose WHERE identity_id = %s", identity.id)
    async with listening(server):
        for identity in (person, key):
            runtime = await server.spaces.runtime(identity)
            assert isinstance(runtime.built.vault, StoredVault)
            found = runtime.store
            await until_async(lambda found=found: found.loose_ready, seconds=15)
            assert FULL in found.loose_rows([FULL])


# --- an API key's vault asks the table (Task 7) ------------------------------------------------------------------------


def _regrouped(phone: str) -> str:
    """A phone's letters and digits written with `+` and dashes: one of its fake's loose keys in another layout."""
    digits = loose_key(phone)
    return f"+{digits[:2]} {digits[2:5]}-{digits[5:8]}-{digits[8:]}"


def test_a_new_fake_avoids_a_retired_loose_key(store, monkeypatch):
    """A fake drawn by a vault made after a forget (another instance's, whose memory never held the forgotten fake) is
    never one that shares a loose key with it, nor with another value's fake or a value, as ``vault_loose`` says: a
    model that regrouped it would bring back the value that took the number later."""
    store.loose_complete()
    keeper = StoredVault(ROOT_KEY, store)
    gone = keeper.intern("PHONE", EntityClass.PII, PHONE)
    kept = keeper.intern("PHONE", EntityClass.PII, "+39 320 1112233")
    store.forget_entity(gone.id)
    vault = StoredVault(ROOT_KEY, store, working=0, held_at_most=0)
    assert not vault._retired_loose
    for n, candidate in enumerate([_regrouped(gone.surrogate), _regrouped(kept.surrogate), _regrouped(kept.original)]):
        assert candidate != gone.surrogate  # as written, a string no store refuses: its loose key is what is taken
        drawn = [(0, candidate), (1, f"+39 320 98765{n:02d}")]
        monkeypatch.setattr(vault, "_draws", lambda *args, drawn=drawn: iter(drawn))
        assert vault.intern("PHONE", EntityClass.PII, f"+39 351 12345{n:02d}").surrogate == drawn[1][1]


def test_a_servers_vault_restores_a_regrouped_fake_from_the_table(store):
    """An IBAN's fake the store alone holds, regrouped by a model, restored loosely in the model's layout within an
    unmask's call (``prefetch_fakes``, ``Engine.unmask_checked``); a vault whose loose keys are not all made yet
    (``loose_ready``) restores none, and says the text not checked."""
    from latet.config import Config
    from latet.engine.build import build_masker
    from latet.engine.guard import Place
    from latet.engine.pipeline import Engine

    store.loose_complete()
    keeper = StoredVault(ROOT_KEY, store)
    iban = keeper.intern("IBAN", EntityClass.PII, "IT60 X054 2811 1010 0000 0123 456")
    vault = StoredVault(ROOT_KEY, store, working=0, held_at_most=0)
    masker, _ = build_masker(Config(profile="balanced", ner="off"), vault)
    engine = Engine(vault, masker)
    compact = iban.surrogate.replace(" ", "")
    text = f"IBAN: {compact}."
    with vault.holding():
        vault.prefetch([text])
        vault.prefetch_fakes([text])
        done = engine.unmask_checked(text)
    assert (done.text, done.loose, done.unrestored) == (f"IBAN: {loose_key(iban.original).upper()}.", 1, [])
    store.loose_ready = False
    with vault.holding():
        vault.prefetch([text])
        vault.prefetch_fakes([text])
        done = engine.unmask_checked(text)
    start = text.index(compact)
    assert (done.text, done.loose) == (text, 0)
    assert done.unrestored == [
        Place("", "", 0, len(text), "not-checked"),
        Place("IBAN", "PII", start, start + len(compact), "ambiguous"),
    ]


def test_a_persons_vault_reads_a_cards_fake_by_its_digits_from_its_store(server):
    """The final check of a request lets a model's call's number through where it is a card's or a phone's fake of the
    vault written as its digits alone (``mediate._fakes_digits``, the coordinator's amendment of Task 11's fix round
    1): on a person's vault that holds none of its values in memory, read from its store's loose keys in one call; a
    card it does not know, and the value's own digits, are none; and none is while its loose keys are not all made."""
    from latet.gateway.mediate import _fakes_digits

    person, _ = server.identities.add_person("Emily Carter")
    store = PgVaultStore(server.db, person.id, ROOT_KEY)
    store.loose_complete()
    card = StoredVault(ROOT_KEY, store).intern("CREDIT_CARD", EntityClass.PII, "4539 1488 0343 6467")
    fake = loose_key(card.surrogate)
    assert store.loose_complete()
    vault = StoredVault(ROOT_KEY, store, working=0, held_at_most=0)
    assert vault.in_memory(card.id) is None  # its store alone holds it
    texts = [fake, f"{fake}.0", "4111111111111111", "4539148803436467", "2"]
    assert _fakes_digits(vault, texts) == {fake, f"{fake}.0"}
    store.loose_ready = False
    assert _fakes_digits(vault, texts) == set()
