"""Any text here (``notes/unknown-values-design.md`` §4a, Task 20 of ``notes/unknown-values-plan.md``): beside
approving a new field's value, a card offers to approve any text at that field, for a new member's leaf whose value is a
string, so that a field whose short word-like value changes with each request (``"ab12cd34"``, ``"turn-12"``) is
approved once. It admits any string at that place, holder and leaf, for the card's destination, profile and scope, as an
exception typed ``string`` written by hand does, and no wider; every detector still reads each value on every request;
it is never offered nor accepted for a new value of a known member, an ID, a cache key or a model; and the approval
keeps no value. Through the real gateway on a computer, its ``NewParts`` over the vault's database, and through the
dashboard's API."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from latet.api.rest import approved_view
from latet.engine.types import EntityClass
from latet.gateway.approved_parts import (
    ApprovedPart,
    ApprovedParts,
    Destination,
    PartsScope,
    approve_parts,
    from_record,
    matches,
    to_record,
)
from latet.gateway.cards import AnyTextChosen
from latet.gateway.new_parts import NewPart
from latet.gateway.outcome import PARTS_WAITING, Block, Pass
from latet.gateway.parts_service import NewParts, detectors_recheck
from latet.state.local import LocalParts
from latet.storage.db import Store

from ..conftest import ROOT_KEY
from ..latet_cli import latet_app as _cli
from ..latet_cli import no_agent as _no_agent
from .test_exceptions_api import _closed
from .test_mediate_new_parts import NAME, _codex, _mediator
from .test_new_parts_api import API, ASK, OURS, _daemon, _listed, _opened, files  # noqa: F401 - the fixture
from .test_request_claude_code_body import claude_code_body
from .test_request_new_parts_http import _waited, site_of, turns  # noqa: F401 - the fixtures
from .test_request_ws_new_parts import WORDS, _frame, _socket
from .test_request_ws_new_parts import _Site as _WsSite

T0 = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
CHATGPT_AT = Destination("chatgpt", "https://chatgpt.com:443")
CODEX_PROFILE = "chatgpt.codex.responses.1"
FIELD = "/x_flag"
FIRST, OTHERS = "ab12cd34", ("9f00e1a2", "turn-13")


def _member(shown: str | None, place: str = FIELD, holder: str = "", leaf: Any = "string") -> NewPart:
    return NewPart("member", place, holder, leaf, shown, len(shown or "x"), "member")


def _approved_any_text(part: NewPart | None = None, **where: Any) -> ApprovedPart:
    [row] = approve_parts(
        [part or _member(FIRST)],
        any_text=True,
        scope=where.get("scope", PartsScope("identity", "")),
        destination=where.get("destination", CHATGPT_AT),
        profile=where.get("profile", CODEX_PROFILE),
        issuer="owner",
        approver="",
        requesters=("",),
        now=T0,
        existing=(),
    )
    return row


def _flag(value: str, member: str = "x_flag") -> bytes:
    return _codex(**{member: value})


def _any_text(site: Any, index: int = 0) -> Any:
    """The first card of ``site`` approved with its part ``index`` as any text, by you."""
    card = site.cards()[0]
    return site.run(
        site.parts.decide_card, card.id, approve=True, parts=[index], any_text=[index], decider="", issuer="owner"
    )


# --- what it admits ------------------------------------------------------------------------------------------------


def test_any_text_admits_another_word_like_value_at_the_same_place(site_of, turns):  # noqa: F811
    """Codex's request carries a new field whose value changes with each request: approved as any text once, the next
    values at that place pass with no card, each request's evidence naming the one approval; a text no card shows
    passes there too, as under an exception typed ``string``."""
    site = site_of("ask")
    _waited(site.codex(_flag(FIRST)))
    [card] = site.cards()
    [part] = card.parts
    assert (part.kind, part.place, part.leaf, part.shown) == ("member", FIELD, "string", FIRST)
    decided = _any_text(site)
    assert decided.state == "approved"
    [approval] = decided.approvals
    [row] = site.parts.approved.rows
    assert row.any_text and not row.by_value and row.part.shown is None
    for value in (FIRST, *OTHERS, "Release notes for the third quarter"):
        response = site.codex(_flag(value))
        assert response.status_code == 200, (value, response.text)
        decision = turns[-1].decision
        assert type(decision) is Pass and decision.evidence.approvals == (approval,), value
    assert site.cards() == [] and site.sent() == 4


def test_approved_by_its_value_the_next_value_still_waits(site_of, turns):  # noqa: F811
    """The contrast: the same field approved by its value admits that value alone, and the next one waits on a card."""
    site = site_of("ask")
    _waited(site.codex(_flag(FIRST)))
    assert site.approve().state == "approved"
    assert site.codex(_flag(FIRST)).status_code == 200
    _waited(site.codex(_flag(OTHERS[0])))
    [card] = site.cards()
    assert card.parts[0].shown == OTHERS[0]


def test_any_text_stays_at_its_place_holder_destination_and_profile(site_of, turns):  # noqa: F811
    """What any text admits is bound to the field's place, its holder and its leaf, and to the card's destination (its
    name and origin), profile and scope: anywhere else the same value is a new part that waits."""
    row = _approved_any_text(scope=PartsScope("identity", "ada"))
    index = ApprovedParts([row], version=1)
    admits = partial(index.admits, requester="ada", now=T0 + timedelta(hours=1))
    assert admits([_member(OTHERS[0])], destination=CHATGPT_AT, profile=CODEX_PROFILE).missing == ()
    assert admits([_member(None)], destination=CHATGPT_AT, profile=CODEX_PROFILE).missing == ()
    elsewhere = [
        (_member(OTHERS[0], place="/x_other"), CHATGPT_AT, CODEX_PROFILE),
        (_member(OTHERS[0], place="/x_flag/a"), CHATGPT_AT, CODEX_PROFILE),
        (_member(OTHERS[0], holder="message:user"), CHATGPT_AT, CODEX_PROFILE),
        (_member(None, leaf="number"), CHATGPT_AT, CODEX_PROFILE),
        (NewPart("value", FIELD, "", "string", OTHERS[0], 8, "member"), CHATGPT_AT, CODEX_PROFILE),
        (_member(OTHERS[0]), Destination("openai", "https://api.openai.com:443"), CODEX_PROFILE),
        (_member(OTHERS[0]), Destination("chatgpt", "https://chatgpt.example.test:443"), CODEX_PROFILE),
        (_member(OTHERS[0]), CHATGPT_AT, "openai.responses.1"),
    ]
    for part, destination, profile in elsewhere:
        assert admits([part], destination=destination, profile=profile).missing == (part,), (part.place, destination)
    # Another person's requests: a person's approval is theirs alone.
    other = index.admits([_member(OTHERS[0])], requester="bob", destination=CHATGPT_AT, profile=CODEX_PROFILE,
                         now=T0 + timedelta(hours=1))  # fmt: skip
    assert other.missing == (_member(OTHERS[0]),)
    # Through the gateway: approved at /x_flag, a new field elsewhere with a value approved there still waits.
    site = site_of("ask")
    _waited(site.codex(_flag(FIRST)))
    _any_text(site)
    _waited(site.codex(_flag(FIRST, "x_other")))
    [card] = site.cards()
    assert [(part.kind, part.place) for part in card.parts] == [("member", "/x_other")]
    assert site.sent() == 0


def test_any_text_admits_a_word_like_value_only_where_it_was_approved_as_any_text():
    """``matches``: an approval by kind made before this task (a text no card could show) admits no word-like value; an
    approval of any text does, at its leaf alone."""
    by_kind = dataclasses.replace(_approved_any_text(_member(None)), any_text=False)
    any_text = _approved_any_text()
    assert matches(by_kind, _member(None)) and not matches(by_kind, _member(OTHERS[0]))
    assert matches(any_text, _member(None)) and matches(any_text, _member(OTHERS[0]))
    assert not matches(any_text, _member(OTHERS[0], place="/x_other"))
    assert not matches(any_text, NewPart("value", FIELD, "", "string", OTHERS[0], 8, "member"))


# --- what it is refused for ----------------------------------------------------------------------------------------


def test_any_text_is_refused_for_a_value_id_cache_key_or_model(files):  # noqa: F811
    """Only a new member's leaf whose value is a string: an approval of any text of anything else cannot be made, nor
    held, and the dashboard's API answers 400 ``any-text`` with nothing written, as it does for indices that are not
    among the parts approved, a refusal that names any, or a body that is not a list of indices."""
    good = _approved_any_text()
    for part in (
        NewPart("value", "/reasoning/effort", "", "string", "ultra", 5, "responses.reasoning.effort"),
        NewPart("id", "/previous_response_id", "", "string", "at_<uuid>", 39, "responses.id"),
        NewPart("cache-key", "/prompt_cache_key", "", "string", "<hex:32>", 32, "cache key"),
        NewPart("model", "/model", "", "string", "gpt-6.3-nova", 12, "model.openai"),
        _member(None, leaf="number"),
        _member(None, leaf="boolean"),
    ):
        with pytest.raises(ValueError, match="any text is approved"):
            approve_parts([part], any_text=True, scope=PartsScope("identity", ""), destination=CHATGPT_AT,
                          profile=CODEX_PROFILE, issuer="owner", approver="", requesters=("",), now=T0,
                          existing=())  # fmt: skip
        with pytest.raises(ValueError, match=r"any text is approved|by its value alone"):
            dataclasses.replace(good, part=dataclasses.replace(part, shown=None))
    with pytest.raises(ValueError, match="any text is approved"):  # it keeps no value, and so is never by value
        dataclasses.replace(good, part=_member(FIRST), by_value=True)
    with pytest.raises(ValueError, match="any text"):
        dataclasses.replace(good, any_text="yes")  # type: ignore[arg-type]
    rt, client = _daemon(files, ASK)
    try:
        parts = (
            NewPart("value", "/reasoning/effort", "", "string", "ultra", 5, "responses.reasoning.effort"),
            NewPart("id", "/previous_response_id", "", "string", "at_<uuid>", 39, "responses.id"),
            NewPart("cache-key", "/prompt_cache_key", "", "string", "<hex:32>", 32, "cache key"),
            NewPart("model", "/model", "", "string", "gpt-6.3-nova", 12, "model.openai"),
            NewPart("member", "/x_count", "", "number", None, 2, "member"),
            _member(FIRST),
        )
        card = _opened(rt, client, *parts)
        wrong: list[dict[str, Any]] = [{"action": "approve", "any_text": [index]} for index in range(5)]
        wrong += [
            {"action": "approve", "parts": [4], "any_text": [5]},
            {"action": "approve", "parts": [5], "any_text": [5, 5]},
            {"action": "approve", "any_text": [9]},
            {"action": "approve", "any_text": "5"},
            {"action": "approve", "any_text": [True]},
            {"action": "approve", "any_text": [-1]},
            {"action": "refuse", "any_text": [5]},
            {"action": "refuse", "parts": [5], "any_text": [5]},
        ]
        for body in wrong:
            refused = client.post(f"{API}/new-parts/{card}", json=body, headers=OURS)
            assert refused.status_code == 400 and refused.json()["code"] == "any-text", (body, refused.text)
        assert len(_listed(client)["cards"]) == 1  # nothing was written
        assert client.get(f"{API}/approved-parts").json()["approved"] == []
        done = client.post(f"{API}/new-parts/{card}", json={"action": "approve", "parts": [5], "any_text": [5]},
                           headers=OURS)  # fmt: skip
        assert done.status_code == 200 and done.json() == {"ok": True, "state": "partly"}, done.text
        [approved] = client.get(f"{API}/approved-parts").json()["approved"]
        assert approved["any_text"] is True and approved["kind"] == "member" and approved["place"] == FIELD
    finally:
        _closed(rt, client)


def test_cards_and_approvals_refuse_any_text_for_a_part_not_chosen():
    """``AnyTextChosen`` is a ``ValueError`` of its own, never ``PartsChosen``: the API answers it with its own code."""
    from latet.gateway.cards import PartsChosen

    assert issubclass(AnyTextChosen, ValueError) and not issubclass(AnyTextChosen, PartsChosen)
    assert "ab12" not in str(AnyTextChosen())


# --- what it keeps --------------------------------------------------------------------------------------------------


def test_any_text_keeps_no_value(files, caplog):  # noqa: F811
    """The approval of any text keeps no value: its part shows nothing, its sealed record holds none, the dashboard's
    list says *any text* with no value though your own requests met it with the history on, and no log line carries
    it."""
    caplog.set_level(logging.DEBUG)
    rt, client = _daemon(files, ASK)
    try:
        card = _opened(rt, client, _member(FIRST))
        done = client.post(f"{API}/new-parts/{card}", json={"action": "approve", "any_text": [0]}, headers=OURS)
        assert done.status_code == 200 and done.json()["state"] == "approved", done.text
        [approved] = client.get(f"{API}/approved-parts").json()["approved"]
        assert approved["shown"] is None and approved["any_text"] is True and approved["place"] == FIELD
        rows, _counter = client.portal.call(rt.new_parts.backend.load)  # type: ignore[union-attr]
        [row] = rows
        assert row.any_text and row.part.shown is None and row.part.length == 0 and row.requesters == ("",)
        assert FIRST not in json.dumps(to_record(row))
        assert FIRST not in client.get(f"{API}/approved-parts").text
    finally:
        _closed(rt, client)
    assert FIRST not in caplog.text


def test_any_text_is_kept_and_read_back_and_an_older_record_is_one_value():
    """The sealed record says it (``to_record``, ``from_record``); a record written before it, which does not say it,
    is read as an approval of no more than what it holds."""
    row = _approved_any_text()
    assert from_record(to_record(row)) == row and to_record(row)["any_text"] is True
    older = to_record(dataclasses.replace(_approved_any_text(_member(None)), any_text=False))
    del older["any_text"]
    assert from_record(older).any_text is False
    with pytest.raises(ValueError, match="not an approved part's record"):
        from_record({**to_record(row), "any_text": "true"})
    view = approved_view(row, viewer="", history_on=True, now=T0)
    assert view["any_text"] is True and view["shown"] is None


async def test_a_computer_keeps_an_any_text_approval_across_a_start(tmp_path):
    """A computer's store keeps it as made: read again by another ``LocalParts`` over the same database, it is any
    text still, and still keeps no value."""
    store = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        clock = {"now": T0}
        made = _approved_any_text()
        await LocalParts(store, clock=lambda: clock["now"]).write_approvals([made])
        rows, _counter = await LocalParts(store, clock=lambda: clock["now"]).load()
        assert rows == [made] and rows[0].any_text and rows[0].part.shown is None
    finally:
        store.close()


# --- every detector still reads it ----------------------------------------------------------------------------------


@pytest.mark.parametrize("agent", ["codex", "claude-code"])
def test_a_detector_finding_in_an_any_text_field_is_masked_as_always(site_of, turns, agent):  # noqa: F811
    """The approval admits the field, never what a detector finds in it: a word the vault learnt, or a person's name in
    a longer text, at the very place approved as any text, refuses the request as it would have without it, on the path
    Latet rewrites (Codex) and on the one it only checks (Claude Code's new text field)."""
    site = site_of("ask")

    def send(value: str) -> httpx.Response:
        if agent == "codex":
            return site.codex(_flag(value))
        return site.claude(claude_code_body() | {"x_codename": value})

    _waited(send(FIRST))
    _any_text(site)
    assert send(OTHERS[0]).status_code == 200 and site.sent() == 1
    site.mediator.engine.vault.intern("PROJECT", EntityClass.CUSTOM, "zorbak")
    site.mediator.engine.vault.intern("PERSON", EntityClass.PII, NAME)
    for value in ("zorbak", f"ask {NAME} before merging"):
        response = send(value)
        assert response.status_code == 400, (value, response.text)
        assert turns[-1].decision.code == "refused", (value, turns[-1].decision)
        assert "zorbak" not in response.text and NAME not in response.text
    assert site.sent() == 1 and site.cards() == []


# --- revoked ----------------------------------------------------------------------------------------------------------


def test_revoking_any_text_makes_the_next_request_wait(site_of, turns):  # noqa: F811
    """Over HTTP: once revoked, the next request at that field waits again, on a card of its own."""
    site = site_of("ask")
    _waited(site.codex(_flag(FIRST)))
    [approval] = _any_text(site).approvals
    assert site.codex(_flag(OTHERS[0])).status_code == 200 and site.sent() == 1
    assert site.run(site.parts.revoke, approval, "") is True
    _waited(site.codex(_flag(OTHERS[1])))
    assert site.sent() == 1
    [card] = site.cards()
    assert card.parts[0].shown == OTHERS[1]
    assert type(turns[-1].decision) is Block and turns[-1].decision.code == PARTS_WAITING


@contextlib.asynccontextmanager
async def _ws_site(tmp_path) -> AsyncIterator[_WsSite]:
    mediator = _mediator("ask")
    store = Store(tmp_path / "latet-ws.db", ROOT_KEY)
    clock = {"now": T0}
    parts = NewParts(
        LocalParts(store, clock=lambda: clock["now"]),
        clock=lambda: clock["now"],
        changed=mediator.live_changed,
        recheck=detectors_recheck(mediator),
    )
    try:
        yield _WsSite(mediator, parts, clock)
    finally:
        mediator.close()
        store.close()


async def test_revoking_any_text_makes_the_next_frame_wait(tmp_path):
    """Over a WebSocket: a frame's new field approved as any text lets the next frames through with other values; once
    revoked, the connection that used it ends at its next frame, and a new connection's frame waits on a card."""
    async with _ws_site(tmp_path) as site:
        async with _socket(site) as used:
            assert (await used.frame(_frame(None, x_flag=FIRST)))["error"]["message"] == WORDS
            [card] = await site.cards()
            decided = await site.parts.decide_card(
                card.id, approve=True, parts=[0], any_text=[0], decider="", issuer="owner"
            )
            [approval] = decided.approvals
            for value in OTHERS:
                assert (await used.frame(_frame(None, x_flag=value)))["type"] == "response.created", value
            assert len(used.sent) == 2
            assert await site.parts.revoke(approval, "")
            closed = await used.frame(_frame(None, x_flag=OTHERS[0]))
            assert closed["type"] == "websocket.close" and closed["code"] == 1008, closed
            assert len(used.sent) == 2
        async with _socket(site) as fresh:
            assert (await fresh.frame(_frame(None, x_flag=OTHERS[1])))["error"]["message"] == WORDS
            assert fresh.sent == []


# --- deciding it ----------------------------------------------------------------------------------------------------


def test_an_approval_of_one_value_does_not_stand_for_any_text(site_of, turns):  # noqa: F811
    """A decision of any text makes an approval of its own where only one value of that field is approved already
    (that one covers its value alone); the other cards it now admits whole end with it (Ruling R26); and a card decided
    later whose value at that field any text admits names the approval in force there, making no second one."""
    site = site_of("ask")
    _waited(site.codex(_flag(FIRST)))
    [by_value] = site.approve().approvals
    _waited(site.codex(_flag(OTHERS[0])))
    _waited(site.codex(_flag("turn-99")))
    _waited(site.codex(_codex(x_flag=OTHERS[1], x_note="hello")), 2)
    assert sorted(len(card.parts) for card in site.cards()) == [1, 1, 2]
    [card] = [card for card in site.cards() if [part.shown for part in card.parts] == [OTHERS[0]]]
    decided = site.run(site.parts.decide_card, card.id, approve=True, any_text=[0], decider="", issuer="owner")
    [approval] = decided.approvals
    assert approval != by_value
    rows = {row.id: row for row in site.parts.approved.rows}
    assert rows[approval].any_text and not rows[by_value].any_text
    # turn-99's card is any text at that field, decided with it; the card that also carries x_note still waits.
    [left] = site.cards()
    assert len(left.parts) == 2
    decided = site.approve()
    assert decided.state == "approved" and approval in decided.approvals and len(decided.approvals) == 2
    assert len(site.parts.approved.rows) == 3
    assert site.codex(_codex(x_flag="turn-100", x_note="hello")).status_code == 200


async def test_the_requesters_rule_weighs_every_value_of_a_field_decided_as_any_text(tmp_path):
    """Review I1 (Ruling R50): an approval of any text reaches every value at its field, so the requesters' rule weighs
    whoever met that field with any value, not only the value on the card decided. Mark met the field with one value,
    Emily with another: approving Emily's part as any text, Mark is among its field's requesters with one other person,
    and may not; once Bob meets the field too, two others did, and he may. The approval keeps the field's requesters,
    and the other cards at that field end with it (Ruling R26)."""
    from latet.ee.new_parts import may_approve
    from latet.gateway.cards import CardBook, NotWithoutOthers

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
            return may_approve("u_mark", tally, frozenset())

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
    from latet.ee.new_parts import may_approve
    from latet.gateway.cards import CardBook, NotWithoutOthers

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
                return may_approve(decider, tally, frozenset())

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
    from latet.ee.new_parts import may_approve
    from latet.gateway.cards import CardBook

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
            allowed=lambda card, part, tally: may_approve("u_mark", tally, frozenset()),
        )  # fmt: skip
        assert decided.state == "approved"
    finally:
        store.close()


def test_an_any_text_approval_lifts_the_refused_records_at_its_field(site_of, turns):  # noqa: F811
    """Ruling R50: values refused before at a field approved as any text are refused no more, so their records leave
    the list with it (as an approved value's own record does); a record at another field stays."""
    site = site_of("ask")
    _waited(site.codex(_flag("o1", "x_other")))
    site.refuse()
    _waited(site.codex(_flag("r1")))
    site.refuse()
    assert len(site.run(site.parts.cards.refused_parts, viewer="")) == 2
    _waited(site.codex(_flag("r2")))
    _any_text(site)
    [left] = site.run(site.parts.cards.refused_parts, viewer="")
    assert left.part.place == "/x_other"
    assert site.codex(_flag("r1")).status_code == 200


def test_the_cli_approves_any_text(monkeypatch, tmp_path):
    """`latet server new-parts approve <card> --any-text N` sends the parts it names as any text, among those it
    approves; one not among its `--part` stops before anything is asked."""
    from latet.cli import server as server_cli

    asked: list[tuple[str, str, Any]] = []

    def call(method: str, where: str, body: Any = None, **given: Any) -> dict[str, Any]:
        asked.append((method, where, body))
        return {"ok": True, "state": "approved", "approvals": ["a0123456789"]}

    monkeypatch.setattr(server_cli, "admin_call", call)
    monkeypatch.setenv("LATET_SERVER_URL", "https://latet.example.test")
    monkeypatch.setenv("LATET_DATA_DIR", str(tmp_path / "data"))
    _no_agent(monkeypatch)
    done = CliRunner().invoke(_cli(), ["server", "new-parts", "approve", "c0123456789", "--any-text", "0"])
    assert done.exit_code == 0, done.output
    assert asked == [("POST", "new-parts/c0123456789", {"action": "approve", "any_text": [0]})]
    assert "any text" in done.output
    both = ["approve", "c0123456789", "--part", "1", "--part", "0", "--any-text", "1"]
    assert CliRunner().invoke(_cli(), ["server", "new-parts", *both]).exit_code == 0
    assert asked[-1][2] == {"action": "approve", "parts": [0, 1], "any_text": [1]}
    for wrong in (["--part", "0", "--any-text", "1"], ["--any-text", "0", "--any-text", "0"], ["--any-text", "-1"]):
        stopped = CliRunner().invoke(_cli(), ["server", "new-parts", "approve", "c0123456789", *wrong])
        assert stopped.exit_code != 0, (wrong, stopped.output)
    assert len(asked) == 2
    refuse = CliRunner().invoke(_cli(), ["server", "new-parts", "refuse", "c0123456789", "--any-text", "0"])
    assert refuse.exit_code != 0 and len(asked) == 2
