"""What the code under test allocates and keeps, measured by tracemalloc: for the tests that check a fixed charge against
what it pays for. Memory that no Python allocator gave out, such as OpenSSL's, is not seen."""

from __future__ import annotations

import gc
import tracemalloc
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import pytest


class Traced:
    """What is allocated from its making on: what of it is still live, and the most that was live at once."""

    def __init__(self) -> None:
        assert not tracemalloc.is_tracing(), "tracemalloc is tracing already: a test before this one never stopped it"
        # Set aside until the end: what they allocate at a collection is not the measured code's.
        self._callbacks: list[Callable[[str, dict[str, int]], object]] | None = [*gc.callbacks]
        gc.callbacks.clear()
        gc.collect()
        gc.freeze()  # what was there before, which each later collection passes over
        tracemalloc.start()
        self._start = tracemalloc.get_traced_memory()[0]

    def grown(self) -> int:
        """What is live once the collector has run, which also empties the interpreter's lists of freed objects."""
        gc.collect()
        return tracemalloc.get_traced_memory()[0] - self._start

    def peak(self) -> int:
        """The most that was live at once, since ``restart_peak`` if it was called."""
        return tracemalloc.get_traced_memory()[1] - self._start

    def restart_peak(self) -> None:
        tracemalloc.reset_peak()

    def stop(self) -> None:
        """The end of the measure. A second call changes nothing, also once another measure has begun."""
        callbacks, self._callbacks = self._callbacks, None
        if callbacks is not None:
            tracemalloc.stop()
            gc.unfreeze()
            gc.callbacks[:0] = callbacks  # before any that came meanwhile


@contextmanager
def traced() -> Iterator[Traced]:
    memory = Traced()
    try:
        yield memory
    finally:
        memory.stop()


@pytest.fixture
def trace() -> Iterator[Callable[[], Traced]]:
    """``trace()``: what is allocated from that call on, until the test ends or stops it."""
    made: list[Traced] = []

    def start() -> Traced:
        made.append(Traced())
        return made[-1]

    yield start
    for one in made:
        one.stop()
