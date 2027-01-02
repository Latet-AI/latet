"""What a background review found, learnt on a server while the marks or the values of the vault move: the answer comes
in the engine's thread, which masks every request of the person's on that instance, and never waits there for itself."""

import asyncio

import pytest

from latet.config import LlmReview
from latet.engine import stored as stored_vaults
from latet.engine.reviewer import View
from latet.engine.types import EntityClass, SlotKind
from latet.engine.vault import Entity
from latet.gateway.mediate import ReviewItem

from ..unit.test_reviewer import FakeServer, reviewer
from ..waiting import until_async
from .support import listening
from .test_person_vault import WORKING, _emails, _keep, _working
from .test_vault_marks import _unheard, _vaults, _wordless

pytestmark = pytest.mark.server

TEXT = "Gianfranco called about the invoice"


class _Reading:
    """A text of the person's being read in the background on ``runtime``, its answer held until ``answered``."""

    def __init__(self, runtime, monkeypatch, text: str = TEXT, **found: str) -> None:
        self.mediator, self.vault, self.text = runtime.mediator, runtime.built.vault, text
        config = self.mediator.llm_review = LlmReview(enabled=True, model="fake-model", inline=[])
        self.server = server = FakeServer(found=found or {"Gianfranco": "person"})
        self.reviewer = self.mediator.reviewer = reviewer(server, config, memory=runtime.store)
        self.asked, self.answers, ask = asyncio.Event(), asyncio.Event(), self.reviewer.client.ask

        async def asking(*args):
            self.asked.set()
            await self.answers.wait()
            return await ask(*args)

        monkeypatch.setattr(self.reviewer.client, "ask", asking)

    async def begun(self) -> None:
        session = await self.mediator.run(self.mediator.engine.session, "cc:s1")
        item = ReviewItem(0, self.text, SlotKind.USER_TEXT, None, None, False, View(self.text), False, self.text)
        self.mediator.submit_background(session, self.mediator.llm_review, [item])
        await asyncio.wait_for(self.asked.wait(), 20)

    async def answered(self) -> None:
        """The answer given, and learnt: the engine's thread is free again after it, within a time of its own."""
        self.answers.set()
        assert await self.reviewer.idle(20)
        try:
            await asyncio.wait_for(self.mediator.run(lambda: None), 20)
        except TimeoutError:
            self.vault._marks_lock.release()  # let go of, so that the space closes and the next tests run
            pytest.fail("the engine's thread waits for the marks' lock, which it holds itself")

    def learnt(self, value: str) -> bool:
        return self.vault.by_original(value) is not None


@pytest.mark.parametrize("meanwhile", ["a marked value is forgotten here", "another instance marks a value"])
async def test_an_answer_is_learnt_while_the_marks_are_behind(instances, monkeypatch, meanwhile):
    first, second = instances
    _working(first, second)
    person, _ = first.identities.add_person("Emily Carter")
    entities = _emails(5)
    _keep(first, person, entities)
    async with listening(first, second):
        here, there = await _vaults(first, second, person, "stored")
        runtime = await first.spaces.runtime(person)
        reading, marked = _Reading(runtime, monkeypatch), [entities[0].id]
        if meanwhile == "another instance marks a value":
            await reading.begun()
            _unheard(second, "marks", monkeypatch)
            assert await asyncio.to_thread(there.mark, marked) == marked
        else:
            assert await asyncio.to_thread(here.mark, marked) == marked
            await reading.begun()
            assert await asyncio.to_thread(runtime.forget, entities[0].id) is not None
        await reading.answered()
        assert await asyncio.to_thread(reading.learnt, "Gianfranco")


@pytest.mark.parametrize(
    ("kind", "held"),
    [("stored", True), ("stored", False), ("plain", True)],
    ids=["held here", "out of memory here", "a vault whole in memory, its words not made yet"],
)
async def test_a_forget_heard_from_elsewhere_costs_a_review_under_way_the_value_alone(
    instances, monkeypatch, kind, held
):
    """A Forget is told by its entry. Where the entry is in memory its value is known, and the others a review finds
    meanwhile are learnt; where it is not, none of them is: any could be the one forgotten."""
    if not held:
        monkeypatch.setattr(stored_vaults, "WHOLE_VALUES", 0)  # as of a vault too large to be held whole
    first, second = instances
    _working(first, second)
    person, _ = first.identities.add_person("Emily Carter")
    paolo = Entity("e9".ljust(20, "0"), "PERSON", EntityClass.NER, "Paolo Conti", "Marco Villa", 0, 1.0)  # the oldest
    _keep(first, person, [paolo, *_emails(5 if held else 2 * WORKING)])
    if kind == "plain":
        _wordless(first, person, monkeypatch)
    async with listening(first, second):
        here, _ = await _vaults(first, second, person, kind)
        runtime, other = await first.spaces.runtime(person), await second.spaces.runtime(person)
        text = "Gianfranco called Paolo Conti about the invoice"
        reading = _Reading(runtime, monkeypatch, text, **{"Gianfranco": "person", "Paolo Conti": "person"})
        told, forget = [], reading.reviewer.forget_answers

        def forgotten(values=None) -> None:
            told.append(values)
            forget(values)

        monkeypatch.setattr(reading.reviewer, "forget_answers", forgotten)
        await reading.begun()
        assert (here.in_memory(paolo.id) is not None) == held
        assert await asyncio.to_thread(other.forget, paolo.id) is not None
        await until_async(lambda: told and here.in_memory(paolo.id) is None, seconds=20)
        assert told == [["Paolo Conti"] if held else None]
        await reading.answered()
        assert await asyncio.to_thread(reading.learnt, "Gianfranco") == held
        assert not await asyncio.to_thread(reading.learnt, "Paolo Conti")


async def test_a_value_forgotten_elsewhere_and_not_known_here_comes_back_nowhere_and_its_text_is_read_again(
    instances, monkeypatch
):
    """A Forget is told by its entry's id, which names no value to an instance whose memory does not hold the entry. So
    the answer of a review under way there, which found the value, is kept nowhere: not in the vault, not in what the
    reviewer remembers, here and in PostgreSQL, not in the findings recorded for the dashboard. Nor is what else it
    found, as any of it could be the value: the same text, sent again, is read again, and the rest learnt then."""
    monkeypatch.setattr(stored_vaults, "WHOLE_VALUES", 0)  # as of a vault too large to be held whole
    first, second = instances
    _working(first, second)
    person, _ = first.identities.add_person("Emily Carter")
    paolo = Entity("e9".ljust(20, "0"), "PERSON", EntityClass.NER, "Paolo Conti", "Marco Villa", 0, 1.0)  # the oldest
    _keep(first, person, [paolo, *_emails(2 * WORKING)])
    async with listening(first, second):
        here, _ = await _vaults(first, second, person, "stored")
        runtime, other = await first.spaces.runtime(person), await second.spaces.runtime(person)
        text = "Gianfranco called Paolo Conti about the invoice"
        found = {"Gianfranco": "person", "Paolo Conti": "person"}
        reading, records = _Reading(runtime, monkeypatch, text, **found), []
        runtime.mediator.on_review = records.append
        await reading.begun()
        assert here.in_memory(paolo.id) is None
        heard = runtime.built.engine.rules_version
        assert await asyncio.to_thread(other.forget, paolo.id) is not None
        await until_async(lambda: runtime.built.engine.rules_version > heard, seconds=20)
        await reading.answered()
        for value in found:
            assert not await asyncio.to_thread(reading.learnt, value)
        assert await asyncio.to_thread(reading.reviewer.known, text) is None
        assert not any(record.answer.findings or record.masked for record in records)
        reading.server.found.pop("Paolo Conti")
        reading.asked.clear()
        reading.answers.clear()
        await reading.begun()  # sent again: asked of the reviewer again
        await reading.answered()
        assert await asyncio.to_thread(reading.learnt, "Gianfranco")
        assert not await asyncio.to_thread(reading.learnt, "Paolo Conti")
        assert [finding.value for record in records for finding in record.masked] == ["Gianfranco"]
