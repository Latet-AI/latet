"""The last step of masking on a Latet server (0.19.0's Task 16B, the speed gate): marks written on one instance and
read on another, each in PostgreSQL and announced on Valkey, and the step on the instance that read them. An event's
write of 200 marks under 50 ms on PostgreSQL (globals.md); the step on the other instance's vault, which writes each
place marked there, costing what it costs on a vault in memory (the store asked nothing per place: P17's own shape is
the unit test's). The figures are printed (``TASK16B``) for the task's report."""

import asyncio
import json
import random
import statistics
import time
from typing import Any

import pytest

from latet.config import Config, IdentityConfig, Profile
from latet.engine.build import build
from latet.engine.masker import MaskReport
from latet.engine.stored import StoredVault
from latet.engine.types import EntityClass, SlotKind
from latet.engine.vault import Entity, Vault
from latet.gateway.mediate import _DIGIT_RUNS, Mediator, fakes_in

from ..conftest import ROOT_KEY
from .support import listening
from .test_person_vault import _keep, _working
from .test_vault_marks import _vaults

pytestmark = [pytest.mark.server, pytest.mark.timing]

AT_ONCE = 200  # the marks of one event (an answer's values given back)
EVENTS = 12  # two not counted
WRITE_CEILING = 0.050  # an event's write of 200 marks on PostgreSQL
# The step on the other instance against the same on a vault in memory: the store adds no round trip per place written
# (P17's own shape, 1.1 MB and 100,000 marks, is the unit test's: tests/unit/test_given_back_speed.py).
STORE_FACTOR = 1.5


def _codes(count: int) -> list[Entity]:
    """``count`` codes of a strict data rule (``DATA``), each with a fake of its shape, the later ones kept later."""
    rng = random.Random(3)
    now = time.time()
    return [
        Entity(
            f"d{n:019d}", "DATA", EntityClass.STRUCT, f"INV-{rng.randrange(1000, 9999)}-{rng.randrange(1000, 9999)}-{n}",
            f"QZX-{rng.randrange(1000, 9999)}-{rng.randrange(1000, 9999)}-{n}", 0, now + n / 1000,
        )
        for n in range(count)
    ]  # fmt: skip


async def test_marks_written_on_one_instance_are_read_on_another_and_stepped_as_in_memory(instances):
    """Twelve events of 200 marks written on the first instance (the vault on its store, its marks in PostgreSQL and
    announced), the median of the ten after two, the store's write timed apart too; the second instance reads them at
    its refresh; then the step on the second instance's vault (strict data mode off, a strict value shown: its gate
    open) on a tool's result that holds each code regrouped (`INV418712340`, the step's own reading: no detector finds
    such a form), best of five readings, each with what the step kept dropped; and the same on a vault in memory that
    holds the same marks."""
    first, second = instances
    _working(first, second)
    person, _ = first.identities.add_person("Emily Carter")
    entities = _codes(AT_ONCE * EVENTS)
    _keep(first, person, entities)
    async with listening(first, second):
        marking, reading = await _vaults(first, second, person, "stored")
        assert isinstance(reading, StoredVault)

        stored: list[float] = []
        saved = marking._on_mark
        assert saved is not None

        def store_write(ids: Any) -> Any:
            started = time.perf_counter()
            try:
                return saved(ids)
            finally:
                stored.append(time.perf_counter() - started)

        marking._on_mark = store_write  # the store's write (PostgreSQL, then the message on Valkey), timed apart

        def write(ids: list[str]) -> float:
            started = time.perf_counter()
            assert marking.mark(ids) == ids
            return time.perf_counter() - started

        writes = [
            await asyncio.to_thread(write, [entity.id for entity in entities[n * AT_ONCE : (n + 1) * AT_ONCE]])
            for n in range(EVENTS)
        ][2:]
        stored = stored[2:]
        started = time.perf_counter()
        await asyncio.to_thread(reading.refresh)
        read = time.perf_counter() - started
        assert all(reading.is_marked(entity.id) for entity in entities)

        rows = [
            {"id": n, "note": "invoice " + "".join(c for c in entity.original if c.isalnum()) + " paid", "qty": n % 40}
            for n, entity in enumerate(entities)
        ]
        result = json.dumps({"rows": rows})
        steps, text, written = await asyncio.to_thread(_stepped, reading, entities[0].id, result)

        def judged() -> float:
            started = time.perf_counter()
            fakes_in(reading, [text])
            return time.perf_counter() - started

        # The final check's judgment of the digits a /verify holds (``fakes_in``), on the vault on its store: every run
        # of 7 digits or more of the result as masked asked at once (Task 15's M3, carried here to be measured).
        verified = [await asyncio.to_thread(judged) for _ in range(4)][1:]
    local = Vault(ROOT_KEY, entities=entities, marked=[entity.id for entity in entities])
    local.compile_marks()
    held, _, written_here = _stepped(local, entities[0].id, result)
    assert not any("".join(c for c in entity.original if c.isalnum()) in text for entity in entities)
    figures = {
        "write of 200 marks, median ms": round(statistics.median(writes) * 1000, 2),
        "write, worst ms": round(max(writes) * 1000, 2),
        "the store's write alone (PostgreSQL and Valkey), median ms": round(statistics.median(stored) * 1000, 2),
        "read at refresh on the other instance, ms": round(read * 1000, 2),
        "step on the other instance, best ms": round(min(steps) * 1000, 2),
        "step on a vault in memory, best ms": round(min(held) * 1000, 2),
        "codes written by the step": written,
        "fakes_in on the masked result, median ms": round(statistics.median(verified) * 1000, 2),
        "runs of 7+ digits asked": len(set(_DIGIT_RUNS.findall(text))),
    }
    print("\nTASK16B " + json.dumps(figures))
    assert written == written_here == len(entities)  # each regrouped code hidden by the step alone
    assert statistics.median(writes) < WRITE_CEILING, figures
    assert min(steps) < STORE_FACTOR * min(held), figures


def _stepped(vault: Vault, strict: str, result: str) -> tuple[list[float], str, int]:
    """The step's time on ``result`` masked as a tool's result with ``vault`` (strict data mode off, ``strict`` shown:
    the gate open), best of five readings in one conversation, what the step kept dropped before each (cold, as the
    benchmark measures it; the first reading, which reads the conversation's fakes too, not counted); the result as
    masked; and how many places the step wrote."""
    built = build(Config(profile=Profile.BALANCED, ner="off", identity=IdentityConfig(enabled=False)), vault)
    mediator = Mediator(built.engine, built.verifier)
    spent: list[float] = []

    def timed(name: str) -> Any:
        original = getattr(Mediator, name)

        def run(self: Mediator, *args: Any, **kwargs: Any) -> Any:
            started = time.perf_counter()
            try:
                return original(self, *args, **kwargs)
            finally:
                spent.append(time.perf_counter() - started)

        return run

    session = mediator.engine.session("stepped")
    mediator.engine.show(session, [strict])
    assert mediator.engine.last_step.step_open(session)
    steps: list[float] = []
    text, written = "", 0
    try:
        with pytest.MonkeyPatch.context() as patch:
            for name in ("_step", "_step_values"):
                patch.setattr(Mediator, name, timed(name))
            for n in range(6):
                mediator._stepped.discard_if()
                mediator._stepped_values.discard_if()
                spent.clear()
                done = mediator._mask_new(
                    result, SlotKind.TOOL_RESULT, session, MaskReport(), False, None, "invoices", True, False, (),
                    numbers_back=True,
                )  # fmt: skip
                text, written = done.text, sum(replaced.rule == "marks" for replaced in done.replacements)
                if n:
                    steps.append(sum(spent))
    finally:
        mediator.close()
    return steps, text, written
