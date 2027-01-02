"""An amount the person types, across a Latet server's instances (0.19.0's Task 7; Review Focus 5's server half; P4):
the requests of a conversation, or the plugin's calls, alternate between two instances. The amount the person typed in
clear on one stays in the model's texts the other masks, as the history Latet has not read is said on both; another
conversation hides the amount."""

import asyncio
import threading

import pytest

from latet.config import Config, IdentityConfig, Profile
from latet.engine.build import build
from latet.engine.masker import MaskReport
from latet.engine.types import EntityClass, SlotKind
from latet.engine.vault import Vault
from latet.gateway.mediate import Mediator
from latet.server.live import ValkeyConversations
from latet.server.vault import PgVaultStore

from ..conftest import ROOT_KEY
from ..unit.test_unmask_checked import _learn
from ..waiting import until_async
from .support import listening

pytestmark = pytest.mark.server

EMILY = "u_emilycarte"
CODE, CODE_FAKE = "AFT-8659-3438", "EES-1878-6009"
AMOUNT, AMOUNT_FAKE = "4500.00", "9974.76"


def _instance(bus, vault: Vault) -> Mediator:
    """An instance's mediator over the identity's conversations in Valkey, strict data mode on."""
    config = Config(profile=Profile.MAX, ner="off", identity=IdentityConfig(enabled=False))
    built = build(config, vault, None, conversations=ValkeyConversations(bus, EMILY, ROOT_KEY))
    return Mediator(built.engine, built.verifier)


def test_the_typed_amount_and_unread_history_cross_instances(buses):
    a, b = buses
    vault = Vault(ROOT_KEY)
    one, other = _instance(a, vault), _instance(b, vault)
    code = _learn(one.engine, "DATA", EntityClass.STRUCT, CODE, CODE_FAKE)
    amount = _learn(one.engine, "DATA", EntityClass.STRUCT, AMOUNT, AMOUNT_FAKE)
    assert vault.mark([code.id, amount.id]) == [code.id, amount.id]
    session = one.engine.session("cc:s1")
    one.engine.show(session, [code.id])  # the conversation was shown a strict value: the gate is open
    typed = one.typed_before(session, [(f"Yes, pay half of {AMOUNT} for {CODE}.", SlotKind.USER_TEXT, False)])
    assert typed == [frozenset()] and session.typed == {amount.id}
    one.engine.unread_history(session)
    there = other.engine.session("cc:s1")  # the plugin's next call, on another instance
    assert there.typed == {amount.id} and there.history_unread
    said = f"Paying {AMOUNT} for {CODE}."
    done = other.mask_value(said, SlotKind.ASSISTANT_TEXT, there, MaskReport(), from_model=True)
    assert done.text == f"Paying {AMOUNT} for {CODE_FAKE}."
    elsewhere = other.engine.session("cc:s2")
    other.engine.show(elsewhere, [code.id])
    done = other.mask_value(said, SlotKind.ASSISTANT_TEXT, elsewhere, MaskReport(), from_model=True)
    assert done.text == f"Paying {AMOUNT_FAKE} for {CODE_FAKE}."


def _step_holds(runtime, entity_id: str) -> bool:
    """Whether what the last step of masking read of a conversation (``LastStep._step_reads``) holds ``entity_id``'s."""
    return any(entity_id in read.of for read in runtime.built.engine.last_step._step_reads.values())


async def test_a_forget_drops_what_the_step_read_on_every_instance(instances, monkeypatch):
    """Nothing is kept after a Forget (``Engine.forgotten``): what the last step read of a conversation shown the
    value, its entity held with it, goes on the instance that forgot it and on the other, as it hears of it."""
    monkeypatch.setattr(PgVaultStore, "words_complete", lambda self: False)  # its whole vault in memory
    a, b = instances
    emily, _ = a.identities.add_person("Emily Carter")
    async with listening(a, b):
        here, there = await a.spaces.runtime(emily), await b.spaces.runtime(emily)
        code = (await asyncio.to_thread(here.built.vault.intern, "DATA", EntityClass.STRUCT, CODE)).id  # its id alone
        assert await asyncio.to_thread(here.built.vault.mark, [code]) == [code]
        await until_async(lambda: code in there.built.vault.marks, seconds=5.0)
        for runtime in (here, there):  # a conversation shown the code, and a model's text read by the step
            session = runtime.built.engine.session("cc:s1")
            runtime.built.engine.show(session, [code])
            said = f"Paid {CODE}."
            await asyncio.to_thread(
                runtime.mediator.mask_value, said, SlotKind.ASSISTANT_TEXT, session, MaskReport(), from_model=True
            )
            assert _step_holds(runtime, code)
        assert await asyncio.to_thread(here.forget, code) is not None
        assert not _step_holds(here, code)
        await until_async(lambda: there.built.vault.get(code) is None, seconds=5.0)
        assert not _step_holds(there, code)


async def test_a_step_that_reads_the_entry_while_its_forget_asks_postgresql_keeps_nothing(instances, monkeypatch):
    """Carried 265: the instance that hears of the Forget asks PostgreSQL whether it holds the entry again before its
    vault forgets it; a request's step that reads the entry from memory meanwhile holds nothing of it once the Forget
    is done (``Engine.forgotten`` after the vault's forget, as ``Runtime.forget`` does)."""
    monkeypatch.setattr(PgVaultStore, "words_complete", lambda self: False)  # its whole vault in memory
    a, b = instances
    emily, _ = a.identities.add_person("Emily Carter")
    async with listening(a, b):
        here, there = await a.spaces.runtime(emily), await b.spaces.runtime(emily)
        code = (await asyncio.to_thread(here.built.vault.intern, "DATA", EntityClass.STRUCT, CODE)).id  # its id alone
        assert await asyncio.to_thread(here.built.vault.mark, [code]) == [code]
        await until_async(lambda: code in there.built.vault.marks, seconds=5.0)
        session = there.built.engine.session("cc:s1")
        there.built.engine.show(session, [code])
        store = b.spaces._spaces[emily.id].parts.vault
        load, stepped = store.load_entity, []

        def step() -> None:
            report = MaskReport()
            there.mediator.mask_value(f"Paid {CODE}.", SlotKind.ASSISTANT_TEXT, session, report, from_model=True)

        def load_entity(entity_id: str):
            found = load(entity_id)
            if entity_id == code:  # a request of the conversation, on a thread of its own, while PostgreSQL is asked
                worker = threading.Thread(target=step)
                worker.start()
                worker.join(10)
                stepped.append(_step_holds(there, code))
            return found

        monkeypatch.setattr(store, "load_entity", load_entity)
        assert await asyncio.to_thread(here.forget, code) is not None
        await until_async(lambda: there.built.vault.get(code) is None and bool(stepped), seconds=5.0)
        assert stepped == [True]  # the step read it from memory, the vault not forgetting it yet
        await until_async(lambda: not _step_holds(there, code), seconds=5.0)
