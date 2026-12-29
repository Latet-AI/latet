"""The plugin's answer on a Latet server (``ValkeyApprovals.answer``), handed over once: taken out of Valkey only by the
poll that returns it, never by a wake-up that the poll may not live to see. A poll ended before it resumed (its
instance stopping, ``latet.gateway.stopping``; its space ending) leaves the answer where the plugin's next poll finds
it, on any instance. Valkey here is a stand-in that keeps the slot and runs the take as its script does; the queue's
other scripts against a real Valkey are ``tests/server/test_queue.py``'s."""

import asyncio
import contextlib
from types import SimpleNamespace

import pytest

from latet.bridge.api import _unless_stopping
from latet.server import queue as queue_module
from latet.server.queue import ValkeyApprovals

from ...conftest import ROOT_KEY

BATCH = "b" * 32
ANSWER = {"items": [{"text": "the build is green"}]}


class _Pipe:
    def __init__(self) -> None:
        self.calls = 0

    def __getattr__(self, name):
        def call(*args, **kwargs):
            self.calls += 1
            return self

        return call

    def execute(self, raise_on_error=True):
        return [0] * self.calls


class _Valkey:
    """The keys the plugin's answer goes through: its slot (made empty with its batch, holding the sealed answer once
    given) and the take that hands it over once."""

    def __init__(self) -> None:
        self.keys: dict[str, bytes] = {}
        self.taken = 0

    def exists(self, key):
        return int(key in self.keys)

    def pipeline(self):
        return _Pipe()

    def register_script(self, source):
        def run(keys, args, client=None):
            assert source == queue_module._TAKE, "only the take runs here"
            value = self.keys.get(keys[0])
            if not value:
                return None
            del self.keys[keys[0]]
            self.taken += 1
            return value

        return run


def _queue():
    valkey = _Valkey()
    bus = SimpleNamespace(client=valkey, key=lambda value: "latet:" + value, publish=lambda channel, message: None)
    queue = ValkeyApprovals(bus, None, "u_emilycarte", ROOT_KEY, instance="one")  # type: ignore[arg-type]
    slot = queue._key("answer", BATCH)
    valkey.keys[slot] = b""  # made with the batch: a call waits for its answer
    return queue, valkey, slot


def _given(queue, valkey, slot):
    """The answer given, as ``give`` keeps it, and the identity's channel telling every instance."""
    valkey.keys[slot] = queue._sealer.seal_json(ANSWER, slot)
    queue.heard({"answered": BATCH})


async def _waiting(queue, polls=1):
    """The polls begun, and each parked on its wait: one turn of the event loop runs each to it."""
    for _ in range(3):
        await asyncio.sleep(0)
    assert queue._polling.get(BATCH) == polls


async def test_a_poll_ended_before_it_resumes_leaves_the_answer_for_the_next_poll():
    # The review's M2: the identity's channel said the answer was given, and the poll ended before it ran again (its
    # instance stopping). The wake-up took the answer out of Valkey and the poll that would have returned it was gone:
    # the next poll, on any instance, found no slot (404), and the plugin withheld the text you had approved.
    queue, valkey, slot = _queue()
    poll = asyncio.create_task(queue.answer(BATCH, 20))
    await _waiting(queue)
    _given(queue, valkey, slot)
    poll.cancel()  # before it resumes
    with pytest.raises(asyncio.CancelledError):
        await poll
    assert valkey.taken == 0 and slot in valkey.keys
    assert await queue.answer(BATCH, 1) == ANSWER  # the next poll's, here or on another instance
    assert valkey.taken == 1 and slot not in valkey.keys
    assert not queue._polling and not queue._answers


@pytest.mark.parametrize("first", ["the stop", "the answer"])
async def test_a_poll_the_stop_ends_as_its_answer_comes_still_hands_it_over_once(first):
    # As ``Bridge.wait`` polls, its stop and the answer's wake-up in the same turn of the event loop, either first: the
    # answer goes out, in this poll or in the next one, and once.
    queue, valkey, slot = _queue()
    stopping = asyncio.Event()
    poll = asyncio.create_task(_unless_stopping(queue.answer(BATCH, 20), stopping))
    await _waiting(queue)
    if first == "the stop":
        stopping.set()
        _given(queue, valkey, slot)
    else:
        _given(queue, valkey, slot)
        stopping.set()
    first = await poll
    answers = [first] if first is not None else [await queue.answer(BATCH, 1)]
    assert answers == [ANSWER] and valkey.taken == 1


async def test_a_poll_woken_by_its_answer_returns_it():
    queue, valkey, slot = _queue()
    poll = asyncio.create_task(queue.answer(BATCH, 20))
    await _waiting(queue)
    _given(queue, valkey, slot)
    assert await asyncio.wait_for(poll, 1) == ANSWER
    assert valkey.taken == 1


async def test_every_poll_open_here_on_the_same_batch_gets_its_answer():
    # One taken from Valkey, shared by the polls this instance holds for the batch, as before: a plugin that asked again
    # while its earlier poll still waited gets it, whichever poll ran first.
    queue, valkey, slot = _queue()
    polls = [asyncio.create_task(queue.answer(BATCH, 20)) for _ in range(2)]
    await _waiting(queue, polls=2)
    _given(queue, valkey, slot)
    assert await asyncio.wait_for(asyncio.gather(*polls), 1) == [ANSWER, ANSWER]
    assert valkey.taken == 1


async def test_an_answer_given_before_the_poll_is_returned_at_once():
    queue, valkey, slot = _queue()
    valkey.keys[slot] = queue._sealer.seal_json(ANSWER, slot)
    assert await asyncio.wait_for(queue.answer(BATCH, 20), 1) == ANSWER


async def test_a_poll_with_no_answer_ends_with_none_at_its_hold_or_when_its_space_closes():
    queue, valkey, slot = _queue()
    assert await queue.answer(BATCH, 0.2) is None
    poll = asyncio.create_task(queue.answer(BATCH, 20))
    await _waiting(queue)
    queue.close()
    assert await asyncio.wait_for(poll, 1) is None
    assert slot in valkey.keys and valkey.taken == 0
    with contextlib.suppress(KeyError):
        del valkey.keys[slot]
    with pytest.raises(KeyError):  # no slot: nothing waits with this id
        await queue.answer(BATCH, 1)
