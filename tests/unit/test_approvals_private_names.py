"""No module of the approvals code reaches into another module's private names: what one module takes from another is
public in the module that owns it, so that renaming a private name, or changing what a private helper does, never
silently changes another module's API, nor raises an import error inside a route, where such imports are lazy. Python's
own rule for a name that starts with an underscore, which neither pyright's standard mode nor ruff's selected rules
check.

The approvals code (``APPROVALS``) is the modules of the approvals of new parts, of the Live Reviewer's and of Latet
Enterprise's central approvals. Each is read whole: a name that starts with an underscore (never a dunder) imported from
another module of Latet, read on another module of Latet (``module._name``), or read as a member of anything but
``self`` and ``cls`` where the module defines no member of that name (``self.central._deciding()``), fails. The
server's administration routes (server/admin.py), which hold the API keys' cards and approvals beside much else, are
read whole the same way, but for their other private uses, none of the approvals code's, each named
(``ADMINISTRATION_KEPT``): one more fails, and one gone must leave the list. And no module of src/latet imports such a
name of the approvals code, nor reads it on one of its modules: the dashboard's routes (api/rest.py) and the spaces
(server/spaces.py), which hold approvals routes beside much else, are read that way alone, their other private imports
being those of the publication sweep, not the approvals code's."""

import ast
from collections.abc import Iterator
from pathlib import Path

SRC = Path(__file__).parents[2] / "src" / "latet"
# The Enterprise Edition's, read where it is there: a Community run (the public CI's community job) has no src/latet/ee.
APPROVALS_EE = (
    "ee/approvals.py",
    "ee/approvals_api.py",
    "ee/approvals_cli.py",
    "ee/new_part_met.py",
    "ee/new_parts.py",
    "ee/new_parts_api.py",
)
APPROVALS = (
    *(APPROVALS_EE if (SRC / "ee").is_dir() else ()),
    "gateway/approvals.py",
    "gateway/approved_parts.py",
    "gateway/cards.py",
    "gateway/declared_parts.py",
    "gateway/new_parts.py",
    "gateway/parts_service.py",
    "server/space_parts.py",
)
ADMINISTRATION = "server/admin.py"
# The administration routes' private uses that are not the approvals code's, by what each reaches.
ADMINISTRATION_KEPT = frozenset(
    {
        "latet.server.machines._within",  # the machines' body reader, bounded
        "runtime._lock",  # an API key's settings runtime's lock, held while its change is approved
        "server._ended",  # what Valkey kept for an identity, ended when its space closes
        "server._clean",  # and cleaned up again at the beat, when Valkey failed
    }
)


def _private(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def _name_of(path: Path) -> str:
    parts = path.relative_to(SRC.parent).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _is_module(name: str) -> bool:
    where = SRC.parent.joinpath(*name.split("."))
    return where.with_suffix(".py").is_file() or (where / "__init__.py").is_file()


def _absolute(path: Path, node: ast.ImportFrom) -> str | None:
    """What an ``import from`` of ``path`` names, a relative one resolved against its package; None for one outside
    Latet."""
    if node.level:
        package = _name_of(path if path.name == "__init__.py" else path.parent / "__init__.py").split(".")
        return ".".join([*package[: len(package) - node.level + 1], *([node.module] if node.module else [])])
    if node.module and (node.module == "latet" or node.module.startswith("latet.")):
        return node.module
    return None


def _modules_bound(path: Path, tree: ast.Module) -> dict[str, str]:
    """The names a module binds to modules of Latet (``import latet.x as x``, ``from latet import x``), by name."""
    bound: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "latet" or alias.name.startswith("latet."):
                    if alias.asname:
                        bound[alias.asname] = alias.name
                    else:
                        bound[alias.name.split(".")[0]] = alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and (source := _absolute(path, node)) is not None:
            for alias in node.names:
                if _is_module(f"{source}.{alias.name}"):
                    bound[alias.asname or alias.name] = f"{source}.{alias.name}"
    return bound


def _module_read(node: ast.expr, bound: dict[str, str]) -> str | None:
    """The module of Latet an expression names (``x``, ``latet.x.y``), as the module binds it; None for any other."""
    if isinstance(node, ast.Name):
        return bound.get(node.id)
    if isinstance(node, ast.Attribute) and (outer := _module_read(node.value, bound)) is not None:
        inner = f"{outer}.{node.attr}"
        return inner if _is_module(inner) else None
    return None


def _imported(path: Path) -> Iterator[tuple[int, str, str]]:
    """Each private name ``path`` takes from another module of Latet: its line, the module that owns it, the name."""
    module = _name_of(path)
    tree = ast.parse(path.read_text(encoding="utf-8"))
    bound = _modules_bound(path, tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (source := _absolute(path, node)) not in (None, module):
            for alias in node.names:
                if _private(alias.name) and not _is_module(f"{source}.{alias.name}"):
                    yield node.lineno, str(source), alias.name
        elif isinstance(node, ast.Attribute) and _private(node.attr):
            owner = _module_read(node.value, bound)
            if owner is not None and owner != module:
                yield node.lineno, owner, node.attr


def _own_members(tree: ast.Module) -> set[str]:
    """The members a module defines: its functions and classes (methods included), the attributes it assigns anywhere
    (``self._x = ...``) and the names assigned in a class's body (its fields)."""
    own: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            own.add(node.name)
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, (ast.Store, ast.Del)):
            own.add(node.attr)
        if isinstance(node, ast.ClassDef):
            for statement in node.body:
                targets = (
                    statement.targets
                    if isinstance(statement, ast.Assign)
                    else [statement.target]
                    if isinstance(statement, ast.AnnAssign)
                    else []
                )
                own.update(target.id for target in targets if isinstance(target, ast.Name))
    return own


def _foreign_members(path: Path) -> Iterator[tuple[int, str]]:
    """Each private member ``path`` reads on anything but ``self``, ``cls`` or a module, that it does not define."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    bound, own = _modules_bound(path, tree), _own_members(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute) or not _private(node.attr) or node.attr in own:
            continue
        if isinstance(node.value, ast.Name) and node.value.id in ("self", "cls"):
            continue
        if _module_read(node.value, bound) is None:
            yield node.lineno, ast.unparse(node)


def _private_uses(path: Path) -> list[tuple[int, str]]:
    """Each private name of another module ``path`` imports or reads (``owner.name``), and each private member it reads
    and does not define (as it reads it), with its line."""
    imported = [(line, f"{owner}.{name}") for line, owner, name in _imported(path)]
    return imported + list(_foreign_members(path))


def test_the_approvals_modules_are_there():
    """Each module the tests below read is there: one moved or renamed is read again under its new name."""
    assert [where for where in (*APPROVALS, ADMINISTRATION) if not (SRC / where).is_file()] == []


def test_no_approvals_module_imports_another_module_s_private_name():
    """No module of the approvals code, nor the administration routes, imports, or reads on another module, a private
    name of another module of Latet, nor reads a private member it does not define on anything but ``self`` and
    ``cls``; but for the administration routes' other uses, each named."""
    found = []
    for where in (*APPROVALS, ADMINISTRATION):
        kept = ADMINISTRATION_KEPT if where == ADMINISTRATION else frozenset()
        found += [f"{where}:{line}: {what}" for line, what in _private_uses(SRC / where) if what not in kept]
    assert found == []


def test_each_private_use_the_administration_keeps_is_there_still():
    """Each private use of the administration routes named as kept is there still: one gone leaves the list, so that
    the list never lets a later one through unseen."""
    assert ADMINISTRATION_KEPT - {what for _line, what in _private_uses(SRC / ADMINISTRATION)} == set()


def test_no_module_imports_a_private_name_of_the_approvals_code():
    """No module of src/latet imports a private name of a module of the approvals code, nor reads one on it."""
    owners = {_name_of(SRC / where) for where in APPROVALS}
    found = [
        f"{path.relative_to(SRC).as_posix()}:{line}: {owner}.{name}"
        for path in sorted(SRC.rglob("*.py"))
        for line, owner, name in _imported(path)
        if owner in owners
    ]
    assert found == []


def test_the_reading_finds_each_way_of_reaching_a_private_name(tmp_path, monkeypatch):
    """The reading itself (a negative control): a private name imported, absolutely or relatively, read on a module
    bound by an import or reached by its dotted name, and a private member read on another module's object are each
    found; a private member read on ``self``, or one the module defines, a dunder, a module imported by its name and a
    public name are not."""
    package = tmp_path / "latet"
    (package / "gateway").mkdir(parents=True)
    for name in ("__init__.py", "gateway/__init__.py", "gateway/owner.py"):
        (package / name).write_text("", encoding="utf-8")
    module = package / "gateway" / "reader.py"
    module.write_text(
        """
import latet.gateway.owner
import latet.gateway.owner as named
from latet.gateway import owner
from latet.gateway.owner import _imported, __version__, public
from . import owner as relative
from .owner import _relative
class Mine:
    _field: int = 0
    def __init__(self, other):
        self._kept = other._foreign
    def _helper(self, other):
        return self._kept, self._unknown, other._kept, other._helper, other._field, other.__class__
owner._read, named._named, latet.gateway.owner._dotted, relative._through, owner.public
""",
        encoding="utf-8",
    )
    monkeypatch.setitem(globals(), "SRC", package)  # the reading of a package of its own, under tmp_path
    imported = sorted((owner, name) for _line, owner, name in _imported(module))
    assert imported == [
        ("latet.gateway.owner", "_dotted"),
        ("latet.gateway.owner", "_imported"),
        ("latet.gateway.owner", "_named"),
        ("latet.gateway.owner", "_read"),
        ("latet.gateway.owner", "_relative"),
        ("latet.gateway.owner", "_through"),
    ]
    assert [read for _line, read in _foreign_members(module)] == ["other._foreign"]
