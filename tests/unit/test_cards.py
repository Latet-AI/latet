"""Cards and refused parts (``notes/unknown-values-design.md`` §3 and §6): the exact set of new parts one request
carried, one card per set, scope, destination and request profile, which every request carrying that set joins, its
counts rising in memory and written at most once a minute; the tally of who met each part; deciding a card, whole or
part by part, a part a detector now stops taken off; a refused part's record, refusing it for 30 days, asked again once;
the quotas; what a viewer sees; and a computer's store of them, sealed and bound to a counter, deleted when decided."""

from __future__ import annotations

import asyncio
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, cast
from zoneinfo import ZoneInfo

import pytest

from latet.gateway.approved_parts import ApprovalsFull, ApprovedPart, Destination, PartsScope, approve_parts
from latet.gateway.cards import (
    CardBook,
    CardLimits,
    CardNotYours,
    CardStale,
    Decided,
    Slot,
    cut_example,
)
from latet.gateway.new_parts import NewPart
from latet.state.local import LocalParts
from latet.storage.db import Store

from ..conftest import ROOT_KEY

if TYPE_CHECKING:
    from latet.state.protocols import PartsBackend

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
OPENAI = Destination("openai", "https://api.openai.com:443")
PROFILE = "openai.responses.1"
ME = PartsScope("identity", "")  # a computer's: you
COMPANY = PartsScope("company", "")
EFFORT = NewPart("value", "/reasoning/effort", "", "string", "ultra", 5, "responses.reasoning.effort")
VERBOSITY = NewPart("value", "/text/verbosity", "", "string", "whisper", 7, "responses.text.verbosity")
_ID_VALUE = "at_0193b5f2-7c1d-7e2a-9f3b-4c5d6e7f8a9b"
ID = NewPart("id", "/input/*/id", "", "string", "at_<uuid>", len(_ID_VALUE), "responses.id")
MEMBER = NewPart("member", "/x_tenant_marker", "", "string", "orion-blue", 10, "member")
OTHER_KEY = b"\x08" * 32


class Clock:
    """A clock that moves only when told."""

    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


class Counting:
    """A computer's backend, its writes of cards counted; every other call goes to it (``as_backend`` says so to the
    type checker)."""

    def __init__(self, inner: LocalParts) -> None:
        self._inner = inner
        self.writes = 0

    def __getattr__(self, name: str):
        return getattr(self._inner, name)

    async def write_cards(self, change):
        self.writes += 1
        return await self._inner.write_cards(change)


def _value(shown: str, place: str = "/reasoning/effort") -> NewPart:
    return NewPart("value", place, "", "string", shown, len(shown), "responses.reasoning.effort")


@pytest.fixture
def store(tmp_path):
    opened = Store(tmp_path / "latet.db", ROOT_KEY)
    yield opened
    opened.close()


@pytest.fixture
def clock():
    return Clock()


def as_backend(counting: Counting) -> PartsBackend:
    """``counting`` as the backend it stands in for: what it does not count goes to its inner one (``__getattr__``)."""
    return cast("PartsBackend", counting)


def _book(store, clock, **options):
    backend = Counting(LocalParts(store, clock=clock))
    return CardBook(as_backend(backend), clock=clock, **options), backend


def _fresh(store, clock, **options):
    """Another book over the same store: what a restart reads back."""
    return CardBook(LocalParts(store, clock=clock), clock=clock, **options)


async def _block(book, parts, *, requester="", scope=ME, destination=OPENAI, profile=PROFILE, label="Codex", **more):
    return await book.blocked(
        parts, requester=requester, scope=scope, destination=destination, profile=profile, label=label, **more
    )


async def _all_clean(card, parts):
    return parts


async def _decide(book, card_id, *, approve=True, parts=None, decider="", issuer="owner", recheck=_all_clean):
    return await book.decide(card_id, approve=approve, parts=parts, decider=decider, issuer=issuer, recheck=recheck)


def _on_disk(path: Path) -> bytes:
    """A database's file and its journal beside it, as they are on the disk."""
    return b"".join(p.read_bytes() for p in sorted(path.parent.glob(path.name + "*")) if p.is_file())


# --- joining a card ----------------------------------------------------------------------------------------------


async def test_the_same_set_joins_one_card(store, clock):
    """Review Focus 1: an agent retrying the same blocked request makes one card whose counts rise, written at most
    once a minute, never a card per retry."""
    book, backend = _book(store, clock)
    answers = {await _block(book, [EFFORT, ID]) for _ in range(20)}
    [(answer, card_id)] = answers
    assert answer == "waiting" and card_id.startswith("c") and len(card_id) == 11
    [view] = await book.cards(viewer="", history_on=True)
    assert view.id == card_id and [part.requests for part in view.parts] == [20, 20]
    assert all(part.people == 1 and part.alone for part in view.parts)
    assert backend.writes <= 2
    # The same set in another order, a minute on: its counts written once, and read back after a restart.
    clock.advance(seconds=60)
    assert await _block(book, [ID, EFFORT]) == ("waiting", card_id)
    assert backend.writes <= 2
    [view] = await _fresh(store, clock).cards(viewer="", history_on=True)
    assert [part.requests for part in view.parts] == [21, 21]
    # What waits in memory is written by a flush (the daemon's stop), and only then.
    for _ in range(3):
        await _block(book, [EFFORT, ID])
    writes = backend.writes
    await book.flush()
    await book.flush()
    assert backend.writes == writes + 1
    [view] = await _fresh(store, clock).cards(viewer="", history_on=True)
    assert [part.requests for part in view.parts] == [24, 24]


async def test_another_set_is_another_card_even_with_a_shared_part(store, clock):
    """Two sets are two cards, even where they share a part, so that one person's part never rides on a card many
    wait on; the shared part's counts are the part's own, and approving it on one card makes no second approval of it
    when the other card is approved."""
    book, _ = _book(store, clock)
    _, both = await _block(book, [EFFORT, VERBOSITY])
    _, alone = await _block(book, [EFFORT])
    assert both != alone
    views = {view.id: view for view in await book.cards(viewer="", history_on=True)}
    assert [part.shown for part in views[both].parts] == ["ultra", "whisper"]
    assert [part.shown for part in views[alone].parts] == ["ultra"]
    assert views[alone].parts[0].requests == 2 and views[both].parts[1].requests == 1
    first = await _decide(book, alone)
    assert first.state == "approved" and len(first.approvals) == 1
    assert [view.id for view in await book.cards(viewer="", history_on=True)] == [both]
    second = await _decide(book, both)
    rows, _ = await LocalParts(store).load()
    assert len(rows) == 2 and {row.part for row in rows} == {EFFORT, VERBOSITY}
    assert second.state == "approved" and set(second.approvals) == {row.id for row in rows}
    assert first.approvals[0] in second.approvals  # the approval already in force, named, not made again


async def test_three_requesters_are_not_alone(store, clock):
    book, _ = _book(store, clock)
    for person in ("u_emily", "u_mark", "u_daniel"):
        assert (await _block(book, [EFFORT], requester=person, scope=COMPANY))[0] == "waiting"
    await _block(book, [EFFORT], requester="u_emily", scope=COMPANY)
    [view] = await book.cards(viewer="u_mark", history_on=True)
    [part] = view.parts
    assert part.people == 3 and part.requests == 4 and not part.alone
    assert view.waiting_for == "security" and view.scope_kind == "company" and view.others == 0
    # A part one requester alone met is marked so.
    await _block(book, [VERBOSITY], requester="u_emily", scope=COMPANY)
    alone = [view for view in await book.cards(viewer="u_emily", history_on=True) if view.parts[0].shown == "whisper"]
    assert alone[0].parts[0].people == 1 and alone[0].parts[0].alone


async def test_a_viewer_sees_only_the_parts_their_requests_met(store, clock):
    """§6: a person sees, on a card, only the parts their own requests met, and a count of the others; a card none of
    whose parts they met is not theirs to see."""
    book, _ = _book(store, clock)
    _, emily = await _block(book, [EFFORT, VERBOSITY], requester="u_emily", scope=COMPANY)
    _, mark = await _block(book, [EFFORT], requester="u_mark", scope=COMPANY)
    views = {view.id: view for view in await book.cards(viewer="u_mark", history_on=True)}
    assert [part.shown for part in views[emily].parts] == ["ultra"] and views[emily].others == 1
    assert [part.index for part in views[emily].parts] == [0]
    assert [part.shown for part in views[mark].parts] == ["ultra"] and views[mark].others == 0
    assert await book.cards(viewer="u_alice", history_on=True) == []


async def test_history_off_shows_kinds_and_places_only(store, clock):
    book, _ = _book(store, clock)
    _, card_id = await _block(book, [EFFORT, ID, MEMBER], examples={ID.key(): _ID_VALUE})
    [view] = await book.cards(viewer="", history_on=False)
    assert [(part.kind, part.place, part.holder, part.shown, part.example) for part in view.parts] == [
        ("value", "/reasoning/effort", "", None, None),
        ("id", "/input/*/id", "", None, None),
        ("member", "/x_tenant_marker", "", None, None),
    ]
    assert [part.length for part in view.parts] == [None, None, None]  # Ruling R31: no length either
    assert (view.id, view.label, view.destination, view.scope_kind, view.waiting_for, view.opened) == (
        card_id,
        "Codex",
        "openai",
        "identity",
        "you",
        NOW,
    )
    [view] = await book.cards(viewer="", history_on=True)
    assert [(part.shown, part.example) for part in view.parts] == [
        ("ultra", None),
        ("at_<uuid>", "at_0193\N{HORIZONTAL ELLIPSIS}"),
        ("orion-blue", None),
    ]


async def test_each_requester_sees_only_their_own_example(store, clock):
    """Security 5 and §6: an ID's or a cache key's part is keyed by its shape, so everyone whose IDs have that shape
    meets one part; each sees the example of their own requests alone, never another person's, on their own card or
    another's. A requester none of whose requests carried one sees none."""
    book, _ = _book(store, clock)
    mark_id = "at_77aa" + _ID_VALUE[7:]
    _, card_id = await _block(book, [ID], requester="u_emily", scope=COMPANY, examples={ID.key(): _ID_VALUE})
    assert await _block(book, [ID], requester="u_mark", scope=COMPANY, examples={ID.key(): mark_id}) == (
        "waiting",
        card_id,
    )
    await _block(book, [ID], requester="u_daniel", scope=COMPANY)
    _, marks = await _block(book, [ID, EFFORT], requester="u_mark", scope=COMPANY, examples={ID.key(): mark_id})
    ours = {"u_emily": "at_0193\N{HORIZONTAL ELLIPSIS}", "u_mark": "at_77aa\N{HORIZONTAL ELLIPSIS}", "u_daniel": None}
    for reader in (book, _fresh(store, clock)):
        for viewer, example in ours.items():
            views = await reader.cards(viewer=viewer, history_on=True)
            assert {view.id for view in views} == {card_id, marks}  # each met the ID part of both
            assert [part.example for view in views for part in view.parts if part.kind == "id"] == [example] * len(
                views
            )


async def test_each_requester_sees_only_the_length_of_their_own_value(store, clock):
    """Ruling R27: a member's leaf the card shows no value of is keyed without its length, so requesters whose values
    differ in length meet one part; each sees the length of their own value alone. A requester beyond the ones a tally
    keeps sees nothing of the part, its length included. A value the card shows has one length for everyone."""
    book, _ = _book(store, clock)

    def unshown(length: int) -> NewPart:
        return NewPart("member", "/x_tenant_marker", "", "string", None, length, "member")

    _, card_id = await _block(book, [unshown(40), EFFORT], requester="u_emily", scope=COMPANY)
    for person, length in (("u_mark", 12), ("u_daniel", 7)):
        assert await _block(book, [unshown(length), EFFORT], requester=person, scope=COMPANY) == ("waiting", card_id)
    await book.flush()  # their joins, counted in memory, written for the restart below
    for reader in (book, _fresh(store, clock)):
        for viewer, length in (("u_emily", 40), ("u_mark", 12), ("u_daniel", 7)):
            [view] = await reader.cards(viewer=viewer, history_on=True)
            assert [(part.shown, part.length) for part in view.parts] == [(None, length), (EFFORT.shown, 5)]
            [hidden] = await reader.cards(viewer=viewer, history_on=False)  # Ruling R31: no length with it off
            assert [(part.shown, part.length) for part in hidden.parts] == [(None, None), (None, None)]
    for index in range(61):  # 64 requesters kept in all
        await _block(book, [unshown(20), EFFORT], requester=f"u_{index:02d}", scope=COMPANY)
    await _block(book, [unshown(99), EFFORT], requester="u_last", scope=COMPANY)
    assert await book.cards(viewer="u_last", history_on=True) == []
    [view] = await book.cards(viewer="u_mark", history_on=True)
    assert view.parts[0].length == 12 and view.parts[0].people == 64


def test_an_example_is_cut_to_its_prefix_and_four_characters():
    cache_key = NewPart("cache-key", "/prompt_cache_key", "", "string", "<uuid>", 36, "cache key")
    assert cut_example(ID, _ID_VALUE) == "at_0193\N{HORIZONTAL ELLIPSIS}"
    assert cut_example(cache_key, _ID_VALUE[3:]) == "0193\N{HORIZONTAL ELLIPSIS}"
    assert cut_example(ID, "at_" + "a" * 40) is None  # a value of another shape than the part's
    assert cut_example(EFFORT, "ultra") is None  # a value, a member and a model have no example
    assert cut_example(MEMBER, "orion-blue") is None


async def test_a_part_no_card_can_show_never_reaches_one(store, clock):
    """Ruling R13: a new value, ID, cache key or model is approved by what its card shows; one with nothing to show
    is refused by the walk and never reaches a card."""
    book, _ = _book(store, clock)
    unshown = NewPart("value", "/reasoning/effort", "", "string", None, 40, "responses.reasoning.effort")
    with pytest.raises(ValueError, match="never reaches"):
        await _block(book, [EFFORT, unshown])
    with pytest.raises(ValueError, match="one new part"):
        await _block(book, [])
    assert await book.cards(viewer="", history_on=True) == []


# --- refused parts -----------------------------------------------------------------------------------------------


async def test_a_refused_part_refuses_for_30_days_and_opens_no_card(store, clock):
    book, _ = _book(store, clock)
    _, card_id = await _block(book, [EFFORT, VERBOSITY])
    assert await _decide(book, card_id, approve=False) == Decided("refused", ())
    answer, effort = await _block(book, [EFFORT, VERBOSITY])
    assert answer == "refused" and effort is not None and effort.startswith("r") and len(effort) == 11
    answer, verbosity = await _block(book, [VERBOSITY, ID], examples={ID.key(): _ID_VALUE})
    assert answer == "refused" and verbosity not in (None, effort)
    answer, card_id = await _block(book, [ID])
    assert answer == "waiting"
    assert [view.id for view in await book.cards(viewer="", history_on=True)] == [card_id]  # the refused opened none
    clock.advance(days=30, seconds=-1)
    assert (await _block(book, [EFFORT]))[0] == "refused"
    clock.advance(seconds=1)
    assert (await _block(book, [EFFORT]))[0] == "waiting"  # its 30 days are over: it asks again
    kept = await LocalParts(store).load_cards()
    assert kept.refused == ()  # and the records went from the store at its next write


async def test_ask_again_once(store, clock):
    book, _ = _book(store, clock)
    _, card_id = await _block(book, [EFFORT])
    await _decide(book, card_id, approve=False)
    _, record = await _block(book, [EFFORT])
    with pytest.raises(CardNotYours):
        await book.ask_again(record, requester="u_stranger")
    assert await book.ask_again(record, requester="") is True
    assert await book.ask_again(record, requester="") is False  # once per record
    [kept] = await book.refused_parts(viewer="")
    assert kept.id == record and kept.asked_again
    # The part asks again: its next request opens a card.
    answer, again = await _block(book, [EFFORT])
    assert answer == "waiting"
    # Refused once more, it has a record of its own, asked again once too, and so across a restart.
    await _decide(book, again, approve=False)
    answer, second = await _block(book, [EFFORT])
    assert answer == "refused" and second != record
    assert await book.ask_again(second, requester="") is True
    assert await _fresh(store, clock).ask_again(second, requester="") is False
    assert await book.ask_again("r0000000000", requester="") is False


async def test_refused_records_are_bounded_per_scope(store, clock):
    book, _ = _book(store, clock, limits=CardLimits(refused_most=2))
    for word in ("one", "two", "three"):
        _, card_id = await _block(book, [_value(word)])
        await _decide(book, card_id, approve=False)
        clock.advance(seconds=1)
    assert [record.part.shown for record in await book.refused_parts(viewer="")] == ["two", "three"]
    assert (await _block(book, [_value("one")]))[0] == "waiting"  # the oldest went first


# --- deciding a card ---------------------------------------------------------------------------------------------


async def test_a_part_a_detector_now_stops_is_taken_off_at_approval(store, clock):
    """Review Focus 5: a value a detector stops since the card was opened (a vault entry added meanwhile) is taken off
    at approval and approved by nothing; the rest of the card is."""
    book, _ = _book(store, clock)
    _, card_id = await _block(book, [EFFORT, VERBOSITY])
    seen = []

    async def recheck(card, parts):
        seen.append((card.id, [part.shown for part in parts]))
        return [part for part in parts if part.shown != "whisper"]

    decided = await _decide(book, card_id, recheck=recheck)
    assert decided.state == "partly" and len(decided.approvals) == 1
    assert seen == [(card_id, ["ultra", "whisper"])]
    [row], _ = await LocalParts(store).load()
    assert row.part == EFFORT and row.id == decided.approvals[0] and row.issuer == "owner"
    assert await book.cards(viewer="", history_on=True) == []
    # Every part stopped: nothing approved, and the card is decided.
    _, other = await _block(book, [VERBOSITY])

    async def stops_all(card, parts):
        return []

    assert await _decide(book, other, recheck=stops_all) == Decided("refused", ())
    assert len((await LocalParts(store).load())[0]) == 1


async def test_a_decision_ends_the_cards_it_settles(store, clock):
    """Ruling R26: a decision also ends every other card of its scope, destination and profile whose every part is
    now approved or refused, since its next request can only pass or be refused; a card with a part still undecided
    stays. A refused part's record goes once that part is approved."""
    book, _ = _book(store, clock)
    _, emily_pr = await _block(book, [EFFORT, MEMBER], requester="u_emily", scope=COMPANY)
    _, emily_pq = await _block(book, [EFFORT, VERBOSITY], requester="u_emily", scope=COMPANY)
    _, mark_p = await _block(book, [EFFORT], requester="u_mark", scope=COMPANY)
    _, mark_q = await _block(book, [VERBOSITY], requester="u_mark", scope=COMPANY)
    _, elsewhere = await _block(book, [EFFORT], requester="u_mark", scope=COMPANY, profile="openai.chat.1")
    assert (await _decide(book, emily_pr, decider="u_daniel", issuer="security")).state == "approved"

    async def waiting():
        return {
            view.id for viewer in ("u_emily", "u_mark") for view in await book.cards(viewer=viewer, history_on=True)
        }

    assert await waiting() == {emily_pq, mark_q, elsewhere}  # another profile's card is another card's business
    with pytest.raises(CardStale):
        await _decide(book, mark_p, decider="u_daniel", issuer="security")
    # A refusal settles too: VERBOSITY refused on one card ends the other that holds nothing else undecided.
    await _decide(book, emily_pq, approve=False, parts=[1], decider="u_daniel", issuer="security")
    assert await waiting() == {elsewhere}
    assert {card.id for card in (await LocalParts(store).load_cards()).cards} == {elsewhere}

    # Refused, asked again, then approved on another card: the record goes.
    _, first = await _block(book, [_value("max2")])
    await _decide(book, first, approve=False)
    _, record = await _block(book, [_value("max2")])
    assert await book.ask_again(record, requester="") is True
    _, again = await _block(book, [_value("max2"), _value("max3", "/text/verbosity")])
    assert (await _decide(book, again)).state == "approved"
    assert await book.refused_parts(viewer="") == []
    assert [record.part.shown for record in (await LocalParts(store).load_cards()).refused] == ["whisper"]


async def test_a_routing_change_during_the_recheck_stops_the_decision(store, clock):
    """Ruling R26: who may decide is checked again once the re-check is done, before anything is written: central
    approvals turned on while the detectors read the parts send the card to the security team, and the person's
    decision writes nothing."""
    routes = {"identity": "you"}
    book, backend = _book(store, clock, routing=lambda scope: routes[scope.kind])
    _, card_id = await _block(book, [EFFORT])
    writes = backend.writes

    async def slow(card, parts):
        routes["identity"] = "security"
        return parts

    with pytest.raises(CardNotYours):
        await _decide(book, card_id, recheck=slow)
    assert backend.writes == writes and (await LocalParts(store).load())[0] == []
    [view] = await book.cards(viewer="", history_on=True)
    assert view.id == card_id and view.waiting_for == "security"


async def test_a_recheck_that_fails_decides_nothing(store, clock):
    book, backend = _book(store, clock)
    _, card_id = await _block(book, [EFFORT])
    writes = backend.writes

    async def broken(card, parts):
        raise RuntimeError("the detectors could not run")

    with pytest.raises(RuntimeError):
        await _decide(book, card_id, recheck=broken)
    assert backend.writes == writes and (await LocalParts(store).load())[0] == []
    assert [view.id for view in await book.cards(viewer="", history_on=True)] == [card_id]


async def test_part_by_part(store, clock):
    """A card is approved whole or part by part, or refused: either way it is decided, and a part neither approved
    nor refused comes back on a card of its own at its next request."""
    book, _ = _book(store, clock)
    _, card_id = await _block(book, [EFFORT, VERBOSITY, MEMBER])
    decided = await _decide(book, card_id, parts=[2, 0])
    assert decided.state == "partly" and len(decided.approvals) == 2
    rows, _ = await LocalParts(store).load()
    assert {row.part for row in rows} == {EFFORT, MEMBER}
    with pytest.raises(CardStale):
        await _decide(book, card_id)
    _, left = await _block(book, [VERBOSITY])
    for chosen in ([], [3], [0, 0], [True]):
        with pytest.raises(ValueError, match="indices"):
            await _decide(book, left, parts=chosen)
    _, card_id = await _block(book, [_value("max2"), _value("max3", "/text/verbosity")])
    assert await _decide(book, card_id, approve=False, parts=[1]) == Decided("refused", ())
    assert (await _block(book, [_value("max2")]))[0] == "waiting"
    assert (await _block(book, [_value("max3", "/text/verbosity")]))[0] == "refused"


async def test_who_decides_follows_the_routing(store, clock):
    """On a computer the person decides their own cards; a card that waits for the security team, the
    administration or a key's controllers is decided only by them (the routing a server's edition gives)."""
    book, _ = _book(store, clock)
    _, mine = await _block(book, [EFFORT])
    for decider, issuer in (("u_other", "owner"), ("", "security"), ("", "administration")):
        with pytest.raises(CardNotYours):
            await _decide(book, mine, decider=decider, issuer=issuer)
    _, company = await _block(book, [EFFORT], requester="u_emily", scope=COMPANY)
    with pytest.raises(CardNotYours):
        await _decide(book, company, decider="u_emily", issuer="person")
    assert (await _decide(book, company, decider="u_mark", issuer="security")).state == "approved"
    with pytest.raises(CardStale):
        await _decide(book, "c0000000000")

    key = PartsScope("key", "k_build")
    routed, _ = _book(store, clock, routing=lambda scope: "controllers" if scope.kind == "key" else "you")
    _, card_id = await _block(routed, [VERBOSITY], requester="k_build", scope=key)
    [view] = await routed.cards(viewer="k_build", history_on=True)
    assert view.waiting_for == "controllers"
    with pytest.raises(CardNotYours):
        await _decide(routed, card_id, decider="admin:t1", issuer="administration")
    decided = await _decide(routed, card_id, decider="u_daniel", issuer="controllers")
    rows, _ = await LocalParts(store).load()
    assert [row.issuer for row in rows if row.id in decided.approvals] == ["controllers"]


async def test_a_full_scope_of_approvals_keeps_the_card_waiting(store, clock):
    book, _ = _book(store, clock)
    rows: list[ApprovedPart] = []
    for index in range(128):
        rows += approve_parts(
            [_value(f"v{index}")],
            scope=ME,
            destination=OPENAI,
            profile=PROFILE,
            issuer="owner",
            approver="",
            requesters=("",),
            now=NOW,
            existing=rows,
        )
    await LocalParts(store).write_approvals(rows)
    _, card_id = await _block(book, [EFFORT])
    with pytest.raises(ApprovalsFull):
        await _decide(book, card_id)
    assert [view.id for view in await book.cards(viewer="", history_on=True)] == [card_id]
    assert len((await LocalParts(store).load())[0]) == 128


# --- quotas ------------------------------------------------------------------------------------------------------


async def test_quotas(store, clock):
    """Review I-10: new cards per requester are limited per hour; a requester's own oldest card drops first, never
    another's."""
    book, _ = _book(store, clock)

    async def emily(index):
        return await _block(book, [_value(f"v{index}")], requester="u_emily", scope=COMPANY)

    for index in range(12):
        assert (await emily(index))[0] == "waiting"
        clock.advance(minutes=1)
    assert await emily(12) == ("limit", "hour")  # why no card was opened (R49): the hour, not a full scope
    assert (await _block(book, [_value("m1")], requester="u_mark", scope=COMPANY))[0] == "waiting"
    assert (await emily(0))[0] == "waiting"  # a retry of a card already open is no new card
    clock.advance(hours=1)
    for index in range(12, 16):
        assert (await emily(index))[0] == "waiting"
    before = [view.id for view in await book.cards(viewer="u_emily", history_on=True)]
    assert len(before) == 16
    answer, newest = await emily(16)
    assert answer == "waiting"
    after = [view.id for view in await book.cards(viewer="u_emily", history_on=True)]
    assert len(after) == 16 and before[0] not in after and newest in after
    assert len(await book.cards(viewer="u_mark", history_on=True)) == 1
    with pytest.raises(CardStale):  # a dropped card is decided by no one
        await _decide(book, before[0], decider="u_mark", issuer="security")


async def test_a_full_scope_drops_the_requester_s_own_oldest_card(store, clock):
    book, _ = _book(store, clock, limits=CardLimits(company=3))
    opened = {}
    for name, person in (("e1", "u_emily"), ("m1", "u_mark"), ("m2", "u_mark")):
        opened[name] = (await _block(book, [_value(name)], requester=person, scope=COMPANY))[1]
        clock.advance(seconds=1)
    answer, newest = await _block(book, [_value("e2")], requester="u_emily", scope=COMPANY)
    assert answer == "waiting"
    assert [view.id for view in await book.cards(viewer="u_emily", history_on=True)] == [newest]
    assert [view.id for view in await book.cards(viewer="u_mark", history_on=True)] == [opened["m1"], opened["m2"]]
    # Someone with no card of their own to drop gets the limit.
    assert await _block(book, [_value("a1")], requester="u_alice", scope=COMPANY) == ("limit", "full")


class SharedHour:
    """The new cards each requester opened in the hour, as every process that opens them counts them (a server's
    instances, in Valkey): ``taken``, the slots each requester holds, some taken elsewhere; what each call asked.
    ``answering``: False, the count does not answer (each slot uncounted)."""

    def __init__(self, *, answering: bool = True, **taken: int) -> None:
        self.taken = dict(taken)
        self.answering = answering
        self.asked: list[tuple[str, int, float]] = []
        self.given: list[str] = []

    async def take(self, requester: str, limit: int, window: float) -> Slot:
        self.asked.append((requester, limit, window))
        if not self.answering:
            return "uncounted"
        self.taken[requester] = self.taken.get(requester, 0) + 1
        return "counted" if self.taken[requester] <= limit else "past"

    async def give_back(self, requester: str) -> None:
        self.given.append(requester)
        self.taken[requester] = max(0, self.taken.get(requester, 0) - 1)


async def test_a_shared_hour_past_its_limit_opens_no_card(store, clock):
    """M6: on a server the 12 new cards of an hour are a requester's on every instance together. Emily opened 12
    through the other instances already: this book, which opened none of them, opens no card of hers (the hour, as its
    own count would say it), writes nothing, and opens Mark's; joining a card already open takes no slot."""
    shared = SharedHour(u_emily=11)
    book, backend = _book(store, clock, shared_hour=shared)
    answer, opened = await _block(book, [_value("e1")], requester="u_emily", scope=COMPANY)
    assert answer == "waiting" and shared.asked == [("u_emily", 12, 3600.0)]  # her twelfth, in the hour
    writes = backend.writes
    assert await _block(book, [_value("e2")], requester="u_emily", scope=COMPANY) == ("limit", "hour")
    assert backend.writes == writes and [view.id for view in await book.cards(viewer="u_emily", history_on=True)] == [
        opened
    ]
    assert (await _block(book, [_value("m1")], requester="u_mark", scope=COMPANY))[0] == "waiting"
    asked = len(shared.asked)
    assert await _block(book, [_value("e1")], requester="u_emily", scope=COMPANY) == ("waiting", opened)
    assert len(shared.asked) == asked  # a request that joins her card opens none


async def test_the_book_s_own_count_still_applies_and_is_weighed_first(store, clock):
    """The shared hour is beside the book's own count, never instead of it (a computer's only one, and a server's when
    Valkey does not answer): past its own 12, or with the scope full and none of the requester's own to drop, the book
    answers without asking the shared count, which never takes a slot for a card that is not opened."""
    shared = SharedHour()
    book, _ = _book(store, clock, limits=CardLimits(per_hour=2, company=3), shared_hour=shared)
    for name in ("e1", "e2"):
        assert (await _block(book, [_value(name)], requester="u_emily", scope=COMPANY))[0] == "waiting"
    assert await _block(book, [_value("e3")], requester="u_emily", scope=COMPANY) == ("limit", "hour")
    assert (await _block(book, [_value("m1")], requester="u_mark", scope=COMPANY))[0] == "waiting"
    assert await _block(book, [_value("a1")], requester="u_alice", scope=COMPANY) == ("limit", "full")
    assert [who for who, _, _ in shared.asked] == ["u_emily", "u_emily", "u_mark"]
    assert shared.taken == {"u_emily": 2, "u_mark": 1}


async def test_a_card_whose_write_fails_gives_its_slot_back(store, clock):
    """A card whose write fails was not opened: the slot it took in the shared hour is given back, and the request
    fails as it did (its agent told it waits, ``forward.carded``). A slot the count left uncounted (Valkey did not
    answer) is never given back: one counted for another card would go with it."""

    class Unanswered(Exception):
        """The store did not answer."""

    class Failing(LocalParts):
        async def write_cards(self, change):
            raise Unanswered

    shared = SharedHour()
    book = CardBook(Failing(store, clock=clock), clock=clock, shared_hour=shared)
    with pytest.raises(Unanswered):
        await _block(book, [_value("e1")], requester="u_emily", scope=COMPANY)
    assert shared.given == ["u_emily"] and shared.taken == {"u_emily": 0}
    shared = SharedHour(answering=False, u_emily=3)
    book = CardBook(Failing(store, clock=clock), clock=clock, shared_hour=shared)
    with pytest.raises(Unanswered):
        await _block(book, [_value("e1")], requester="u_emily", scope=COMPANY)
    assert shared.asked and shared.given == [] and shared.taken == {"u_emily": 3}


async def test_a_card_whose_write_is_cancelled_keeps_its_slot(store, clock):
    """A card's write cancelled while it runs (its request gone) may have been kept: its slot stays counted, never
    given back, so that the hour errs on counting it."""
    writing = asyncio.Event()

    class Endless(LocalParts):
        async def write_cards(self, change):
            writing.set()
            await asyncio.Event().wait()  # never answers: the request is cancelled meanwhile
            return await super().write_cards(change)

    shared = SharedHour()
    book = CardBook(Endless(store, clock=clock), clock=clock, shared_hour=shared)
    opening = asyncio.create_task(_block(book, [_value("e1")], requester="u_emily", scope=COMPANY))
    await asyncio.wait_for(writing.wait(), 5)
    opening.cancel()
    with pytest.raises(asyncio.CancelledError):
        await opening
    assert shared.given == [] and shared.taken == {"u_emily": 1}


# --- a card nobody decides ---------------------------------------------------------------------------------------

# Every scope a card can wait in, with whose requests open it: a computer's, a person's, an API key's, the company's.
SCOPES = {
    "computer": (ME, ""),
    "person": (PartsScope("identity", "u_emily"), "u_emily"),
    "key": (PartsScope("key", "k_build"), "k_build"),
    "company": (COMPANY, "u_emily"),
}


@pytest.mark.parametrize("whose", list(SCOPES))
async def test_a_card_nobody_decides_ends_30_days_after_it_opened(store, clock, whose):
    """In every scope: a card nobody decides waits and is joined 29 days after it opened, by the book's clock; from its
    30th day it is left out of every read before anything is written, and a decision on it decides nothing; then it is
    dropped where the records past their days go, as a card dropped today is: its tallies go with it (a company card's
    other requester's meetings too), and nothing is approved. The next request that carries its set opens a new card,
    which counts in the hour, the book's own and the one every instance shares; a younger card stays."""
    scope, requester = SCOPES[whose]
    shared = SharedHour()
    book, backend = _book(store, clock, limits=CardLimits(per_hour=1), shared_hour=shared)

    async def block(*parts, by=requester):
        return await _block(book, list(parts), requester=by, scope=scope)

    async def read() -> list[list[str]]:
        """The cards that wait, as each read gives them: the viewer's, the decider's, by id, and their count."""
        return [
            [view.id for view in await book.cards(viewer=requester, history_on=True)],
            [card.id for card, _tallies in await book.deciding()],
            sorted(await book.waiting()),
            [str(await book.count())],
        ]

    _, old = await block(EFFORT, MEMBER)
    if whose == "company":
        assert await block(EFFORT, MEMBER, by="u_mark") == ("waiting", old)
    clock.advance(days=2)
    shared.taken.clear()  # another hour, on every instance too
    _, young = await block(VERBOSITY)
    clock.advance(days=27)  # 29 days after it opened: it waits, and a request joins it
    assert await block(EFFORT, MEMBER) == ("waiting", old)
    assert await read() == [[old, young], [old, young], sorted([old, young]), ["2"]]
    clock.advance(days=1, seconds=-1)
    assert await read() == [[old, young], [old, young], sorted([old, young]), ["2"]]
    clock.advance(seconds=1)  # 30 days: it waits no more, in every read, before anything is written
    writes = backend.writes
    assert await read() == [[young], [young], [young], ["1"]]
    assert await book.cards(viewer="u_mark", history_on=True) == []
    deciders = ((requester, "person"), ("", "owner"), ("u_daniel", "security"), ("admin:t1", "administration"))
    for decider, issuer in deciders:  # whoever it waited for
        with pytest.raises(CardStale):
            await _decide(book, old, decider=decider, issuer=issuer)
    assert backend.writes == writes and (await LocalParts(store).load())[0] == []
    assert sorted(card.id for card in (await LocalParts(store).load_cards()).cards) == sorted([old, young])
    clock.advance(days=1)  # 31 days: the next request that carries its set opens a new card, counted in the hour
    shared.taken.clear()
    asked = len(shared.asked)
    answer, again = await block(EFFORT, MEMBER)
    assert answer == "waiting" and again not in (old, young)
    assert shared.asked[asked:] == [(requester, 1, 3600.0)]
    assert await block(_value("max2")) == ("limit", "hour")  # the book's own hour counts it too
    kept = await LocalParts(store).load_cards()  # the old card and its tallies gone from the store
    assert {card.id for card in kept.cards} == {again, young}
    assert sorted((tally.part.shown, tally.requesters, tally.requests) for tally in kept.tallies) == [
        ("orion-blue", (requester,), 1),
        ("ultra", (requester,), 1),
        ("whisper", (requester,), 1),
    ]
    assert (await LocalParts(store).load())[0] == []  # nothing approved


async def test_a_card_that_ends_while_its_parts_are_read_again_is_not_decided(store, clock):
    """A card read by a decision whose 30 days end while its parts are read again with every detector is decided by
    nothing: the decision answers as for any card that went meanwhile, and nothing is approved."""
    book, _ = _book(store, clock)
    _, card_id = await _block(book, [EFFORT])
    clock.advance(days=30, seconds=-1)

    async def slow(card, parts):
        clock.advance(seconds=1)
        return parts

    with pytest.raises(CardStale):
        await _decide(book, card_id, recheck=slow)
    assert (await LocalParts(store).load())[0] == [] and await book.count() == 0


async def test_a_card_s_30_days_are_counted_in_seconds_across_a_clock_change(store):
    """A card's 30 days are 30 times 86,400 seconds from when it opened, whatever zone its book's clock gives the time
    in (a server's is the database session's): opened in Rome at noon on 20 March, before the clocks went forward on
    the 29th, it still waits one second short of them, at 12:59:59 on 19 April, and waits no more at them. Counted in
    Rome's days, it ended at noon."""
    rome = ZoneInfo("Europe/Rome")
    clock = Clock(datetime(2026, 3, 20, 12, 0, tzinfo=rome))
    book, _ = _book(store, clock)
    await _block(book, [EFFORT])
    ends = clock.now.timestamp() + 30 * 86_400
    clock.now = datetime.fromtimestamp(ends - 1, rome)
    assert (clock.now.hour, clock.now.minute) == (12, 59) and await book.count() == 1
    clock.now = datetime.fromtimestamp(ends, rome)
    assert await book.count() == 0


async def test_a_refusal_s_30_days_are_counted_in_seconds_across_a_clock_change(store):
    """A refused part's 30 days are 30 times 86,400 seconds from the refusal, whatever zone its book's clock gives the
    time in: refused in Rome at noon on 20 March, before the clocks went forward on the 29th, it still refuses its
    request one second short of them, at 12:59:59 on 19 April, and lifts at them. Counted in Rome's days, it ended an
    hour early, at noon."""
    rome = ZoneInfo("Europe/Rome")
    clock = Clock(datetime(2026, 3, 20, 12, 0, tzinfo=rome))
    book, _ = _book(store, clock)
    _, card_id = await _block(book, [EFFORT])
    await _decide(book, card_id, approve=False)
    ends = clock.now.timestamp() + 30 * 86_400
    clock.now = datetime.fromtimestamp(ends - 1, rome)
    assert (clock.now.hour, clock.now.minute) == (12, 59) and (await _block(book, [EFFORT]))[0] == "refused"
    assert len(await book.refused_parts(viewer="")) == 1 == len(await book.refused_records())
    clock.now = datetime.fromtimestamp(ends, rome)
    assert (await _block(book, [EFFORT]))[0] == "waiting"


async def test_a_flush_drops_a_card_past_its_days(store, clock):
    """The daemon's stop (``flush``) writes the drop of a card past its 30 days, its tallies with it, approving
    nothing, with no request first."""
    book, _ = _book(store, clock)
    await _block(book, [EFFORT, MEMBER])
    clock.advance(days=30)
    assert len((await LocalParts(store).load_cards()).cards) == 1  # nothing written yet
    await book.flush()
    kept = await LocalParts(store).load_cards()
    assert (kept.cards, kept.tallies) == ((), ()) and (await LocalParts(store).load())[0] == []


# --- a computer's store ------------------------------------------------------------------------------------------


async def test_cards_are_sealed_on_disk(tmp_path, store, clock):
    """A card, a tally and a refused part's record hold a request's values, a member's name, an ID's example and
    their places: sealed with the vault's key, none of them in the database's file nor its journal; and a decided
    card's sealed data goes."""
    book, _ = _book(store, clock)
    member = NewPart("member", "/x_tenant_marker/codename", "message:user", "string", "orion-blue", 10, "member")
    _, card_id = await _block(
        book, [EFFORT, ID, member], requester="u_emily", label="Hermes Agent", examples={ID.key(): _ID_VALUE}
    )
    _, refused = await _block(book, [VERBOSITY], requester="u_emily")
    await _decide(book, refused, approve=False)
    clear = (
        b"ultra",
        b"whisper",
        b"orion-blue",
        b"x_tenant_marker",
        b"codename",
        b"/reasoning/effort",
        b"message:user",
        b"at_<uuid>",
        b"at_0193",
        b"0193b5f2",
        b"Hermes Agent",
        b"u_emily",
        b"api.openai.com",
        b"openai.responses",
    )
    for checkpoint in (False, True):
        if checkpoint:
            store._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        on_disk = _on_disk(tmp_path / "latet.db")
        assert not [text for text in clear if text in on_disk]
    again = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        kept = await LocalParts(again).load_cards()
        assert [card.id for card in kept.cards] == [card_id] and len(kept.tallies) == 3 and len(kept.refused) == 1
    finally:
        again.close()
    stranger = Store(tmp_path / "latet.db", OTHER_KEY)
    try:
        kept = await LocalParts(stranger).load_cards()
        assert (kept.cards, kept.tallies, kept.refused) == ((), (), ())  # another root key's: they count for nothing
    finally:
        stranger.close()
    # Decided, its sealed data goes, and so do the tallies no card waiting holds; its counter row stays.
    await _decide(book, card_id)
    raw = sqlite3.connect(tmp_path / "latet.db", isolation_level=None)
    try:
        assert raw.execute("SELECT COUNT(*) FROM cards").fetchone() == (0,)
        assert raw.execute("SELECT COUNT(*) FROM part_tally").fetchone() == (0,)
        assert raw.execute("SELECT COUNT(*) FROM refused_parts").fetchone() == (1,)
        [(counter, ended)] = raw.execute("SELECT counter, ended FROM card_counters WHERE id = ?", (card_id,)).fetchall()
        assert counter == 2 and ended == int(NOW.timestamp())
        # The two decided cards' counter rows and the refused part's: a tally's counter row goes with the tally.
        assert raw.execute("SELECT COUNT(*) FROM card_counters").fetchone() == (3,)
    finally:
        raw.close()


async def test_a_decided_card_written_back_does_not_return(tmp_path, store, clock):
    """A card's row is sealed with its scope, its id and the counter it was written at, and its counter row, sealed
    too, keeps the highest write: a decided card's row written back, its counter's clear column set back, or a row's
    bytes moved to another id, brings back nothing."""
    book, _ = _book(store, clock)
    _, card_id = await _block(book, [EFFORT])
    _, other = await _block(book, [VERBOSITY])
    _, third = await _block(book, [ID])
    raw = sqlite3.connect(tmp_path / "latet.db", isolation_level=None)
    try:
        [old] = raw.execute("SELECT scope, counter, data FROM cards WHERE id = ?", (card_id,)).fetchall()
        await _decide(book, card_id, approve=False)
        raw.execute("INSERT INTO cards (id, scope, counter, data) VALUES (?, ?, ?, ?)", (card_id, *old))
        assert {card.id for card in (await LocalParts(store).load_cards()).cards} == {other, third}
        raw.execute("UPDATE card_counters SET counter = 1, ended = NULL WHERE id = ?", (card_id,))
        assert {card.id for card in (await LocalParts(store).load_cards()).cards} == {other, third}
        assert {view.id for view in await _fresh(store, clock).cards(viewer="", history_on=True)} == {other, third}
        with pytest.raises(CardStale):
            await _decide(_fresh(store, clock), card_id)
        # Another card's bytes under a third card's id, at its very counter, open as nothing.
        [moved] = raw.execute("SELECT data FROM cards WHERE id = ?", (other,)).fetchall()
        raw.execute("UPDATE cards SET data = ? WHERE id = ?", (moved[0], third))
        assert [card.id for card in (await LocalParts(store).load_cards()).cards] == [other]
    finally:
        raw.close()
    # The next write takes out what no longer reads; 30 days after, the decided card's counter row goes too.
    clock.advance(days=30)
    await _block(book, [_value("max2")])
    raw = sqlite3.connect(tmp_path / "latet.db", isolation_level=None)
    try:
        assert raw.execute("SELECT COUNT(*) FROM cards WHERE id = ?", (card_id,)).fetchone() == (0,)
        assert raw.execute("SELECT COUNT(*) FROM card_counters WHERE id = ?", (card_id,)).fetchone() == (0,)
    finally:
        raw.close()


async def test_approvals_written_with_their_card_end_it(store, clock):
    """``write_approvals(rows, card=...)`` ends the card they decide in the same transaction."""
    book, _ = _book(store, clock)
    _, card_id = await _block(book, [EFFORT])
    rows = approve_parts(
        [EFFORT],
        scope=ME,
        destination=OPENAI,
        profile=PROFILE,
        issuer="owner",
        approver="",
        requesters=("",),
        now=NOW,
        existing=(),
    )
    parts = LocalParts(store, clock=clock)
    assert await parts.write_approvals(rows, card=card_id) == 1
    assert (await parts.load_cards()).cards == () and (await parts.load())[0] == rows


async def test_no_value_or_place_is_in_what_formats_a_card(store, clock):
    """R-79: a card, a tally, a refused part, their views and what a backend is given hold the client's text; what
    formats them names ids, kinds, counts and states alone."""
    book, _ = _book(store, clock)
    _, card_id = await _block(book, [EFFORT, ID, MEMBER], examples={ID.key(): _ID_VALUE})
    _, refused = await _block(book, [VERBOSITY])
    await _decide(book, refused, approve=False)
    kept = await LocalParts(store).load_cards()
    [view] = await book.cards(viewer="", history_on=True)
    [record] = await book.refused_parts(viewer="")
    things = [kept, *kept.cards, *kept.tallies, *kept.refused, view, *view.parts, record, book]
    for thing in things:
        text = repr(thing) + str(thing)
        for client_text in ("ultra", "whisper", "orion-blue", "x_tenant_marker", "/reasoning", "at_", "Codex"):
            assert client_text not in text, (type(thing).__name__, client_text)
    assert card_id in repr(kept.cards[0])


# --- read again (a server's space, whose cards other processes write: Ruling R37) --------------------------------


class _Moving(Counting):
    """A backend whose counter every write moves by one, as a server's does (``space_parts.PgParts``)."""

    def __init__(self, inner: LocalParts, counter: int = 10) -> None:
        super().__init__(inner)
        self.counter = counter

    async def write_cards(self, change):
        await super().write_cards(change)
        self.counter += 1
        return self.counter


async def test_a_reading_again_for_this_book_s_own_write_keeps_its_counts(store, clock):
    """A reading again asked for the counter the book's own last write made (nothing another process wrote since) has
    nothing to read: the counts it holds in memory and has not written stay. One asked for a later counter reads the
    backend again, those counts given up."""
    backend = _Moving(LocalParts(store, clock=clock))
    book = CardBook(as_backend(backend), clock=clock)
    await book.reread(backend.counter)  # memory holds what the backend holds at 10
    _, card_id = await _block(book, [EFFORT])  # opened: written at 11
    await _block(book, [EFFORT])  # joined: counted in memory, written at most once a minute
    await book.reread(backend.counter)
    [view] = await book.cards(viewer="", history_on=True)
    assert view.id == card_id and view.parts[0].requests == 2
    await book.reread(backend.counter + 1)  # another process wrote at 12
    [view] = await book.cards(viewer="", history_on=True)
    assert view.parts[0].requests == 1  # as written


async def test_a_decision_whose_re_check_spans_a_reading_again_is_not_stale(store, clock):
    """The card a decision read is the same card once memory is read again while its parts are re-checked (another
    object, equal): it is decided, never answered as stale."""
    book, _ = _book(store, clock)
    _, card_id = await _block(book, [EFFORT])

    async def read_again_meanwhile(card, parts):
        await book.reread()
        return parts

    decided = await _decide(book, card_id, recheck=read_again_meanwhile)
    assert decided.state == "approved" and await book.cards(viewer="", history_on=True) == []
