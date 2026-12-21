"""The marks of a computer's vault: which entries' values were given back to an agent, kept beside the entries (ids and
a count, never a value), read again at the start, and gone with their entry on Forget, in the vault, its upgrade copies
and the vault's memory alike, also when the Forget meets the mark's write."""

import sqlite3
import threading

import pytest

from latet.config import Config, IdentityConfig
from latet.engine.types import EntityClass
from latet.engine.vault import MarkFailed, Vault
from latet.storage.db import FORGET, Store

from ..conftest import ROOT_KEY

CODE = "AFT-8659-3438"
OTHER = "ORD-2291-7740"


def _marks(path) -> dict[str, int]:
    """The marks' rows of the vault at ``path``, read as they are: by id, the count each was written at."""
    db = sqlite3.connect(path)
    try:
        return {str(entity_id): int(counted) for entity_id, counted in db.execute("SELECT id, counted FROM marks")}
    finally:
        db.close()


@pytest.fixture
def kept(tmp_path):
    """A computer's vault over its store, as the daemon builds it, with two values of strict data mode kept."""
    store = Store(tmp_path / "latet.db", ROOT_KEY)
    vault = Vault(ROOT_KEY, on_insert=store.save_entity, on_mark=store.save_marks)
    code = vault.intern("DATA", EntityClass.STRUCT, CODE, rule="strict:data")
    other = vault.intern("DATA", EntityClass.STRUCT, OTHER, rule="strict:data")
    yield store, vault, code, other
    store.close()


def test_a_mark_is_kept_and_read_again_at_start(kept, tmp_path):
    store, vault, code, other = kept
    assert vault.mark([code.id]) == [code.id]
    assert vault.is_marked(code.id) and not vault.is_marked(other.id)
    # The table holds an entry's id and the write's count, nothing of the value nor of its fake.
    db = sqlite3.connect(tmp_path / "latet.db")
    try:
        assert [row[1] for row in db.execute("PRAGMA table_info(marks)")] == ["id", "counted"]
    finally:
        db.close()
    first = _marks(tmp_path / "latet.db")
    assert list(first) == [code.id]
    store.close()

    again = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        assert again.load_marks() == [code.id]
        vault = Vault(ROOT_KEY, again.load_entities(), on_mark=again.save_marks, marked=again.load_marks())
        assert vault.is_marked(code.id) and not vault.is_marked(other.id)
        # The next write's count follows the last one kept, also in a process started after it.
        assert vault.mark([other.id]) == [other.id]
        assert _marks(tmp_path / "latet.db")[other.id] > first[code.id]
    finally:
        again.close()


def test_the_daemon_keeps_its_marks_and_reads_them_again_at_start(tmp_path):
    from latet.runtime import make_runtime

    def started():
        config = Config(identity=IdentityConfig(enabled=False))
        return make_runtime(config, data=tmp_path / "data", config_file=tmp_path / "config.yaml", root_key=ROOT_KEY)

    rt = started()
    try:
        code = rt.built.vault.intern("DATA", EntityClass.STRUCT, CODE, rule="strict:data")
        assert rt.built.vault.mark([code.id]) == [code.id]
    finally:
        rt.close()
    rt = started()
    try:
        assert rt.built.vault.is_marked(code.id)
        rt.forget(code.id)
        assert not rt.built.vault.is_marked(code.id)
        assert isinstance(rt.store, Store) and rt.store.load_marks() == []
    finally:
        rt.close()


def test_a_mark_written_twice_is_one(kept, tmp_path):
    store, vault, code, _ = kept
    assert store.save_marks([code.id, code.id]) == [code.id]
    assert store.save_marks([code.id]) == [code.id]  # marked before: still marked, never twice
    assert list(_marks(tmp_path / "latet.db")) == [code.id]
    # The vault writes a value it holds marked no more.
    written = []
    vault = Vault(ROOT_KEY, store.load_entities(), on_mark=lambda ids: written.append(ids) or store.save_marks(ids))
    assert vault.mark([code.id]) == [code.id] and vault.mark([code.id]) == [code.id]
    assert written == [[code.id]]


def test_an_entry_that_is_not_there_is_never_marked(kept, tmp_path):
    store, vault, code, _ = kept
    assert store.save_marks(["k" * 20]) == []
    assert vault.mark(["k" * 20]) == [] and not vault.is_marked("k" * 20)
    assert _marks(tmp_path / "latet.db") == {}
    # Marks read at the start for an entry the vault does not hold (one that does not open) are not held.
    assert not Vault(ROOT_KEY, [code], marked=["k" * 20]).is_marked("k" * 20)


def test_a_mark_goes_with_its_entry_on_forget(kept, tmp_path):
    store, vault, code, other = kept
    vault.mark([code.id, other.id])
    assert vault.forget(code.id) is not None
    assert not vault.is_marked(code.id) and vault.is_marked(other.id)
    store.forget_entity(code.id)
    assert store.load_marks() == [other.id]
    assert list(_marks(tmp_path / "latet.db")) == [other.id]
    store.forget_entities([other.id])
    assert store.load_marks() == []


def test_a_mark_goes_with_its_entry_from_an_upgrade_copy_that_holds_marks(tmp_path):
    from latet.state.local import local_backends
    from latet.storage import upgrade_copies

    data, config = tmp_path / "data", tmp_path / "config.yaml"
    config.write_text("profile: max\n", encoding="utf-8")
    backends = local_backends(data, config, ROOT_KEY)
    try:
        store = backends.vault
        assert isinstance(store, Store)
        vault = Vault(ROOT_KEY, on_insert=store.save_entity, on_mark=store.save_marks)
        code = vault.intern("DATA", EntityClass.STRUCT, CODE, rule="strict:data")
        other = vault.intern("DATA", EntityClass.STRUCT, OTHER, rule="strict:data")
        vault.mark([code.id, other.id])
        with_marks = upgrade_copies.take(data, config, "0.19.0", "0.19.1")
        assert with_marks is not None
        # A copy an earlier Latet took has no table of marks, nor the trigger beside it: the Forget leaves it so.
        without = upgrade_copies.take(data, config, "0.18.1", "0.19.0")
        assert without is not None
        db = sqlite3.connect(without.folder / "latet.db", isolation_level=None)
        db.execute("DROP TRIGGER marks_go_with_their_entry")
        db.execute("DROP TABLE marks")
        db.close()

        store.forget_entity(code.id)
        assert list(_marks(with_marks.folder / "latet.db")) == [other.id]
        db = sqlite3.connect(without.folder / "latet.db")
        try:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            assert "marks" not in tables
            assert {row[0] for row in db.execute("SELECT id FROM entities")} == {other.id}
        finally:
            db.close()
    finally:
        backends.vault.close()
        if backends.history is not None:
            backends.history.close()


def test_a_forget_made_by_an_earlier_latet_takes_the_mark_too(kept, tmp_path):
    """Minor 8 (carried 85): after a downgrade, 0.18 forgets a value with its own statement, which knows no marks, and
    meets the value again, its id the same keyed hash. The vault's trigger took the mark with the entry: back on 0.19,
    the value is no marked one, and the other value keeps its mark."""
    store, vault, code, other = kept
    assert vault.mark([code.id, other.id]) == [code.id, other.id]
    store.close()
    db = sqlite3.connect(tmp_path / "latet.db", isolation_level=None)  # as 0.18 opens it: its own statements alone
    try:
        row = db.execute("SELECT * FROM entities WHERE id = ?", (code.id,)).fetchone()
        db.execute(FORGET, (code.id,))
        db.execute(f"INSERT INTO entities VALUES ({', '.join('?' * len(row))})", row)  # the value met again
    finally:
        db.close()
    assert _marks(tmp_path / "latet.db") == {other.id: 1}
    again = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        assert again.load_marks() == [other.id]
    finally:
        again.close()


def test_a_mark_that_cannot_be_written_raises_and_holds_nothing(kept, tmp_path):
    store, _, code, _ = kept

    def fails(ids):
        raise sqlite3.OperationalError("database is locked")

    vault = Vault(ROOT_KEY, store.load_entities(), on_mark=fails)
    count = vault.marks_count
    with pytest.raises(MarkFailed) as failed:
        vault.mark([code.id])
    assert CODE not in str(failed.value) and code.surrogate not in str(failed.value)
    assert not vault.is_marked(code.id) and vault.marks_count == count
    assert _marks(tmp_path / "latet.db") == {}


def test_a_forget_between_the_check_and_the_write_leaves_no_mark(kept, tmp_path):
    """The vault holds the value as it is asked to mark it; a Forget that does not wait for the mark (one that does not
    go through ``Vault.forgetting``, as another process's would not) takes it out of memory and the store before the
    write reaches the store: the write, made from the entries that are there, marks nothing, and the value learnt
    again, its id the same keyed hash of it, is no marked one."""
    store, vault, code, _ = kept

    def forgotten_first(ids):
        vault.forget(code.id)
        store.forget_entity(code.id)
        return store.save_marks(ids)

    vault = Vault(ROOT_KEY, store.load_entities(), on_insert=store.save_entity, on_mark=forgotten_first)
    assert vault.mark([code.id]) == []
    assert not vault.is_marked(code.id) and store.load_marks() == []
    again = vault.intern("DATA", EntityClass.STRUCT, CODE, rule="strict:data")
    assert again.id == code.id
    assert not vault.is_marked(code.id)
    assert store.load_marks() == [] and _marks(tmp_path / "latet.db") == {}


def _forgotten_and_learnt_again(vault, store, entity):
    """``Runtime.forget``'s two parts, the vault's and the store's, inside ``Vault.forgetting``; then the same value
    learnt again, as the next request that resends the history holding it would."""
    with vault.forgetting():
        if vault.forget(entity.id) is not None:
            store.forget_entity(entity.id)
    vault.intern(entity.etype, entity.eclass, entity.original, rule=entity.rule)


def _marked_with_a_forget(kept, tmp_path, *, before_the_write):
    """A mark of the first value whose write meets a Forget of it and the value learnt again, on another thread, just
    before the write reaches the store or just after: whether that thread waited for the mark, and the mark left in
    memory and in the file once both are done."""
    store, _, code, _ = kept
    waited = []

    def write(ids):
        meeting = threading.Thread(target=_forgotten_and_learnt_again, args=(vault, store, code))
        if not before_the_write:
            ids = store.save_marks(ids)
        meeting.start()
        meeting.join(0.3)  # time enough to forget and learn again, were nothing to keep it waiting
        waited.append(meeting)
        return store.save_marks(ids) if before_the_write else ids

    vault = Vault(ROOT_KEY, store.load_entities(), on_insert=store.save_entity, on_mark=write)
    vault.mark([code.id])
    [meeting] = waited
    alive = meeting.is_alive()
    meeting.join(5)
    assert not meeting.is_alive()
    assert vault.get(code.id) is not None  # learnt again: the same id
    return alive, vault.is_marked(code.id), code.id in _marks(tmp_path / "latet.db")


def test_a_forget_between_the_write_and_the_hold_leaves_no_mark(kept, tmp_path):
    """The write reaches the store; a Forget, then the value learnt again, come before the vault holds the mark. The
    Forget waits for the mark to be held (``Vault.forgetting``), then takes it away with the entry: the vault and the
    file agree that the value learnt again has no mark."""
    assert _marked_with_a_forget(kept, tmp_path, before_the_write=False) == (True, False, False)


def test_a_forget_and_the_value_learnt_again_during_the_write_leave_no_mark(kept, tmp_path):
    """A Forget and the value learnt again just before the mark's write reaches the store: they wait for the mark, so
    that the write never marks the entry learnt again, and the Forget then takes the mark away with the entry."""
    assert _marked_with_a_forget(kept, tmp_path, before_the_write=True) == (True, False, False)


def test_two_marks_of_one_value_at_once_write_it_once(kept, tmp_path):
    store, _, code, _ = kept
    calls, entered, release = [], threading.Event(), threading.Event()

    def slow(ids):
        calls.append(list(ids))
        entered.set()
        release.wait(5)
        return store.save_marks(ids)

    vault = Vault(ROOT_KEY, store.load_entities(), on_mark=slow)
    first = threading.Thread(target=vault.mark, args=([code.id],))
    second = threading.Thread(target=vault.mark, args=([code.id],))
    first.start()
    assert entered.wait(5)
    second.start()
    second.join(0.3)  # time enough to reach the store too, were nothing to keep it waiting
    release.set()
    first.join(5)
    second.join(5)
    assert calls == [[code.id]] and vault.marks_count == 1 and vault.is_marked(code.id)
    assert list(_marks(tmp_path / "latet.db")) == [code.id]


@pytest.mark.parametrize("forget", ["forget", "forget_all"])
def test_the_daemons_forget_waits_for_a_mark_under_way(tmp_path, monkeypatch, forget):
    """The daemon's Forget, of one value or of many, meets a mark of the value between its write and its hold, and
    the value is learnt again: the Forget waits for the mark, and nothing marks the value learnt again."""
    from latet.runtime import make_runtime

    written, go = threading.Event(), threading.Event()
    save = Store.save_marks

    def held_after_the_write(self, ids):
        marked = save(self, ids)
        written.set()
        go.wait(5)
        return marked

    monkeypatch.setattr(Store, "save_marks", held_after_the_write)
    config = Config(identity=IdentityConfig(enabled=False))
    rt = make_runtime(config, data=tmp_path / "data", config_file=tmp_path / "config.yaml", root_key=ROOT_KEY)
    try:
        vault = rt.built.vault
        code = vault.intern("DATA", EntityClass.STRUCT, CODE, rule="strict:data")
        marking = threading.Thread(target=vault.mark, args=([code.id],))
        marking.start()
        assert written.wait(5)

        def forgotten_and_learnt_again():
            if forget == "forget":
                rt.forget(code.id)
            else:
                rt.forget_all([code.id])
            vault.intern("DATA", EntityClass.STRUCT, CODE, rule="strict:data")

        meeting = threading.Thread(target=forgotten_and_learnt_again)
        meeting.start()
        meeting.join(0.3)
        waited = meeting.is_alive()
        go.set()
        marking.join(5)
        meeting.join(5)
        assert waited and not meeting.is_alive()
        assert vault.get(code.id) is not None and not vault.is_marked(code.id)
        assert isinstance(rt.store, Store) and rt.store.load_marks() == []
    finally:
        go.set()
        rt.close()


@pytest.mark.parametrize("forget", ["forget", "forget_all"])
def test_a_mark_does_not_wait_for_a_forget_in_the_upgrade_copies(tmp_path, monkeypatch, forget):
    """The daemon's Forget follows the upgrade copies after the marks' lock (a copy another process holds keeps it
    seconds): a mark asked meanwhile, an answer's that gives another value back, is written at once, and the copies
    still forget the value."""
    from latet.runtime import make_runtime
    from latet.storage.upgrade_copies import Follow

    following, go = threading.Event(), threading.Event()
    followed: list[list[str]] = []

    def slow(self, entity_ids):
        followed.append(sorted(entity_ids))
        following.set()
        go.wait(5)

    monkeypatch.setattr(Follow, "forget_entities", slow)
    config = Config(identity=IdentityConfig(enabled=False))
    rt = make_runtime(config, data=tmp_path / "data", config_file=tmp_path / "config.yaml", root_key=ROOT_KEY)
    try:
        vault = rt.built.vault
        code = vault.intern("DATA", EntityClass.STRUCT, CODE, rule="strict:data")
        other = vault.intern("DATA", EntityClass.STRUCT, OTHER, rule="strict:data")
        assert isinstance(rt.store, Store) and rt.store.copies is not None
        forgetting = threading.Thread(target=getattr(rt, forget), args=(code.id if forget == "forget" else [code.id],))
        forgetting.start()
        assert following.wait(5)
        marking = threading.Thread(target=vault.mark, args=([other.id],))
        marking.start()
        marking.join(2)
        assert not marking.is_alive() and vault.is_marked(other.id) and vault.get(code.id) is None
        go.set()
        forgetting.join(5)
        assert not forgetting.is_alive() and followed == [[code.id]]
        assert rt.store.load_marks() == [other.id]
    finally:
        go.set()
        rt.close()


@pytest.mark.parametrize("forget", ["forget", "forget_all"])
def test_a_save_does_not_wait_for_a_forgets_compile(tmp_path, monkeypatch, forget):
    """The daemon's Forget compiles the marks' parts that held the value's terms again once the runtime's lock is let
    go of: a save of the settings asked meanwhile is not held behind the compile, which comes after the store's part."""
    from latet.runtime import make_runtime

    compiling, go = threading.Event(), threading.Event()
    compile_marks = Vault.compile_marks
    order: list[str] = []

    def held(self):
        order.append("compile")
        compiling.set()
        go.wait(5)
        compile_marks(self)

    config = Config(identity=IdentityConfig(enabled=False))
    rt = make_runtime(config, data=tmp_path / "data", config_file=tmp_path / "config.yaml", root_key=ROOT_KEY)
    try:
        vault = rt.built.vault
        bay = vault.intern("DATA", EntityClass.STRUCT, "north warehouse bay", rule="strict:data")
        vault.mark([bay.id])
        vault.compile_marks()
        assert isinstance(rt.store, Store)
        forget_entities = Store.forget_entities

        def stored(self, ids, **kwargs):
            order.append("store")
            forget_entities(self, ids, **kwargs)

        monkeypatch.setattr(Store, "forget_entities", stored)
        monkeypatch.setattr(Vault, "compile_marks", held)
        forgetting = threading.Thread(target=getattr(rt, forget), args=(bay.id if forget == "forget" else [bay.id],))
        forgetting.start()
        assert compiling.wait(5)
        saving = threading.Thread(target=rt.update_config, args=(lambda now: None,))
        saving.start()
        saving.join(2)
        waited = saving.is_alive()
        go.set()
        forgetting.join(5)
        saving.join(5)
        assert not waited and not forgetting.is_alive() and order == ["store", "compile"]
        assert not vault.is_marked(bay.id) and vault.marks.pending == 0
    finally:
        go.set()
        rt.close()


def test_marks_count_moves_with_each_mark_and_forget(kept):
    _, vault, code, other = kept
    third = vault.intern("DATA", EntityClass.STRUCT, "INV-5531-0042", rule="strict:data")
    version = vault.version
    assert vault.marks_count == 0
    vault.mark([code.id])
    assert vault.marks_count == 1
    vault.mark([code.id])  # nothing new
    vault.mark(["k" * 20])  # nothing the vault holds
    assert vault.marks_count == 1
    vault.mark([code.id, other.id])
    assert vault.marks_count == 2
    vault.forget(third.id)  # a value never marked
    assert vault.marks_count == 2
    vault.forget(code.id)
    assert vault.marks_count == 3
    # A mark changes nothing that is masked or restored: the vault's version moved only by the two Forgets.
    assert vault.version == version + 2


def test_a_vault_with_marks_off_marks_nothing(kept, tmp_path):
    store, _, code, _ = kept
    written = []
    vault = Vault(ROOT_KEY, store.load_entities(), on_mark=lambda ids: written.append(ids) or [], marks_on=False)
    assert vault.mark([code.id]) == [] and not vault.is_marked(code.id) and vault.marks_count == 0
    assert written == [] and _marks(tmp_path / "latet.db") == {}


def test_a_vault_with_no_store_of_marks_holds_them_in_memory(kept):
    _, _, code, _ = kept
    vault = Vault(ROOT_KEY, [code])
    assert vault.mark([code.id]) == [code.id] and vault.is_marked(code.id) and vault.marks_count == 1


def test_the_store_asks_for_a_32_mib_page_cache(kept, tmp_path):
    """The vault's connection keeps up to 32 MiB of the file's pages (``PRAGMA cache_size``, in KiB where it is
    negative), not SQLite's 2 MB: an answer's marks written beside 100,000 each land on a leaf of their own of the
    marks' key, read through that cache (0.19.1's Task 7). Asked as the store opens its vault, a new one or one kept."""
    store, _, _, _ = kept
    assert store._db.execute("PRAGMA cache_size").fetchone()[0] == -32768
    store.close()
    again = Store(tmp_path / "latet.db", ROOT_KEY)
    try:
        assert again._db.execute("PRAGMA cache_size").fetchone()[0] == -32768
    finally:
        again.close()
