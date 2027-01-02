"""The guard in conversations, held to a measurement (design revision item 15; plan 2's Task 10a): a fixed corpus of
coding-agent output (`tests/data/agent_output_corpus.txt`: diffs of Latet's own source, its git log, JSON documents,
its tests' log, tracebacks, server and build logs with ids, ports, timestamps, versions and hex), holding no fake,
checked as a conversation's answers are against a conversation of some hundreds of entities of every kind whose fakes
the vault drew, gives at most one place per 50 KB. Each section of the corpus is one block of an answer, restored by
the conversation's restores (its loose patterns judged) and read by ``guard.conversation_leftovers``; with no entity
of the request's own (``current``), with ten of them, and with all."""

from __future__ import annotations

import random
from collections import Counter
from pathlib import Path

import pytest

from latet.config import Config, Profile
from latet.engine.build import build_masker
from latet.engine.guard import Place, conversation_leftovers
from latet.engine.pipeline import Engine
from latet.engine.rehydrate import restore_checked
from latet.engine.session import Session
from latet.engine.types import EntityClass
from latet.engine.vault import Vault

from ..conftest import ROOT_KEY
from .test_name_part_corpus import people

CORPUS = Path(__file__).resolve().parents[2] / "tests" / "data" / "agent_output_corpus.txt"
BYTES_A_PLACE = 50 * 1024  # the ceiling: one place per 50 KB at most

CITIES = ["Milano", "Torino", "Lucca", "Cremona", "Pavia", "Bari", "Lecce", "Trento", "Udine", "Parma", "Genova",
          "Verona", "Padova", "Siena", "Pisa", "Rimini", "Forlì", "Ancona", "Perugia", "Cagliari"]  # fmt: skip
COMPANIES = ["Acme Logistics", "Brightwave Ltd", "Calder Systems", "Dunmore & Co", "Elmstead Foods", "Farrow Labs",
             "Gilchrist Partners", "Holloway Media", "Ironbridge Capital", "Juniper Health"]  # fmt: skip


def _conversation() -> tuple[Engine, Session]:
    """A conversation of some hundreds of entities of every kind a coding agent meets, their fakes drawn by the vault,
    their loose forms judged."""
    vault = Vault(ROOT_KEY)
    masker, _ = build_masker(Config(profile=Profile.MAX, ner="off"), vault)
    engine = Engine(vault, masker)
    rng = random.Random(15)
    found: list[tuple[str, EntityClass, str]] = []
    found += [("PERSON", EntityClass.NER, name) for name in people(160)]
    found += [("PHONE", EntityClass.PII, f"+39 3{rng.randrange(10**8, 10**9)}") for _ in range(40)]
    found += [("PHONE", EntityClass.PII, f"+44 7{rng.randrange(10**8, 10**9)}") for _ in range(20)]
    found += [("IBAN", EntityClass.PII, f"IT{rng.randrange(10, 99)}X0542811101{rng.randrange(10**11, 10**12)}") for _ in range(40)]  # fmt: skip
    found += [("CREDIT_CARD", EntityClass.PII, f"4{rng.randrange(10**14, 10**15)}") for _ in range(30)]
    found += [("EMAIL", EntityClass.PII, f"{name.lower().replace(' ', '.')}@example.org") for name in people(190)[160:]]
    found += [("CITY", EntityClass.NER, city) for city in CITIES]
    found += [("COMPANY", EntityClass.NER, company) for company in COMPANIES]
    found += [("STREET_ADDRESS", EntityClass.NER, f"Via Roma {n}") for n in range(1, 11)]
    found += [("DATA", EntityClass.STRUCT, f"{rng.randrange(1000, 99999)}.{rng.randrange(0, 100):02d}") for _ in range(40)]  # fmt: skip
    found += [("DATA", EntityClass.STRUCT, f"INV-{rng.randrange(10**3, 10**4)}-{rng.randrange(10**3, 10**4)}") for _ in range(30)]  # fmt: skip
    session = Session("corpus", kept=False)
    engine.show(session, [vault.intern(etype, eclass, original).id for etype, eclass, original in found])
    engine.judge_loose(session)
    return engine, session


def _sections() -> list[str]:
    text = CORPUS.read_text(encoding="utf-8")
    return [section.split("\n", 1)[1] for section in text.split("=== ")[1:] if "\n" in section]


@pytest.fixture(scope="module")
def conversation() -> tuple[Engine, Session]:
    return _conversation()


def test_the_corpus_and_the_conversation_are_of_their_size(conversation):
    engine, session = conversation
    assert CORPUS.stat().st_size >= 300 * 1024 and len(_sections()) >= 20
    assert len(session.entity_ids) >= 400
    kinds = Counter(e.etype for i in session.entity_ids if (e := engine.vault.get(i)) is not None)
    assert set(kinds) >= {"PERSON", "PHONE", "IBAN", "CREDIT_CARD", "EMAIL", "CITY", "COMPANY", "DATA"}
    assert any(session.loose_safe.values())  # loose patterns judged safe: restored as a conversation restores them


@pytest.mark.parametrize(
    "mine",
    [0, 10, None],
    ids=["no-entity-of-the-request", "ten-of-the-request", "every-entity-of-the-request"],
)
def test_coding_agent_output_rarely_holds_a_place(conversation, mine):
    """With every entity of the conversation new in the request too (its first one, or a pasted file): four digits
    are reported then only for a card, an IBAN or a phone of the request, and only where a cue says they are its last
    digits (Rulings P2-23 and P2-24): a log's ports and process ids end such fakes by chance."""
    engine, session = conversation
    scope = engine.guard_scope(session)
    current = frozenset(sorted(session.entity_ids)[:mine])
    restores = engine.restores(session, json_mode=False)
    places: list[tuple[str, str, str]] = []
    size = 0
    for section in _sections():
        done = restore_checked(section, restores)
        found: list[Place] = conversation_leftovers(
            done.text, scope=scope, current=current, vault=engine.vault, refused=done.refused, spans=done.spans
        )
        places += [(p.reason, p.type, done.text[p.start : p.end]) for p in found]
        size += len(section.encode("utf-8"))
    assert len(places) <= size / BYTES_A_PLACE, (len(places), size, places)
