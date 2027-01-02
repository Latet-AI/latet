"""The locks of E4's jobs: on a server Valkey's (`Bus.lock(name, seconds)`, which runs out after ``seconds`` when its
holder dies, and `Bus.lease`, which also says whether it is still the holder's); in the tests ``MemoryLocks``, the same
for every object given it, with a clock the test moves."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Protocol

LockFn = Callable[[str, float], AbstractContextManager[bool]]


class Lease(Protocol):
    """A lock taken or not (its truth), and whether it is still this holder's now, with ``margin`` seconds of it left
    at least (C1). ``release()`` gives it back now, from any thread, while it is still this holder's (never another's
    that took it since): a holder that stops before its work ends (E6's term sync, closed in the middle of a read)."""

    def __bool__(self) -> bool: ...
    def held(self, margin: float = 0.0) -> bool: ...
    def release(self) -> None: ...


LeaseFn = Callable[[str, float], AbstractContextManager[Lease]]
