"""The tutorial's plain names (``latet.tutorial.fakes``, the owner's decision of 2026-12-11): its demo people and
addresses get common names, chosen, the same at every run; nothing else changes, in the sandbox or outside it."""

from __future__ import annotations

import re

from latet.engine.surrogates.data.names import ordinary
from latet.engine.types import EntityClass
from latet.engine.vault import Vault
from latet.tutorial.fakes import MAILBOXES, PEOPLE, chosen
from latet.tutorial.sandbox import ROOT_KEY


def _vault() -> Vault:
    vault = Vault(ROOT_KEY)
    vault.chosen = chosen
    return vault


def test_the_names_are_plain_and_no_part_is_an_ordinary_word_or_a_demo_value():
    parts = {p for fake in [*PEOPLE.values(), *MAILBOXES.values()] for p in re.split(r"[ .]", fake.lower())}
    values = {p for value in [*PEOPLE, *MAILBOXES] for p in re.split(r"[ .@-]", value.lower())}
    assert parts and not [p for p in parts if ordinary(p)] and not parts & values


def test_the_sandboxs_vault_gives_them_and_another_vault_draws_its_own():
    vault = _vault()
    assert vault.intern("PERSON", EntityClass.PII, "Emily Carter", rule="human:person").surrogate == "Laura Bennett"
    address = vault.intern("EMAIL", EntityClass.PII, "emily.carter@acme.com")
    domain = vault.by_original("acme.com")
    assert domain is not None and address.surrogate == f"laura.bennett@{domain.surrogate}"
    written = vault.intern("EMAIL", EntityClass.LLM, "daniel dot okafor at stmarys-health dot org")
    other = vault.by_original("stmarys-health.org")
    assert other is not None
    assert written.surrogate == "thomas dot reed at " + other.surrogate.replace(".", " dot ")
    plain = Vault(ROOT_KEY)  # the same key, no names chosen: Latet's own draws
    assert plain.intern("PERSON", EntityClass.PII, "Emily Carter").surrogate != "Laura Bennett"


def test_a_name_another_value_has_is_drawn_instead():
    vault = _vault()
    vault.intern("PERSON", EntityClass.PII, "Laura Bennett")  # a value of the text: never a fake
    assert vault.intern("PERSON", EntityClass.PII, "Emily Carter").surrogate != "Laura Bennett"


def test_any_other_value_is_drawn_as_everywhere():
    assert chosen("PERSON", "Mario Rossi", None) is None
    assert chosen("EMAIL", "mario.rossi@acme.it", "margie-6e5a.example") is None
    assert chosen("PHONE", "+44 20 7946 0958", None) is None
    assert (
        _vault().intern("CITY", EntityClass.PII, "Pisa").surrogate
        == Vault(ROOT_KEY).intern("CITY", EntityClass.PII, "Pisa").surrogate
    )
