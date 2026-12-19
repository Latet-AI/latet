"""What the model wrote, on a Latet server (0.19.0's Task 8; design section 5): its records by restored form, the ids
restored in each and its known lines are kept a week after their last use (an hour before), within a limit in bytes
beside the limit in number; an instance of 0.18 reads the record of a text as it did (the ids have a key of their own
beside it), and one of 0.19 reads a record of 0.18, which names none; a request's lines are asked in one round trip; a
line written by hand, or moved from another, is no known line."""

from __future__ import annotations

import threading
from types import SimpleNamespace
from typing import Any, cast

import pytest

from latet.engine.pipeline import FORGOTTEN_LATELY
from latet.server import live
from latet.server.backends import shown_forgotten
from latet.server.live import GIVEN_TTL, ValkeyConversations, weighed
from latet.server.sealing import Sealer

from ..conftest import ROOT_KEY
from .test_live import EMILY, _keys

pytestmark = pytest.mark.server

SAID = "You said: pay EES-1878-6009"


@pytest.fixture(autouse=True)
def first_lines_said(monkeypatch):
    """Each test's own count of what does not open, as test_live.py's: what files ran before counts nothing here."""
    monkeypatch.setattr(live, "UNREADABLE", live._Unreadable())


def test_records_last_a_week_within_their_byte_limit(buses, clock, monkeypatch):
    a, b = buses
    mine = ValkeyConversations(a, EMILY, ROOT_KEY, clock=clock)
    mine.remember(b"R" * 32, SAID)
    mine.remember_ids(b"R" * 32, ("e1", "e2"))
    mine.remember_lines([(b"L" * 32, ("e1",)), (b"M" * 32, ("e2",))])
    assert mine.flush(5)
    for family in ("reverse", "reverse-ids", "line"):
        found = _keys(a, f"{family}:{EMILY}:*")
        assert found, family
        for key in found:
            assert GIVEN_TTL < a.client.ttl(key) <= GIVEN_TTL + live._BACKSTOP, family
    clock.now += 6 * 86400  # used six days later, on another instance: kept a week from then
    theirs = ValkeyConversations(b, EMILY, ROOT_KEY, clock=clock)
    assert theirs.recall(b"R" * 32) == SAID and theirs.recall_ids(b"R" * 32) == ("e1", "e2")
    assert theirs.recall_lines([b"M" * 32, b"N" * 32, b"L" * 32]) == [("e2",), None, ("e1",)]
    assert a.client.zscore(a.key(f"records:{EMILY}"), (b"R" * 32).hex()) == clock.now
    assert a.client.zscore(a.key(f"lines:{EMILY}"), (b"L" * 32).hex()) == clock.now

    # Past their bytes, the least recently used go first, a record with its ids; and so do the lines, each weighed with
    # the ids it names (listed for a Forget: ``records-named:``, ``lines-named:``).
    text = "You said: " + "x" * 2000
    sealer = Sealer(ROOT_KEY, b"valkey")
    named = weighed(len("e0|") + 64) + weighed(len("e0"))
    record, line = weighed(len(sealer.seal(text.encode(), "x"))), weighed(len(sealer.seal_json(["e0"], "x"))) + named
    monkeypatch.setattr(live, "REVERSE_BYTES", 3 * record + record // 2)
    monkeypatch.setattr(live, "LINES_BYTES", 3 * line + line // 2)
    for n in range(5):
        clock.now += 1
        mine.remember(bytes([n]) * 32, text)
        mine.remember_lines([(bytes([n]) * 32, (f"e{n}",))])
    assert mine.flush(5)
    assert [theirs.recall(bytes([n]) * 32) for n in range(5)] == [None, None, text, text, text]
    assert theirs.recall_lines([bytes([n]) * 32 for n in range(5)]) == [None, None, ("e2",), ("e3",), ("e4",)]
    assert theirs.recall(b"R" * 32) is None and theirs.recall_ids(b"R" * 32) == ()
    assert _keys(a, f"reverse-ids:{EMILY}:*") == []  # the oldest record went with its ids
    assert int(a.client.hget(a.key(f"records-size:{EMILY}"), "#total")) <= 3 * record + record // 2
    assert int(a.client.hget(a.key(f"lines-size:{EMILY}"), "#total")) <= 3 * line + line // 2


def test_records_and_lines_have_a_ceiling_in_number(buses, clock, monkeypatch):
    a, b = buses
    monkeypatch.setattr(live, "REVERSE_KEPT", 3)
    monkeypatch.setattr(live, "LINES_KEPT", 3)
    mine = ValkeyConversations(a, EMILY, ROOT_KEY, clock=clock)
    for n in range(5):
        clock.now += 1
        mine.remember(bytes([n]) * 32, f"You said: {n}")
        mine.remember_ids(bytes([n]) * 32, (f"e{n}",))
        mine.remember_lines([(bytes([n]) * 32, (f"e{n}",))])
    assert mine.flush(5)
    assert a.client.zcard(a.key(f"records:{EMILY}")) == 3 and len(_keys(a, f"reverse:{EMILY}:*")) == 3
    assert len(_keys(a, f"reverse-ids:{EMILY}:*")) == 3
    assert a.client.zcard(a.key(f"lines:{EMILY}")) == 3 and len(_keys(a, f"line:{EMILY}:*")) == 3
    theirs = ValkeyConversations(b, EMILY, ROOT_KEY, clock=clock)
    assert [theirs.recall_ids(bytes([n]) * 32) for n in range(5)] == [(), (), ("e2",), ("e3",), ("e4",)]


def test_an_instance_of_0_18_reads_a_record_of_0_19(buses, clock):
    a, b = buses
    mine = ValkeyConversations(a, EMILY, ROOT_KEY, clock=clock)
    mine.remember(b"R" * 32, SAID)
    mine.remember_ids(b"R" * 32, ("e1",))
    assert mine.flush(5)
    member = (b"R" * 32).hex()
    # 0.18's ``recall``, as it was: the record by its restored form, renewed for an hour, its member in its index.
    pipe = b.client.pipeline()
    pipe.getex(b.key(f"reverse:{EMILY}:{member}"), ex=3600)
    pipe.zadd(b.key(f"reverses:{EMILY}"), {member: clock()}, xx=True)
    found, _ = pipe.execute()
    assert Sealer(ROOT_KEY, b"valkey").open(found, f"{EMILY}:reverse:{member}").decode() == SAID
    # And a record 0.18 wrote (its writer's own: the record and its index) is read by 0.19, with no ids.
    old = (b"S" * 32).hex()
    sealed = Sealer(ROOT_KEY, b"valkey").seal(b"You said: old", f"{EMILY}:reverse:{old}")
    a.client.set(a.key(f"reverse:{EMILY}:{old}"), sealed, ex=3600)
    a.client.zadd(a.key(f"reverses:{EMILY}"), {old: clock()})
    theirs = ValkeyConversations(b, EMILY, ROOT_KEY, clock=clock)
    assert theirs.recall(b"S" * 32) == "You said: old" and theirs.recall_ids(b"S" * 32) == ()


def test_a_requests_lines_are_one_round_trip(buses, monkeypatch):
    a, _ = buses
    mine = ValkeyConversations(a, EMILY, ROOT_KEY)
    mine.remember_lines([(bytes([n]) * 32, (f"e{n}", "e0")) for n in range(50)])
    assert mine.flush(5)
    asked = []
    command, pipeline = a.client.execute_command, a.client.pipeline
    monkeypatch.setattr(a.client, "execute_command", lambda *args, **kw: asked.append(args[0]) or command(*args, **kw))
    monkeypatch.setattr(a.client, "pipeline", lambda *args, **kw: asked.append("pipeline") or pipeline(*args, **kw))
    found = mine.recall_lines([bytes([n]) * 32 for n in range(60)])
    assert found == [(f"e{n}", "e0") for n in range(50)] + [None] * 10
    assert asked == ["pipeline"]
    asked.clear()
    assert mine.recall_lines([]) == [] and asked == []


def test_a_line_written_by_hand_or_moved_is_no_known_line(buses):
    a, _ = buses
    mine = ValkeyConversations(a, EMILY, ROOT_KEY)
    mine.remember_lines([(b"L" * 32, ("e1",))])
    assert mine.flush(5)
    moved = a.client.get(a.key(f"line:{EMILY}:{(b'L' * 32).hex()}"))
    a.client.set(a.key(f"line:{EMILY}:{(b'M' * 32).hex()}"), moved)  # another line's record, copied
    a.client.set(a.key(f"line:{EMILY}:{(b'N' * 32).hex()}"), b"by hand")
    assert mine.recall_lines([b"L" * 32, b"M" * 32, b"N" * 32]) == [("e1",), None, None]
    assert live.UNREADABLE.counts == {"line": 2}


def test_a_forget_drops_the_records_and_lines_that_named_the_entry(buses, clock):
    """After a Forget nothing is kept of the value (the owner's decision 10.3): every record of a model's text and every
    known line that named the entry go whole from Valkey, with the others they named, wherever the Forget is made or
    heard (``ValkeyConversations.forgotten``, off the caller's thread; ``shown_forgotten`` where no root key is open);
    what never named it stays, and the counts of what they take go down with them."""
    a, b = buses
    mine = ValkeyConversations(a, EMILY, ROOT_KEY, clock=clock)
    for n, ids in enumerate((("e1", "e2"), ("e3",), ("e2", "e1"))):
        mine.remember(bytes([n]) * 32, f"You said: {n}")
        mine.remember_ids(bytes([n]) * 32, ids)
        mine.remember_lines([(bytes([n]) * 32, ids)])
    assert mine.flush(5)
    sizes = [int(a.client.hget(a.key(f"{family}-size:{EMILY}"), "#total")) for family in ("records", "lines")]
    theirs = ValkeyConversations(b, EMILY, ROOT_KEY, clock=clock)
    theirs.forgotten(["e1"])  # heard on another instance: no round trip on the caller's thread
    assert theirs.flush(5)
    assert [mine.recall(bytes([n]) * 32) for n in range(3)] == [None, "You said: 1", None]
    assert [mine.recall_ids(bytes([n]) * 32) for n in range(3)] == [(), ("e3",), ()]
    assert mine.recall_lines([bytes([n]) * 32 for n in range(3)]) == [None, ("e3",), None]
    assert len(_keys(a, f"reverse:{EMILY}:*")) == 1 and len(_keys(a, f"reverse-ids:{EMILY}:*")) == 1
    assert len(_keys(a, f"line:{EMILY}:*")) == 1
    after = [int(a.client.hget(a.key(f"{family}-size:{EMILY}"), "#total")) for family in ("records", "lines")]
    assert all(0 < later < before for later, before in zip(after, sizes, strict=True))
    # Where no root key is open, and no instance holds the identity's space (the administration's forget,
    # ``shown_forgotten``): by the ids alone.
    shown_forgotten(cast(Any, SimpleNamespace(bus=a)), EMILY, ["e3"])
    assert mine.recall(b"\x01" * 32) is None and mine.recall_lines([b"\x01" * 32]) == [None]
    assert _keys(a, f"reverse:{EMILY}:*") == [] and _keys(a, f"line:{EMILY}:*") == []
    assert a.client.zcard(a.key(f"records-named:{EMILY}")) == 0 == a.client.zcard(a.key(f"lines-named:{EMILY}"))
    assert live.forget_named(a, EMILY, ["e1", "e3"]) == 0  # nothing left to take


def _held_send(mine: ValkeyConversations) -> tuple[threading.Event, threading.Event]:
    """The writer's next round trip held open until released: (sending, release)."""
    writer = mine._writer
    send, sending, release = writer._send, threading.Event(), threading.Event()

    def held(batch: Any) -> None:
        if not sending.is_set():
            sending.set()
            assert release.wait(10)
        send(batch)

    writer._send = held  # type: ignore[method-assign]
    return sending, release


def _gone(a: Any, mine: ValkeyConversations, key: bytes) -> bool:
    """Whether nothing of the record ``key`` is in Valkey: neither its text nor its ids, nor its count's fields."""
    member = key.hex()
    sizes = a.client.hkeys(a.key(f"records-size:{EMILY}"))
    return (
        mine.recall(key) is None
        and mine.recall_ids(key) == ()
        and a.client.zscore(a.key(f"records:{EMILY}"), member) is None
        and not [field for field in sizes if field.decode().endswith(member)]
    )


def test_a_forget_takes_a_text_in_the_round_trip_under_way_whose_ids_wait(buses, clock):
    """Carried 289: a text of the model and its ids are two writes. The text is in the round trip the writer is
    sending when the Forget comes, its ids still wait: the Forget takes the ids from what waits, and the text, which
    reaches Valkey with no ids to find it by, out of Valkey by its member after that round trip."""
    a, _ = buses
    mine = ValkeyConversations(a, EMILY, ROOT_KEY, clock=clock)
    sending, release = _held_send(mine)
    key = b"F" * 32
    mine.remember(key, SAID)
    assert sending.wait(5)  # the text alone in the round trip
    mine.remember_ids(key, ("e1",))
    mine.remember_lines([(key, ("e1",))])
    mine.forgotten(["e1"])
    release.set()
    assert mine.flush(5)
    assert _gone(a, mine, key) and mine.recall_lines([key]) == [None]


def test_a_forget_takes_a_text_sent_before_its_ids(buses, clock):
    """The text was sent in a round trip before, its ids wait behind another write being sent: the Forget takes the
    text out of Valkey by its member too."""
    a, _ = buses
    mine = ValkeyConversations(a, EMILY, ROOT_KEY, clock=clock)
    key = b"G" * 32
    mine.remember(key, SAID)
    assert mine.flush(5)
    sending, release = _held_send(mine)
    mine.remember(b"H" * 32, "You said: something else")
    assert sending.wait(5)
    mine.remember_ids(key, ("e1",))
    mine.forgotten(["e1"])
    release.set()
    assert mine.flush(5)
    assert _gone(a, mine, key)
    assert mine.recall(b"H" * 32) == "You said: something else"  # one that never named it stays


def test_a_record_that_names_an_entry_forgotten_lately_is_not_kept(buses, clock):
    """Carried 290, on a server: an answer in flight at the Forget restored the value before it and is remembered after
    it. Its record and its line name the entry forgotten: neither is kept, its text with them; one that names
    another entry is."""
    a, b = buses
    mine = ValkeyConversations(a, EMILY, ROOT_KEY, clock=clock)
    mine.forgotten(["e1"])
    assert mine.flush(5)
    key = b"J" * 32
    mine.remember(key, SAID)
    mine.remember_ids(key, ("e2", "e1"))
    mine.remember_lines([(key, ("e1",)), (b"K" * 32, ("e2",))])
    mine.remember(b"L" * 32, "You said: the rest")
    mine.remember_ids(b"L" * 32, ("e2",))
    assert mine.flush(5)
    theirs = ValkeyConversations(b, EMILY, ROOT_KEY, clock=clock)
    assert _gone(a, theirs, key) and theirs.recall_lines([key, b"K" * 32]) == [None, ("e2",)]
    assert theirs.recall(b"L" * 32) == "You said: the rest" and theirs.recall_ids(b"L" * 32) == ("e2",)


def test_a_forget_past_the_number_has_the_writer_refuse_every_record_that_names_an_entry(buses, clock):
    """0.19.0's final re-review, N-1, on a server: the writer's own set of the entries forgotten lately lets the first
    ids of a Forget of more than it holds go before their hour. It fails closed: a write that names any entry is not
    kept then (the one let go above all), its text with it; one that names none is. The set keeps its number. The
    Forget's ids are a set: the one let go is the first it gave."""
    a, b = buses
    mine = ValkeyConversations(a, EMILY, ROOT_KEY, clock=clock)
    ids = [f"forgotten-{n}" for n in range(FORGOTTEN_LATELY + 1)]
    mine.forgotten(ids)
    assert mine.flush(30)
    held = cast(Any, mine)._writer._forgotten._at
    assert len(held) == FORGOTTEN_LATELY
    [first] = [entity_id for entity_id in ids if entity_id not in held]
    mine.remember(b"M" * 32, SAID)
    mine.remember_ids(b"M" * 32, (first,))
    mine.remember_lines([(b"M" * 32, (first,))])
    mine.remember(b"N" * 32, "You said: another")
    mine.remember_ids(b"N" * 32, ("another",))  # any entry: it may be the one let go
    mine.remember(b"O" * 32, "You said: nothing restored")
    assert mine.flush(5)
    theirs = ValkeyConversations(b, EMILY, ROOT_KEY, clock=clock)
    assert _gone(a, theirs, b"M" * 32) and theirs.recall_lines([b"M" * 32]) == [None]
    assert _gone(a, theirs, b"N" * 32)
    assert theirs.recall(b"O" * 32) == "You said: nothing restored"


def test_the_verifiers_evidence_keeps_its_hour(buses, clock):
    """What the verifier keeps of a text the model wrote (``Verifier.wrote``: that it wrote it) keeps the hour and the
    shape it had before 0.19.0: a sealed ``w`` under ``reverse:``, listed in ``reverses:``, never among the records of
    the model's texts (``records:``), whose week and byte limit it does not share."""
    a, b = buses
    mine = ValkeyConversations(a, EMILY, ROOT_KEY, clock=clock)
    mine.remember_written(b"W" * 32)
    assert mine.flush(5)
    member = (b"W" * 32).hex()
    name = a.key(f"reverse:{EMILY}:{member}")
    assert 0 < a.client.ttl(name) <= 3600
    assert a.client.zscore(a.key(f"reverses:{EMILY}"), member) is not None
    assert a.client.zscore(a.key(f"records:{EMILY}"), member) is None
    assert Sealer(ROOT_KEY, b"valkey").open(a.client.get(name), f"{EMILY}:reverse:{member}") == b"w"
    theirs = ValkeyConversations(b, EMILY, ROOT_KEY, clock=clock)
    assert theirs.recall_written(b"W" * 32) and not theirs.recall_written(b"X" * 32)
    assert 0 < a.client.ttl(name) <= 3600
