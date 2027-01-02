"""An e-mail address's domain in a conversation (Task 13's defect D1): masking `marco.rossi@acme.it` teaches the vault
the domain `acme.it` too (a `DOMAIN` entity, whose fake is the domain of the address's fake), and a model may write
that domain alone (`See margie-6e5a.example for the terms.`). The conversation is shown the domain with the address
(``Engine.show``), so that its restores and its guard read it as one of its own: the domain written alone comes back,
in the text and in a tool call, on the gateway and in the plugin, under `report` and under `hold` alike. An address at a
mailbox provider teaches no domain, and nothing more is shown."""

from __future__ import annotations

import json

import pytest

from latet.bridge.api import Bridge
from latet.engine.pipeline import Engine
from latet.engine.rehydrate import restore_text
from latet.engine.session import Session
from latet.engine.stored import StoredVault
from latet.engine.types import SlotKind
from latet.engine.vault import Entity
from latet.gateway.mediate import Mediator
from latet.protocols.sse import serialize

from .test_conversation_loose import (
    PROTOCOLS,
    SESSION,
    _events,
    _fake,
    _mediator,
    _prepared,
    _stream,
    _streamed_answer,
    _whole,
    _whole_answer,
)
from .test_exchange_leftovers import _answered
from .test_leftover_hold import _arguments, _exchange, _text
from .test_stored_vault import _engine, _many, _Store, _vault

ADDRESS, DOMAIN = "marco.rossi@acme.it", "acme.it"
PROMPT = f"Write to {ADDRESS} about the terms."


def _domain(mediator: Mediator) -> tuple[str, str]:
    """The id and the fake of the domain the address taught the vault."""
    entity = mediator.engine.vault.by_original(DOMAIN)
    assert entity is not None and entity.etype == "DOMAIN"
    assert _fake(mediator, ADDRESS).endswith("@" + entity.surrogate)  # the address's fake holds it
    return entity.id, entity.surrogate


def test_an_address_shown_to_a_conversation_brings_its_domain():
    mediator = _mediator()
    prepared = _prepared(mediator, "chat", PROMPT)
    assert prepared.session is not None
    domain_id, _ = _domain(mediator)
    address = mediator.engine.vault.by_original(ADDRESS)
    assert address is not None
    assert {address.id, domain_id} <= prepared.session.entity_ids
    # The guard reads it as the conversation's too.
    assert domain_id in {e.id for e in mediator.engine.guard_scope(prepared.session)}


def test_an_address_at_a_mailbox_provider_brings_nothing_more():
    mediator = _mediator()
    session = mediator.engine.session("public")
    mediator.engine.mask_text("Write to marco.rossi@gmail.com.", SlotKind.USER_TEXT, session)
    address = mediator.engine.vault.by_original("marco.rossi@gmail.com")
    assert address is not None and mediator.engine.vault.by_original("gmail.com") is None
    assert session.entity_ids == {address.id}


def test_a_conversation_shown_the_address_before_is_shown_its_domain_at_its_next_request():
    """A conversation kept before an address brought its domain (0.17's: the address alone) gets the domain at its
    next request that holds the address, though the address is no news to it."""
    mediator = _mediator()
    session = mediator.engine.session("kept")
    mediator.engine.mask_text(PROMPT, SlotKind.USER_TEXT, session)
    domain_id, _ = _domain(mediator)
    session.entity_ids.discard(domain_id)  # as a conversation of 0.17 holds it
    mediator.engine.mask_text(PROMPT, SlotKind.USER_TEXT, session)  # the same text: its masking kept, nothing new
    assert domain_id in session.entity_ids


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "whole"])
def test_a_domain_written_alone_comes_back_in_each_protocols_answer_and_tool_call(protocol, stream):
    mediator = _mediator()
    prepared = _prepared(mediator, protocol, PROMPT, stream=stream)
    _, fake = _domain(mediator)
    said, args = f"See {fake} for the terms.", json.dumps({"site": fake, "note": f"terms at https://{fake}/terms"})
    answer = _streamed_answer if stream else _whole_answer
    assert answer(mediator, prepared, protocol, said, args) == (
        f"See {DOMAIN} for the terms.",
        {"site": DOMAIN, "note": f"terms at https://{DOMAIN}/terms"},
    )
    assert [p for block in prepared.checked for p in block.places] == []  # restored: nothing left to report


def test_a_domain_written_alone_comes_back_in_the_plugin():
    mediator = _mediator()
    bridge = Bridge(mediator, "token")
    bridge._mask({"session": SESSION, "items": [{"text": PROMPT, "kind": "user_text"}]})
    _, fake = _domain(mediator)
    answer = _answered(bridge, {"session": SESSION, "items": [f"See {fake} for the terms."]})
    assert answer == {"items": [f"See {DOMAIN} for the terms."], "restored": 1, "leftovers": {}}
    tool = _answered(bridge, {"session": SESSION, "items": [json.dumps({"site": fake})], "json": True, "model": True})
    assert tool == {"items": [json.dumps({"site": DOMAIN})], "restored": 1, "leftovers": {}}


def _domain_answer(protocol: str, stream: bool):
    """The provider's answer, once the request is masked: the domain's fake alone in the text and a tool call."""

    def answer(mediator: Mediator) -> tuple[str, bytes]:
        _, fake = _domain(mediator)
        said, args = f"See {fake} for the terms.", json.dumps({"to": fake})
        if stream:
            return "text/event-stream", b"".join(serialize(k, json.dumps(e)) for k, e in _stream(protocol, said, args))
        return "application/json", json.dumps(_whole(protocol, said, args)).encode()

    return answer


@pytest.mark.parametrize("hold", [True, False], ids=["hold", "report"])
@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_a_domain_written_alone_in_a_tool_call_goes_on_restored_under_either_rule(tmp_path, protocol, hold):
    """Through the real gateway and recorder: the tool call that names the domain alone is restored, so it holds no
    place, and `hold` passes it on as `report` does; the exchange counts nothing left."""
    done = await _exchange(
        tmp_path, _domain_answer(protocol, True), protocol=protocol, stream=True, hold=hold, prompt=PROMPT
    )
    assert done.status == 200
    events = _events(done.wire)
    assert _text(protocol, events) == f"See {DOMAIN} for the terms."
    assert [json.loads(args) for args in _arguments(protocol, events)][-1] == {"to": DOMAIN}
    assert done.row["leftovers"] == {} and "blocked" not in done.row["flags"]


def test_the_plugins_hold_passes_a_tool_input_whose_domain_came_back(tmp_path):
    mediator = _mediator()
    mediator.leftovers = "hold"
    bridge = Bridge(mediator, "token")
    bridge._mask({"session": SESSION, "items": [{"text": PROMPT, "kind": "user_text"}]})
    _, fake = _domain(mediator)
    given = json.dumps({"command": f"curl https://{fake}/terms"})
    answer = _answered(bridge, {"session": SESSION, "items": [given], "json": True, "model": True})
    assert "held" not in answer and answer["leftovers"] == {}
    assert answer["items"] == [json.dumps({"command": f"curl https://{DOMAIN}/terms"})]


# --- an address out of memory (an API key's vault; Ruling P2-37) --------------------------------------------------------


def _out_of_memory() -> tuple[Engine, StoredVault, _Store, Entity, Entity]:
    """An API key's vault whose address and domain, kept by a first conversation, left its memory since (many values
    kept after them): what a resumed conversation, or a text found in the cache, shows a conversation by id alone."""
    store = _Store()
    vault = _vault(store)
    engine = _engine(vault)
    engine.mask_text(PROMPT, SlotKind.USER_TEXT, Session("first", kept=False))
    address, domain = vault.by_original(ADDRESS), vault.by_original(DOMAIN)
    assert address is not None and domain is not None
    _many(vault, 500)
    assert vault.in_memory(address.id) is None and vault.in_memory(domain.id) is None
    return engine, vault, store, address, domain


def test_an_address_out_of_memory_still_brings_its_domain():
    engine, _, _, address, domain = _out_of_memory()
    session = Session("resumed", kept=False)
    engine.show(session, [address.id])
    assert session.entity_ids == {address.id, domain.id} and not session.leftovers_unchecked()
    said = f"See {domain.surrogate} for the terms."
    restored, ids = restore_text(said, engine.restores(session, json_mode=False))
    assert (restored, ids) == (f"See {DOMAIN} for the terms.", [domain.id])


def test_an_address_whose_domain_cannot_be_looked_up_leaves_the_answer_not_checked_until_it_can():
    """Fail closed: the store does not answer while the conversation is shown the address. Its answers' blocks are
    `not-checked` (the domain's fake may be there, unrestored), and the next showing, the store back, finds the domain
    and clears it, whatever it is shown then."""
    engine, _, store, address, domain = _out_of_memory()
    session = Session("resumed", kept=False)
    store.down = True
    try:
        engine.show(session, [address.id])
    finally:
        store.down = False
    assert domain.id not in session.entity_ids and session.leftovers_unchecked()
    engine.show(session, [])  # the next request: nothing new shown, the address looked up again
    assert domain.id in session.entity_ids and not session.leftovers_unchecked()


def test_a_conversation_left_unchecked_reports_not_checked_on_the_gateway_and_in_the_plugin():
    mediator = _mediator()
    prepared = _prepared(mediator, "chat", PROMPT, stream=True)
    assert prepared.session is not None
    prepared.session.domains_unread = frozenset({"an address"})
    _streamed_answer(mediator, prepared, "chat", "Done.", json.dumps({"to": "nobody"}))
    assert {p.reason for block in prepared.checked for p in block.places} == {"not-checked"}
    bridge = Bridge(mediator, "token")
    bridge._mask({"session": SESSION, "items": [{"text": PROMPT, "kind": "user_text"}]})
    mediator.engine.session("cc:" + SESSION).domains_unread = frozenset({"an address"})
    assert _answered(bridge, {"session": SESSION, "items": ["Done."]})["leftovers"] == {"not-checked": 1}


def test_two_showings_at_once_never_lose_an_address_left_unread():
    """Two requests of one conversation shown at once (engine review M1): one finds the store down for an address, the
    other, which read the conversation's addresses left unread before the first wrote, finds its own. The address left
    unread stays so: what the second writes is read at its write, never a copy from before the first's."""
    engine, vault, store, address, domain = _out_of_memory()
    session = Session("resumed", kept=False)
    in_memory = vault.in_memory
    meanwhile = []

    def first_then(entity_id: str) -> Entity | None:
        if entity_id == domain.id and not meanwhile:  # the second showing, under way: the first runs to its end
            meanwhile.append(True)
            store.down = True
            try:
                engine.show(session, [address.id])
            finally:
                store.down = False
            assert session.leftovers_unchecked()
        return in_memory(entity_id)

    vault.in_memory = first_then  # type: ignore[method-assign]
    engine.show(session, [domain.id])
    assert meanwhile and session.leftovers_unchecked()  # still `not-checked`: the address's domain was never read
    vault.in_memory = in_memory  # type: ignore[method-assign]
    engine.show(session, [])
    assert domain.id in session.entity_ids and not session.leftovers_unchecked()


def test_the_values_out_of_memory_are_asked_of_the_store_at_once():
    """A resumed conversation shown many values out of memory asks the store for them in one call, not one call each
    (engine review M1)."""
    engine, vault, store, address, domain = _out_of_memory()
    others = [e.id for e in store.rows.values() if e.id not in (address.id, domain.id)][:5]
    assert all(vault.in_memory(i) is None for i in others)
    store.calls.clear()
    session = Session("resumed", kept=False)
    engine.show(session, [address.id, *others])
    assert store.calls.count("by_ids") == 1 and domain.id in session.entity_ids
