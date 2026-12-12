"""Memory's loose index (``Vault._loose``), kept current in place as values join and leave memory (``Vault._keyed``,
plan 2's Task 3b): after any sequence of values kept, given another fake by another process, forgotten, let go with
the working set, and kept together in a call that commits, rolls back or fails to commit, it is the index made from
scratch of the values memory holds."""

import contextlib
from dataclasses import replace

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from latet.engine.stored import VaultUnread
from latet.engine.types import EntityClass
from latet.engine.vault import _LooseIndex

from ..unit.test_stored_vault import _Store, _vault


def _iban(n: int) -> str:
    """A valid Italian IBAN of its own for each ``n``."""
    bban = "X" + f"{n:022d}"
    check = 98 - int("".join(str(int(c, 36)) for c in bban + "IT00")) % 97
    return f"IT{check:02d}{bban}"


def _value(kind: str, n: int) -> tuple[str, EntityClass, str]:
    if kind == "IBAN":
        return "IBAN", EntityClass.PII, _iban(n)
    if kind == "PHONE":
        return "PHONE", EntityClass.PII, f"+39 347 {n % 1000:03d} {n // 1000 % 10000:04d}"
    if kind == "PERSON":
        return "PERSON", EntityClass.NER, f"{['Luca', 'Marta', 'Giulia', 'Paolo'][n % 4]} Ferri{n}"
    return "EMAIL", EntityClass.PII, f"customer{n}@gmail.com"


def _shape(index: _LooseIndex) -> tuple[dict, set, set, dict]:
    """What an index answers, its claims' order aside, and how many entities give each value's key and word."""
    fakes = {
        key: sorted((e.id, e.surrogate, kind, own) for e, kind, own in claims) for key, claims in index.fakes.items()
    }
    return fakes, set(index.values), set(index.parts), dict(index._given)


def _from_scratch(vault) -> _LooseIndex:
    made = _LooseIndex(tuple(vault.phone_regions))
    for entity in vault._by_key.values():
        made.add(entity)
    return made


kinds = st.sampled_from(["IBAN", "PHONE", "PERSON", "EMAIL"])
steps = st.lists(
    st.one_of(
        st.tuples(st.just("keep"), kinds, st.integers(0, 60)),
        st.tuples(st.just("rename"), st.integers(0, 40), st.integers(1, 9)),
        st.tuples(st.just("forget"), st.integers(0, 40), st.just(0)),
        st.tuples(st.sampled_from(["commit", "rollback", "refused"]), kinds, st.integers(0, 60)),
    ),
    max_size=40,
)


@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(steps, st.integers(3, 12))
def test_the_index_kept_in_place_is_the_one_made_from_scratch(sequence, working):
    store = _Store()
    vault = _vault(store, working=working)
    first = vault._loose()  # made first: every step after keeps it in place
    kept = []
    for step, a, b in sequence:
        if step == "keep":
            kept.append(vault.intern(*_value(a, b)))
        elif step == "rename" and kept:
            entity = vault.get(kept[a % len(kept)].id)
            if entity is not None and entity.etype in ("IBAN", "PHONE") and entity.surrogate[-1].isdigit():
                renamed = entity.surrogate[:-1] + str((int(entity.surrogate[-1]) + b) % 10)
                vault.learn(replace(entity, surrogate=renamed))  # another process gave it this fake
        elif step == "forget" and kept:
            vault.forget(kept[a % len(kept)].id)
        elif step in ("commit", "rollback", "refused"):
            store.refuse_commit = step == "refused"
            with contextlib.suppress(RuntimeError, VaultUnread), vault.holding(scoped=True):
                kept.append(vault.intern(*_value(a, b + 100)))
                if step == "rollback":
                    raise RuntimeError("the call failed")
            store.refuse_commit = False
        assert vault._loose_index is first and vault._loose() is first  # never made again
        assert _shape(first) == _shape(_from_scratch(vault))
