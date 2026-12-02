"""A release that declares a part ends its approvals (``notes/unknown-values-design.md`` §4, "When a release declares
it"; Task 17 of ``notes/unknown-values-plan.md``): what a release of Latet learns that people had to approve before (a
new value, an ID's or a cache key's shape, a model, a member's value) is named in ``declared_parts.DECLARED``, and at
the first start of that release each approval by value of exactly that part (its request profile, its destination's
name, its kind, its place and its value) moves to ``declared``: it grants nothing from then on, Latet knowing the part
itself, and stays listed as *Now known to Latet* for 30 days. Anything else is left as it is.

Every entry has a witness here (``WITNESSES``): a body that carries the part at its place, which this release's walk
reads under ``refuse`` with no part reported. Releasing Latet (docs/src/content/docs/releasing.md) says to add both."""

from __future__ import annotations

import copy
import dataclasses
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from latet.api.rest import approved_view
from latet.gateway import declared_parts
from latet.gateway.approved_parts import ApprovedPart, Destination, PartsScope, approve_parts
from latet.gateway.body_coverage import BodyRefused, Ledger, UnknownMembers, inspect_body
from latet.gateway.declared_parts import DECLARED, Declared
from latet.gateway.new_parts import NewPart, id_shape
from latet.gateway.parts_service import NewParts, NotRenewable
from latet.gateway.request_policy import body_protocol
from latet.gateway.routes import DEFAULT_UPSTREAMS
from latet.protocols.base import BodyScan
from latet.state.local import LocalParts
from latet.storage.db import Store

from ..conftest import ROOT_KEY
from .test_request_codex_body import codex_body

T0 = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
CHATGPT = Destination("chatgpt", "https://chatgpt.com:443")
PROFILE = "chatgpt.codex.responses.1"
ME = PartsScope("identity", "")  # a computer's: you
ROUTES = {route.name: route for route in DEFAULT_UPSTREAMS}
ULTRA = NewPart("value", "/reasoning/effort", "", "string", "ultra", 5, "responses.reasoning.effort")
MEGA = NewPart("value", "/reasoning/effort", "", "string", "mega", 4, "responses.reasoning.effort")
# A new member's string no card can show (not word-like): approved by its kind, place, holder and leaf alone.
UNSHOWN = NewPart("member", "/x_tenant_marker", "", "string", None, 40, "member")
# What a later release would declare of ULTRA: its request profile, destination's name, kind, place and value.
ULTRA_KNOWN = Declared(PROFILE, "chatgpt", "value", "/reasoning/effort", "ultra", "0.16.1")


# --- the witnesses ----------------------------------------------------------------------------------------------------

# One body for each entry of DECLARED, which carries the part it declares at its place.
WITNESSES: dict[Declared, Callable[[], dict[str, Any]]] = {}


def _segments(place: str) -> list[str]:
    return [segment.replace("~1", "/").replace("~0", "~") for segment in place.split("/")[1:]]


def _at(value: Any, segments: list[str]) -> Iterator[Any]:
    """What ``value`` holds at a canonical place's ``segments``, each ``*`` every item of an array."""
    if not segments:
        yield value
        return
    head, *rest = segments
    if head == "*" and isinstance(value, list):
        for item in value:
            yield from _at(item, rest)
    elif isinstance(value, dict) and head in value:
        yield from _at(value[head], rest)


def carries(entry: Declared, body: dict[str, Any]) -> bool:
    """Whether ``body`` carries the part ``entry`` declares at its place: its value, or, an ID or a cache key, a value
    of its shape. (A model in a URL's path is no body's: such an entry needs a witness of its own kind.)"""
    found = [value for value in _at(body, _segments(entry.place)) if isinstance(value, str)]
    if entry.kind in ("id", "cache-key"):
        return any(id_shape(value, bare=entry.kind == "cache-key") == entry.shown for value in found)
    return entry.shown in found


def walked(entry: Declared, body: dict[str, Any], mode: UnknownMembers = "refuse") -> list[NewPart]:
    """The parts this release's walk reports of ``body`` as ``entry``'s request profile and destination read it, under
    ``mode``: those ``observe_part`` is told and the inspection names. Under ``refuse`` a part is refused as it is read
    (``BodyRefused``, raised)."""
    protocol = body_protocol(entry.profile)
    assert protocol is not None, "a declaration's request profile reads a body"
    seen: list[NewPart] = []
    inspection = inspect_body(
        copy.deepcopy(body), protocol, ROUTES[entry.destination], BodyScan(), False, Ledger(),
        unknown_members=mode, observe_part=seen.append,
    )  # fmt: skip
    return [*seen, *(part for part in inspection.new_parts if part not in seen)]


def test_every_declaration_has_a_witness():
    assert set(WITNESSES) == set(DECLARED)


@pytest.mark.parametrize("entry", DECLARED, ids=lambda entry: f"{entry.profile}:{entry.kind}:{entry.since}")
def test_the_walk_reports_no_part_for_a_declaration(entry: Declared):
    """Each entry's witness carries its part, and this release's walk reports no part of it: under ``refuse``, nothing
    refused and nothing told; under ``ask``, no part to wait for."""
    body = WITNESSES[entry]()
    assert carries(entry, body), "the witness carries the declared part at its place"
    assert walked(entry, body, "refuse") == []
    assert walked(entry, body, "ask") == []


def test_a_witness_tells_a_known_value_from_a_new_one():
    """The check a witness goes through is not empty: a value this release knows (Codex's ``high`` effort) is carried
    and reported nowhere; one it does not know (``ultra``) is carried, and refused under ``refuse``, a part under
    ``ask``."""
    known = Declared(PROFILE, "chatgpt", "value", "/reasoning/effort", "high", "0.16.0")
    body = codex_body()
    body["reasoning"]["effort"] = "high"
    assert carries(known, body) and walked(known, body) == [] and walked(known, body, "ask") == []
    body["reasoning"]["effort"] = "ultra"
    assert carries(ULTRA_KNOWN, body) and not carries(known, body)
    with pytest.raises(BodyRefused) as refused:
        walked(ULTRA_KNOWN, body)
    assert refused.value.code == "body-new-value"
    assert walked(ULTRA_KNOWN, body, "ask") == [ULTRA]


def test_a_declaration_names_each_of_its_fields():
    names = "a declaration names its request profile"
    with pytest.raises(ValueError, match=names):
        Declared(PROFILE, "chatgpt", "value", "/reasoning/effort", "", "0.16.1")
    with pytest.raises(ValueError, match=names):
        Declared(PROFILE, "chatgpt", "word", "/reasoning/effort", "ultra", "0.16.1")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match=names):
        Declared(PROFILE, "", "value", "/reasoning/effort", "ultra", "0.16.1")
    assert ULTRA_KNOWN.key() == (PROFILE, "chatgpt", "value", "/reasoning/effort", "ultra")


# --- the move ---------------------------------------------------------------------------------------------------------


async def _kept(card: Any, parts: tuple[NewPart, ...]) -> tuple[NewPart, ...]:
    return parts


class _Computer:
    """A computer's approvals (``LocalParts``) and the ``NewParts`` over them, on a clock the test moves; each ``start``
    is a start of Latet: a new ``NewParts`` over the same store, its narrowings counted in ``changed``."""

    def __init__(self, store: Store) -> None:
        self.now = T0
        self.backend = LocalParts(store, clock=lambda: self.now)
        self.changed: list[int] = []
        self.parts = self.start()

    def start(self) -> NewParts:
        self.parts = NewParts(
            self.backend, clock=lambda: self.now, changed=lambda: self.changed.append(1), recheck=_kept
        )
        return self.parts

    def approve(self, *parts: NewPart, destination: Destination = CHATGPT, profile: str = PROFILE) -> list[Any]:
        return approve_parts(
            parts, scope=ME, destination=destination, profile=profile, issuer="owner", approver="",
            requesters=("",), now=self.now, existing=(),
        )  # fmt: skip

    def admitted(self, part: NewPart, destination: Destination = CHATGPT, profile: str = PROFILE) -> tuple[str, ...]:
        return self.parts.admission(
            [part], requester="", destination=destination, profile=profile, now=self.now
        ).approvals

    async def row(self, approval: str) -> ApprovedPart:
        [found] = [row for row in (await self.backend.load())[0] if row.id == approval]
        return found


@pytest.fixture
def computer(tmp_path) -> Iterator[_Computer]:
    store = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        yield _Computer(store)
    finally:
        store.close()


async def test_an_exact_declaration_marks_the_approval_now_known(computer, monkeypatch):
    """A release declares ``ultra``: at its first start your approval of it moves to ``declared`` in one write, ending
    then, and grants nothing; the dashboard lists it as now known to Latet, and it is never renewed. ``changed`` is
    told (a narrowing). Your approval of ``mega``, of another value, and a revoked one stay as they were; the next
    start writes nothing."""
    ultra, mega = computer.approve(ULTRA, MEGA)
    computer.now = T0 + timedelta(days=3)
    [revoked] = computer.approve(ULTRA, profile="openai.responses.1")
    await computer.backend.write_approvals([ultra, mega, revoked])
    await computer.backend.set_state(revoked.id, "revoked")
    computer.now = T0 + timedelta(days=5)
    before = (await computer.backend.load())[1]
    entries = (ULTRA_KNOWN, dataclasses.replace(ULTRA_KNOWN, profile="openai.responses.1"))
    monkeypatch.setattr(declared_parts, "DECLARED", entries)
    await computer.parts.ready()
    assert (await computer.backend.load())[1] == before + 1  # one write, whatever it moved
    declared = await computer.row(ultra.id)
    assert declared.state == "declared" and declared.ends == computer.now and declared.granted == ultra.granted
    assert (await computer.row(mega.id)).state == "active" and (await computer.row(revoked.id)).state == "revoked"
    assert computer.changed == [1]
    assert computer.admitted(ULTRA) == () and computer.admitted(MEGA) == (mega.id,)
    shown = approved_view(declared, viewer="", history_on=True, now=computer.now)
    assert shown["state"] == "declared"
    with pytest.raises(NotRenewable):
        await computer.parts.renew(ultra.id, "")
    computer.now += timedelta(hours=1)
    computer.start()
    await computer.parts.ready()
    assert (await computer.backend.load())[1] == before + 1 and computer.changed == [1]


@pytest.mark.parametrize(
    "entry",
    [
        Declared(PROFILE, "chatgpt", "value", "/reasoning/summary", "ultra", "0.16.1"),
        Declared(PROFILE, "openai", "value", "/reasoning/effort", "ultra", "0.16.1"),
        Declared("openai.responses.1", "chatgpt", "value", "/reasoning/effort", "ultra", "0.16.1"),
        Declared(PROFILE, "chatgpt", "value", "/reasoning/effort", "ultra-max", "0.16.1"),
        Declared(PROFILE, "chatgpt", "model", "/reasoning/effort", "ultra", "0.16.1"),
    ],
    ids=["another-place", "another-destination", "another-profile", "another-value", "another-kind"],
)
async def test_another_place_or_destination_changes_nothing(computer, monkeypatch, entry):
    """A declaration that differs from the approval in its place, its destination's name, its request profile, its
    value or its kind moves nothing: the approval stays active and admits, nothing is written, nothing is told."""
    [ultra] = computer.approve(ULTRA)
    counter = await computer.backend.write_approvals([ultra])
    monkeypatch.setattr(declared_parts, "DECLARED", (entry,))
    await computer.parts.ready()
    assert (await computer.row(ultra.id)).state == "active" and (await computer.backend.load())[1] == counter
    assert computer.admitted(ULTRA) == (ultra.id,) and computer.changed == []


async def test_an_approval_by_kind_is_never_declared(computer, monkeypatch):
    """An approval of a new member's leaf no card could show (by its kind) names no value, so no declaration names it,
    whatever value an entry of its profile, destination, kind and place gives."""
    [unshown] = computer.approve(UNSHOWN)
    counter = await computer.backend.write_approvals([unshown])
    entries = tuple(
        Declared(PROFILE, "chatgpt", "member", "/x_tenant_marker", shown, "0.16.1") for shown in ("x", "*", "member")
    )
    monkeypatch.setattr(declared_parts, "DECLARED", entries)
    await computer.parts.ready()
    assert (await computer.row(unshown.id)).state == "active" and (await computer.backend.load())[1] == counter
    assert computer.admitted(UNSHOWN) == (unshown.id,) and computer.changed == []
    assert declared_parts.declaring(unshown, entries) is None


async def test_declared_approvals_leave_the_list_after_30_days(computer, monkeypatch):
    """Declared at a start, the approval is listed (now known to Latet) for 30 days from then, and let go after."""
    [ultra] = computer.approve(ULTRA)
    await computer.backend.write_approvals([ultra])
    computer.now = T0 + timedelta(days=10)
    monkeypatch.setattr(declared_parts, "DECLARED", (ULTRA_KNOWN,))
    await computer.parts.ready()
    declared_at = computer.now
    computer.now = declared_at + timedelta(days=29)
    await computer.parts.refresh()
    [listed] = computer.parts.held_rows("")
    assert listed.id == ultra.id and listed.state == "declared"
    computer.now = declared_at + timedelta(days=31)
    await computer.parts.refresh()
    assert computer.parts.held_rows("") == [] and (await computer.backend.load())[0] == []


async def test_a_declaration_is_never_set_by_hand(computer):
    """An approval is declared by a release alone, through its store's ``declare`` (one write, its entries on a
    server): ``set_state`` refuses ``declared``, nothing written."""
    [ultra] = computer.approve(ULTRA)
    counter = await computer.backend.write_approvals([ultra])
    with pytest.raises(ValueError, match="declare"):
        await computer.backend.set_state(ultra.id, "declared")
    assert (await computer.row(ultra.id)).state == "active" and (await computer.backend.load())[1] == counter


async def test_a_suspended_approval_is_declared_too(computer, monkeypatch):
    """An approval suspended (it needs approval again) is still in force: a release that declares its part moves it to
    ``declared`` as it moves an active one, ending then."""
    [ultra] = computer.approve(ULTRA)
    await computer.backend.write_approvals([ultra])
    await computer.backend.set_state(ultra.id, "suspended")
    computer.now = T0 + timedelta(days=2)
    monkeypatch.setattr(declared_parts, "DECLARED", (ULTRA_KNOWN,))
    await computer.parts.ready()
    declared = await computer.row(ultra.id)
    assert (declared.state, declared.ends) == ("declared", computer.now) and computer.changed == [1]


class _Spied(LocalParts):
    """A computer's store that fails its declarations while ``failing``, and keeps the ids of the approvals each
    declaration found to move (``moving``)."""

    def __init__(self, store: Store, clock: Callable[[], datetime]) -> None:
        super().__init__(store, clock=clock)
        self.failing = False
        self.moving: list[list[str]] = []

    async def declare(self, declared: Any, *, actor: str | None = None) -> int:
        rows, _ = await self.load()
        self.moving.append(sorted(row.id for row in rows if declared_parts.declaring(row, declared) is not None))
        if self.failing:
            raise OSError("the disk is gone")
        return await super().declare(declared, actor=actor)


async def test_a_failed_declaration_admits_nothing_and_is_tried_again(computer, monkeypatch):
    """A declaration whose write fails leaves the approvals unread (nothing is admitted by them, not even what no
    release declares), tells ``changed`` all the same, and is tried again at the next read, which moves it."""
    backend = _Spied(computer.backend._store, clock=lambda: computer.now)
    computer.backend = backend
    parts = computer.start()
    ultra, mega = computer.approve(ULTRA, MEGA)
    await backend.write_approvals([ultra, mega])
    monkeypatch.setattr(declared_parts, "DECLARED", (ULTRA_KNOWN,))
    backend.failing = True
    with pytest.raises(OSError, match="disk"):
        await parts.ready()
    assert computer.admitted(ULTRA) == () and computer.admitted(MEGA) == ()
    assert computer.changed == [1] and (await computer.row(ultra.id)).state == "active"
    backend.failing = False
    assert await parts.refresh()
    assert (await computer.row(ultra.id)).state == "declared" and computer.admitted(MEGA) == (mega.id,)
    assert computer.changed == [1, 1] and backend.moving == [[ultra.id], [ultra.id]]


async def test_an_approval_let_go_is_never_declared(computer, monkeypatch):
    """An approval that ended more than 30 days before a start (in a store not read since) is let go first, then the
    release's declaration finds only what is still listed: the one let go is never declared, nor logged so on a
    server."""
    backend = _Spied(computer.backend._store, clock=lambda: computer.now)
    computer.backend = backend
    computer.start()
    computer.now = T0 - timedelta(days=130)
    [old] = computer.approve(ULTRA)  # ended 40 days before T0
    computer.now = T0
    [live] = computer.approve(ULTRA, profile="openai.responses.1")
    await backend.write_approvals([old, live])
    entries = (ULTRA_KNOWN, dataclasses.replace(ULTRA_KNOWN, profile="openai.responses.1"))
    monkeypatch.setattr(declared_parts, "DECLARED", entries)
    await computer.parts.ready()
    assert backend.moving == [[live.id]]
    [kept] = (await backend.load())[0]
    assert (kept.id, kept.state) == (live.id, "declared")
