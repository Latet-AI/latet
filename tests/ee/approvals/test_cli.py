"""`latet server approvals` (Latet Enterprise): who decides on what lowers protection, shown and changed through E5's
administration route with an administration token; a refusal of the server changes nothing and says why."""

import pytest
from typer.testing import CliRunner

from latet.server.client import ServerError

SAVED = {"changes": "self", "live_review": "self"}


@pytest.fixture
def server(monkeypatch):
    """E0c's administration call, answered as E5's route answers: the section, or the section set. Patched where the
    command reads it at each call: in latet.cli.server, which `approvals_cli` calls it through."""
    from latet.cli import server as server_cli

    saved, calls = dict(SAVED), []

    def admin_call(method, path, body=None, **_options):
        calls.append((method, path, body))
        if method == "PUT":
            saved.update(body or {})
        return {"approvals": dict(saved)}

    monkeypatch.setattr(server_cli, "admin_call", admin_call)
    return calls


def _cli(*args):
    import latet.cli.admin  # noqa: F401 - registers the commands, Latet Enterprise's too
    from latet.cli.main import app

    return CliRunner().invoke(app, list(args))


def test_who_decides_is_shown_and_changed_through_the_server(server):
    shown = _cli("server", "approvals", "show")
    assert shown.exit_code == 0, shown.output
    assert "whoever's settings they are decides" in shown.output and "whoever sends them decides" in shown.output
    changed = _cli("server", "approvals", "set", "--changes", "security")
    assert changed.exit_code == 0, changed.output
    assert server[-1] == ("PUT", "ee/approvals/settings", {"changes": "security"})
    assert "the security team decides, on API keys' too" in changed.output
    assert "Tell people first" not in changed.output
    assert _cli("server", "approvals", "set").exit_code == 2  # nothing to change


def test_texts_sent_to_the_security_team_are_said_to_be_told_to_people_first(server):
    """R46 (the plan review's L5): people learn of the routing at their first text, after it started: the command says
    the company tells them first, and what keeps a person from turning the Live Reviewer off to decide alone."""
    changed = _cli("server", "approvals", "set", "--live-review", "security")
    assert changed.exit_code == 0, changed.output
    assert "Tell people first" in changed.output and "--changes security" in changed.output
    # The company's policy cannot keep it on: a policy is a rules file, which has no Live Reviewer (transfer.KEYS).
    assert "policy" not in changed.output


def test_instances_of_another_release_alive_are_said_as_the_server_says_them(monkeypatch):
    """The whole-branch security review's L5: what the server says of instances that do not run its release with the
    Enterprise Edition is printed after who decides, as `latet server policy set` prints its problems; nothing when it
    says none."""
    from latet.cli import server as server_cli

    problem = "1 instance does not run this release of Latet with the Enterprise Edition: stop it"
    answers = [{"approvals": {"changes": "security", "live_review": "self"}, "problems": [problem]},
               {"approvals": {"changes": "security", "live_review": "self"}, "problems": []}]  # fmt: skip
    monkeypatch.setattr(server_cli, "admin_call", lambda method, path, body=None, **_options: answers.pop(0))
    warned = _cli("server", "approvals", "set", "--changes", "security")
    assert warned.exit_code == 0 and problem in warned.output
    assert "the security team decides" in warned.output.split(problem)[0]  # who decides first, then what is not right
    quiet = _cli("server", "approvals", "set", "--changes", "security")
    assert quiet.exit_code == 0 and "instance" not in quiet.output


def test_a_refusal_of_the_server_changes_nothing_and_says_why(monkeypatch):
    from latet.cli import server as server_cli

    def refusing(method, path, body=None, **_options):
        raise ServerError(403, "the trial of Latet Enterprise ended: what it holds can be read, not changed")

    monkeypatch.setattr(server_cli, "admin_call", refusing)
    refused = _cli("server", "approvals", "set", "--live-review", "security")
    assert refused.exit_code == 2 and "can be read, not changed" in refused.output


def test_who_decides_is_changed_by_you_never_by_an_agent(monkeypatch):
    """E0c's `admin_call` refuses an agent's change before it reads a token or reaches a server (`_mutation`)."""
    monkeypatch.setenv("CLAUDECODE", "1")
    refused = _cli("server", "approvals", "set", "--changes", "security")
    assert refused.exit_code == 2 and "run it yourself" in refused.output


REOPENED = [
    {"reopened": True, "until": "2027-04-01T10:00:00+00:00", "rows": 2050, "new_values": 1024, "new_fields": 22,
     "requester": {"id": "u_emilycarte", "kind": "person", "name": "Emily Carter"}},
    {"reopened": True, "until": None, "rows": 1024, "new_values": 1024, "new_fields": 1024,
     "requester": {"id": "u_billingci2", "kind": "key", "name": "Billing CI"}},
    {"reopened": True, "until": "2027-04-01T12:00:00+02:00", "rows": 3, "new_values": 0, "requester": {"id": "u_oldkeyabcd"}},
    {"reopened": False, "until": None, "rows": None, "new_values": None, "new_fields": None,
     "requester": {"id": "u_alicewonga", "kind": "person", "name": "Alice Wong"}},
]  # fmt: skip


def test_a_record_is_reopened_through_the_server(monkeypatch):
    """`latet server approvals reopen` (the addendum's A.4) names whom the server took, when their closed record was to
    end, that it ends within 25 hours, and how many more values and fields it may meet before it closes again (each
    kind's room, as the server counts it), those met since the reopen, old ones met again included; a key since
    deleted by its id; nothing to reopen is said, and exits 0."""
    from latet.cli import server as server_cli

    answers, calls = list(REOPENED), []

    def admin_call(method, path, body=None, **_options):
        calls.append((method, path, body))
        return answers.pop(0)

    monkeypatch.setattr(server_cli, "admin_call", admin_call)
    person = _cli("server", "approvals", "reopen", "emily.carter@acme.com")
    assert person.exit_code == 0, person.output
    assert calls == [("POST", "ee/approvals/met/reopen", {"requester": "emily.carter@acme.com"})]
    said = " ".join(person.output.split())
    assert "Emily Carter (person, u_emilycarte)" in said and "2027-04-01 10:00 UTC" in said and "25 hours" in said
    assert "met since this reopen, old ones met again included" in said
    assert "1,024 more values and 22 more fields before it closes again" in said and "2,050 rows" in said
    key = _cli("server", "approvals", "reopen", "Billing CI")
    said = " ".join(key.output.split())
    assert key.exit_code == 0 and "Billing CI (API key, u_billingci2)" in said and "It was not closed" in said
    assert "more fields before it closes." in said and "25 hours" not in said
    gone = _cli("server", "approvals", "reopen", "u_oldkeyabcd")
    said = " ".join(gone.output.split())
    assert gone.exit_code == 0 and "u_oldkeyabcd (no person or API key now)" in said
    assert "2027-04-01 10:00 UTC" in said  # said in UTC
    assert "0 more values and ? more fields" in said  # a count the answer lacks is said as unknown
    nothing = _cli("server", "approvals", "reopen", "alice.wong@acme.com")
    assert nothing.exit_code == 0, nothing.output
    assert "Nothing to reopen for Alice Wong (person, u_alicewonga)" in " ".join(nothing.output.split())


def test_a_refused_reopen_exits_2_and_says_why(monkeypatch):
    from latet.cli import server as server_cli

    def refusing(method, path, body=None, **_options):
        raise ServerError(404, "there is no such person or API key on this server")

    monkeypatch.setattr(server_cli, "admin_call", refusing)
    refused = _cli("server", "approvals", "reopen", "nobody@acme.com")
    assert refused.exit_code == 2 and "Not reopened: there is no such person or API key" in refused.output


def test_a_record_is_reopened_by_you_never_by_an_agent(monkeypatch):
    """E0c's `admin_call` refuses an agent's change before it reads a token or reaches a server (`_mutation`)."""
    monkeypatch.setenv("CLAUDECODE", "1")
    refused = _cli("server", "approvals", "reopen", "emily.carter@acme.com")
    assert refused.exit_code == 2 and "run it yourself" in refused.output


def _takers_of_the_administration_call(src):
    """Each place of a module under ``src`` (src/latet) that imports E0c's `admin_call` by its name from
    latet.cli.server, aliased or not, relatively or not, or with every name of that module (``*``): its path and
    line."""
    import ast

    found = []
    for path in sorted(src.rglob("*.py")):
        # A module's package, for a relative import: its folder (latet.cli for latet/cli/x.py and latet/cli/__init__.py).
        package = path.relative_to(src.parent).parent.parts
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.ImportFrom):
                continue
            base = package[: len(package) - node.level + 1] if node.level else ()
            module = ".".join([*base, *([node.module] if node.module else [])])
            if module == "latet.cli.server" and {alias.name for alias in node.names} & {"admin_call", "*"}:
                found.append(f"{path.relative_to(src).as_posix()}:{node.lineno}")
    return [where for where in found if where.split(":")[0] != "cli/server.py"]


def test_no_module_takes_the_administration_call_by_its_name():
    """No module of src/latet imports E0c's `admin_call` by its name (aliased or not): each command reads it from
    latet.cli.server at each call, never a copy taken when its module was first imported, which a test that patched it
    then (tests/server/test_new_parts_keys.py's `administered`) would leave behind, answering every later command with
    that test's closed server and never refusing an agent's change."""
    from pathlib import Path

    assert _takers_of_the_administration_call(Path(__file__).parents[3] / "src" / "latet") == []


def test_the_reading_finds_each_way_of_taking_the_administration_call(tmp_path):
    """The reading itself (a negative control): the name imported, aliased, among others, relatively, or with every
    name, is each found; the module imported, and the call read on it, are not."""
    src = tmp_path / "latet"
    (src / "cli").mkdir(parents=True)
    (src / "ee").mkdir()
    takers = {
        "ee/plain.py": "from latet.cli.server import admin_call",
        "ee/aliased.py": "from latet.cli.server import admin_call as ask",
        "ee/among.py": "from latet.cli.server import server_app, admin_call",
        "ee/every.py": "from latet.cli.server import *",
        "cli/relative.py": "from .server import admin_call",
    }
    readers = {
        "ee/module.py": "from latet.cli import server as cli_server; cli_server.admin_call",
        "ee/dotted.py": "import latet.cli.server; latet.cli.server.admin_call",
        "cli/server.py": "def admin_call(): pass",
    }
    for name, text in {**takers, **readers}.items():
        (src / name).write_text(text, encoding="utf-8")
    assert sorted(where.split(":")[0] for where in _takers_of_the_administration_call(src)) == sorted(takers)
