"""Bounded caches, each behind a lock of its own: ``LRU`` lets the least recently used go past its capacity, and
``WeighedLRU`` weighs what it keeps and may be bounded by that too."""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable


class LRU[K, V]:
    def __init__(self, capacity: int) -> None:
        self.capacity = capacity
        self._data: OrderedDict[K, V] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: K) -> V | None:
        with self._lock:
            value = self._data.get(key)
            if value is not None:
                self._data.move_to_end(key)
            return value

    def put(self, key: K, value: V) -> None:
        with self._lock:
            self._data[key] = value
            self._data.move_to_end(key)
            while len(self._data) > self.capacity:
                self._data.popitem(last=False)

    def values(self) -> list[V]:
        """What it holds, the least recently used first: a copy, taken under its lock."""
        with self._lock:
            return list(self._data.values())

    def discard_if(self, gone: Callable[[V], bool] | None = None) -> int:
        """What ``gone`` says of dropped, under its lock; every value when None. How many went."""
        return len(self.drop_if(gone))

    def drop_if(self, gone: Callable[[V], bool] | None = None) -> list[K]:
        """What ``gone`` says of dropped, under its lock; every value when None. The keys of those that went."""
        with self._lock:
            keys = [key for key, value in self._data.items() if gone is None or gone(value)]
            for key in keys:
                self._discard(key)
            return keys

    def discard(self, key: K) -> None:
        """What ``key`` holds dropped, under its lock."""
        with self._lock:
            self._discard(key)

    def _discard(self, key: K) -> None:
        self._data.pop(key, None)

    def __len__(self) -> int:
        return len(self._data)


class WeighedLRU[K, V](LRU[K, V]):
    """An ``LRU`` that weighs what it keeps (``weigh``: bytes, roughly), and may be bounded by that too: past ``budget``
    the least recently used go, and a value heavier than ``largest`` is not kept (asked for again, it is made again).
    None: bounded by the count alone."""

    def __init__(
        self, capacity: int, weigh: Callable[[V], int], budget: int | None = None, largest: int | None = None
    ) -> None:
        super().__init__(capacity)
        self._weigh = weigh
        self.budget, self.largest = budget, largest
        self.weight = 0  # what the values kept weigh
        self._weights: dict[K, int] = {}

    def put(self, key: K, value: V) -> None:
        weight = self._weigh(value)
        with self._lock:
            self._drop(key)
            if self.largest is not None and weight > self.largest:
                return  # not kept, and what was kept under its key before is gone too: this replaced it
            self._data[key] = value
            self._weights[key] = weight
            self.weight += weight
            self._trim()

    def bound(self, budget: int | None, largest: int | None) -> None:
        """New bounds, which what is kept already meets at once."""
        with self._lock:
            self.budget, self.largest = budget, largest
            if largest is not None:
                for key in [k for k, weight in self._weights.items() if weight > largest]:
                    self._drop(key)
            self._trim()

    def _drop(self, key: K) -> None:
        self._data.pop(key, None)
        self.weight -= self._weights.pop(key, 0)

    def _discard(self, key: K) -> None:
        self._drop(key)

    def _trim(self) -> None:
        while len(self._data) > self.capacity or (self.budget is not None and self.weight > self.budget):
            oldest, _ = self._data.popitem(last=False)
            self.weight -= self._weights.pop(oldest)
