"""The marks of a vault on a Latet server (Latet 0.19.0, notes/tool-numbers-design.md section 3): which entries' values
were given back to an agent, kept in PostgreSQL beside the entries (``vault_marks``, migration 022), each with the count
of the marks' own counter (``<identity>:marks``), moved last in the mark's transaction and locked until it commits, so
that another instance reads them by that count and never misses one committed after a later one. Another instance reads
them at its vault's refresh (a person's vault on its store), or as it hears of them, and at the beat's check when the
message was lost (a vault held in memory as well). A mark goes with its entry, whichever instance forgets it, and the
same value learnt again is no marked one. An API key's vault marks nothing. A mark that cannot be read refuses the
request, as a vault that cannot be read refuses it."""

import asyncio
import contextlib
import dataclasses
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from starlette.testclient import TestClient

from latet.bridge import api as bridge_api
from latet.engine import json_numbers
from latet.engine import stored as stored_vaults
from latet.engine.marks import Marks, Wanted
from latet.engine.stored import StoredVault
from latet.engine.types import EntityClass
from latet.engine.vault import Entity, Vault
from latet.protocols.rewrite import marking
from latet.server import spaces as spaces_module
from latet.server.app import create_server_app
from latet.server.master import root_key
from latet.server.tokens import route_key
from latet.server.vault import PgVaultStore, marks_owner

from ..conftest import ROOT_KEY
from .support import URL, listening, until
from .test_indexed_vault import _ready
from .test_key_vault import upstream  # noqa: F401 - the stub model every space of a test reaches
from .test_person_vault import CHAT, FIRST, _chat, _emails, _keep, _leaves, _token_of, _working

pytestmark = pytest.mark.server


@pytest.fixture
def stores(server):
    """Three stores of one person's vault, as three instances hold them: the first with its index of prints."""
    person, _ = server.identities.add_person("Emily Carter")
    made = [PgVaultStore(server.db, person.id, ROOT_KEY, forgets_values=False, index=n == 0) for n in range(3)]
    try:
        yield made
    finally:
        for store in made:
            store.close()


def _saved(store: PgVaultStore, count: int = 3):
    entities = _emails(count)
    for entity in entities:
        assert store.save_entity(entity) is None
    return entities


def _vault(store: PgVaultStore) -> StoredVault:
    return StoredVault(ROOT_KEY, store, held_at_most=0)


def _rows(server, identity_id: str) -> list[tuple[str, int]]:
    """The marks PostgreSQL keeps for ``identity_id``: each entry's id and the count it was marked with."""
    with server.db.connection() as conn:
        rows = conn.execute(
            "SELECT entity_id, counted FROM vault_marks WHERE identity_id = %s ORDER BY counted, entity_id",
            (identity_id,),
        ).fetchall()
    return [(str(entity_id), int(counted)) for entity_id, counted in rows]


def _wordless(server, person, monkeypatch) -> None:
    """The person's vault as a Latet before the words left it: its space holds it whole in memory (a plain ``Vault``)
    until its words are made, which no instance does here, so that each one's space holds it so."""
    with server.db.connection() as conn:
        conn.execute("DELETE FROM vault_words WHERE identity_id = %s", (person.id,))
    monkeypatch.setattr(spaces_module, "_make_words", lambda store, jobs: 0)


def _unheard(server, kind: str, monkeypatch) -> None:
    """Valkey takes no message of ``kind`` from ``server``: no instance hears it, as when its announcement is lost."""
    publish = server.bus.publish

    def lost(channel, message):
        if isinstance(message, dict) and message.get("kind") == kind:
            raise OSError("the connection was lost")
        publish(channel, message)

    monkeypatch.setattr(server.bus, "publish", lost)


async def _vaults(first, second, person, kind: str) -> tuple[Vault, Vault]:
    """The person's vault on each instance, of the kind asked: on its store (``StoredVault``) or held in memory."""
    one, two = await first.spaces.runtime(person), await second.spaces.runtime(person)
    found = (one.built.vault, two.built.vault)
    if kind == "stored":
        assert all(isinstance(vault, StoredVault) for vault in found)
    else:
        assert all(type(vault) is Vault for vault in found)
    return found


# --- written once, read by their count ----------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["stored", "plain"])
async def test_a_mark_is_read_by_another_instance_at_refresh(instances, monkeypatch, kind):
    """A vault on its store reads another instance's marks at its refresh (each request's), its message lost; a vault
    held in memory, which has no refresh, as it hears of them."""
    first, second = instances
    _working(first, second)
    person, _ = first.identities.add_person("Emily Carter")
    entities = _emails(5)
    _keep(first, person, entities)
    if kind == "plain":
        _wordless(first, person, monkeypatch)
    async with listening(first, second):
        marking, reading = await _vaults(first, second, person, kind)
        if kind == "stored":
            _unheard(first, "marks", monkeypatch)
        marked = [entities[0].id, entities[2].id]
        assert await asyncio.to_thread(marking.mark, marked) == marked
        assert marking.is_marked(entities[0].id) and not marking.is_marked(entities[1].id)
        before = reading.marks_count
        if kind == "stored":
            await asyncio.sleep(0.3)  # a moment for what might be heard
            assert not reading.is_marked(entities[0].id) and isinstance(reading, StoredVault)
            await asyncio.to_thread(reading.refresh)
        else:
            await until(lambda: reading.is_marked(entities[2].id))
        assert [reading.is_marked(entity.id) for entity in entities] == [True, False, True, False, False]
        assert reading.marks_count > before
    assert [entity_id for entity_id, _ in _rows(first, person.id)] == sorted(marked)


def test_a_marks_count_is_read_with_the_vaults_own_and_its_own_marks_are_not_read_again(stores, monkeypatch):
    """The marks' count is read in the round trip a refresh makes already; a vault does not read its own marks again,
    nor anything when no count moved."""
    mine, other, _ = stores
    entities = _saved(other)
    _ready(mine)
    reading, marking = _vault(mine), _vault(other)
    asked = []
    since = mine.marks_since

    def counted(count):
        asked.append(count)
        return since(count)

    monkeypatch.setattr(mine, "marks_since", counted)
    reading.refresh()
    assert asked == []  # nothing moved
    assert marking.mark([entities[1].id]) == [entities[1].id]
    reading.refresh()
    assert len(asked) == 1 and reading.is_marked(entities[1].id)
    assert reading.mark([entities[0].id]) == [entities[0].id]  # its own: kept with its count
    reading.refresh()
    assert len(asked) == 1
    assert marking.is_marked(entities[1].id) and not marking.is_marked(entities[0].id)
    marking.refresh()
    assert marking.is_marked(entities[0].id)


def test_an_entry_let_go_of_while_its_mark_was_written_is_read_back_marked_at_the_next_refresh(stores, monkeypatch):
    """Task 2's review, finding 2: a vault keeps the count of its own marks (so as not to read them again) only when it
    holds every entry the store marked. One let go of from memory while its mark was written (``_trim``) is marked in
    the store and not here, and is read back as marked at the next refresh: never left unmarked."""
    mine, _, _ = stores
    entities = _saved(mine)
    _ready(mine)
    vault = _vault(mine)
    first = vault.in_memory(entities[0].id)
    assert first is not None and vault.in_memory(entities[1].id) is not None
    save = mine.save_marks

    def let_go_meanwhile(entity_ids):
        answer = save(entity_ids)
        with vault._lock:  # as ``_trim`` lets the least recently used go
            vault._unindex(first)
        return answer

    monkeypatch.setattr(mine, "save_marks", let_go_meanwhile)
    assert vault.mark([entities[0].id, entities[1].id]) == [entities[1].id]
    assert not vault.is_marked(entities[0].id) and vault.in_memory(entities[0].id) is None
    vault.refresh()
    assert vault.is_marked(entities[0].id) and vault.is_marked(entities[1].id)


def test_two_marks_committed_in_the_other_order_are_both_read(stores, monkeypatch):
    """Design section 8: the marks' counter is moved last and its row stays locked until the mark commits. A mark whose
    entries were held first and that commits after a later one is counted after it, and read; a mark that waits for the
    count of one not committed yet is not read before it."""
    first, second, reader = stores
    entities = _saved(first, 4)
    gate, inside = threading.Event(), threading.Event()
    counting = first._mark_count

    def before_its_count(conn, ids):
        inside.set()
        assert gate.wait(10)
        return counting(conn, ids)

    monkeypatch.setattr(first, "_mark_count", before_its_count)
    with ThreadPoolExecutor(1) as pool:
        slow = pool.submit(first.save_marks, [entities[0].id])
        assert inside.wait(10)  # its entry held and found unmarked, its mark not written nor counted yet
        assert second.save_marks([entities[1].id]) == (1, [entities[1].id])  # committed first
        assert reader.marks_since(0)[:2] == (1, [entities[1].id])
        gate.set()
        assert slow.result(10) == (2, [entities[0].id])
    assert reader.marks_since(1)[:2] == (2, [entities[0].id])

    gate.clear()
    inside.clear()

    def after_its_count(conn, ids):
        count = counting(conn, ids)
        inside.set()
        assert gate.wait(10)
        return count

    monkeypatch.setattr(first, "_mark_count", after_its_count)
    with ThreadPoolExecutor(2) as pool:
        slow = pool.submit(first.save_marks, [entities[2].id])
        assert inside.wait(10)  # counted, the counter's row locked until it commits
        fast = pool.submit(second.save_marks, [entities[3].id])
        time.sleep(0.3)
        assert not fast.done()  # it waits for the count before its own
        assert reader.marks_since(2)[:2] == (2, [])
        gate.set()
        assert slow.result(10) == (3, [entities[2].id])
        assert fast.result(10) == (4, [entities[3].id])
    count, ids, whole = reader.marks_since(2)
    assert (count, sorted(ids), whole) == (4, sorted([entities[2].id, entities[3].id]), False)


def test_marking_new_values_writes_each_row_once(server, stores, monkeypatch):
    """0.19.2 (T6): a new mark's row is written once, with the count it is read by: never written with 0 first and
    stamped after (two versions of the row, and two entries in the index of counts, each). Read inside the mark's own
    transaction (``pg_stat_xact_user_tables``), as it commits: 200 rows inserted, none updated."""
    store = stores[0]
    entities = _emails(200)
    together = store.together()
    for entity in entities:
        assert store.save_entity(entity) is None
    together.commit()
    transaction, written = server.db.transaction, []

    @contextlib.contextmanager
    def watched():
        with transaction() as conn:
            yield conn
            written.append(
                conn.execute(
                    "SELECT n_tup_ins, n_tup_upd FROM pg_stat_xact_user_tables WHERE relid = 'vault_marks'::regclass"
                ).fetchone()
            )

    monkeypatch.setattr(server.db, "transaction", watched)
    ids = [entity.id for entity in entities]
    assert store.save_marks(ids) == (1, ids)
    assert written == [(200, 0)]
    assert _rows(server, store.identity) == [(entity_id, 1) for entity_id in sorted(ids)]


@pytest.mark.parametrize("more", [False, True], ids=["one", "one-and-another"])
def test_two_instances_marking_one_fresh_value_end_with_one_mark(server, stores, monkeypatch, more):
    """0.19.2 (T6): two instances that each hold an entry and find it unmarked, and mark it at once, end with one mark
    and no deadlock: the first to move the marks' count writes the mark with that count; the other waits for it to
    commit, moves the count after it and writes no second mark (it says so: 0 when it marked none new). Another entry
    the second asks beside it is marked with the second's own count. Every mark's count is one a mark committed and
    told, and the marks' count read covers it."""
    first, second, reader = stores
    entities = _saved(first, 2)
    shared, other = entities[0].id, entities[1].id
    asked = [(first, [shared]), (second, [shared, other] if more else [shared])]
    both = threading.Barrier(2, timeout=10)

    def held_by_both(counting):
        def counted(conn, ids):
            both.wait()  # each holds the entry and found it unmarked: neither has moved the count
            return counting(conn, ids)

        return counted

    for store, _ in asked:
        monkeypatch.setattr(store, "_mark_count", held_by_both(store._mark_count))
    with ThreadPoolExecutor(2) as pool:
        answers = [pool.submit(store.save_marks, ids) for store, ids in asked]
        done = [answer.result(20) for answer in answers]
    assert [marked for _, marked in done] == [ids for _, ids in asked]
    counts = sorted(count for count, _ in done)
    # The second to count marked nothing new, or (asked beside it) the other entry alone, with its own count.
    assert counts == [0, 1] if not more else counts in ([0, 1], [1, 2])
    rows = _rows(server, first.identity)
    assert sorted(entity_id for entity_id, _ in rows) == sorted(asked[1][1])
    assert {count for _, count in rows} <= set(counts) - {0}  # each mark's count the one its mark committed and told
    assert reader.marks_since(0) == (2, [entity_id for entity_id, _ in rows], True)


# How a 0.19.0 or 0.19.1 instance marks (its ``_MARKS`` and ``_MARK_COUNT``): each new mark's row written with 0 first,
# then the count moved and the rows stamped with it. Instances of both run side by side while a server's instances are
# replaced one at a time (no migration between them).
_OLDER_MARKS = (
    "WITH held AS (SELECT id, seq FROM vault_entities WHERE identity_id = %s AND id = ANY(%s)"
    " ORDER BY seq FOR KEY SHARE),"
    " added AS (INSERT INTO vault_marks (identity_id, entity_id, counted) SELECT %s, id, 0 FROM held ORDER BY seq"
    " ON CONFLICT DO NOTHING RETURNING entity_id)"
    " SELECT h.id, a.entity_id IS NOT NULL FROM held h LEFT JOIN added a ON a.entity_id = h.id ORDER BY h.seq"
)
_OLDER_MARK_COUNT = (
    "WITH c AS (INSERT INTO change_counters (owner, counter) VALUES (%s, 1)"
    " ON CONFLICT (owner) DO UPDATE SET counter = change_counters.counter + 1 RETURNING counter),"
    " s AS (UPDATE vault_marks SET counted = (SELECT counter FROM c)"
    " WHERE identity_id = %s AND entity_id = ANY(%s::text[]))"
    " SELECT counter FROM c"
)


def test_a_mark_beside_an_older_instance_marking_the_same_value_is_tried_once_more(server, stores, monkeypatch):
    """0.19.2 (T6), beside a 0.19.1 instance during a rolling replacement: the older one writes its mark's row (count 0,
    not committed) before it moves the count; this one, which does not see that row, finds the entry unmarked, moves
    the count and waits for the row; the older one then waits for the count: PostgreSQL ends one of the two. Ended here,
    the mark is tried once more, and finds the older one's mark; ended there, this one's mark commits. Either way the
    value is marked once, with a count a mark committed, and this instance's answer is no error."""
    new, _, reader = stores
    entity_id = _saved(new, 1)[0].id
    tried = []
    transaction = new._marks_written

    def counted(asked):
        tried.append(asked)
        return transaction(asked)

    monkeypatch.setattr(new, "_marks_written", counted)
    with server.db.connection() as older, ThreadPoolExecutor(1) as pool:
        assert older.execute(_OLDER_MARKS, (new.identity, [entity_id], new.identity)).fetchall() == [(entity_id, True)]
        written = pool.submit(new.save_marks, [entity_id])
        deadline = time.monotonic() + 10
        with server.db.connection() as watch:
            while not watch.execute(  # this instance's insert waits for the older one's row, holding the count
                "SELECT count(*) FROM pg_stat_activity WHERE %s = ANY(pg_blocking_pids(pid))",
                (older.info.backend_pid,),
            ).fetchone()[0]:
                watch.commit()  # a new snapshot of the activity each time
                assert time.monotonic() < deadline and not written.done()
                time.sleep(0.02)
        try:
            older.execute(_OLDER_MARK_COUNT, (marks_owner(new.identity), new.identity, [entity_id]))
            older.commit()
            older_ended = False
        except psycopg.errors.DeadlockDetected:
            older.rollback()
            older_ended = True
        answer = written.result(20)
    assert answer == ((1, [entity_id]) if older_ended else (0, [entity_id]))
    assert len(tried) == (1 if older_ended else 2)  # ended here: tried once more, whole
    assert _rows(server, new.identity) == [(entity_id, 1)]  # the mark committed first, with its count
    count, ids, _ = reader.marks_since(0)
    assert ids == [entity_id] and count >= 1


# --- a Forget ---------------------------------------------------------------------------------------------------------


def test_a_mark_goes_with_its_entry(server, stores):
    """Its entry deleted, its mark goes with it (the foreign key); another instance drops it at its refresh."""
    mine, other, _ = stores
    entities = _saved(other)
    _ready(mine)
    reading, marking = _vault(mine), _vault(other)
    assert marking.mark([entities[0].id, entities[1].id]) == [entities[0].id, entities[1].id]
    reading.refresh()
    assert reading.is_marked(entities[0].id) and reading.is_marked(entities[1].id)
    other.forget_entity(entities[0].id)  # another instance's Forget
    assert [entity_id for entity_id, _ in _rows(server, other.identity)] == [entities[1].id]
    before = reading.marks_count
    reading.refresh()
    assert not reading.is_marked(entities[0].id) and reading.is_marked(entities[1].id)
    assert reading.marks_count > before


async def test_a_forget_on_one_instance_leaves_no_mark_on_the_other(instances):
    """A value forgotten on one instance (its dashboard) is marked on neither, and the same value learnt again on the
    other (the same entry's id) is no marked one."""
    first, second = instances
    _working(first, second)
    person, _ = first.identities.add_person("Emily Carter")
    text = f"write to {FIRST} about the invoice"
    async with listening(first, second):
        one, two = await first.spaces.runtime(person), await second.spaces.runtime(person)
        await _leaves(one, text)
        entity = await asyncio.to_thread(one.built.vault.by_original, FIRST)
        assert entity is not None
        assert await asyncio.to_thread(one.built.vault.mark, [entity.id]) == [entity.id]
        await until(lambda: two.built.vault.is_marked(entity.id))
        assert await asyncio.to_thread(two.forget, entity.id) is not None
        assert not two.built.vault.is_marked(entity.id)
        await until(lambda: not one.built.vault.is_marked(entity.id))
        assert _rows(first, person.id) == []
        assert await _leaves(one, text) != text  # learnt again
        again = await asyncio.to_thread(one.built.vault.by_original, FIRST)
        assert again is not None and again.id == entity.id
        await asyncio.sleep(0.3)  # a moment for what might be heard
        assert not one.built.vault.is_marked(entity.id) and not two.built.vault.is_marked(entity.id)
        await asyncio.to_thread(two.built.vault.refresh)
        assert not two.built.vault.is_marked(entity.id) and _rows(first, person.id) == []


def test_a_mark_of_an_entry_forgotten_meanwhile_is_no_foreign_key_error(server, stores, monkeypatch):
    """P6: the marks are written for the entries that are there, held while they are written: a Forget under way waits
    for the mark or is waited for, and an entry it deleted is not marked, with no error of its foreign key."""
    marking, forgetting, _ = stores
    entities = _saved(marking)
    gate, inside = threading.Event(), threading.Event()
    counting = forgetting._count

    def deleted_not_committed(conn, ids, *args, **kwargs):
        count = counting(conn, ids, *args, **kwargs)
        inside.set()
        assert gate.wait(10)
        return count

    monkeypatch.setattr(forgetting, "_count", deleted_not_committed)
    with ThreadPoolExecutor(2) as pool:
        forget = pool.submit(forgetting.forget_entity, entities[0].id)
        assert inside.wait(10)  # its entry deleted, not committed yet
        mark = pool.submit(marking.save_marks, [entities[0].id, entities[1].id])
        time.sleep(0.3)
        assert not mark.done()  # it waits for the Forget
        gate.set()
        forget.result(10)
        assert mark.result(10) == (1, [entities[1].id])
    assert marking.save_marks(["e" + "9" * 19]) == (0, [])  # an entry there never was: nothing, and no error
    assert _rows(server, marking.identity) == [(entities[1].id, 1)]


def test_a_reading_of_the_marks_begun_before_a_forget_here_holds_no_mark_of_it(stores):
    """Task 2's review, concern 3: a reading of the marks (``marks_caught_up``) whose snapshot was taken before this
    vault forgot a value holds no mark of it after: not of one put out by a value learnt (``spaces._learned``, which
    holds no lock of the marks: it runs on the event loop too), nor of one forgotten and learnt again meanwhile, whose
    entry is held again under the same id while the mark read is the one that went with the forget."""
    mine, other, _ = stores
    entities = _saved(other)
    vault = Vault(ROOT_KEY, mine.load_entities())
    ids = [entity.id for entity in entities]
    assert other.save_marks(ids) == (1, ids)
    newcomer = dataclasses.replace(entities[0], id="e" + "8" * 19, original="someone.else@example.com")
    # A fake given once is never given again: the value kept again has another.
    kept_again = dataclasses.replace(entities[1], surrogate="fk99999.zeta@posta.example")
    since = mine.marks_since

    def read_before_the_forgets(count):
        answer = since(count)  # every mark: the snapshot is taken before the forgets below
        other.forget_entity(entities[0].id)  # forgotten elsewhere, its fake given anew to the newcomer
        other.forget_entity(entities[1].id)
        assert other.save_entity(kept_again) is None  # and the second kept again, unmarked
        assert spaces_module._learned(vault, newcomer)  # the first put out here as the newcomer is learnt
        assert vault.forget(entities[1].id) is not None
        vault.learn(kept_again)
        return answer

    vault.marks_caught_up(read_before_the_forgets)
    assert [vault.is_marked(entity_id) for entity_id in ids] == [False, False, True]
    vault.marks_caught_up(since)  # read again, whole: the forgets moved their count
    assert [vault.is_marked(entity_id) for entity_id in ids] == [False, False, True]


@pytest.mark.parametrize("kind", ["stored", "plain"])
async def test_a_forget_heard_after_the_value_was_kept_again_leaves_no_mark_of_it(instances, monkeypatch, kind):
    """Task 2's review, finding 1: a value marked here, forgotten on another instance and kept there again (the same
    entry's id) before this one heard the forget, is unmarked as the forget is heard (``spaces._forget``, its entry
    there again), before any beat: the marks are read again, whole, as PostgreSQL keeps them now. Marked again there
    since, it is marked here too: a mark is never dropped blindly."""
    first, second = instances
    _working(first, second)
    person, _ = first.identities.add_person("Emily Carter")
    text = f"write to {FIRST} about the invoice"
    _keep(first, person, _emails(3))
    if kind == "plain":
        _wordless(first, person, monkeypatch)
    async with listening(first, second):
        one, two = await first.spaces.runtime(person), await second.spaces.runtime(person)
        here, there = await _vaults(first, second, person, kind)
        await _leaves(one, text)
        entity = await asyncio.to_thread(here.by_original, FIRST)
        assert entity is not None
        assert await asyncio.to_thread(here.mark, [entity.id]) == [entity.id]
        await until(lambda: there.is_marked(entity.id))
        for lost in ("forgotten", "entity", "marks"):
            _unheard(second, lost, monkeypatch)
        assert await asyncio.to_thread(two.forget, entity.id) is not None
        assert await _leaves(two, text) != text  # kept again there
        again = await asyncio.to_thread(there.by_original, FIRST)
        assert again is not None and again.id == entity.id and _rows(first, person.id) == []
        await asyncio.sleep(0.3)  # a moment for what might be heard
        assert here.is_marked(entity.id)  # nothing heard here yet
        space = first.spaces._spaces[person.id]
        await asyncio.to_thread(spaces_module._forget, space, entity.id)  # its message, heard late: no beat between
        assert not here.is_marked(entity.id)
        assert await asyncio.to_thread(there.mark, [entity.id]) == [entity.id]  # marked again there, not heard
        await asyncio.to_thread(spaces_module._forget, space, entity.id)  # the forget's message heard once more
        assert here.is_marked(entity.id)


# --- the beat, an API key, a read that fails ----------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["stored", "plain"])
async def test_a_lost_message_is_caught_up_by_the_beat(instances, monkeypatch, kind):
    first, second = instances
    _working(first, second)
    person, _ = first.identities.add_person("Emily Carter")
    entities = _emails(5)
    _keep(first, person, entities)
    if kind == "plain":
        _wordless(first, person, monkeypatch)
    async with listening(first, second):
        marking, reading = await _vaults(first, second, person, kind)
        _unheard(first, "marks", monkeypatch)
        assert await asyncio.to_thread(marking.mark, [entities[3].id]) == [entities[3].id]
        await asyncio.sleep(0.3)  # a moment for what might be heard
        assert not reading.is_marked(entities[3].id)  # nobody heard it
        await second.check()
        await second.check()  # behind at two checks in a row
        await until(lambda: reading.is_marked(entities[3].id))


async def test_an_api_keys_vault_never_marks(server):
    """Its applications hold both texts (design section 3): its vault marks nothing, and its store refuses a mark."""
    key, _ = server.identities.add_key("Billing CI")
    async with listening(server):
        runtime = await server.spaces.runtime(key)
        await _leaves(runtime, f"write to {FIRST} about the invoice")
        vault = runtime.built.vault
        entity = await asyncio.to_thread(vault.by_original, FIRST)
        assert entity is not None and isinstance(vault, StoredVault)
        assert not vault.marks_on
        assert await asyncio.to_thread(vault.mark, [entity.id]) == [] and not vault.is_marked(entity.id)
        with pytest.raises(RuntimeError, match="marks nothing") as refused:
            await asyncio.to_thread(runtime.store.save_marks, [entity.id])
        assert FIRST not in str(refused.value)
    assert _rows(server, key.id) == []


def test_a_mark_read_that_fails_refuses_the_request(server, upstream, monkeypatch):  # noqa: F811
    """Another instance's mark that cannot be read refuses the request as a vault that cannot be read refuses it,
    nothing sent, nothing of it quoted."""
    _working(server)
    person, token = _token_of(server, "Emily Carter")
    entities = _emails(5)
    _keep(server, person, entities)
    body = {"model": "gpt-4.1-mini", "messages": [{"role": "user", "content": f"write to {FIRST}"}]}
    path, headers = f"/u/{route_key(token)}/openai{CHAT}", {"authorization": "Bearer sk-test"}

    def silent(*args, **kwargs):
        raise psycopg.OperationalError("the connection to db.acme.lan was closed")

    with TestClient(create_server_app(server), base_url=URL) as client:
        _chat(client, token, [{"role": "user", "content": "hello"}])
        space = server.spaces._spaces[person.id]
        vault, store = space.runtime.built.vault, space.parts.vault
        assert isinstance(vault, StoredVault)
        other = PgVaultStore(server.db, person.id, root_key(server.db, server.master, person.id), forgets_values=False)
        try:
            assert other.save_marks([entities[1].id]) == (1, [entities[1].id])  # another instance's, not heard
        finally:
            other.close()
        before = len(upstream.received)
        with monkeypatch.context() as failing:
            failing.setattr(store, "marks_since", silent)
            unmarked = client.post(path, json=body, headers=headers)
        with monkeypatch.context() as failing:
            failing.setattr(store, "current", silent)
            unread = client.post(path, json=body, headers=headers)
        assert len(upstream.received) == before  # nothing sent
        assert unmarked.status_code == unread.status_code >= 400 and unmarked.json() == unread.json()
        assert "did not answer" in unmarked.text
        assert FIRST not in unmarked.text and "db.acme.lan" not in unmarked.text
        assert not vault.is_marked(entities[1].id)
        _chat(client, token, [{"role": "user", "content": f"write to {FIRST}"}])  # the store answers again
        assert vault.is_marked(entities[1].id)


def test_a_number_put_back_through_the_servers_bridge_is_marked_before_the_answer(server, monkeypatch):
    """0.19.0's Task 13 on a server: the plugin's bridge, at the person's address, puts back the number of a tool
    call's input that holds a fake of the conversation (the hook saying that the calls put numbers back), and its mark
    is in PostgreSQL (``vault_marks``) when the answer is rendered; the number sent again is answered the same, no
    other mark written."""
    monkeypatch.setattr(json_numbers, "NUMBERS_PUT_BACK", True)
    _working(server)
    person, token = _token_of(server, "Emily Carter")
    amount = Entity(
        "d" + "0" * 19, "DATA", EntityClass.STRUCT, "4500.05", "2145.13", 0, time.time(), rule="strict:data"
    )
    _keep(server, person, [amount])
    base, mine = f"/u/{route_key(token)}/_latet/engine/v1", {"x-latet-token": token}
    rendered = bridge_api._rendered
    at_answer: list[list[tuple[str, int]]] = []

    def noted(answer):
        at_answer.append(_rows(server, person.id))
        return rendered(answer)

    with TestClient(create_server_app(server), base_url=URL) as client:
        # The session's history holds the fake (a resumed conversation's): the bridge scopes it to the session.
        scoped = client.post(f"{base}/scope", json={"session": "s1", "items": ['{"amount": "2145.13"}']}, headers=mine)
        assert scoped.status_code == 200 and scoped.json() == {"added": 1}, scoped.text
        call = {"session": "s1", "items": [], "json": False, "model": True, "numbers": ["2145.13", "42"],
                "exact": [True, True], "numbers_back": True}  # fmt: skip
        monkeypatch.setattr(bridge_api, "_rendered", noted)
        answer = client.post(f"{base}/rehydrate", json=call, headers=mine)
        again = client.post(f"{base}/rehydrate", json=call, headers=mine)
    assert answer.status_code == again.status_code == 200, answer.text
    assert answer.json()["numbers"] == again.json()["numbers"] == ["4500.05", None]
    assert answer.json()["leftovers"] == {}
    assert [entity_id for entity_id, _ in at_answer[0]] == [amount.id]  # marked before the answer was rendered
    assert _rows(server, person.id) == at_answer[0]  # the second call wrote no other mark


def test_the_servers_mask_reads_a_kept_amount_as_the_local_bridge_does(server):
    """Task 13's fix round 1, concern 3 (Task 16A, item 5): on a server, ``/mask`` did not find a kept amount by its
    value in a tool's result (count 0), and the test above registers the fake with ``/scope``. Not a defect of the
    server's: a kept `DATA` value is masked by its value where strict data mode masks, and the person's rules were the
    default's, without it (the local bridge's tests run with ``Profile.MAX``). The step does read a person's marks
    there: once a call put the value back (marked), the session's tool repeats it hidden, in prose and as a JSON
    number; a session never shown its fake keeps it (the conversation's amounts, design section 4). With strict data
    mode on, the value is masked by its value."""
    _working(server)
    person, token = _token_of(server, "Emily Carter")
    amount = Entity(
        "d" + "0" * 19, "DATA", EntityClass.STRUCT, "4500.05", "2145.13", 0, time.time(), rule="strict:data"
    )
    _keep(server, person, [amount])
    base, mine = f"/u/{route_key(token)}/_latet/engine/v1", {"x-latet-token": token}
    prose, document = "Paid 4500.05 today.", '{"amount": 4500.05}'
    with TestClient(create_server_app(server), base_url=URL) as client:

        def masked(session: str, text: str) -> tuple[str, int]:
            item = {"text": text, "kind": "tool_result", "tool": "invoices"}
            body = {"session": session, "items": [item], "numbers_back": True}
            answer = client.post(f"{base}/mask", json=body, headers=mine)
            assert answer.status_code == 200, answer.text
            [found] = answer.json()["items"]
            return found["text"], found["count"]

        assert client.portal is not None
        runtime = client.portal.call(server.spaces.runtime, person)
        assert runtime.config.data != "strict"  # the default's rules: no strict data mode
        # Kept, never given back: nothing masks it, in any session.
        assert masked("s1", prose) == (prose, 0) and masked("s1", document) == (document, 0)
        # The session's history holds the fake, and a call puts the value back: marked, as given back.
        scoped = client.post(f"{base}/scope", json={"session": "s1", "items": ['{"amount": "2145.13"}']}, headers=mine)
        assert scoped.status_code == 200 and scoped.json() == {"added": 1}, scoped.text
        call = {"session": "s1", "items": [], "json": False, "model": True, "numbers": ["2145.13"], "exact": [True],
                "numbers_back": True}  # fmt: skip
        answer = client.post(f"{base}/rehydrate", json=call, headers=mine)
        assert answer.status_code == 200 and answer.json()["numbers"] == ["4500.05"], answer.text
        assert [entity_id for entity_id, _ in _rows(server, person.id)] == [amount.id]
        # The tool repeats it: the step hides it in the session shown its fake, and in no other.
        assert masked("s1", prose) == ("Paid 2145.13 today.", 1)
        assert masked("s1", document) == ('{"amount": 2145.13}', 1)
        assert masked("s2", prose) == (prose, 0)
        # Strict data mode on: the value is masked by its value, in a session never shown its fake too.
        with runtime._lock:
            runtime.update_config(lambda config: config.model_copy(update={"data": "strict"}))
            runtime.settings.save_reviewed(runtime.config)
        assert masked("s3", '{"amount": "4500.05"}') == ('{"amount": "2145.13"}', 1)


# --- the marks' readings, held whole (Task 3) -------------------------------------------------------------------------

CODES = Wanted(frozenset({"code"}), None)
MARKED_MANY = 10_000  # the design's ceiling: the readings of 100,000 marks held in a space's memory (plan review P5)
# Values kept in one transaction: each is a savepoint of it, and PostgreSQL reads a transaction of tens of thousands of
# them slowly (its cache of subtransactions overflows).
KEPT_AT_ONCE = 5_000


def _codes(count: int) -> list[Entity]:
    """``count`` codes of strict data mode's, each with a fake of its shape, the later ones kept later."""
    base = time.time() - count / 1000
    values = [(f"AFT-{n:07d}-{n * 17 % 10000:04d}", f"KXB-{n:07d}-{n * 31 % 10000:04d}") for n in range(count)]
    return [
        Entity(f"m{n:019d}", "DATA", EntityClass.STRUCT, value, fake, 0, base + n / 1000, rule="strict:data")
        for n, (value, fake) in enumerate(values)
    ]


def test_a_marked_entry_out_of_memory_is_read_from_the_store(stores):
    """A vault on its store holds the reading of every mark, the entry let go after it is read (design section 3,
    "in memory, whole"): read where the store opens values, at the start and at a refresh."""
    first, second, third = stores
    codes = _codes(5)
    for entity in codes:
        assert first.save_entity(entity) is None
    assert first.save_marks([e.id for e in codes[:2]]) == (1, [e.id for e in codes[:2]])
    vault = StoredVault(ROOT_KEY, second, working=0, held_at_most=0)
    text = " ".join(e.original for e in codes)
    assert all(vault.in_memory(e.id) is None for e in codes)  # none held: their readings alone
    assert [hit.entity_id for hit in vault.marks.find(text, CODES)] == [e.id for e in codes[:2]]
    reading = vault.marks.get(codes[0].id)
    assert reading is not None and reading.fake == codes[0].surrogate

    assert third.save_marks([codes[3].id])[1] == [codes[3].id]  # another instance's, read at the refresh
    assert vault.refresh()
    assert [hit.entity_id for hit in vault.marks.find(text, CODES)] == [codes[0].id, codes[1].id, codes[3].id]
    assert all(vault.in_memory(e.id) is None for e in codes)
    third.forget_entity(codes[1].id)  # forgotten elsewhere: its mark with it
    vault.refresh()
    assert [hit.entity_id for hit in vault.marks.find(text, CODES)] == [codes[0].id, codes[3].id]


def test_of_several_entries_of_one_number_the_first_marked_is_read_first(stores):
    """Another instance reads the marks in the order they were marked, by their count: of several entries of one number
    the one marked first is found first there too (design section 4)."""
    first, second, _ = stores
    values = ["4500.00", "4,500.00", "4500.0", "4500.000", "4 500.00", "4.500,00"]
    fakes = ["9871.11", "9,872.22", "9873.3", "9874.444", "9 875.55", "9.876,66"]
    entries = [
        Entity(f"n{n:019d}", "DATA", EntityClass.STRUCT, value, fake, 0, time.time(), rule="strict:data")
        for n, (value, fake) in enumerate(zip(values, fakes, strict=True))
    ]
    for entity in entries:
        assert first.save_entity(entity) is None
    for entity in reversed(entries):  # one write each, the last id first
        first.save_marks([entity.id])
    vault = StoredVault(ROOT_KEY, second, working=0, held_at_most=0)
    found = vault.marks.find("paid 4500.00", Wanted(frozenset({"amount"}), None))
    assert [hit.entity_id for hit in found] == [entity.id for entity in reversed(entries)]


def test_a_marked_entry_that_does_not_open_has_no_reading(stores, server):
    """An entry whose value does not open (sealed under another key) is left out by the store: its mark is kept, and
    nothing is found for it, the request not refused."""
    first, second, _ = stores
    codes = _codes(2)
    for entity in codes:
        assert first.save_entity(entity) is None
    first.save_marks([e.id for e in codes])
    with server.db.connection() as conn:
        conn.execute(
            "UPDATE vault_entities SET original = %s WHERE identity_id = %s AND id = %s",
            (b"sealed with another key", first.identity, codes[0].id),
        )
    vault = StoredVault(ROOT_KEY, second, working=0, held_at_most=0)
    assert vault.is_marked(codes[0].id) and vault.is_marked(codes[1].id)
    assert codes[0].id not in vault.marks
    text = f"{codes[0].original} {codes[1].original}"
    assert [hit.entity_id for hit in vault.marks.find(text, CODES)] == [codes[1].id]


async def test_marks_are_counted_in_the_spaces_share(server, monkeypatch):
    """A person's vault past ``WHOLE_VALUES`` holds a working set of its values, and the readings of each of its
    100,000 marks: weighed in its space's share (``space_size``), as its values are."""
    monkeypatch.setattr(stored_vaults, "WHOLE_VALUES", 0)
    _working(server)
    person, _ = server.identities.add_person("Emily Carter")
    codes = _codes(MARKED_MANY)
    for at in range(0, MARKED_MANY, KEPT_AT_ONCE):
        _keep(server, person, codes[at : at + KEPT_AT_ONCE])
    store = PgVaultStore(server.db, person.id, root_key(server.db, server.master, person.id), forgets_values=False)
    try:
        assert len(store.save_marks([e.id for e in codes])[1]) == MARKED_MANY
    finally:
        store.close()
    async with listening(server):
        runtime = await server.spaces.runtime(person)
        vault = runtime.built.vault
        assert isinstance(vault, StoredVault) and not vault.holds_all
        assert len(vault.marks) == MARKED_MANY and sum(vault.in_memory(e.id) is not None for e in codes) < 1_000
        weighed = spaces_module.space_size(runtime)
        marks, vault.marks = vault.marks, Marks()
        try:
            unmarked = spaces_module.space_size(runtime)
        finally:
            vault.marks = marks
        assert weighed - unmarked == marks.bytes >= MARKED_MANY * 100
        hits = marks.find(f"paid {codes[-1].original} and {codes[0].original}", CODES)
        assert [hit.entity_id for hit in hits] == [codes[-1].id, codes[0].id]


def test_a_value_put_back_from_an_entry_let_go_of_from_memory_is_marked(server, stores):
    """0.19.0's security review, Minor 1: an answer restored on the event loop from what was made before puts back a
    value whose entry left memory meanwhile (``_trim``, once its conversation's hold lapsed). On the loop memory alone
    is read (``StoredVault.get``): such a value counts as one that marks (``marking``), and the vault's mark, off the
    loop, reads its entry from the store and marks it there and here, its reading held, before the answer's event goes
    on. One the store no longer holds (forgotten) is not marked, nor a secret, read so: the answer goes on."""
    mine, _, _ = stores
    now = time.time()
    code = Entity("d" + "0" * 19, "DATA", EntityClass.STRUCT, "AFT-8659-3438", "EES-1878-6009", 0, now, "strict:data")
    gone = Entity(
        "d" + "0" * 18 + "1", "DATA", EntityClass.STRUCT, "BKR-4410-2981", "QTP-9921-0047", 0, now, "strict:data"
    )
    secret = Entity("s" + "0" * 19, "PASSWORD", EntityClass.SECRET, "basalt-quarry-7731", "copper-meadow-4410", 0, now)
    for entity in (code, gone, secret):
        assert mine.save_entity(entity) is None
    _ready(mine)
    vault = _vault(mine)
    for entity in (code, gone, secret):
        held = vault.in_memory(entity.id)
        assert held is not None
        with vault._lock:  # as ``_trim`` lets the least recently used go
            vault._unindex(held)
    mine.forget_entity(gone.id)

    async def on_the_loop() -> list[bool]:
        marks = marking(vault)
        assert marks is not None
        return [marks(entity.id, entity.original) for entity in (code, gone, secret)]

    # None of them known on the loop: each may mark; the vault's mark reads them and marks the one that is.
    on_the_loop_too = asyncio.run(on_the_loop())
    assert (on_the_loop_too, vault.mark([code.id, gone.id, secret.id])) == ([True, True, True], [code.id])
    assert vault.is_marked(code.id) and not vault.is_marked(gone.id) and not vault.is_marked(secret.id)
    assert [hit.entity_id for hit in vault.marks.find("Ref AFT-8659-3438.", CODES)] == [code.id]
    assert code.id in [entity_id for entity_id, _ in _rows(server, mine.identity)]
