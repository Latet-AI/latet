"""The new cards of the hour counted in Valkey for every instance (``latet.server.space_parts.ValkeyHour``).
Against a Valkey that hangs rather than refuses: each count is awaited under its
card book's lock, which every step of the book waits for (a freshness read's reading again, a list), so it has
``HOUR_DEADLINE`` to answer; past it the instance counts on its own, and asks Valkey nothing for ``HOUR_QUIET`` seconds,
so that a hang holds the lock past the deadline but once. Against a Valkey that answers: a requester it finds past the
hour is remembered so on the instance until the window there ends, and refused with no call meanwhile (the branch
security review's Low 2), so that an agent that loops costs the card book's lock no round trip."""

from __future__ import annotations

import asyncio
import logging
import threading
import time

import pytest

from latet.gateway.cards import CardBook
from latet.logline import Paced
from latet.server import space_parts
from latet.server.space_parts import HOUR_QUIET, ValkeyHour
from latet.state.local import LocalParts
from latet.storage.db import Store

from ...conftest import ROOT_KEY
from ..test_cards import COMPANY, Clock, _block, _value

HANG = 10.0  # how long the stand-in's Valkey hangs: past every bound here
# What "never waited for Valkey" is measured against: half the hang, so that it proves the wait was not Valkey's on a
# slow runner too (macOS's and Windows', where the tests not marked `timing` run as well), never the deadline itself.
UNWAITED = HANG / 2


class Hanging:
    """A bus whose Valkey takes the connection and never answers, as redis-py waits on it until its socket's timeout:
    each call waits until ``answer`` is set (``HANG`` at most)."""

    def __init__(self) -> None:
        self.answer = threading.Event()
        self.takes = 0

    def slot(self, key: str, limit: int, window: float) -> float | None:
        self.takes += 1
        self.answer.wait(HANG)
        return None

    def give_back(self, key: str) -> None:
        self.answer.wait(HANG)


async def test_a_valkey_that_hangs_holds_the_card_book_no_longer_than_the_deadline(tmp_path, monkeypatch, caplog):
    """Emily's new card asks Valkey, which hangs: the book's reading again (what a freshness read does on every request)
    and its list wait for the deadline at most, never for Valkey; her card opens on this instance's own count. For
    ``HOUR_QUIET`` seconds the next new card asks Valkey nothing and opens at once; after them, Valkey is asked again.
    One line in the log, the error's type alone."""
    monkeypatch.setattr(space_parts, "HOUR_UNANSWERED", Paced())  # whatever an earlier test made happen
    bus, now = Hanging(), [100.0]
    hour = ValkeyHour(bus, clock=lambda: now[0])  # type: ignore[arg-type]  # the bus's two calls the hour makes
    store = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        clock = Clock()
        book = CardBook(LocalParts(store, clock=clock), clock=clock, shared_hour=hour)
        with caplog.at_level(logging.WARNING, logger="latet.server.space_parts"):
            opening = asyncio.create_task(_block(book, [_value("e1")], requester="u_emily", scope=COMPANY))
            for _ in range(200):  # until Valkey is asked, the book's lock held
                if bus.takes:
                    break
                await asyncio.sleep(0.01)
            assert bus.takes == 1
            started = time.monotonic()
            await book.reread()
            await book.cards(viewer="u_emily", history_on=True)
            assert time.monotonic() - started < UNWAITED  # Valkey still hangs: never waited for
            assert not bus.answer.is_set()
            answer, _ = await opening
            assert answer == "waiting"  # on this instance's own count
            started = time.monotonic()
            assert (await _block(book, [_value("m1")], requester="u_mark", scope=COMPANY))[0] == "waiting"
            assert time.monotonic() - started < UNWAITED and bus.takes == 1  # quiet: Valkey not asked
            now[0] += HOUR_QUIET
            bus.answer.set()  # Valkey answers again
            assert (await _block(book, [_value("e2")], requester="u_emily", scope=COMPANY))[0] == "waiting"
            assert bus.takes == 2
        said = [record.getMessage() for record in caplog.records if record.name == "latet.server.space_parts"]
        assert len(said) == 1 and "TimeoutError" in said[0] and "u_emily" not in said[0], said
    finally:
        bus.answer.set()  # the thread that waited on it ends
        store.close()


class Shared:
    """A bus whose Valkey answers at once, each key counted in a window of its own from its first slot, as ``Bus.slot``
    counts it: None within the limit, else the seconds its window has left. ``asked``: the keys each call named."""

    def __init__(self, clock) -> None:
        self.clock = clock
        self.counts: dict[str, tuple[int, float]] = {}  # the key: its count, and when its window ends
        self.asked: list[str] = []

    def slot(self, key: str, limit: int, window: float) -> float | None:
        self.asked.append(key)
        now = self.clock()
        count, ends = self.counts.get(key, (0, now + window))
        if now >= ends:
            count, ends = 0, now + window
        self.counts[key] = (count + 1, ends)
        return None if count + 1 <= limit else ends - now

    def give_back(self, key: str) -> None:
        count, ends = self.counts[key]
        self.counts[key] = (max(0, count - 1), ends)


DAN, EMILY = "new-cards:u_dan", "new-cards:u_emily"


async def test_a_requester_past_the_hour_is_refused_here_without_asking_valkey_until_its_window_ends(tmp_path):
    """Dan opened his twelve new cards of the hour on other instances, half an hour ago. His agent loops, each request
    with a new value: Valkey is asked once, finds him past, and says the half hour his window has left; his next
    requests are refused on this instance with no call, so that the company's card book, one for every space here, is
    never held for a round trip of his. Emily, not past, is asked and counted as ever. Once his window ends, Dan's next
    new card asks Valkey again, and opens."""
    now = [100.0]
    bus = Shared(lambda: now[0])
    bus.counts[DAN] = (12, now[0] + 1800)
    hour = ValkeyHour(bus, clock=lambda: now[0])  # type: ignore[arg-type]  # the bus's two calls the hour makes
    store = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        clock = Clock()
        book = CardBook(LocalParts(store, clock=clock), clock=clock, shared_hour=hour)
        for n in range(5):
            assert await _block(book, [_value(f"d{n}")], requester="u_dan", scope=COMPANY) == ("limit", "hour")
        assert bus.asked == [DAN]
        assert (await _block(book, [_value("e1")], requester="u_emily", scope=COMPANY))[0] == "waiting"
        assert bus.asked == [DAN, EMILY]
        now[0] += 1799
        assert await _block(book, [_value("d5")], requester="u_dan", scope=COMPANY) == ("limit", "hour")
        assert bus.asked == [DAN, EMILY]
        now[0] += 1  # his window ends
        assert (await _block(book, [_value("d6")], requester="u_dan", scope=COMPANY))[0] == "waiting"
        assert bus.asked == [DAN, EMILY, DAN]
    finally:
        store.close()


async def test_the_requesters_remembered_past_the_hour_are_bounded(monkeypatch):
    """At most ``HOUR_PAST_KEPT`` requesters are remembered past the hour on an instance, the one remembered longest
    ago forgotten first: its next new card asks Valkey again, which still refuses it. One past a lower limit is not
    taken as past a higher one, and one whose window ended is forgotten."""
    monkeypatch.setattr(space_parts, "HOUR_PAST_KEPT", 2)
    now = [100.0]
    bus = Shared(lambda: now[0])
    for who in ("u_ann", "u_bob", "u_cid"):
        bus.counts[f"new-cards:{who}"] = (12, now[0] + 600)
    hour = ValkeyHour(bus, clock=lambda: now[0])  # type: ignore[arg-type]
    for who in ("u_ann", "u_bob", "u_cid"):
        assert await hour.take(who, 12, 3600.0) == "past"
    assert await hour.take("u_cid", 12, 3600.0) == "past"
    assert await hour.take("u_bob", 12, 3600.0) == "past"
    assert len(bus.asked) == 3  # Bob and Cid remembered
    assert await hour.take("u_ann", 12, 3600.0) == "past"  # Ann forgotten first: asked again, still past
    assert len(bus.asked) == 4
    assert await hour.take("u_ann", 20, 3600.0) == "counted"  # past 12 is not past 20: asked
    assert len(bus.asked) == 5
    now[0] += 600  # their windows end
    assert await hour.take("u_cid", 12, 3600.0) == "counted"
    assert len(bus.asked) == 6


@pytest.mark.parametrize("left", [0.0, 7200.0])
async def test_a_requester_is_remembered_past_the_hour_no_longer_than_its_window(left):
    """Valkey's word on how long a window has left is kept within the window asked for: none, nothing remembered; a key
    that would last longer (one written by hand), the hour at most."""
    now = [100.0]

    class Answering(Shared):
        def slot(self, key: str, limit: int, window: float) -> float | None:
            self.asked.append(key)
            return left

    bus = Answering(lambda: now[0])
    hour = ValkeyHour(bus, clock=lambda: now[0])  # type: ignore[arg-type]
    assert await hour.take("u_dan", 12, 3600.0) == "past"
    now[0] += 3600 if left else 0
    assert await hour.take("u_dan", 12, 3600.0) == "past"
    assert len(bus.asked) == 2
