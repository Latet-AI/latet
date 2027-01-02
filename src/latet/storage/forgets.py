"""What a Forget takes while an answer that holds the value is on its way to the store.

The local reviewer's answers hold values in clear, and are kept off the event loop: a Forget can land between the
reading of a text and the keeping of its answer, which would bring the value back after it. The Forget wins: an answer
that found a value forgotten since its text began to be read is kept nowhere, and the text is read again if it comes
back. One for each store, for every reviewer that keeps its answers there; the store's Forget opens it (``forgetting``).

A person's on a server does not: the sealed answers kept for a person carry nothing that tells which hold a value
(``PgVaultStore.save_review``), so the Forget does not search them, and each goes once its text has not been sent for 90
days. Those on their way are told of it all the same (``note``)."""

from __future__ import annotations

import contextlib
import threading
import weakref
from collections.abc import Callable, Collection, Iterable, Iterator


class Reading:
    """One text being read: the values forgotten since it began (None among them: values not told, so any)."""

    __slots__ = ("__weakref__", "gone")

    def __init__(self) -> None:
        self.gone: list[frozenset[str] | None] = []

    def lost(self, found: Collection[str]) -> bool:
        """Whether one of the values ``found`` in it was forgotten meanwhile."""
        return any(values is None or not values.isdisjoint(found) for values in self.gone)


class Forgets:
    def __init__(self) -> None:
        self._turn = threading.Condition(threading.Lock())  # held for a moment only: the event loop takes it too
        self._readings: weakref.WeakSet[Reading] = weakref.WeakSet()  # each as long as its review holds it
        self._open: list[frozenset[str] | None] = []  # what the store is forgetting now
        self._writing: set[object] = set()  # the answers being written to the store now

    def begin(self) -> Reading:
        """A text that begins to be read: what is being forgotten now counts as forgotten since."""
        reading = Reading()
        with self._turn:
            reading.gone += self._open
            self._readings.add(reading)
        return reading

    def keep(self, reading: Reading, found: Collection[str], put: Callable[[], None]) -> None:
        """An answer that found ``found`` kept in memory by ``put``, unless one of them was forgotten meanwhile."""
        with self._turn:
            if not reading.lost(found):
                put()

    def save(self, reading: Reading, found: Collection[str], write: Callable[[], None]) -> None:
        """The same answer written to the store by ``write``, which may wait on it: never on the event loop."""
        writing = object()
        with self._turn:
            if reading.lost(found):
                return
            self._writing.add(writing)
        try:
            write()
        finally:
            with self._turn:
                self._writing.discard(writing)
                self._turn.notify_all()

    def note(self, values: Iterable[str] | None) -> None:
        """``values`` forgotten (None: not told which): no answer on its way that found one is kept from now on."""
        self._noted(None if values is None else frozenset(values))

    @contextlib.contextmanager
    def forgetting(self, values: Iterable[str]) -> Iterator[None]:
        """Open while the store forgets ``values``: entered once every answer already being written is in the store,
        where the Forget finds it; none that found one of them is written after."""
        gone = frozenset(values)
        with self._turn:
            self._open.append(gone)
        try:
            self._noted(gone)
            with self._turn:
                before = set(self._writing)
                self._turn.wait_for(lambda: self._writing.isdisjoint(before))
            yield
        finally:
            with self._turn:
                self._open.remove(gone)

    def _noted(self, gone: frozenset[str] | None) -> None:
        with self._turn:
            for reading in self._readings:
                reading.gone.append(gone)
