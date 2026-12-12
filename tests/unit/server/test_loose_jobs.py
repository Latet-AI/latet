"""The jobs that make a vault's loose keys after the upgrade to 0.18.0 (``spaces._make_loose``), seen without a
server: they take their turn one at a time, a person's before an API key's (final review, server I1: a person's
conversations are `not-checked` until their vault's keys are made, and a person's vault is small), and the beat's check
that starts them again says a space it could not judge by its error's type (final review, server M6)."""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

import pytest

from latet.logline import Paced
from latet.server.spaces import LooseTurns, Spaces


async def test_a_persons_job_takes_its_turn_before_an_api_keys():
    turns = LooseTurns()
    ran: list[str] = []
    started = asyncio.Event()
    go = asyncio.Event()

    async def job(name: str, person: bool, first: bool = False) -> None:
        async with turns.turn(person):
            ran.append(name)
            if first:
                started.set()
                await go.wait()

    first = asyncio.create_task(job("key 1", False, first=True))
    await started.wait()
    waiting = [asyncio.create_task(job("key 2", False))]
    await asyncio.sleep(0)
    waiting.append(asyncio.create_task(job("person 1", True)))
    await asyncio.sleep(0)
    waiting.append(asyncio.create_task(job("key 3", False)))
    await asyncio.sleep(0)
    waiting.append(asyncio.create_task(job("person 2", True)))
    await asyncio.sleep(0)
    go.set()
    await asyncio.gather(first, *waiting)
    assert ran == ["key 1", "person 1", "person 2", "key 2", "key 3"]


async def test_a_job_cancelled_while_it_waits_gives_its_turn_on():
    turns = LooseTurns()
    ran: list[str] = []
    go = asyncio.Event()

    async def job(name: str, person: bool, hold: bool = False) -> None:
        async with turns.turn(person):
            ran.append(name)
            if hold:
                await go.wait()

    first = asyncio.create_task(job("key 1", False, hold=True))
    await asyncio.sleep(0)
    cancelled = asyncio.create_task(job("person 1", True))
    after = asyncio.create_task(job("key 2", False))
    await asyncio.sleep(0)
    cancelled.cancel()
    go.set()
    await asyncio.gather(first, after)
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    assert ran == ["key 1", "key 2"]
    async with turns.turn(True):  # free again
        ran.append("person 2")
    assert ran[-1] == "person 2"


def test_a_space_the_beat_cannot_judge_is_said_by_its_errors_type(caplog):
    class Unreadable:
        @property
        def loose_ready(self) -> bool:
            raise RuntimeError("Mario Rossi")

    space = SimpleNamespace(
        closed=False, identity=SimpleNamespace(id="person-1"), parts=SimpleNamespace(vault=Unreadable())
    )
    spaces = SimpleNamespace(_spaces={"person-1": space}, _loose_unjudged=Paced())
    with caplog.at_level(logging.WARNING, logger="latet.server.spaces"):
        Spaces._fill_loose_again(spaces)  # type: ignore[arg-type]
    [record] = caplog.records
    assert "person-1" in record.getMessage() and "RuntimeError" in record.getMessage()
    assert "Mario Rossi" not in record.getMessage()
