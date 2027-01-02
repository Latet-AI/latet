"""A test's wait for what happens elsewhere (another thread, process, instance or connection): ``until`` asks a check
again until it answers something true, and fails, saying ``what`` and the deadline, when it does not within
``seconds``. By the clock, not by a count of naps: on Windows the event loop's clock moves in steps of 15.6 ms, and a
nap of 10 ms can end at once while the loop is busy."""

import asyncio
import inspect
import time
from collections.abc import Callable
from typing import Any

NAP = 0.01  # seconds between two checks


def until(check: Callable[[], Any], *, seconds: float = 10.0, what: str = "") -> Any:
    """What ``check()`` answers once it answers something true; an AssertionError if it does not within ``seconds``."""
    deadline = time.monotonic() + seconds
    while not (found := check()):
        if time.monotonic() > deadline:
            raise AssertionError(f"{what}: not within {seconds:g} s" if what else f"not within {seconds:g} s")
        time.sleep(NAP)
    return found


async def until_async(check: Callable[[], Any], *, seconds: float = 10.0, what: str = "") -> Any:
    """``until`` without holding the event loop; a check may answer an awaitable, whose answer counts."""
    deadline = time.monotonic() + seconds
    while True:
        found = check()
        if inspect.isawaitable(found):
            found = await found
        if found:
            return found
        if time.monotonic() > deadline:
            raise AssertionError(f"{what}: not within {seconds:g} s" if what else f"not within {seconds:g} s")
        await asyncio.sleep(NAP)
