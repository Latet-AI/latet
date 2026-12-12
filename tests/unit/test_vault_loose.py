"""What a vault answers of a loose key (a fake's letters and digits in order, a phone's national number): whose fake it
is, whether it is a value's or a forgotten fake's, and which words are parts of a person's fake; and the fakes it
draws, which never share a loose key with another value's fake, a value or a forgotten fake."""

from dataclasses import replace

import pytest

from latet.config import Config
from latet.engine.build import build
from latet.engine.detectors.pii import DEFAULT_PHONE_REGIONS
from latet.engine.loose import NO_CLAIMS, loose_key, national_key
from latet.engine.types import EntityClass
from latet.engine.vault import Entity, EntryGone, MaskingError, Vault, fake_reading

from ..conftest import ROOT_KEY

FREE = "+39 320 9876543"  # a fake no value of these tests has, nor shares a loose key with


def _draws(vault, monkeypatch, *candidates: str) -> None:
    """The vault's next value drawn as ``candidates``, in order: the fakes it tries."""
    monkeypatch.setattr(vault, "_draws", lambda *args: iter(enumerate(candidates)))


def test_claims_of_a_fake_by_full_and_national_key(vault):
    e = vault.intern("PHONE", EntityClass.PII, "+39 333 1234567")
    assert vault.loose_claims(loose_key(e.surrogate)).fakes == ((e, "full"),)
    assert vault.loose_claims(national_key(e.surrogate, ["IT"])).fakes == ((e, "national"),)


def test_a_value_key_is_taken(vault):
    e = vault.intern("PHONE", EntityClass.PII, "+39 333 1234567")
    assert vault.loose_claims(loose_key(e.original)).value_taken
    assert vault.loose_claims("3331234567").value_taken  # its national number
    assert not vault.loose_claims(loose_key(e.surrogate)).value_taken


def test_one_value_in_two_layouts_shares_its_digits(vault):
    a = vault.intern("PHONE", EntityClass.PII, "333 123 4567")
    b = vault.intern("PHONE", EntityClass.PII, "3331234567")
    assert loose_key(a.surrogate) == loose_key(b.surrogate)  # today's seed, kept: not refused as a collision
    assert vault.loose_claims(loose_key(a.surrogate)).fakes == ((a, "full"), (b, "full"))


def test_a_new_fake_avoids_another_values_loose_key(vault, monkeypatch):
    first = vault.intern("PHONE", EntityClass.PII, "+39 333 1234567")
    digits = loose_key(first.surrogate)
    regrouped = f"+{digits[:2]} {digits[2:5]}-{digits[5:8]}-{digits[8:]}"  # first's fake in another layout
    assert regrouped != first.surrogate and not vault._taken(regrouped)
    _draws(vault, monkeypatch, regrouped, FREE)
    second = vault.intern("PHONE", EntityClass.PII, "+39 320 7654321")
    assert second.surrogate == FREE
    assert loose_key(second.surrogate) != loose_key(first.surrogate)


def test_a_new_fake_avoids_another_fakes_national_number(vault, monkeypatch):
    first = vault.intern("PHONE", EntityClass.PII, "+39 333 1234567")
    national = national_key(first.surrogate, ["IT"])
    assert national is not None
    _draws(vault, monkeypatch, f"{national[:3]} {national[3:]}", FREE)  # written without its country code
    assert vault.intern("PHONE", EntityClass.PII, "320 7654321").surrogate == FREE


def test_a_new_fake_avoids_a_values_digits(vault, monkeypatch):
    vault.intern("PHONE", EntityClass.PII, "+39 333 1234567")
    # The value's digits in another layout, and its national number: a model writing either reads a real number.
    _draws(vault, monkeypatch, "+39 333-123-4567", "333 123 4567", FREE)
    assert vault.intern("PHONE", EntityClass.PII, "+39 320 7654321").surrogate == FREE


def test_a_new_fake_avoids_its_own_values_digits(vault, monkeypatch):
    _draws(vault, monkeypatch, "+39 333-123-4567", FREE)
    assert vault.intern("PHONE", EntityClass.PII, "+39 333 1234567").surrogate == FREE


def test_forget_retires_loose_keys(vault):
    e = vault.intern("PHONE", EntityClass.PII, "+39 333 1234567")
    vault.forget(e.id)
    assert vault.loose_claims(loose_key(e.surrogate)).retired
    assert vault.loose_claims(loose_key(e.surrogate)).fakes == ()
    assert vault.loose_claims(national_key(e.surrogate, ["IT"])).retired
    assert not vault.loose_claims(loose_key(e.original)).value_taken  # a value forgotten is no value it knows


def test_a_new_fake_avoids_a_forgotten_fakes_loose_key(vault, monkeypatch):
    gone = vault.intern("PHONE", EntityClass.PII, "+39 333 1234567")
    vault.forget(gone.id)
    assert not vault._taken(gone.surrogate)  # its string is free again in memory, its loose keys are not
    _draws(vault, monkeypatch, gone.surrogate, FREE)
    assert vault.intern("PHONE", EntityClass.PII, "+39 320 7654321").surrogate == FREE


def test_an_emptied_vault_started_afresh_gives_a_value_met_again_its_first_fake(vault):
    """The tutorial's Start over (its vault, history and conversation emptied): the same value gets the same fake, as
    the chapters' texts say; a forget alone gives it another."""
    first = vault.intern("PHONE", EntityClass.PII, "+39 333 1234567")
    vault.forget(first.id)
    again = vault.intern("PHONE", EntityClass.PII, "+39 333 1234567")
    assert loose_key(again.surrogate) != loose_key(first.surrogate)  # its old fake's keys are retired
    with pytest.raises(MaskingError, match="still holds values"):
        vault.start_afresh()  # a value is still there: nothing let go
    assert vault.loose_claims(loose_key(first.surrogate)).retired
    vault.forget(again.id)
    vault.start_afresh()
    assert not vault.loose_claims(loose_key(first.surrogate)).retired
    assert vault.intern("PHONE", EntityClass.PII, "+39 333 1234567").surrogate == first.surrogate


def test_fake_part(vault):
    e = vault.intern("PERSON", EntityClass.NER, "Mario Rossi")
    first, last = e.surrogate.split()[0], e.surrogate.split()[-1]
    assert vault.fake_part(first.lower()) and vault.fake_part(last.upper())
    assert not vault.fake_part("Mario")


def test_kinds_of_no_loose_key_claim_none(vault):
    for etype, eclass, value in (
        ("PERSON", EntityClass.NER, "Mario Rossi"),
        ("EMAIL", EntityClass.PII, "mario.rossi@example.org"),
        ("PASSWORD", EntityClass.SECRET, "hunter2hunter2"),
    ):
        e = vault.intern(etype, eclass, value)
        assert vault.loose_claims(loose_key(e.surrogate)) == NO_CLAIMS
        assert vault.loose_claims(loose_key(e.original)) == NO_CLAIMS
    assert not vault.fake_part("hunter2hunter2") and not vault.fake_part("example")


def test_keys_of_a_value_written_in_escapes_are_its_readings(vault):
    e = vault.intern("PHONE", EntityClass.PII, "333%201234567", reads="333 1234567")
    reading = fake_reading(e)
    assert reading is not None and "%20" in e.surrogate
    assert vault.loose_claims("3331234567").value_taken
    assert vault.loose_claims(loose_key(reading)).fakes == ((e, "full"),)
    # The escape's digits are in no key: `%20` is no `20` a model writes.
    assert vault.loose_claims(loose_key(e.original)) == NO_CLAIMS
    assert vault.loose_claims(loose_key(e.surrogate)) == NO_CLAIMS


def test_the_answers_follow_the_vault(vault):
    a = vault.intern("IBAN", EntityClass.PII, "IT60X0542811101000000123456")
    assert vault.loose_claims(loose_key(a.surrogate)).fakes == ((a, "full"),)
    b = vault.intern("CREDIT_CARD", EntityClass.PII, "4111 1111 1111 1111")
    assert vault.loose_claims(loose_key(b.surrogate)).fakes == ((b, "full"),)
    assert vault.loose_claims(loose_key(a.surrogate)).fakes == ((a, "full"),)


def test_a_learn_that_replaces_a_fake_retires_the_old_one(vault):
    a = vault.intern("IBAN", EntityClass.PII, "IT60X0542811101000000123456")
    # Another process kept the same value with another fake: the old one's key is retired, and claimed by nobody.
    moved = replace(a, surrogate="IT02L1234512345123456789012", counter=1)
    vault.learn(moved)
    old = vault.loose_claims(loose_key(a.surrogate))
    assert old.retired and old.fakes == ()
    new = vault.loose_claims(loose_key(moved.surrogate))
    assert new.fakes == ((moved, "full"),) and not new.retired


def test_a_learn_of_a_new_entry_or_of_the_same_fake_retires_nothing(vault):
    a = vault.intern("PHONE", EntityClass.PII, "+39 333 1234567")
    vault.learn(a)  # the same entity again
    vault.learn(replace(a, rule="phone"))  # the same fake, another rule
    other = replace(a, id="b" * 20, original="+39 320 7654321", surrogate=FREE)
    vault.learn(other)  # a new entry
    for e in (a, other):
        assert not vault.loose_claims(loose_key(e.surrogate)).retired
        assert not vault.loose_claims(national_key(e.surrogate, ["IT"])).retired
    assert vault.loose_claims(loose_key(FREE)).fakes == ((other, "full"),)


def _showing() -> Entity:
    """A phone kept with a fake that shows its value (`0333 1234567` holds `333 1234567`), which a vault loaded with a
    store draws anew (``Vault._redraw``)."""
    return Entity("c" * 20, "PHONE", EntityClass.PII, "333 1234567", "0333 1234567", 0, 0.0, decoded=False)


def test_a_redraw_retires_the_old_fakes_keys():
    old = _showing()
    vault = Vault(ROOT_KEY, [old], on_replace=lambda _old, _new: None)
    drawn = vault.get(old.id)
    assert drawn is not None and drawn.surrogate != old.surrogate
    claims = vault.loose_claims(loose_key(old.surrogate))
    assert claims.retired and claims.fakes == ()
    new = vault.loose_claims(loose_key(drawn.surrogate))
    assert new.fakes == ((drawn, "full"),) and not new.retired


def test_an_entry_another_process_forgot_meanwhile_retires_its_fakes_keys():
    def gone(_old, _new):
        raise EntryGone

    old = _showing()
    vault = Vault(ROOT_KEY, [old], on_replace=gone)
    assert vault.get(old.id) is None
    claims = vault.loose_claims(loose_key(old.surrogate))
    assert claims.retired and claims.fakes == ()


def test_everything_is_covered_in_memory(vault):
    assert vault.covered("any text") and vault.covered("")


def test_phone_regions_are_the_maskers(vault):
    assert vault.phone_regions == DEFAULT_PHONE_REGIONS
    built = build(Config.model_validate({"profile": "balanced", "ner": "off", "phone_regions": ["DE", "AT"]}), vault)
    assert built.vault.phone_regions == ("DE", "AT")
    assert Vault(ROOT_KEY).phone_regions == DEFAULT_PHONE_REGIONS


def _iban(n: int) -> str:
    """A valid Italian IBAN of its own for each ``n``."""
    bban = "X" + f"{n:022d}"
    check = 98 - int("".join(str(int(c, 36)) for c in bban + "IT00")) % 97
    return f"IT{check:02d}{bban}"


def test_a_draw_does_not_walk_every_value_memory_holds(monkeypatch):
    """Memory's loose index is kept current in place as each value joins or leaves memory (plan 2's Task 3b): a server's
    vault drawing the fake of a new IBAN reads the loose keys of that value and its candidates alone, as many with 50
    values in memory as with 500, where it made the index again from every value at each draw (Task 3: 100 new IBANs
    a call took 4.8 times main, slower with every serve)."""
    from latet.engine import vault as vault_module

    from .test_stored_vault import _Store, _vault

    counted = {"loose_keys": 0, "loose_key": 0}
    real_keys, real_key = vault_module.loose_keys, vault_module.loose_key
    asking = [False]  # in the store (the test's stand-in for PostgreSQL scans its rows): not memory's work

    def keys(*args, **kwargs):
        counted["loose_keys"] += not asking[0]
        return real_keys(*args, **kwargs)

    def key(*args, **kwargs):
        counted["loose_key"] += not asking[0]
        return real_key(*args, **kwargs)

    def store_of() -> _Store:
        store = _Store()
        rows = store.loose_rows

        def loose_rows(*args, **kwargs):
            asking[0] = True
            try:
                return rows(*args, **kwargs)
            finally:
                asking[0] = False

        store.loose_rows = loose_rows  # type: ignore[method-assign]
        return store

    monkeypatch.setattr(vault_module, "loose_keys", keys)
    monkeypatch.setattr(vault_module, "loose_key", key)
    spent = []
    for held in (50, 500):
        stored = _vault(store_of(), working=5_000)
        for n in range(held):
            stored.intern("IBAN", EntityClass.PII, _iban(n))
        stored.intern("PHONE", EntityClass.PII, "+39 347 555 1234")  # memory's index made by now
        counted.update(loose_keys=0, loose_key=0)
        stored.intern("IBAN", EntityClass.PII, _iban(10_000 + held))
        spent.append(dict(counted))
    assert spent[0] == spent[1] and spent[0]["loose_keys"] < 20, spent
