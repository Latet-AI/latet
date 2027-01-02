"""What the engine finds in a text without keeping anything (the applications API's scan), a session that keeps no
conversation, and the restore of a text from every fake of the vault (its unmask)."""

from typing import Any

import pytest

from latet.config import Config
from latet.engine import pipeline
from latet.engine.build import build, build_masker
from latet.engine.masker import MaskReport
from latet.engine.pipeline import Engine
from latet.engine.rehydrate import StreamRehydrator, restore_text, restores_for
from latet.engine.session import Scope, Session
from latet.engine.types import EntityClass, SlotKind
from latet.engine.vault import Entity, Vault
from latet.gateway.mediate import LiveItem, Mediator

from ..conftest import ROOT_KEY

CANARY = "mario.rossi@acme.it"
IBAN = "GB82WEST12345698765432"
GH_PAT = "ghp_" + "R7tK2pQ9xZ4mW8vB3nL6hJ1cF5dS0aY2eU4i"


def _engine(**config: Any) -> Engine:
    """An engine as the engine's unit tests build one: an in-memory vault, the `balanced` profile, no name model."""
    vault = Vault(ROOT_KEY)
    masker, _ = build_masker(Config(profile="balanced", ner="off", **config), vault)
    return Engine(vault, masker)


@pytest.fixture
def engine() -> Engine:
    return _engine()


class _Projects:
    """A session attached to a folder gets it as its project, with the rules ``scope`` gives (None: the global ones)."""

    def __init__(self, scope: Scope | None = None) -> None:
        self.scope = scope

    def scope_for(self, session: Session) -> Scope | None:
        return self.scope

    def attach(self, session: Session, cwd: Any) -> None:
        session.project_id, session.cwd = "acme", cwd

    def any_strict(self) -> bool:
        """Whether a project masks as strict data mode does (``ScopeSource.any_strict``): as its rules say."""
        return self.scope is not None and self.scope.masker.masks_as_strict()


def test_findings_write_nothing(engine):
    before = (engine.vault.count, engine.vault.version)
    spans = engine.find(f"write to {CANARY}, IBAN {IBAN}", SlotKind.USER_TEXT, Session("s", kept=False))
    assert {s.etype for s in spans} == {"EMAIL", "IBAN"}
    assert (engine.vault.count, engine.vault.version) == before


def test_findings_are_what_mask_replaces(engine):
    # A token, an address whose domain comes back alone, an IBAN and a fake of the vault's own (a value like any other):
    # found where masking replaces them, as the types it replaces them as.
    fake = engine.mask_text("ops@nordest-intra.it", SlotKind.USER_TEXT, Session("before", kept=False)).text
    text = f"token {GH_PAT}, write to {CANARY} (acme.it), IBAN {IBAN}, cc {fake}"
    found = engine.find(text, SlotKind.USER_TEXT, Session("s", kept=False))
    masked = engine.mask_text(text, SlotKind.USER_TEXT, Session("s", kept=False))
    assert [(s.start, s.end, s.etype) for s in found] == [(r.start, r.end, r.etype) for r in masked.replacements]
    assert [text[s.start : s.end] for s in found] == [GH_PAT, CANARY, "acme.it", IBAN, fake]


def test_findings_leave_out_allowed_types():
    engine = _engine(policies={"EMAIL": "allow"})
    text = f"write to {CANARY}, IBAN {IBAN}"
    spans = engine.find(text, SlotKind.USER_TEXT, Session("s", kept=False))
    assert [s.etype for s in spans] == ["IBAN"]
    assert [r.etype for r in engine.mask_text(text, SlotKind.USER_TEXT, Session("s", kept=False)).replacements] == [
        "IBAN"
    ]


def test_findings_report_the_spaces_own_fakes(engine):
    fake = engine.mask_text(CANARY, SlotKind.USER_TEXT, Session("a", kept=False)).text
    text = f"reply to {fake}"
    spans = engine.find(text, SlotKind.USER_TEXT, Session("s", kept=False))
    assert [(s.etype, text[s.start : s.end]) for s in spans] == [("EMAIL", fake)]


def test_findings_follow_the_rules_of_the_sessions_project(engine):
    # As mask_text picks them: a project's own masker (one that lets addresses through), and nothing where Latet is off.
    text = f"write to {CANARY}, IBAN {IBAN}"
    own, _ = build_masker(Config(profile="balanced", ner="off", policies={"EMAIL": "allow"}), engine.vault)
    engine.scopes = _Projects(Scope(key="acme", tag="acme", masker=own))
    session = Session("s", kept=False)
    engine.attach(session, "/work/acme")
    assert [s.etype for s in engine.find(text, SlotKind.USER_TEXT, session)] == ["IBAN"]
    assert {s.etype for s in engine.find(text, SlotKind.USER_TEXT, Session("t", kept=False))} == {"EMAIL", "IBAN"}
    engine.scopes = _Projects(Scope(key="off", tag="off", masker=own, enabled=False))
    assert engine.find(text, SlotKind.USER_TEXT, session) == []


def test_unmask_restores_fakes_of_any_conversation(engine):
    masked = engine.mask_text(f"from {CANARY}", SlotKind.USER_TEXT, Session("a", kept=False)).text
    assert engine.unmask(masked) == (f"from {CANARY}", 1)
    other = engine.mask_text(f"IBAN {IBAN}", SlotKind.USER_TEXT, Session("b", kept=False)).text
    assert engine.unmask(f"{masked}; {other}; {masked}") == (f"from {CANARY}; IBAN {IBAN}; from {CANARY}", 2)


def test_unmask_keeps_the_vaults_restores_until_it_moves(engine, monkeypatch):
    made: list[int] = []
    real = pipeline.restores_for
    monkeypatch.setattr(pipeline, "restores_for", lambda entities, **kw: made.append(1) or real(entities, **kw))
    masked = engine.mask_text(f"from {CANARY}", SlotKind.USER_TEXT, Session("a", kept=False)).text
    engine.unmask(masked)
    assert engine.unmask(f"{masked} again") == (f"from {CANARY} again", 1)
    assert len(made) == 1
    other = engine.mask_text(f"IBAN {IBAN}", SlotKind.USER_TEXT, Session("b", kept=False)).text
    assert engine.unmask(other) == (f"IBAN {IBAN}", 1)  # a value kept since: made again, with it
    assert len(made) == 2


class _Narrowing(Vault):
    """A vault that gives, for a text, only the entities whose fake is in it (as a key's vault on a server will)."""

    reads_store = True

    def candidates_in(self, text: str) -> list[Entity]:
        return [e for e in self.entities() if e.surrogate in text]


def test_unmask_reads_a_vault_that_narrows_for_each_text():
    # Its restores depend on the text: none is kept from one text for the next, though the vault did not move.
    vault = _Narrowing(ROOT_KEY)
    masker, _ = build_masker(Config(profile="balanced", ner="off"), vault)
    engine = Engine(vault, masker)
    email = engine.mask_text(CANARY, SlotKind.USER_TEXT, Session("a", kept=False)).text
    iban = engine.mask_text(IBAN, SlotKind.USER_TEXT, Session("a", kept=False)).text
    assert engine.unmask(email) == (CANARY, 1)
    assert engine.unmask(iban) == (IBAN, 1)


def test_unmask_leaves_other_text_alone(engine):
    ours = engine.mask_text(CANARY, SlotKind.USER_TEXT, Session("a", kept=False)).text
    theirs = Vault(b"\x09" * 32).intern("EMAIL", EntityClass.PII, CANARY).surrogate  # the same value, another vault
    assert theirs != ours and theirs.split("@")[1] != ours.split("@")[1]
    for text in (f"from {theirs}", "plain words, nothing masked", "", "   "):
        assert engine.unmask(text) == (text, 0)


def test_unmask_restores_no_name_part(engine):
    person = Entity(
        id=engine.vault.entity_id("PERSON", "Mario Rossi"),
        etype="PERSON",
        eclass=EntityClass.NER,
        original="Mario Rossi",
        surrogate="Laura Rinaldi",
        counter=0,
        created=0.0,
        rule="ner",
    )
    engine.vault.learn(person)
    assert "Rinaldi" in {r.pattern for r in restores_for([person])}  # a conversation shown the name restores its parts
    assert "Rinaldi" not in {r.pattern for r in restores_for([person], parts=False)}
    assert engine.unmask("Rinaldi called") == ("Rinaldi called", 0)
    assert engine.unmask("Laura Rinaldi called, LAURA RINALDI too") == ("Mario Rossi called, MARIO ROSSI too", 1)


def test_unmask_restores_a_one_word_name_as_it_was_given_only(engine):
    """Ruling T4a: a person's fake of one word is restored across a whole vault in the very form it was given, as its
    parts are left out: an ordinary `anna` or `ANNA` in a text is no fake, and becomes no one's real name. A
    conversation shown the name restores it in every case, as before."""
    person = Entity(
        id=engine.vault.entity_id("PERSON", "Mario"),
        etype="PERSON",
        eclass=EntityClass.NER,
        original="Mario",
        surrogate="Anna",
        counter=0,
        created=0.0,
        rule="ner",
    )
    engine.vault.learn(person)
    assert {r.pattern for r in restores_for([person])} == {"Anna", "ANNA", "anna"}
    assert {r.pattern for r in restores_for([person], parts=False)} == {"Anna"}
    assert engine.unmask("Anna called; anna and ANNA did not") == ("Mario called; anna and ANNA did not", 1)


def test_a_first_name_two_people_share_stays_as_the_fake(engine):
    """Design §1, "One pass, conflicts refused": a conversation shown two persons whose fakes share the first name
    `Paolo` restores the name alone to neither (it once became the first's), and each full name to its own."""
    people = [
        Entity(
            id=engine.vault.entity_id("PERSON", original),
            etype="PERSON",
            eclass=EntityClass.NER,
            original=original,
            surrogate=fake,
            counter=0,
            created=0.0,
            rule="ner",
        )
        for original, fake in (("Mario Rossi", "Paolo Rizzo"), ("Luca Bianchi", "Paolo Zorzi"))
    ]
    for person in people:
        engine.vault.learn(person)
    session = Session("s", kept=False)
    engine.show(session, [person.id for person in people])
    for json_mode in (False, True):
        restores = engine.restores(session, json_mode)
        assert restore_text("Ciao Paolo", restores) == ("Ciao Paolo", [])
        assert restore_text("Paolo Rizzo e Paolo Zorzi", restores) == (
            "Mario Rossi e Luca Bianchi",
            [people[0].id, people[1].id],
        )
        assert restore_text("Rizzo e Zorzi", restores)[0] == "Rossi e Bianchi"  # the parts no one else claims


def test_ordinary_word_never_restored_as_a_name(engine):
    """Review Focus 1 (design revision item 13): a conversation shown a person whose fake holds an ordinary word
    (`Green`, `Gentile`) leaves that word as the model wrote it, where it once became the real surname; the whole fake,
    and a part that is no ordinary word, come back as before. The gateway and the plugin restore so
    (``Engine.restores``)."""
    people = [
        Entity(
            id=engine.vault.entity_id("PERSON", original),
            etype="PERSON",
            eclass=EntityClass.NER,
            original=original,
            surrogate=fake,
            counter=0,
            created=0.0,
            rule="ner",
        )
        for original, fake in (("John Smith", "Oliver Green"), ("Marco Rossi", "Luca Gentile"))
    ]
    for person in people:
        engine.vault.learn(person)
    session = Session("s", kept=False)
    engine.show(session, [person.id for person in people])
    for json_mode in (False, True):
        restores = engine.restores(session, json_mode)
        assert restore_text("Click the Green button", restores) == ("Click the Green button", [])
        assert restore_text("Gentile cliente, la pratica di Luca Gentile", restores)[0] == (
            "Gentile cliente, la pratica di Marco Rossi"
        )
        assert restore_text("Oliver Green wrote it. Thanks, Oliver", restores)[0] == "John Smith wrote it. Thanks, John"
    # Streamed, as the gateway restores an answer: the same at every cut, and a character at a time.
    restores = engine.restores(session, False)
    text = "Click the Green button, Oliver Green. Gentile cliente"
    restored = "Click the Green button, John Smith. Gentile cliente"
    for cut in range(len(text) + 1):
        stream = StreamRehydrator(restores)
        assert stream.feed(text[:cut]) + stream.feed(text[cut:]) + stream.flush() == restored, cut
    stream = StreamRehydrator(restores)
    assert "".join(stream.feed(c) for c in text) + stream.flush() == restored
    assert stream.restored == [people[0].id]


def test_a_session_not_kept_writes_no_conversation(engine, monkeypatch):
    written: list[str] = []
    monkeypatch.setattr(engine.conversations, "update", lambda session, shown=(): written.append(session.key))
    engine.scopes = _Projects()
    for key, kept in (("x", False), ("y", True)):
        session = Session(key, kept=kept)
        engine.attach(session, "/work/acme")
        engine.mask_text(f"from {CANARY}", SlotKind.USER_TEXT, session)
        assert session.project_id == "acme" and session.entity_ids  # what the call itself reads, in its memory
    assert written == ["y", "y"]  # the kept one alone: its project, then what it was shown


def test_findings_keep_what_is_redacted():
    # A type redacted, not masked, is found all the same: mask replaces it with a notice of its type, at that place.
    engine = _engine(policies={"IBAN": "redact"})
    text = f"IBAN {IBAN}, write to {CANARY}"
    found = engine.find(text, SlotKind.USER_TEXT, Session("s", kept=False))
    masked = engine.mask_text(text, SlotKind.USER_TEXT, Session("s", kept=False))
    assert [(s.start, s.end, s.etype) for s in found] == [(r.start, r.end, r.etype) for r in masked.replacements]
    [redacted] = [r for r in masked.replacements if r.etype == "IBAN"]
    assert text[redacted.start : redacted.end] == IBAN and redacted.replacement == "[REDACTED:IBAN]"
    assert masked.text.startswith("IBAN [REDACTED:IBAN], write to ") and CANARY not in masked.text


def _mediator(engine: Engine) -> Mediator:
    built = build(Config(profile="balanced", ner="off"), engine.vault)
    return Mediator(engine, built.verifier)


def test_a_session_not_kept_keeps_no_text_as_it_left(engine, monkeypatch):
    """An application's call is no conversation: none of its texts is kept as it left (``Mediator.given``), nor read
    back from there; a conversation's are, as before."""
    mediator = _mediator(engine)
    kept: list[bytes] = []
    read: list[bytes] = []
    real_keep, real_masked = mediator.given.keep, mediator.given.masked
    monkeypatch.setattr(mediator.given, "keep", lambda key, left: kept.append(key) or real_keep(key, left))
    monkeypatch.setattr(mediator.given, "masked", lambda key: read.append(key) or real_masked(key))
    for _ in range(2):
        done = mediator.mask_value(f"from {CANARY}", SlotKind.USER_TEXT, Session("apps", kept=False), MaskReport())
        assert CANARY not in done.text
    assert kept == [] and read == []
    mediator.mask_value(f"from {CANARY}", SlotKind.USER_TEXT, Session("conversation"), MaskReport())
    assert len(kept) == 1 and len(read) == 1


def test_a_session_not_kept_keeps_what_it_approved_in_its_memory_alone(engine, monkeypatch):
    mediator = _mediator(engine)
    written: list[str] = []
    monkeypatch.setattr(engine.conversations, "update", lambda session, shown=(): written.append(session.key))
    for key, kept in (("x", False), ("y", True)):
        session = Session(key, kept=kept)
        item = LiveItem(0, f"from {CANARY}", SlotKind.USER_TEXT, None, None, False, "from someone")
        mediator._approve(session, [item])
        assert session.approved  # what the call itself reads, in its memory
    assert written == ["y"]
