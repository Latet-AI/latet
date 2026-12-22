"""Every code path that writes a vault's entries or their word rows stamps the rows of the entries it writes with the
change's count (``PgVaultStore._count``) in the same function (Task 8's fix round 5). Three mechanisms rest on it: an
index of prints catches up by the rows counted past its watermark (``PrintIndex.catch_up``), its cache drops what
those rows name, and a vault confirms its memory by those names alone (``StoredVault.resync(only=...)``). A writer
that moved no count, or stamped no row of the entry it wrote, would leave that entry stale in all three until the next
build or whole resync; a loose row an index never took in would leave a key unasked, its rows unread (plan 2's Task 2:
the loose keys' prints). The guard reads Latet's sources (``src/latet``, so that a package added later, as the
Enterprise edition's, is read too): each statement that inserts into or updates ``vault_entities``, ``vault_words`` or
``vault_loose``, or deletes from ``vault_words``, written in a function or in a module constant a function names, must
sit in a function that calls ``_count``, or be one of the writes listed with the reason no reader's answer changes (a
loose row deleted only leaves a print that finds nothing). Deletions of entries have a guard of their own
(``test_vault_forgets_counted``: the count of forgets).

The marks of a vault (``vault_marks``, Latet 0.19.0) have a count of their own (``<identity>:marks``), by which another
instance reads them (``PgVaultStore.marks_since``): the one statement that inserts into ``vault_marks`` is
``_mark_count``'s, which moves that count last and writes the new marks' rows with it, each once (since 0.19.2), and
no other function inserts into or updates ``vault_marks``, nor deletes from it. ``_mark_count`` stamps no row but those
it inserts itself: a row another function wrote, with 0 or any count, even beside a call of ``_mark_count``, would
keep a count no reader reads it by (``_MARKS_SINCE`` reads the marks counted past what it read, never 0), and its
value, given back, could leave in clear from another instance. A mark goes with its entry alone (its foreign key),
and the count of forgets tells the other instances."""

import ast
import re
from pathlib import Path

SOURCES = Path(__file__).resolve().parents[2] / "src" / "latet"
WRITES = re.compile(
    r"\b(?:(?:INSERT\s+INTO|UPDATE|MERGE\s+INTO|COPY)\s+(?:ONLY\s+)?vault_(?:entities|words|loose)"
    r"|DELETE\s+FROM\s+(?:ONLY\s+)?vault_words)\b",
    re.IGNORECASE,
)
MARKS = re.compile(r"\b(?:INSERT\s+INTO|UPDATE|MERGE\s+INTO|COPY)\s+(?:ONLY\s+)?vault_marks\b", re.IGNORECASE)
MARKS_GONE = re.compile(r"\b(?:DELETE\s+FROM|TRUNCATE(?:\s+TABLE)?)\s+(?:ONLY\s+)?vault_marks\b", re.IGNORECASE)
# Writes that stamp nothing, with why.
WITHOUT_COUNT = {
    # The stamp itself: the statement that moves the count writes it into the rows of the entries it counts.
    ("vault.py", "_count"),
    # A rule kept with a field's name in it, rewritten to the form every reader makes of it as it opens the entry
    # (``modules.kept``): no answer of any reader changes, so nothing is to be told.
    ("vault.py", "_cut_field_names"),
    # The retired keys a forget or a fake given anew leaves: its callers' count stamps them (the keys it returns,
    # ``_count(..., retired=...)``), in the same transaction.
    ("vault.py", "_retire_loose"),
}
# The marks' stamp itself: the statement that moves their count writes the rows of the marks it counts with it.
MARKS_WITHOUT_COUNT = {("vault.py", "_mark_count")}


def _strings(node: ast.AST) -> list[str]:
    """The string constants under ``node``, each alone and all of them joined in order (a statement built with ``+``)."""
    found = [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    return [*found, "".join(found)]


def _writing(tree: ast.Module, writes: re.Pattern[str] = WRITES) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    """The functions of a module that hold a statement ``writes`` finds, or name a module constant that holds one."""
    constants: set[str] = set()
    for node in tree.body:
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        if any(writes.search(text) for text in _strings(value)):
            constants |= {target.id for target in targets if isinstance(target, ast.Name)}
    return [
        function
        for function in ast.walk(tree)
        if isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef)
        and (
            any(writes.search(text) for text in _strings(function))
            or any(isinstance(n, ast.Name) and n.id in constants for n in ast.walk(function))
        )
    ]


def _stamps(function: ast.AST, stamp: str = "_count") -> bool:
    """Whether ``function`` calls ``stamp`` (``self._count(...)``, ``store._count(...)``)."""
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            called = node.func
            if (isinstance(called, ast.Attribute) and called.attr == stamp) or (
                isinstance(called, ast.Name) and called.id == stamp
            ):
                return True
    return False


def _unstamped(source: str, name: str) -> list[str]:
    tree = ast.parse(source)
    return [
        function.name
        for function in _writing(tree)
        if (name, function.name) not in WITHOUT_COUNT and not _stamps(function)
    ] + [
        function.name
        for function in _writing(tree, MARKS)
        if (name, function.name) not in MARKS_WITHOUT_COUNT  # a call of ``_mark_count`` stamps no row of the caller's
    ]


def _marks_deleted(source: str) -> list[str]:
    """The functions of a module that delete a mark themselves (``MARKS_GONE``)."""
    return [function.name for function in _writing(ast.parse(source), MARKS_GONE)]


def test_every_write_of_a_vaults_rows_stamps_them_with_its_count():
    found: dict[str, list[str]] = {}
    unstamped: list[str] = []
    for path in sorted(SOURCES.rglob("*.py")):
        source = path.read_text("utf-8")
        writers = [function.name for function in _writing(ast.parse(source))]
        if writers:
            found[path.relative_to(SOURCES).as_posix()] = writers
        unstamped += [f"{path.relative_to(SOURCES).as_posix()}:{name}" for name in _unstamped(source, path.name)]
    assert not unstamped, f"writes a vault's rows without stamping them with the change's count: {unstamped}"
    # Not vacuous: the writers known today are found, and every one listed is still a writer.
    writers = {"save_entity", "save_rule", "replace_fake", "_fill", "_fill_prints", "backfill_loose"}
    assert writers <= set(found["server/vault.py"])
    assert {name for module, name in WITHOUT_COUNT} <= set(found["server/vault.py"])


def test_every_write_of_a_vaults_marks_stamps_them_with_their_own_count_and_none_deletes_one():
    found: dict[str, list[str]] = {}
    deleted: list[str] = []
    for path in sorted(SOURCES.rglob("*.py")):
        source = path.read_text("utf-8")
        writers = [function.name for function in _writing(ast.parse(source), MARKS)]
        if writers:
            found[path.relative_to(SOURCES).as_posix()] = writers
        deleted += [f"{path.relative_to(SOURCES).as_posix()}:{name}" for name in _marks_deleted(source)]
    assert not deleted, f"deletes a vault's marks, which go with their entries alone: {deleted}"
    # Not vacuous: the one writer of the marks is found, the stamp itself (``save_marks`` holds the entries and finds
    # the unmarked ones, writing nothing, then calls it: each row written once, with its count, since 0.19.2).
    assert "_mark_count" in found["server/vault.py"]


def test_the_guard_finds_a_write_without_the_stamp_in_a_constant_or_in_place():
    unstamped = """
_NEW: Final = (
    "INSERT INTO vault_entities (identity_id, id) VALUES (%s, %s)"
)
_RENAMED = "UPDATE " "vault_words SET word = %s WHERE identity_id = %s"

class Store:
    def keep(self, conn, e):
        conn.execute(_NEW, (self.identity, e.id))

    def rename(self, conn, word):
        conn.execute(_RENAMED, (word, self.identity))

    def edges_gone(self, conn, e):
        conn.execute("DELETE FROM vault_words WHERE identity_id = %s AND entity_id = %s", (self.identity, e.id))

    def lowercase(self, conn, e):
        conn.execute("update vault_entities set rule = %s where id = %s", (e.rule, e.id))

    def stamped(self, conn, e):
        conn.execute(_NEW, (self.identity, e.id))
        self._count(conn, [e.id])

    def read(self, conn):
        return conn.execute("SELECT id FROM vault_entities WHERE identity_id = %s", (self.identity,)).fetchall()

    def strings(self, conn, key):
        conn.execute("INSERT INTO vault_strings (identity_id, key) VALUES (%s, %s)", (self.identity, key))
"""
    assert sorted(_unstamped(unstamped, "store.py")) == ["edges_gone", "keep", "lowercase", "rename"]


def test_the_guard_finds_a_mark_written_without_its_own_count_or_deleted():
    marks = """
_MARKED: Final = (
    "INSERT INTO vault_marks (identity_id, entity_id, counted)"
    " SELECT %s, id, 0 FROM vault_entities WHERE identity_id = %s AND id = ANY(%s)"
)

class Store:
    def mark(self, conn, ids):
        conn.execute(_MARKED, (self.identity, self.identity, ids))

    def mark_counted_as_a_change(self, conn, ids):
        conn.execute(_MARKED, (self.identity, self.identity, ids))
        self._count(conn, ids)

    def restamp(self, conn, ids):
        conn.execute("update vault_marks set counted = 0 where entity_id = any(%s)", (ids,))

    def marked(self, conn, ids):
        conn.execute(_MARKED, (self.identity, self.identity, ids))
        self._mark_count(conn, ids)

    def unmark(self, conn, ids):
        conn.execute("DELETE FROM vault_marks WHERE identity_id = %s AND entity_id = ANY(%s)", (self.identity, ids))

    def read(self, conn):
        return conn.execute("SELECT entity_id FROM vault_marks WHERE identity_id = %s", (self.identity,)).fetchall()
"""
    # ``marked`` too: its rows keep 0, as ``_mark_count`` stamps only the rows it inserts itself.
    assert sorted(_unstamped(marks, "store.py")) == ["mark", "mark_counted_as_a_change", "marked", "restamp"]
    assert _marks_deleted(marks) == ["unmark"]
