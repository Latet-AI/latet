"""The step's gate on a Latet server (0.19.0's Task 5, P4): what opens it, and what a typed amount and a history Latet
has not read say, are kept with the conversation in Valkey, so that a request or the plugin's next call that lands on
another instance, or a conversation's object let go from memory and read again, finds them; a field copied from
another conversation, or written by hand, says nothing; and an entry forgotten leaves the ids typed."""

import pytest

from latet.config import Config, ProjectEntry
from latet.engine.build import build
from latet.engine.pipeline import Engine
from latet.engine.types import EntityClass
from latet.engine.vault import Vault
from latet.projects import Projects
from latet.server import live
from latet.server.live import ValkeyConversations

from ..conftest import ROOT_KEY
from ..unit.test_unmask_checked import _learn

pytestmark = pytest.mark.server

EMILY = "u_emilycarte"
OSS = "/home/emily/oss-site"  # strict data mode off, no field rule: the gate opens on what the conversation was shown
CODE, CODE_FAKE = "AFT-8659-3438", "EES-1878-6009"


def _engine(bus, vault: Vault, config: Config) -> Engine:
    """An instance's engine over the identity's conversations in Valkey, with the person's projects."""
    built = build(config, vault, None, conversations=ValkeyConversations(bus, EMILY, ROOT_KEY))
    built.engine.scopes = Projects(config, vault)
    return built.engine


def test_strict_shown_and_history_unread_cross_instances(buses):
    a, b = buses
    config = Config(ner="off", projects=[ProjectEntry(path=OSS, data="normal")])
    vault = Vault(ROOT_KEY)
    one, other = _engine(a, vault, config), _engine(b, vault, config)
    code = _learn(one, "DATA", EntityClass.STRUCT, CODE, CODE_FAKE)
    assert vault.mark([code.id]) == [code.id]
    session = one.session("cc:s1")
    one.attach(session, OSS)
    assert not one.last_step.step_open(session)
    one.show(session, [code.id])
    one.unread_history(session)
    session.typed = frozenset({code.id})  # Task 7's: the person typed it in clear
    one.conversations.update(session)
    there = other.session("cc:s1")  # the next request, on another instance
    assert (there.strict_shown, there.history_unread, there.typed) == (1, True, frozenset({code.id}))
    assert there.project_id == session.project_id and other.last_step.step_open(there)
    # The object let go and read again where it was written: the same.
    again = _engine(a, vault, config).session("cc:s1")
    assert (again.strict_shown, again.history_unread, again.typed) == (1, True, frozenset({code.id}))
    # Written once: an update with nothing new writes nothing again.
    fields = a.client.hgetall(one.conversations._conv(one.conversations._name("cc:s1")))
    one.conversations.update(session)
    assert a.client.hgetall(one.conversations._conv(one.conversations._name("cc:s1"))) == fields


def test_a_field_copied_from_another_conversation_says_nothing(buses):
    a, b = buses
    mine, theirs = ValkeyConversations(a, EMILY, ROOT_KEY), ValkeyConversations(b, EMILY, ROOT_KEY)
    source = mine.session("cc:s1")
    source.strict_shown, source.history_unread, source.typed = 2, True, frozenset({"e1"})
    mine.update(source)
    target = mine.session("cc:s2")
    target.add({"e2"})
    mine.update(target)
    copied = a.client.hgetall(mine._conv(mine._name("cc:s1")))
    taken = {field: value for field, value in copied.items() if field in (b"s", b"u", b"t:e1")}
    assert len(taken) == 3
    a.client.hset(mine._conv(mine._name("cc:s2")), mapping=taken)
    read = theirs.session("cc:s2")
    assert (read.strict_shown, read.history_unread, read.typed) == (0, False, frozenset())
    a.client.hset(mine._conv(mine._name("cc:s2")), mapping={b"s": b"9", b"u": b"1", b"t:e2": b"1"})
    read = theirs.session("cc:s2")
    assert (read.strict_shown, read.history_unread, read.typed) == (0, False, frozenset())


def test_an_entry_forgotten_leaves_the_ids_typed(buses):
    a, b = buses
    mine, theirs = ValkeyConversations(a, EMILY, ROOT_KEY), ValkeyConversations(b, EMILY, ROOT_KEY)
    session = mine.session("cc:s1")
    session.add({"e1", "e2"})
    session.typed = frozenset({"e1", "e2"})
    mine.update(session)
    held = theirs.session("cc:s1")
    assert held.typed == {"e1", "e2"}
    assert live.forget_shown(a, EMILY, ["e1"]) == 2  # its entry and its typed id
    for conversations in (mine, theirs):
        conversations.forgotten(["e1"])
    assert held.typed == {"e2"} and session.typed == {"e2"}
    assert ValkeyConversations(b, EMILY, ROOT_KEY).session("cc:s1").typed == {"e2"}


def _typed_there(bus, conversations: ValkeyConversations, key: str) -> set[str]:
    """The ids typed in clear that Valkey holds of a conversation, as fields (``t:<id>``)."""
    fields = bus.client.hkeys(conversations._conv(conversations._name(key)))
    return {field.decode()[2:] for field in fields if field.startswith(b"t:")}


def test_a_forget_between_a_read_and_an_update_writes_no_typed_id_back(buses):
    """Fix round 1 (review Important 1): the owner's rule, after a Forget nothing is kept, also when the Forget and a
    write meet. One instance read a conversation's ids typed in clear; a Forget takes one out of Valkey, and that
    instance has not heard of it yet when its next request adds another id: the new one is written, the forgotten one
    is not written back; nor after a read in between finds it gone (with the entry it was shown)."""
    a, b = buses
    mine, theirs = ValkeyConversations(a, EMILY, ROOT_KEY), ValkeyConversations(b, EMILY, ROOT_KEY)
    session = mine.session("cc:s1")
    session.add({"e1", "e2"})
    session.typed = frozenset({"e1", "e2"})
    mine.update(session)
    held = theirs.session("cc:s1")  # read here before the Forget
    assert held.typed == {"e1", "e2"}
    assert live.forget_shown(a, EMILY, ["e1"]) == 2  # in Valkey: its entry and its typed id
    mine.forgotten(["e1"])  # heard where it was made; ``theirs`` has not heard of it yet
    held.typed = held.typed | {"e3"}  # its next request: the person typed another value in clear
    theirs.update(held)
    assert _typed_there(a, mine, "cc:s1") == {"e2", "e3"}
    again = theirs.session("cc:s1")  # a read in between finds the forgotten id gone, still unheard of here
    again.typed = again.typed | {"e4"}
    theirs.update(again)
    assert _typed_there(a, mine, "cc:s1") == {"e2", "e3", "e4"}
    theirs.forgotten(["e1"])
    assert held.typed == {"e2", "e3", "e4"}
    assert ValkeyConversations(b, EMILY, ROOT_KEY).session("cc:s1").typed == {"e2", "e3", "e4"}


def test_a_conversation_not_held_is_written_only_the_ids_typed_its_call_added(buses):
    """Fix round 1 (review Important 1): a request whose conversation's object this instance does not hold (a
    conversation heavier than it holds, or one let go while the request ran) never hears of a Forget: its update writes
    only the ids typed in clear its call added (``typed``), never the others the object still names."""
    a, b = buses
    mine, theirs = ValkeyConversations(a, EMILY, ROOT_KEY), ValkeyConversations(b, EMILY, ROOT_KEY)
    session = mine.session("cc:s1")
    session.typed = frozenset({"e1", "e2"})
    mine.update(session)
    stale = theirs.session("cc:s1")
    theirs._here.discard_if()  # let go while its request ran: this instance no longer holds it
    assert live.forget_shown(a, EMILY, ["e1"]) == 1
    stale.typed = stale.typed | {"e3"}
    theirs.update(stale)  # no id said to be added: none written
    assert _typed_there(a, mine, "cc:s1") == {"e2"}
    theirs.update(stale, typed=("e3",))
    assert _typed_there(a, mine, "cc:s1") == {"e2", "e3"}


def test_ids_typed_are_written_again_when_valkey_lost_the_whole_conversation(buses):
    """Fix round 1: what tells a Forget from a loss. A Forget takes an id's two fields and never the conversation's
    key; a conversation gone whole (expired, dropped as the least recently used, deleted) is written again from the
    instance that holds it, its ids typed in clear with the rest."""
    a, b = buses
    mine = ValkeyConversations(a, EMILY, ROOT_KEY)
    session = mine.session("cc:s1")
    session.typed = frozenset({"e1", "e2"})
    mine.update(session)
    a.client.delete(mine._conv(mine._name("cc:s1")))
    assert mine.session("cc:s1") is session and session.typed == {"e1", "e2"}
    mine.update(session)
    assert _typed_there(a, mine, "cc:s1") == {"e1", "e2"}
    assert ValkeyConversations(b, EMILY, ROOT_KEY).session("cc:s1").typed == {"e1", "e2"}


def test_a_conversation_a_forget_took_entries_out_of_names_its_marked_entries_anew(buses):
    """0.19.0's security review, carried 264: an instance that hears of a Forget takes its entries out of the
    conversations it holds, where they stand (``ValkeyConversations.forgotten``). Shown another marked value then, as
    many entries as before and as many marked, the conversation's marked entries are named anew
    (``LastStep.step_conversation``, which keys what the step read of its texts): never the reading kept while it held
    the one forgotten, which wrote nothing of the other's."""
    a, _ = buses
    config = Config(ner="off", projects=[ProjectEntry(path=OSS, data="normal")])
    vault = Vault(ROOT_KEY)
    one = _engine(a, vault, config)
    code = _learn(one, "DATA", EntityClass.STRUCT, CODE, CODE_FAKE)
    other = _learn(one, "DATA", EntityClass.STRUCT, "BKR-4410-2981", "QTP-9921-0047")
    assert vault.mark([code.id, other.id]) == [code.id, other.id]
    session = one.session("cc:s1")
    one.show(session, [code.id])
    first = one.last_step.step_conversation(session)
    one.conversations.forgotten([code.id])
    one.show(session, [other.id])
    assert session.entity_ids == {other.id} and one.last_step.step_conversation(session) != first
