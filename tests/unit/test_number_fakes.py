"""A plain integer's new fake is never a number people write by themselves (design section 6, "A fake nobody writes by
chance"): a multiple of 100, a power of 2, a year from 1900 to 2100 or a port of ``KNOWN_PORTS``. Once numbers come
back in a model's tool calls, a model's own `"limit": 2000` or `"port": 8080` that is the fake of an id of the
conversation would reach the tool as that id, with no report. A value with decimals gets no fake that reads as one
(`8000.0` is the number 8000). A fake kept before is kept as it is: only a new draw avoids them."""

import random
import time

from latet.engine.json_numbers import KNOWN_PORTS
from latet.engine.loose import number_key, number_value
from latet.engine.surrogates.generators import _PLAIN_DIGITS, Drbg, _number_shape, _reads_by_chance, gen_data
from latet.engine.types import EntityClass
from latet.engine.vault import Entity, Vault, data_number
from latet.storage.db import Store

from ..conftest import ROOT_KEY
from .test_stored_vault import _held, _many, _Store, _vault

# A value of strict data mode and the fake Latet 0.18.1 drew for it with ``ROOT_KEY`` (its first counter): a number
# people write by themselves, as 404 of the 9,000 integers of 4 digits had then.
VALUE, FAKE_BEFORE = "2649", "2000"
_POWERS_OF_2 = frozenset(2**k for k in range(80))


def _common(number: str) -> bool:
    """Whether ``number``, a plain integer as written, is one people write by themselves, whatever its sign."""
    n = abs(int(number))
    return n % 100 == 0 or n in _POWERS_OF_2 or n in range(1900, 2101) or n in KNOWN_PORTS


def _layout(number: str) -> tuple[bool, int]:
    """A plain integer's layout: its sign, and its count of digits."""
    return number.startswith("-"), len(number.removeprefix("-"))


def _kept_before() -> Entity:
    """``VALUE``'s entry as Latet 0.18.1 kept it, with ``FAKE_BEFORE``."""
    entity_id = Vault(ROOT_KEY).entity_id("DATA", VALUE)
    return Entity(entity_id, "DATA", EntityClass.STRUCT, VALUE, FAKE_BEFORE, 0, time.time(), "strict")


def test_a_plain_integers_fake_is_none_of_the_common_numbers():
    """100,000 draws of the generator, of every count of digits and of both signs, each with its own seed: none is a
    common number, and each keeps its value's layout (its sign, its count of digits, no leading zero)."""
    rng = random.Random(9)
    for draw in range(100_000):
        digits = rng.choice((1, 2, 3, 4, 4, 4, 4, 4, 5, 6, 8, 12, 16, 24))
        value = str(rng.randrange(10 ** (digits - 1), 10**digits))
        value = f"-{value}" if rng.random() < 0.1 else value
        fake = gen_data(value, Drbg(ROOT_KEY, draw.to_bytes(8, "big")))
        assert _layout(fake) == _layout(value) and fake.removeprefix("-").isascii()
        assert fake.removeprefix("-").isdecimal() and fake.removeprefix("-")[0] != "0"
        assert not _common(fake), (value, fake)
    # Through the vault: every integer from 1 to 2,999 in one vault, whose short fakes run out and grow a digit at a time
    # (``Vault._draws``), as they did before (404 of the 999 under 1,000 grow, 385 did).
    vault = Vault(ROOT_KEY)
    for number in range(1, 3_000):
        entity = vault.intern("DATA", EntityClass.STRUCT, str(number), rule="strict:data")
        assert entity.surrogate.isdecimal() and not _common(entity.surrogate), (number, entity.surrogate)


def test_more_than_8500_of_the_4_digit_integers_are_left():
    """Of the 9,000 integers of 4 digits, more than 8,500 are no common number; and the generator draws them, and
    nothing else, for an integer of 4 digits."""
    assert sum(not _common(str(n)) for n in range(1000, 10_000)) > 8_500
    drawn = {gen_data("4500", Drbg(ROOT_KEY, seed.to_bytes(8, "big"))) for seed in range(100_000)}
    assert not [fake for fake in drawn if _common(fake)]
    assert len(drawn) > 8_500 and all(len(fake) == 4 for fake in drawn)


def test_the_ports_agents_write_are_known():
    """The ports the probe's agents wrote by themselves (5173, 5432, 8080, 8443), Latet's own (5283), and those agents
    write beside them: Chrome's DevTools (9222), n8n's and debugpy's (5678), Vite's preview (4173), the MCP Inspector's
    proxy (6277), Mailpit's SMTP (1025), SSH's other (2222), Xdebug's (9003), Delve's (2345), Strapi's (1337), Hugo's
    (1313), pgAdmin's (5050), CockroachDB's (26257). Each is a port."""
    named = {5173, 5432, 8080, 8443, 5283, 9222, 5678, 4173, 6277, 1025, 2222, 9003, 2345, 1337, 1313, 5050, 26257}
    assert named <= KNOWN_PORTS and all(0 < port < 65_536 for port in KNOWN_PORTS)


def _reads_common(fake: str) -> bool:
    """Whether ``fake``, a number as written, reads as a common number: design section 6 reads `8000.0` and `8000` as
    one number (condition 2), and a decimal comma as a point (``loose.number_key``)."""
    whole, _, decimals = fake.replace(",", ".").partition(".")
    return set(decimals) <= {"0"} and _common(whole)


def test_a_decimal_values_fake_never_reads_as_a_common_number():
    """A value with decimals keeps them in its fake (`2145.1` for `4500.0`), but a fake whose decimals are all zeros
    (`8000.0`, `8000,00`) is the number 8000 to the answer side: it is no common number either, or a model's own
    `"port": 8000` would come back as the value. 20,000 seeds for each value, each fake in its value's layout; then
    through the vault, read as the answer side reads a fake's number (``data_number``)."""
    for value in ("4500.0", "4500.00", "-4500.0", "4500,0", "9.5"):
        for seed in range(20_000):
            fake = gen_data(value, Drbg(ROOT_KEY, seed.to_bytes(8, "big")))
            assert len(fake) == len(value) and fake.find(".") == value.find(".") and fake.find(",") == value.find(",")
            assert fake.removeprefix("-")[0] != "0" and not _reads_common(fake), (value, fake)
    vault = Vault(ROOT_KEY)
    for number in range(1000, 4000):
        entity = vault.intern("DATA", EntityClass.STRUCT, f"{number}.0", rule="strict:data")
        key = data_number(entity)
        assert key is not None
        read = number_value(key)
        assert not (read.isdecimal() and _common(read)), (number, entity.surrogate)


def test_an_amounts_new_fake_never_ends_in_only_zeros_after_the_point():
    """A fake whose decimals are all zeros (`7613.00` for `4500.00`) is drawn again, whatever its whole part and however
    it is grouped (`8,866.00` for `1,382.00`, as ``vault.data_number`` reads it): a model that writes it without them
    (`7613`) would give the tool `4500`, a whole number of 4 digits that is masked only in the conversation that was
    shown it, and an amount such as `4500.05` would leave the tool the fake (condition 6 of ``comes_back``). The first
    draw stays where it is neither: the value gets the fake it always got. 20,000 seeds for each value."""
    values = ("4500.00", "4500.0", "4500,00", "-4500.00", "12480.5", "9.50", "4,500.00", "4.500,00", "4 500,00")
    kept = 0
    for value in values:
        for seed in range(20_000):
            fake = gen_data(value, Drbg(ROOT_KEY, seed.to_bytes(8, "big")))
            key = number_key(fake)
            assert key is None or key.partition(".")[2].strip("0"), (value, fake)
            first = _number_shape(value, Drbg(ROOT_KEY, seed.to_bytes(8, "big")))
            chance = _PLAIN_DIGITS.fullmatch(value) is not None and _reads_by_chance(first)
            if (number_key(first) or "1.1").partition(".")[2].strip("0") and not chance:
                assert fake == first, (value, seed)
                kept += 1
    assert kept > 0.85 * len(values) * 20_000


def test_a_whole_numbers_fake_is_never_drawn_again_for_its_zeros():
    """Only a number with decimals is drawn again for zeros: `4,500` (read two ways, no decimals as ``number_key``
    reads it) keeps a first fake such as `6,000`, as `1,234,500` and `4 500` do, where it reads as no number people
    write by themselves (``_reads_by_chance``, as before)."""
    for value in ("4,500", "1,234,500", "4 500"):
        for seed in range(2_000):
            first = _number_shape(value, Drbg(ROOT_KEY, seed.to_bytes(8, "big")))
            if _PLAIN_DIGITS.fullmatch(value) and _reads_by_chance(first):
                continue
            assert gen_data(value, Drbg(ROOT_KEY, seed.to_bytes(8, "big"))) == first, (value, seed)


def test_every_count_of_digits_keeps_fakes():
    """The generator draws again until its fake is no common number, as ``Drbg.below`` draws again past its limit: no
    count of digits runs out. One digit keeps 3, 5, 6, 7 and 9 (1 is 2 to the power 0), and they are drawn; a vault
    whose short fakes are taken gives a longer one, as before."""
    assert [n for n in range(1, 10) if not _common(str(n))] == [3, 5, 6, 7, 9]
    for digits in range(2, 7):
        assert sum(not _common(str(n)) for n in range(10 ** (digits - 1), 10**digits)) > 0.8 * 9 * 10 ** (digits - 1)
    drawn = {gen_data(one, Drbg(ROOT_KEY, seed.to_bytes(8, "big"))) for one in "48" for seed in range(200)}
    assert drawn == {"3", "5", "6", "7", "9"}


def test_an_existing_fake_is_kept(tmp_path):
    """A value met now gets a fake that is no common number; one kept before with a common number keeps it after a
    restart, in a vault made before it was kept (another process's), in the store as it was written, and in an API
    key's vault on a server where the value is out of memory. No fake is drawn anew for it, and it is restored."""
    fresh = Vault(ROOT_KEY).intern("DATA", EntityClass.STRUCT, VALUE, rule="strict:data")
    assert fresh.surrogate != FAKE_BEFORE and len(fresh.surrogate) == 4 and not _common(fresh.surrogate)

    old = _kept_before()
    store = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        made_before = Vault(ROOT_KEY, store.load_entities(), on_insert=store.save_entity)
        assert store.save_entity(old) is None
        # A restart: the vault is read from its file, as ``make_runtime`` reads it.
        again = Vault(ROOT_KEY, store.load_entities(), on_insert=store.save_entity, on_replace=store.replace_fake)
        found = again.intern("DATA", EntityClass.STRUCT, VALUE, rule="strict:data")
        assert (found.id, found.surrogate) == (old.id, FAKE_BEFORE)
        restored = again.by_surrogate(FAKE_BEFORE)
        assert restored is not None and restored.original == VALUE
        # Another process, whose vault was made before the value was kept: it draws a fake of its own, and the store
        # answers with the one kept first.
        theirs = made_before.intern("DATA", EntityClass.STRUCT, VALUE, rule="strict:data")
        assert (theirs.id, theirs.surrogate) == (old.id, FAKE_BEFORE)
        # The store, read again, holds the entry as it was written.
        kept = store.load_entity(old.id)
        assert kept is not None and (kept.surrogate, kept.counter) == (FAKE_BEFORE, 0)
        assert [e.surrogate for e in store.load_entities()] == [FAKE_BEFORE]
    finally:
        store.close()

    # An API key's vault on a server (``StoredVault``), the value out of its memory: the store's fake.
    served = _Store()
    assert served.save_entity(old) is None
    vault = _vault(served)
    _many(vault)
    assert not _held(vault, old)
    assert vault.intern("DATA", EntityClass.STRUCT, VALUE, rule="strict:data").surrogate == FAKE_BEFORE
    assert served.rows[old.id].surrogate == FAKE_BEFORE
