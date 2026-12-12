"""The prints of a server's loose keys (plan 2's Task 2) only take questions away: on random vaults and random keys and
words, written to, given new fakes and forgotten by a second store (another instance) between the questions, what the
store that asks PostgreSQL only for the keys and words whose print its index holds answers (``loose_rows``,
``part_words``) is what one that asks for every one of them answers, its index built anew now and then."""

import itertools
from dataclasses import replace

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from latet.engine.types import EntityClass
from latet.engine.vault import Entity, FakeTaken, fake_parts, loose_keys
from latet.server.vault import PgVaultStore

from ..conftest import ROOT_KEY
from ..server.conftest import _services, prefix, schema, server  # noqa: F401 - the server's fixtures

pytestmark = pytest.mark.server

_NAMES = ("Luca", "Anna", "Marco", "Ferri", "Galli", "Rossi", "Conti", "Neri", "Sala", "Bruno")
_REGIONS = ["IT"]
# A database's round trips each step: a tenth of the profile's examples (30 by default, 300 in CI).
_EXAMPLES = max(10, settings().max_examples // 10)
_KEYS = itertools.count()

seven = st.text("0123456789", min_size=7, max_size=7)
_KEEP = st.tuples(st.just("keep"), st.sampled_from(["phone", "local", "iban", "card", "person"]), seven, seven)
_FORGET = st.tuples(st.just("forget"), st.integers(0, 50), st.booleans())
_REFAKE = st.tuples(st.just("refake"), st.integers(0, 50), seven)
_ASK = st.tuples(st.just("ask"), st.lists(seven, max_size=4), st.lists(st.sampled_from([*_NAMES, "De", "nobody"])))
_REBUILD = st.tuples(st.just("rebuild"))
_STEPS = st.lists(st.one_of(_KEEP, _KEEP, _FORGET, _REFAKE, _ASK, _REBUILD), min_size=1, max_size=14)


def _fake(kind: str, digits: str) -> str:
    """A fake of ``kind`` drawn from ``digits``."""
    return {
        "phone": f"+39 347 {digits}",
        "local": f"347 {digits}",
        "iban": f"IT84 W709 3766 {digits} 8180 07",
        "card": f"4022 5{digits[:3]} {digits[3:]} 2854",
        "person": f"{_NAMES[int(digits[0])]} De {_NAMES[int(digits[1])]}",
    }[kind]


def _value(kind: str, digits: str) -> str:
    """A value of ``kind`` drawn from ``digits``."""
    return {
        "phone": f"+39 333 {digits}",
        "local": f"333 {digits}",
        "iban": f"IT60 X054 2811 {digits} 0001 23",
        "card": f"4111 1{digits[:3]} {digits[3:]} 1111",
        "person": f"{_NAMES[int(digits[2])]} {_NAMES[int(digits[3])]}",
    }[kind]


_TYPES = {"phone": "PHONE", "local": "PHONE", "iban": "IBAN", "card": "CREDIT_CARD", "person": "PERSON"}


def _kind(e: Entity) -> str:
    """Of which kind above ``e`` is."""
    if e.etype == "PHONE":
        return "phone" if e.original.startswith("+") else "local"
    return next(kind for kind, etype in _TYPES.items() if etype == e.etype)


def _keys(entities: list[Entity]) -> set[str]:
    """Every loose key of ``entities``' fakes and values, each with its last character changed too."""
    found = {
        key for e in entities for text in (e.original, e.surrogate) for key, _ in loose_keys(e.etype, text, _REGIONS)
    }
    return found | {key[:-1] + ("0" if key[-1] != "0" else "1") for key in found}


def _parts(entities: list[Entity]) -> set[str]:
    """The words of ``entities``' fakes as a text writes them: as they are, in capitals, casefolded."""
    words = {part for e in entities if e.etype == "PERSON" for part in fake_parts(e)}
    return {form for word in words for form in (word, word.upper(), word.title())}


@settings(
    max_examples=_EXAMPLES,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
@given(steps=_STEPS)
def test_pruned_answer_equals_unpruned(server, steps):  # noqa: F811 - the fixture imported above
    identity, _ = server.identities.add_key(f"Prints {next(_KEYS)}")
    mine = PgVaultStore(server.db, identity.id, ROOT_KEY, index=True)
    remote = PgVaultStore(server.db, identity.id, ROOT_KEY)  # another instance, which writes
    asking = PgVaultStore(server.db, identity.id, ROOT_KEY)  # asks PostgreSQL for every key
    kept: list[Entity] = []
    gone: list[Entity] = []
    try:
        assert mine.index is not None and mine.index.build() and mine.index.loose_ready
        for n, step in enumerate([*steps, ("ask", [], [])]):
            if step[0] == "keep":
                _, kind, value, fake = step
                eclass = EntityClass.NER if kind == "person" else EntityClass.PII
                e = Entity(f"e{n:019d}", _TYPES[kind], eclass, _value(kind, value), _fake(kind, fake), 0, 1.0, None)
                try:
                    if remote.save_entity(e) is None:
                        kept.append(e)
                except FakeTaken:
                    pass  # a fake the vault knows: drawn again, in a vault
            elif step[0] == "forget" and kept:
                _, at, by_value = step
                e = kept.pop(at % len(kept))
                if by_value:
                    remote.forget_values([e.original])
                else:
                    remote.forget_entity(e.id)
                gone.append(e)
            elif step[0] == "refake" and kept:
                _, at, digits = step
                old = kept[at % len(kept)]
                new = replace(old, surrogate=_fake(_kind(old), digits), counter=old.counter + 1)
                try:
                    if remote.replace_fake(old, new) is None:
                        kept[at % len(kept)] = new
                        gone.append(old)
                except FakeTaken:
                    pass
            elif step[0] == "rebuild":
                assert mine.index.build() and mine.index.loose_ready
            elif step[0] == "ask":
                _, digits, names = step
                everyone = kept + gone
                keys = _keys(everyone) | {f"39333{d}" for d in digits} | {f"347{d}" for d in digits}
                words = _parts(everyone) | set(names)
                mine.current()
                assert mine.loose_present(keys, words) is not None  # its index answers: the pruned path
                assert mine.loose_rows(keys) == asking.loose_rows(keys)
                assert mine.part_words(words) == asking.part_words(words)
    finally:
        for store in (mine, remote, asking):
            store.close()
