"""The size of the fake-name lists, held to a measurement (design revision item 14): a fixed corpus of ordinary replies
in five languages, with greetings, signatures and names in clear (`tests/data/name_part_corpus.jsonl`), checked
without `shown` against a vault of 10,000 people whose fakes are drawn from the lists, has a `name-part` place in at
most 5% of its replies. Larger lists put more of the names people really bear among the vault's fakes; the build of
the lists (`scripts/build_name_lists.py`) takes the largest size that keeps under this ceiling, measured the same way.

Each reply is read by the guard as a check without `shown` reads it (``guard.leftovers``, no scope), nothing restored
in it: an in-memory vault of 10,000 people makes the whole vault's restores again for each checked call, a fifth of a
second each, so the corpus would take a minute. A sample of the replies is checked through ``Engine.unmask_checked``
too, which must find the very same places."""

import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

from latet.config import Config, Profile
from latet.engine.build import build_masker
from latet.engine.guard import Place, leftovers
from latet.engine.pipeline import Engine
from latet.engine.rehydrate import Restored
from latet.engine.types import EntityClass
from latet.engine.vault import Vault

from ..conftest import ROOT_KEY

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / "tests" / "data" / "name_part_corpus.jsonl"
PEOPLE = 10_000
CEILING = 0.05

_SPEC = importlib.util.spec_from_file_location("build_name_lists", ROOT / "scripts" / "build_name_lists.py")
assert _SPEC is not None and _SPEC.loader is not None
build = importlib.util.module_from_spec(_SPEC)
sys.modules["build_name_lists"] = build
_SPEC.loader.exec_module(build)


def people(count: int) -> list[str]:
    """``count`` different people's names of two words, half read as Italian (an `o` at the end), half as English: what
    the vault draws their fakes for, from each language's lists. The build's own (``build.people``), so that the size it
    measured is measured here the same way."""
    return build.people(count)


def replies() -> list[dict[str, str]]:
    return [json.loads(line) for line in CORPUS.read_text(encoding="utf-8").splitlines() if line.strip()]


def name_parts(vault: Vault, text: str) -> list[Place]:
    """The `name-part` places of ``text`` as a check without `shown` finds them, nothing restored in it."""
    found = leftovers(Restored(text, [], [], [], []), vault=vault, scope=[], shown_clear=None, entities={})
    return [place for place in found if place.reason == "name-part"]


@pytest.fixture(scope="module")
def large_vault() -> Vault:
    vault = Vault(ROOT_KEY)
    for person in people(PEOPLE):
        vault.intern("PERSON", EntityClass.NER, person)
    assert vault.count == PEOPLE
    return vault


def test_the_corpus_holds_some_hundreds_of_replies_in_five_languages():
    corpus = replies()
    assert len(corpus) >= 300 and Counter(reply["language"] for reply in corpus) == dict.fromkeys(
        ("it", "en", "de", "fr", "es"), 60
    )
    assert len(set(people(PEOPLE))) == PEOPLE
    assert (build.PEOPLE, build.CEILING, build.KEY, build.CORPUS) == (PEOPLE, CEILING, ROOT_KEY, CORPUS)


def test_ordinary_replies_rarely_hold_a_part_of_a_fake_of_a_large_vault(large_vault):
    corpus = replies()
    flagged: Counter[str] = Counter()
    words: Counter[str] = Counter()
    for reply in corpus:
        places = name_parts(large_vault, reply["text"])
        if places:
            flagged[reply["language"]] += 1
            words.update(reply["text"][place.start : place.end] for place in places)
    share = sum(flagged.values()) / len(corpus)
    assert share <= CEILING, (f"{share:.1%} of replies", dict(flagged), words.most_common(20))


def test_the_guard_alone_finds_what_a_checked_unmask_finds(large_vault):
    masker, _ = build_masker(Config(profile=Profile.BALANCED, ner="off"), large_vault)
    engine = Engine(large_vault, masker)
    for reply in replies()[::30]:  # two of each language
        checked = engine.unmask_checked(reply["text"])
        assert checked.text == reply["text"]
        assert [place for place in checked.unrestored if place.reason == "name-part"] == name_parts(
            large_vault, reply["text"]
        )
