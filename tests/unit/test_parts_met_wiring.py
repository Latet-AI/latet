"""Every request a company book judges and blocks is in the record of who met each company field first
(``notes/company-met-record-design.md`` §5.2): ``NewParts.blocked`` gives its parts to the company's record (its
``met``, a ``state.protocols.MetRecord``) before anything else is decided about it, whatever follows (a card opened or
joined, a refused part's record, a limit, a request too large), under the scope the company's card of it would have,
whoever decides the requester's cards now. So is every request an approval of the requester's own lets through (the
addendum's A.3), before it leaves: ``NewParts.passed`` gives the record each part such an approval admitted, by its
value, or by its field where it was approved as any text, and nothing a company approval admitted; the approvals are
vetted again after the record's wait, so that a revoke meanwhile stops the send. Without a company (a computer, a
Community server), nothing is written. A fake record and a computer's stores: Community's suite, which never imports
Latet Enterprise."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import threading
from collections.abc import Awaitable, Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from starlette.testclient import TestClient

from latet.gateway.app import GatewayConfig, create_app
from latet.gateway.approved_parts import Destination, PartsScope, approve_parts
from latet.gateway.forward import RequestParts
from latet.gateway.new_parts import NewPart
from latet.gateway.parts_service import PARTS_MOST, NewParts, detectors_recheck
from latet.state.local import LocalParts
from latet.storage.db import Store

from ..conftest import ROOT_KEY
from ..request_recorder import RecordingClient, RecordingTransport
from .test_mediate_new_parts import CHATGPT as CHATGPT_ROUTE
from .test_mediate_new_parts import _mediator
from .test_request_new_parts_http import ANTHROPIC, T0, _Answers, _Site, _waited
from .test_request_ws_new_parts import WORDS, _frame, _socket
from .test_request_ws_new_parts import _Site as _SocketSite

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
CHATGPT = Destination("chatgpt", "https://chatgpt.com:443")
PROFILE = "chatgpt.codex.responses.1"
COMPANY = PartsScope("company", "")
EMILY, MARK, KEY = "u_emily", "u_mark", "u_billingci"
EFFORT_ULTRA = ("value", "/reasoning/effort", "", "string", "ultra")  # the key of Codex's new reasoning effort


def value(shown: str) -> NewPart:
    """A new value of the reasoning effort."""
    return NewPart("value", "/reasoning/effort", "", "string", shown, len(shown), "responses.reasoning.effort")


def member(shown: str) -> NewPart:
    """A new field's value, a string: what an approval of any text there admits (design §4a)."""
    return NewPart("member", "/x_flag", "", "string", shown, len(shown), "member")


@dataclasses.dataclass(frozen=True)
class Meeting:
    """One meeting the record was given."""

    parts: tuple[NewPart, ...]
    requester: str
    kind: str
    scope: PartsScope
    destination: Destination
    profile: str


@dataclasses.dataclass(frozen=True)
class Passing:
    """One request let through by approvals of the requester's own, as the record was given it: the parts by their
    value, and those by their field alone."""

    values: tuple[NewPart, ...]
    fields: tuple[NewPart, ...]
    requester: str
    kind: str
    scope: PartsScope
    destination: Destination
    profile: str


class Meetings:
    """A fake record: each meeting and each passing request it is given, noted in ``said`` once the loop has turned (as
    a write in a thread would be), beside what the company's cards were asked (``"card"``). ``during``: what runs while
    a passing request waits for it, before it is noted."""

    def __init__(self, said: list[Any]) -> None:
        self.said = said
        self.during: Callable[[], Awaitable[None]] | None = None

    async def meet(
        self,
        parts: Sequence[NewPart],
        *,
        requester: str,
        kind: str,
        scope: PartsScope,
        destination: Destination,
        profile: str,
    ) -> None:
        await asyncio.sleep(0)
        self.said.append(Meeting(tuple(parts), requester, kind, scope, destination, profile))

    async def passed(
        self,
        values: Sequence[NewPart],
        fields: Sequence[NewPart],
        *,
        requester: str,
        kind: str,
        scope: PartsScope,
        destination: Destination,
        profile: str,
    ) -> None:
        await asyncio.sleep(0)
        if self.during is not None:
            await self.during()
        self.said.append(Passing(tuple(values), tuple(fields), requester, kind, scope, destination, profile))


def passings(said: list[Any]) -> list[Passing]:
    """The passing requests the record was given, in order."""
    return [one for one in said if isinstance(one, Passing)]


async def _all_clean(record: Any, parts: tuple[NewPart, ...]) -> tuple[NewPart, ...]:
    return parts


@dataclasses.dataclass
class Site:
    """A space's ``NewParts`` and the company's beside it, each over a store of its own, and what the record and the
    company's cards were told, in order."""

    space: NewParts
    company: NewParts
    said: list[Any]

    async def blocked(self, parts: Sequence[NewPart], *, requester: str = EMILY, own: bool = False) -> Any:
        return await self.space.blocked(
            parts, requester=requester, destination=CHATGPT, profile=PROFILE, label="Codex", own=own
        )


@pytest.fixture
def site_of(tmp_path, monkeypatch) -> Iterator[Callable[..., Site]]:
    """``site_of(routing=..., kind=..., company=..., met=..., company_counts=...)``: a space of ``kind`` whose cards
    ``routing`` sends (to the security team, by default), given the company's ``NewParts`` (``company``), which has the
    fake record (``met``); the company's approvals apply where ``company_counts`` says so."""
    opened: list[Store] = []

    def made(
        *,
        routing: str = "security",
        kind: str = "identity",
        company: bool = True,
        met: bool = True,
        company_counts: bool = False,
    ) -> Site:
        said: list[Any] = []
        stores = [Store(tmp_path / f"latet-{len(opened) + n}.db", ROOT_KEY) for n in range(2)]
        opened.extend(stores)
        theirs = NewParts(
            LocalParts(stores[0], clock=lambda: NOW),
            clock=lambda: NOW,
            changed=lambda: None,
            routing=lambda _requester: "security",
            recheck=_all_clean,
            met=Meetings(said) if met else None,
        )
        asked = theirs.cards.blocked

        async def carded(*args: Any, **kwargs: Any) -> Any:
            said.append("card")
            return await asked(*args, **kwargs)

        monkeypatch.setattr(theirs.cards, "blocked", carded)
        space = NewParts(
            LocalParts(stores[1], clock=lambda: NOW),
            clock=lambda: NOW,
            changed=lambda: None,
            routing=lambda _requester: routing,
            company_counts=lambda: company_counts,
            recheck=_all_clean,
            kind="key" if kind == "key" else "identity",
            company=theirs if company else None,
        )
        return Site(space, theirs, said)

    yield made
    for store in opened:
        store.close()


@pytest.mark.parametrize("outcome", ["waiting", "refused", "hour", "full", "request"])
async def test_every_blocked_request_meets_its_parts_first(site_of, outcome):
    """Spec test 4: a request blocked as waiting, refused by a record that lasts, past the hour's or the company's
    cards, or carrying more parts than a card takes, gives the record every one of its parts, once, before anything is
    decided about it and before it is answered: under the company's scope, for its destination and profile."""
    site = site_of()
    parts = [value("ultra"), value("mega")]
    if outcome == "refused":
        _, card = await site.blocked(parts)
        await site.company.decide_card(card, approve=False, decider=MARK, issuer="security")
        site.said.clear()
    elif outcome == "hour":
        site.company.cards.limits = dataclasses.replace(site.company.cards.limits, per_hour=0)
    elif outcome == "full":
        site.company.cards.limits = dataclasses.replace(site.company.cards.limits, company=0)
    elif outcome == "request":
        parts = [value(f"v{n}") for n in range(PARTS_MOST + 1)]
    answer, held = await site.blocked(parts)
    expected = {"waiting": "waiting", "refused": "refused"}.get(outcome, "limit")
    assert answer == expected and (held == outcome if answer == "limit" else isinstance(held, str))
    [meeting, *after] = site.said
    assert after == ([] if outcome == "request" else ["card"])  # the record first, then the company's cards
    assert isinstance(meeting, Meeting) and {part.key() for part in meeting.parts} == {part.key() for part in parts}
    where = (meeting.requester, meeting.kind, meeting.scope, meeting.destination, meeting.profile)
    assert where == (EMILY, "identity", COMPANY, CHATGPT, PROFILE)


@pytest.mark.parametrize(("kind", "requester"), [("identity", EMILY), ("key", KEY)])
async def test_a_destination_of_one_s_own_meets_under_the_requester_s_scope(site_of, kind, requester):
    """A destination of the requester's own (a person's, or an API key's): the scope the company's card of it would
    have, the requester's."""
    site = site_of(kind=kind)
    assert (await site.blocked([value("ultra")], requester=requester, own=True))[0] == "waiting"
    meeting, card = site.said
    assert card == "card" and (meeting.requester, meeting.kind) == (requester, kind)
    assert meeting.scope == PartsScope(kind, requester)


class Broken:
    """A record that fails, against its word: its words are the client's."""

    async def meet(self, parts: Sequence[NewPart], **where: Any) -> None:
        raise RuntimeError("ultra at /reasoning/effort for u_emily")


@pytest.mark.parametrize("outcome", ["waiting", "refused", "hour", "full", "request"])
async def test_a_record_that_fails_leaves_the_answer_as_it_is(site_of, outcome, caplog):
    """A record that raises (``MetRecord.meet`` never should): the request is answered as it would be, waiting on the
    card it opened, refused by its record, past a limit or too large, and the log names the error's type alone."""
    site = site_of()
    parts = [value("ultra")]
    if outcome == "refused":
        _, card = await site.blocked(parts)
        await site.company.decide_card(card, approve=False, decider=MARK, issuer="security")
    elif outcome == "hour":
        site.company.cards.limits = dataclasses.replace(site.company.cards.limits, per_hour=0)
    elif outcome == "full":
        site.company.cards.limits = dataclasses.replace(site.company.cards.limits, company=0)
    elif outcome == "request":
        parts = [value(f"v{n}") for n in range(PARTS_MOST + 1)]
    site.company.met = Broken()
    answer, held = await site.blocked(parts)
    if outcome == "waiting":
        assert answer == "waiting" and held in await site.company.cards.waiting()
    elif outcome == "refused":
        assert answer == "refused" and held is not None
    else:
        assert (answer, held) == ("limit", outcome)
    said = [record.getMessage() for record in caplog.records if record.name == "latet.gateway.parts_service"]
    assert said == ["the record of who met a new part could not be written (RuntimeError)"]


@pytest.mark.parametrize(
    ("routing", "kind", "requester"),
    [("self", "identity", EMILY), ("controllers", "key", KEY), ("administration", "key", KEY)],
)
async def test_a_requester_whose_cards_stay_their_own_still_meets(site_of, routing, kind, requester):
    """A person who decides their own cards, a key whose cards go to its controllers or to the administration: its
    card is its own space's, never the company's, and the record holds the meeting under the company's scope all the
    same (§5.2), so that central approvals turned on later find it there."""
    site = site_of(routing=routing, kind=kind)
    answer, card = await site.blocked([value("ultra")], requester=requester)
    assert answer == "waiting" and card in await site.space.cards.waiting()
    assert await site.company.cards.waiting() == {}
    [meeting] = site.said  # the company's cards were never asked
    assert (meeting.requester, meeting.kind, meeting.scope) == (requester, kind, COMPANY)


async def test_without_a_company_nothing_meets(site_of):
    """Spec test 14 (Community): a space with no company, and one whose company keeps no record, write nothing."""
    for site in (site_of(company=False), site_of(met=False)):
        assert (await site.blocked([value("ultra")]))[0] == "waiting"
        assert all(said == "card" for said in site.said)


# --- a request let through by an approval of the requester's own (the addendum's A.3) ----------------------------------


async def approved(parts: NewParts, part: NewPart, *, scope: PartsScope, issuer: Any, any_text: bool = False) -> str:
    """An approval of ``part`` for ``scope`` (as any text, ``any_text``), issued by ``issuer``, kept in ``parts``' own
    store and read again: its id."""
    [row] = approve_parts(
        [part], any_text=any_text, scope=scope, destination=CHATGPT, profile=PROFILE, issuer=issuer, approver=MARK,
        requesters=(), now=NOW, existing=parts.approved.rows,
    )  # fmt: skip
    await parts.backend.write_approvals([row])
    await parts.refresh()
    return row.id


async def test_a_part_admitted_by_an_approval_of_one_s_own_is_passed_to_the_record(site_of):
    """Each part an approval of the requester's own scope admitted goes to the record, whoever issued it and whichever
    list keeps it: by its value for an approval of its value, by its field for one of any text; one a company approval
    admitted does not, nor does a request whose every part one admitted. The scope is the one the company's card of it
    would have, as ``blocked`` gives it: the company's, or the requester's own for a destination of theirs. A key's
    controllers' approval goes to it too, under the key's kind."""
    site = site_of(routing="self", company_counts=True)
    own = PartsScope("identity", EMILY)
    mine = await approved(site.space, value("ultra"), scope=own, issuer="person")
    wide = await approved(site.space, member("ab12cd34"), scope=own, issuer="person", any_text=True)
    everyone = await approved(site.company, value("mega"), scope=COMPANY, issuer="security")
    where = {"requester": EMILY, "destination": CHATGPT, "profile": PROFILE}
    sent = [value("ultra"), member("9f00e1a2"), value("mega")]
    admission = site.space.admission(sent, now=NOW, **where)
    assert admission.missing == () and admission.admitted == tuple(zip(sent, (mine, wide, everyone), strict=True))
    await site.space.passed(admission, **where)
    assert site.said == [
        Passing((value("ultra"),), (member("9f00e1a2"),), EMILY, "identity", COMPANY, CHATGPT, PROFILE)
    ]
    site.said.clear()
    await site.space.passed(site.space.admission([value("mega")], now=NOW, **where), **where)
    assert site.said == []  # everyone may send it

    # The security team's approval for Emily alone, at a destination of hers: kept in the company's list, of her scope.
    theirs = await approved(site.company, value("giga"), scope=own, issuer="security")
    admission = site.space.admission([value("giga"), value("ultra")], now=NOW, own=True, **where)
    assert admission.admitted == ((value("ultra"), mine), (value("giga"), theirs))
    await site.space.passed(admission, own=True, **where)
    assert site.said == [Passing((value("ultra"), value("giga")), (), EMILY, "identity", own, CHATGPT, PROFILE)]

    keyed = site_of(routing="controllers", kind="key", company_counts=True)
    controllers = await approved(keyed.space, value("ultra"), scope=PartsScope("key", KEY), issuer="controllers")
    admission = keyed.space.admission([value("ultra")], requester=KEY, destination=CHATGPT, profile=PROFILE, now=NOW)
    assert admission.admitted == ((value("ultra"), controllers),)
    await keyed.space.passed(admission, requester=KEY, destination=CHATGPT, profile=PROFILE)
    assert keyed.said == [Passing((value("ultra"),), (), KEY, "key", COMPANY, CHATGPT, PROFILE)]


async def test_a_request_s_parts_let_through_are_those_it_was_reviewed_with(site_of):
    """``RequestParts.admit`` keeps the approval of each part it lets through, and of no part that waits: one not
    approved before its reviewers were asked, approved since or not, is not among them."""
    site = site_of(routing="self")
    own = PartsScope("identity", EMILY)
    first = await approved(site.space, value("ultra"), scope=own, issuer="person")
    await approved(site.space, value("mega"), scope=own, issuer="person")
    parts = RequestParts(site.space, EMILY, CHATGPT, PROFILE, False)
    prepared = SimpleNamespace(unknown_members="ask", new_parts=[value("ultra"), value("mega")])
    parts.reviewed = frozenset({value("ultra").key()})
    admission = parts.admit(prepared, NOW)  # type: ignore[arg-type]
    assert admission.missing == (value("mega"),) and admission.admitted == ((value("ultra"), first),)


@pytest.fixture
def gateway_of(tmp_path) -> Iterator[Callable[..., tuple[_Site, list[Any]]]]:
    """``gateway_of(company=True)``: a computer's gateway whose ``NewParts`` (its owner deciding their own cards) is
    given the company's beside it, which keeps the fake record; without a company, the fake is given to the space's own
    ``NewParts``, which never writes to it. What the record was told, in order."""
    opened: list[tuple[list[Store], Any, TestClient]] = []

    def made(*, company: bool = True) -> tuple[_Site, list[Any]]:
        mediator = _mediator("ask")
        stores = [Store(tmp_path / f"gateway-{len(opened)}-{n}.db", ROOT_KEY) for n in range(2)]
        clock = {"now": T0}
        said: list[Any] = []
        theirs = NewParts(
            LocalParts(stores[0], clock=lambda: clock["now"]),
            clock=lambda: clock["now"],
            changed=lambda: None,
            recheck=_all_clean,
            met=Meetings(said),
        )
        parts = NewParts(
            LocalParts(stores[1], clock=lambda: clock["now"]),
            clock=lambda: clock["now"],
            changed=mediator.live_changed,
            recheck=detectors_recheck(mediator),
            company=theirs if company else None,
            met=None if company else Meetings(said),
        )
        transport = RecordingTransport(_Answers())
        clients: list[RecordingClient] = []

        def client() -> RecordingClient:
            clients.append(RecordingClient(transport))
            return clients[-1]

        settings = GatewayConfig(
            port=5283,
            upstreams=[CHATGPT_ROUTE, ANTHROPIC],
            mediator=mediator,
            client=client,
            new_parts=parts,
            exception_clock=lambda: clock["now"],
        )
        inbound = TestClient(create_app(settings), base_url="http://127.0.0.1:5283")
        inbound.__enter__()
        opened.append((stores, mediator, inbound))
        return _Site(inbound, transport, clients, settings, parts, mediator, clock), said

    yield made
    for stores, mediator, inbound in opened:
        inbound.__exit__(None, None, None)
        mediator.close()
        for store in stores:
            store.close()


def test_a_revoke_during_the_record_s_wait_stops_the_send(gateway_of):
    """Review Focus 1, over HTTP: a request its owner's approval lets through is given to the record before it leaves,
    and waits for it, unsent, however long it takes; sent once the record is written. One whose approval is revoked
    while it waits for the record is vetted again after the wait and not sent (its approvals ended: it waits again on a
    card), nothing of it reaching its provider."""
    site, said = gateway_of()
    _waited(site.codex())
    [approval] = site.approve().approvals
    record = site.parts.company.met if site.parts.company is not None else None
    assert isinstance(record, Meetings)
    seen: list[int] = []

    async def unsent() -> None:
        seen.append(site.sent())

    record.during = unsent
    assert site.codex().status_code == 200 and site.sent() == 1
    [passing] = passings(said)
    assert seen == [0]  # written before it left
    assert [part.key() for part in passing.values] == [EFFORT_ULTRA] and passing.fields == ()
    where = (passing.requester, passing.kind, passing.scope, passing.destination, passing.profile)
    assert where == ("", "identity", COMPANY, CHATGPT, PROFILE)

    entered, release = threading.Event(), asyncio.Event()

    async def held() -> None:
        entered.set()
        await release.wait()

    record.during = held
    with ThreadPoolExecutor(1) as pool:
        request = pool.submit(site.codex)
        assert entered.wait(30)
        done, _ = wait([request], timeout=0.5)
        assert not done and site.sent() == 1  # it waits for the record, unsent
        assert site.run(site.parts.revoke, approval, "")
        site.client.portal.call(release.set)  # type: ignore[union-attr]
        _waited(request.result(timeout=30))
    assert site.sent() == 1 and len(site.transport.sent) == 1  # nothing more reached its provider
    assert len(passings(said)) == 2 and len(site.cards()) == 1  # what it admitted waits again


def test_a_computer_records_nothing(gateway_of):
    """A computer (no company, so no record of the company's): a request its owner's approval lets through is sent as
    before, and nothing is given to any record, not even one its own ``NewParts`` were given."""
    site, said = gateway_of(company=False)
    _waited(site.codex())
    site.approve()
    assert site.codex().status_code == 200 and site.sent() == 1
    assert said == []


async def test_a_passing_frame_is_recorded_before_it_leaves(tmp_path):
    """Review Focus 5: a ``response.create`` frame its owner's approval lets through is given to the record once, and
    waits for it before it is written to its provider, under the requester's own scope (the tests' loopback route is a
    destination of one's own); a frame resting on no approval gives it nothing. A frame whose approval is revoked while
    it waits for the record is vetted again right before its send and not written to its provider (its approvals
    ended: it waits again on a card)."""
    mediator = _mediator("ask")
    stores = [Store(tmp_path / f"socket-{n}.db", ROOT_KEY) for n in range(2)]
    clock = {"now": T0}
    said: list[Any] = []
    record = Meetings(said)
    theirs = NewParts(
        LocalParts(stores[0], clock=lambda: clock["now"]),
        clock=lambda: clock["now"],
        changed=lambda: None,
        recheck=_all_clean,
        met=record,
    )
    parts = NewParts(
        LocalParts(stores[1], clock=lambda: clock["now"]),
        clock=lambda: clock["now"],
        changed=mediator.live_changed,
        recheck=detectors_recheck(mediator),
        company=theirs,
    )
    site = _SocketSite(mediator, parts, clock)
    try:
        async with _socket(site) as case:
            await case.frame(_frame())
            [approval] = (await site.approve()).approvals
            entered, release = asyncio.Event(), asyncio.Event()

            async def held() -> None:
                entered.set()
                await release.wait()

            record.during = held
            # The first frame its approval lets through, the approval revoked while it waits for the record.
            frame = asyncio.ensure_future(case.frame(_frame()))
            await asyncio.wait_for(entered.wait(), 3)
            assert await site.parts.revoke(approval, "")
            release.set()
            assert await frame == {"type": "error", "error": {"type": "latet_blocked", "message": WORDS}}
            assert case.sent == [] and len(passings(said)) == 1
            assert len(await site.cards()) == 1  # what it admitted waits again
            await site.approve()
            entered.clear()
            release.clear()
            frame = asyncio.ensure_future(case.frame(_frame()))
            await asyncio.wait_for(entered.wait(), 3)
            await asyncio.sleep(0.3)
            assert case.sent == [] and not frame.done()  # it waits for the record, unwritten to its provider
            release.set()
            event = await frame
            assert event["type"] == "response.created" and len(case.sent) == 1
            assert json.loads(case.sent[0])["reasoning"]["effort"] == "ultra"
            [_, passing] = passings(said)
            assert [part.key() for part in passing.values] == [EFFORT_ULTRA] and passing.fields == ()
            assert (passing.requester, passing.kind, passing.scope) == ("", "identity", PartsScope("identity", ""))
            assert (await case.frame(_frame(None)))["type"] == "response.created" and len(case.sent) == 2
            assert len(passings(said)) == 2  # it rests on no approval
    finally:
        mediator.close()
        for store in stores:
            store.close()
