"""The requesters' rule of Latet Enterprise's central approvals (``latet.ee.new_parts.may_approve``) for a part decided
as any text (``notes/unknown-values-design.md`` §4a, Rulings R50 and R51): an approval of any text reaches every value
at its field, so the rule weighs whoever met that field with any value, on a ``CardBook`` over a store of its own. In
the Enterprise suite, as the rule is Latet Enterprise's: the Community suite runs without ``src/latet/ee``. Any text
itself is tested in ``tests/unit/test_any_text.py``."""

from __future__ import annotations

from functools import partial
from typing import Any

import pytest

from latet.ee.new_parts import may_approve
from latet.gateway.approved_parts import PartsScope
from latet.gateway.cards import CardBook, NotWithoutOthers
from latet.state.local import LocalParts
from latet.storage.db import Store

from ...conftest import ROOT_KEY
from ...unit.test_any_text import CHATGPT_AT, CODEX_PROFILE, T0, _member


def people(tally: Any) -> dict[str, frozenset[str]]:
    """Whom each requester of ``tally`` stands for, as the deciders' routes name them (``NewPartsApi._people``): every
    requester here is a person, who stands for themselves. Unnamed, they would stand for nobody, and count together as
    one other."""
    return {} if tally is None else {one: frozenset({one}) for one in tally.requesters}


async def test_the_requesters_rule_weighs_every_value_of_a_field_decided_as_any_text(tmp_path):
    """Review I1 (Ruling R50): an approval of any text reaches every value at its field, so the requesters' rule weighs
    whoever met that field with any value, not only the value on the card decided. Mark met the field with one value,
    Emily with another: approving Emily's part as any text, Mark is among its field's requesters with one other person,
    and may not; once Bob meets the field too, two others did, and he may. The approval keeps the field's requesters,
    and the other cards at that field end with it (Ruling R26)."""

    store = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        backend = LocalParts(store, clock=lambda: T0)
        book = CardBook(backend, clock=lambda: T0)
        company = PartsScope("company", "")

        async def block(value: str, requester: str) -> str | None:
            kept = {"scope": company, "destination": CHATGPT_AT, "profile": CODEX_PROFILE, "label": "Codex"}
            return (await book.blocked([_member(value)], requester=requester, **kept))[1]

        async def clean(card: Any, parts: Any) -> Any:
            return parts

        seen: list[set[str] | None] = []

        def allowed(card: Any, part: Any, tally: Any) -> bool:
            seen.append(None if tally is None else set(tally.requesters))
            return may_approve("u_mark", tally, frozenset(), people(tally))

        decide = partial(book.decide, approve=True, parts=None, decider="u_mark", issuer="security", recheck=clean,
                         allowed=allowed)  # fmt: skip
        await block("m1", "u_mark")
        emilys = await block("e1", "u_emily")
        assert emilys is not None
        with pytest.raises(NotWithoutOthers):
            await decide(emilys, any_text=[0])
        assert seen == [{"u_emily", "u_mark"}]
        await block("b1", "u_bob")
        seen.clear()
        decided = await decide(emilys, any_text=[0])
        assert decided.state == "approved"
        assert seen == [{"u_emily", "u_mark", "u_bob"}] * 2  # read before the re-check and right before the write
        [row], _counter = await backend.load()
        assert row.any_text and set(row.requesters) == {"u_emily", "u_mark", "u_bob"}
        assert await book.waiting() == {}
    finally:
        store.close()


@pytest.mark.parametrize("path", ["refused", "approved"])
async def test_the_field_s_requesters_count_its_refused_records_and_its_approvals(tmp_path, path):
    """Review I1, round 2 (Ruling R51): a field's requesters are not only those of the cards that wait. Mark's own card
    of the field, gone before he decides Emily's as any text, still counts him: refused by him (path A, its record keeps
    him) or approved by value by Daniel (path B, the approval keeps him). Either way he may not approve Emily's part as
    any text with one other person; once Bob meets the field too, he may, and his own refused record goes with it."""

    store = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        backend = LocalParts(store, clock=lambda: T0)
        book = CardBook(backend, clock=lambda: T0)
        company = PartsScope("company", "")

        async def block(value: str, requester: str) -> str:
            kept = {"scope": company, "destination": CHATGPT_AT, "profile": CODEX_PROFILE, "label": "Codex"}
            found = (await book.blocked([_member(value)], requester=requester, **kept))[1]
            assert found is not None
            return found

        async def clean(card: Any, parts: Any) -> Any:
            return parts

        seen: list[set[str]] = []

        def allowed(decider: str) -> Any:
            def weighed(card: Any, part: Any, tally: Any) -> bool:
                seen.append(set(tally.requesters) if tally is not None else set())
                return may_approve(decider, tally, frozenset(), people(tally))

            return weighed

        marks = await block("m1", "u_mark")
        emilys = await block("e1", "u_emily")
        if path == "refused":  # a refusal weighs no requesters' rule: Mark refuses his own card
            await book.decide(marks, approve=False, parts=None, decider="u_mark", issuer="security", recheck=clean)
        else:  # Daniel, who met nothing, approves Mark's value
            await book.decide(marks, approve=True, parts=None, decider="u_daniel", issuer="security", recheck=clean,
                              allowed=allowed("u_daniel"))  # fmt: skip
        assert list(await book.waiting()) == [emilys]
        seen.clear()
        decide = partial(book.decide, approve=True, parts=None, decider="u_mark", issuer="security", recheck=clean,
                         allowed=allowed("u_mark"), any_text=[0])  # fmt: skip
        with pytest.raises(NotWithoutOthers):
            await decide(emilys)
        assert seen == [{"u_emily", "u_mark"}]
        await block("b1", "u_bob")
        seen.clear()
        assert (await decide(emilys)).state == "approved"
        assert seen == [{"u_emily", "u_mark", "u_bob"}] * 2
        rows, _counter = await backend.load()
        [wide] = [row for row in rows if row.any_text]
        assert set(wide.requesters) == {"u_emily", "u_mark", "u_bob"}
        assert await book.refused_parts(viewer="u_mark") == []  # path A's record of m1 is any text's now
    finally:
        store.close()


async def test_a_decider_who_met_the_field_approves_its_value_by_the_value_s_own_requesters(tmp_path):
    """The contrast: approved by its value, Emily's part is weighed by its own requesters, whom Mark is not among, so he
    may approve that value alone; only any text weighs the whole field."""

    store = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        book = CardBook(LocalParts(store, clock=lambda: T0), clock=lambda: T0)
        kept = {"scope": PartsScope("company", ""), "destination": CHATGPT_AT, "profile": CODEX_PROFILE, "label": "x"}
        await book.blocked([_member("m1")], requester="u_mark", **kept)
        _, emilys = await book.blocked([_member("e1")], requester="u_emily", **kept)
        assert emilys is not None

        async def clean(card: Any, parts: Any) -> Any:
            return parts

        decided = await book.decide(
            emilys, approve=True, parts=None, decider="u_mark", issuer="security", recheck=clean,
            allowed=lambda card, part, tally: may_approve("u_mark", tally, frozenset(), people(tally)),
        )  # fmt: skip
        assert decided.state == "approved"
    finally:
        store.close()
