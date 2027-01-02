"""The reading the tests of a fixed charge rest on."""

from __future__ import annotations

import gc
import tracemalloc

from ..retained import Traced, traced


def test_a_reading_does_not_count_what_a_callback_of_the_collector_keeps():
    """Hypothesis leaves one in the process for good, and the collector tells it of every collection, a reading's own
    among them."""
    kept = []

    def told(phase, info):
        kept.append((phase, info, bytes(1000)))

    gc.callbacks.append(told)
    try:
        with traced() as memory:
            nothing = memory.grown()
            something = bytes(1000)
            grown = memory.grown()
    finally:
        gc.callbacks.remove(told)
    # Another thread of the process may keep some bytes of its own at either reading (64 inside a ``with lock:``), or
    # let them go between the two. One call of the callback keeps more than 1,000.
    assert abs(nothing) < 500 and 500 < grown - nothing < 1500 and len(something) == 1000


def test_the_collectors_callbacks_are_all_back_once_a_measure_stops_and_a_second_stop_changes_nothing():
    def before(phase, info): ...

    def meanwhile(phase, info): ...

    there = [*gc.callbacks]
    gc.callbacks.append(before)
    try:
        memory = Traced()
        gc.callbacks.append(meanwhile)
        memory.stop()
        assert gc.callbacks == [*there, before, meanwhile]
        with traced():
            memory.stop()
            assert tracemalloc.is_tracing() and not gc.callbacks
        assert gc.callbacks == [*there, before, meanwhile] and not tracemalloc.is_tracing()
    finally:
        gc.callbacks[:] = there
