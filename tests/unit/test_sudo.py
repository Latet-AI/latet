"""Latet run with sudo: what an earlier run left of root's in the person's home is named, with the command that gives it
back, whatever command meets it, and nothing of it is accepted or given back by Latet itself. Who runs Latet and whose
the folders are is told by a stand-in (``owners``), on every system."""

import errno
import os
import re
import shlex
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

import latet.cli.admin  # noqa: F401 - registers every command
from latet import sudo
from latet.cli.main import app
from latet.config import load_config, write_atomic
from latet.integrations.base import RecordsUnavailable, records_preflight
from latet.service import autostart, daemon
from latet.storage.folders import make_private_folder, private_folder_problem
from tests.unit.owners import PERSON, ROOT, run_as


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A person's home with a folder of Latet's in it, and the person's name."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr("latet.config.os_user_name", lambda: "tom")
    (tmp_path / ".config" / "latet").mkdir(parents=True)
    (tmp_path / ".config" / "latet" / "config.yaml").write_text("profile: max\n")
    return tmp_path


def test_what_root_left_is_said_from_its_topmost_folder_with_what_gives_it_back(home, monkeypatch):
    """A folder of root's holds only root's: given back with all it holds, as one file of root's would be alone."""
    folder = home / ".config"
    file = folder / "latet" / "config.yaml"
    run_as(monkeypatch, PERSON, owners={folder: ROOT, folder / "latet": ROOT, file: ROOT})
    assert sudo.left_by_root(file) == (
        f"{folder} is root's, as an earlier `sudo` may have left it; `sudo chown -hR tom {shlex.quote(str(folder))}` "
        "gives it back to you"
    )
    run_as(monkeypatch, PERSON, owners={file: ROOT})
    assert sudo.left_by_root(file) == (
        f"{file} is root's, as an earlier `sudo` may have left it; `sudo chown -h tom {shlex.quote(str(file))}` "
        "gives it back to you"
    )


def test_a_path_that_is_not_there_is_told_by_the_folder_above_it(home, monkeypatch):
    folder = home / ".config" / "latet"
    run_as(monkeypatch, PERSON, owners={folder: ROOT})
    said = sudo.left_by_root(folder / "logs" / "daemon.log")
    assert said is not None and said.startswith(f"{folder} is root's")


def test_nothing_is_said_of_the_persons_own_of_another_accounts_or_of_a_path_outside_the_home(
    home, tmp_path_factory, monkeypatch
):
    file = home / ".config" / "latet" / "config.yaml"
    run_as(monkeypatch, PERSON)
    assert sudo.left_by_root(file) is None
    run_as(monkeypatch, PERSON, owners={file: 502})
    assert sudo.left_by_root(file) is None
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    run_as(monkeypatch, PERSON, owners={elsewhere: ROOT, home: ROOT})
    assert sudo.left_by_root(elsewhere) is None
    assert sudo.left_by_root(home) is None  # the home itself is the system's business
    run_as(monkeypatch, ROOT, owners={file: ROOT})
    assert sudo.left_by_root(file) is None  # root asks: nothing to give back to root
    run_as(monkeypatch, PERSON, "win32", owners={file: ROOT})
    assert sudo.left_by_root(file) is None


def test_a_link_of_roots_is_never_given_back(home, tmp_path_factory, monkeypatch):
    """chown follows a link: it would give away what the link leads to, anywhere on the disk."""
    target = tmp_path_factory.mktemp("target")
    link = home / ".config" / "linked"
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("this account may not make links")
    run_as(monkeypatch, PERSON, owners={link: ROOT})
    assert sudo.left_by_root(link / "config.yaml") is None


def _linked(link: Path, target: Path) -> Path:
    if os.name == "nt":  # a link there is read back in a form of its own (\\?\), and nothing is root's
        pytest.skip("links as POSIX reads them")
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("this account may not make links")
    return link


def test_a_link_inside_the_home_is_followed_to_what_root_left_past_it(home, monkeypatch):
    """A dotfiles folder: what is given back is named where it is, which no link on the way can move."""
    real = home / "dotfiles" / "share" / "latet"
    real.mkdir(parents=True)
    (real / "bridge.token").write_text("t")
    link = _linked(home / ".local", home / "dotfiles")
    run_as(monkeypatch, PERSON, owners={real / "bridge.token": ROOT})
    said = sudo.left_by_root(link / "share" / "latet" / "bridge.token")
    assert said is not None and said.startswith(f"{real / 'bridge.token'} is root's")
    assert f"`sudo chown -h tom {shlex.quote(str(real / 'bridge.token'))}`" in said


def test_a_home_that_is_itself_reached_by_a_link_is_still_the_home(home, monkeypatch, tmp_path_factory):
    there = tmp_path_factory.mktemp("homes") / "tom"
    _linked(there, home)
    monkeypatch.setattr(Path, "home", lambda: there)
    file = home / ".config" / "latet" / "config.yaml"
    inside = _linked(there / "settings", home / ".config")  # by the home's own path, past the link
    run_as(monkeypatch, PERSON, owners={file: ROOT, there / ".config" / "latet" / "config.yaml": ROOT})
    said = sudo.left_by_root(inside / "latet" / "config.yaml")
    assert said is not None and "config.yaml is root's" in said


def test_links_that_lead_to_each_other_end(home, monkeypatch):
    _linked(home / "one", home / "two")
    _linked(home / "two", home / "one")
    run_as(monkeypatch, PERSON)
    assert sudo.left_by_root(home / "one" / "config.yaml") is None


def test_past_a_link_that_leads_out_of_the_home_the_path_is_said_and_no_chown(home, tmp_path_factory, monkeypatch):
    link = _linked(home / ".local", tmp_path_factory.mktemp("elsewhere"))
    file = link / "share" / "latet" / "bridge.token"

    def stop():
        raise _refused(file)

    monkeypatch.setattr(daemon, "stop", stop)
    run_as(monkeypatch, PERSON)
    result = CliRunner().invoke(app, ["stop"])
    said = f"Permission denied: {file}, past the link {link}, which leads out of your home.\n"
    assert (result.output, result.exit_code) == (said, 1)


def test_a_name_with_a_dot_is_given_as_its_number(home, monkeypatch):
    """`chown tom.smith` is also the old way to write an owner and a group."""
    monkeypatch.setattr("latet.config.os_user_name", lambda: "tom.smith")
    file = home / ".config" / "latet" / "config.yaml"
    run_as(monkeypatch, PERSON, owners={file: ROOT})
    said = sudo.left_by_root(file)
    assert said is not None and f"`sudo chown -h {PERSON} " in said


def test_latets_own_folder_is_named_and_not_the_one_it_was_put_in(home, monkeypatch):
    """`LATET_DATA_DIR=~/docker/latet`: what is beside it in a folder of root's is other programs'."""
    above, own = home / "docker", home / "docker" / "latet"
    own.mkdir(parents=True)
    monkeypatch.setenv("LATET_DATA_DIR", str(own))
    run_as(monkeypatch, PERSON, owners={above: ROOT, own: ROOT, above / "database": ROOT})
    assert sudo.left_by_root(own / "bridge.token") == _words(own)
    (above / "database").mkdir()
    other = sudo.left_by_root(above / "database")  # not Latet's: as for any path
    assert other == _words(above)
    run_as(monkeypatch, PERSON, owners={above: ROOT})
    assert sudo.left_by_root(own / "bridge.token") is None  # the folder above is as it should be


def test_the_command_that_gives_it_back_is_printed_whole_on_one_line(home, monkeypatch):
    """Typer's box breaks a long path over two lines, which nobody can copy."""
    folder = home / ".local" / ("a-long-folder-" * 8) / "latet"
    folder.mkdir(parents=True)
    monkeypatch.setenv("LATET_DATA_DIR", str(folder))
    (folder / "connection.yaml").write_text("url: https://latet.acme.lan\n")
    run_as(monkeypatch, PERSON, owners={folder: ROOT})
    monkeypatch.setattr("latet.integrations.base._namespace", lambda *args, **kwargs: True)  # whoever runs the tests
    result = CliRunner().invoke(app, ["status"])
    assert _words(folder) in result.output
    monkeypatch.setattr("latet.cli.main._require", lambda command: None)  # whether Claude Code is installed or not
    result = CliRunner().invoke(app, ["claude"])
    assert result.exit_code == 2 and "\N{BOX DRAWINGS LIGHT VERTICAL}" not in result.output
    assert any(_words(folder) in line for line in result.output.splitlines())


def test_a_data_folder_of_roots_past_a_link_is_said_before_the_link(home, monkeypatch):
    """Given back, it works again where it is: another data folder, the words for a link, would leave the vault."""
    data = home / "dotfiles" / "latet"
    data.mkdir(parents=True)
    (data / "connection.yaml").write_text("url: https://latet.acme.lan\n")  # cannot be looked for: taken to be there
    monkeypatch.setenv("LATET_DATA_DIR", str(_linked(home / "data", home / "dotfiles") / "latet"))
    monkeypatch.setattr("latet.storage.folders.namespace_folder_problem", lambda *args, **kwargs: None)
    run_as(monkeypatch, PERSON, owners={data: ROOT})
    result = CliRunner().invoke(app, ["start"])
    assert result.exit_code == 2 and _words(data) in result.output and "does not go through" not in result.output


@pytest.fixture
def elsewhere(home, monkeypatch, tmp_path_factory):
    """Latet's data folder outside the home, 0700 as Latet makes it."""
    folder = tmp_path_factory.mktemp("srv") / "latet"
    folder.mkdir(mode=0o700)
    monkeypatch.setenv("LATET_DATA_DIR", str(folder))
    return folder


@pytest.mark.skipif(os.name == "nt", reason="a folder's mode is 0777 on Windows")
def test_a_data_folder_of_roots_outside_the_home_is_told_from_a_servers_before_it_is_given_back(elsewhere, monkeypatch):
    """It may be another program's, or a server's: what an agent's setup or a daemon leaves there says it is theirs."""
    run_as(monkeypatch, PERSON, owners={elsewhere: ROOT})
    look, back = f"`sudo ls {elsewhere}`", f"`sudo chown -hR tom {elsewhere}`"
    for said in (sudo.left_by_root(elsewhere), sudo.left_by_root(elsewhere / "integrations.json")):
        assert said is not None and said.index(look) < said.index(back) < said.index("a data folder of your own")
        assert "`integrations.json` or `latet.db`" in said and "bridge.token" not in said
    beside = elsewhere.parent / "other"
    beside.mkdir(mode=0o700)
    run_as(monkeypatch, PERSON, owners={elsewhere: ROOT, beside: ROOT, elsewhere.parent: ROOT})
    assert sudo.left_by_root(beside) is None and sudo.left_by_root(elsewhere.parent) is None
    monkeypatch.setattr("latet.storage.folders.namespace_folder_problem", lambda *args, **kwargs: None)
    result = CliRunner().invoke(app, ["agents", "revert"])
    assert result.exit_code != 0 and look in result.output and back in result.output


@pytest.mark.skipif(os.name == "nt", reason="a folder's mode is 0777 on Windows")
@pytest.mark.parametrize("how", ["another-mode", "a-mount", "roots-home", "a-link", "another-accounts"])
def test_another_folder_of_roots_outside_the_home_is_never_given_to_the_person(elsewhere, monkeypatch, how):
    owner = ROOT
    if how == "another-mode":
        elsewhere.chmod(0o755)
    elif how == "a-mount":
        monkeypatch.setattr(os.path, "ismount", lambda path: str(path) == str(elsewhere))
    elif how == "roots-home":
        monkeypatch.setattr(os.path, "expanduser", lambda path: str(elsewhere) if path == "~root" else path)
    elif how == "a-link":
        monkeypatch.setenv("LATET_DATA_DIR", str(_linked(elsewhere.parent / "link", elsewhere)))
    else:
        owner = 502
    run_as(monkeypatch, PERSON, owners={elsewhere: owner, elsewhere.parent / "link": owner})
    assert sudo.left_by_root(Path(os.environ["LATET_DATA_DIR"])) is None


def test_what_root_left_in_the_persons_own_data_folder_outside_the_home_is_named(elsewhere, monkeypatch):
    logs = elsewhere / "logs"
    logs.mkdir()
    (logs / "daemon.log").write_text("")
    run_as(monkeypatch, PERSON, owners={logs: ROOT, logs / "daemon.log": ROOT})
    assert sudo.left_by_root(logs / "daemon.log") == _words(logs)
    run_as(monkeypatch, PERSON, owners={logs / "daemon.log": ROOT})
    said = sudo.left_by_root(logs / "daemon.log")
    assert said is not None and said.startswith(f"{logs / 'daemon.log'} is root's")
    run_as(monkeypatch, PERSON)
    assert sudo.left_by_root(logs / "daemon.log") is None


def test_past_a_link_in_a_data_folder_outside_the_home_nothing_is_given_back(elsewhere, monkeypatch):
    (elsewhere.parent / "log").mkdir()
    (elsewhere.parent / "log" / "daemon.log").write_text("")
    log = _linked(elsewhere / "logs", elsewhere.parent / "log") / "daemon.log"
    run_as(monkeypatch, PERSON, owners={log: ROOT})
    assert sudo.left_by_root(log) is None


def _start(monkeypatch, current: daemon.Status) -> str:
    monkeypatch.setattr(daemon, "start", lambda **kwargs: current)
    monkeypatch.setattr("latet.wrappers.connected", lambda: None)
    result = CliRunner().invoke(app, ["start"])
    assert result.exit_code == 1
    return result.output


def test_a_start_that_fails_names_what_root_left_in_latets_folder_and_in_its_logs(home, monkeypatch):
    """Only the daemon meets them, and its own words are in a file of its log's folder."""
    data = home / "latet"
    (data / "logs").mkdir(parents=True)
    log, vault = data / "logs" / "daemon.log", data / "latet.db"
    log.write_text("")
    vault.write_text("")
    monkeypatch.setenv("LATET_DATA_DIR", str(data))
    run_as(monkeypatch, PERSON, owners={log: ROOT})
    said = _start(monkeypatch, daemon.Status(False, exited=1))
    assert f"`sudo chown -h tom {shlex.quote(str(log))}`" in said and "exit code 1" in said
    run_as(monkeypatch, PERSON, owners={log: ROOT, vault: ROOT})
    said = _start(monkeypatch, daemon.Status(False, exited=1))
    assert f"{vault} and 1 more in {data} are root's" in said
    assert f"`sudo chown -h tom {shlex.quote(str(vault))} {shlex.quote(str(log))}` gives them back to you" in said
    run_as(monkeypatch, PERSON)
    assert "sudo" not in _start(monkeypatch, daemon.Status(False, exited=1))


def test_another_programs_files_beside_latets_are_never_given_back_with_them(home, monkeypatch):
    """`LATET_DATA_DIR=~/docker`: a database's files there are root's for a reason, and do not stop Latet."""
    data = home / "docker"
    others = (data / "db", data / "db" / "base", data / "models-of-mine")
    for folder in (*others, data / "logs", data / "models" / "ner"):
        folder.mkdir(parents=True)
    logs = [data / "logs" / name for name in ("daemon.log", "daemon.out")]
    wal, model = data / "latet.db-wal", data / "models" / "ner" / "model.onnx"
    for file in (*logs, wal, model):
        file.write_text("")
    monkeypatch.setenv("LATET_DATA_DIR", str(data))
    theirs = dict.fromkeys(others, ROOT)
    run_as(monkeypatch, PERSON, owners=theirs)
    assert sudo.left_in(data) is None
    run_as(monkeypatch, PERSON, owners={**theirs, logs[0]: ROOT})
    said = sudo.left_in(data)
    assert said is not None and said.startswith(f"{logs[0]} is root's")
    assert f"`sudo chown -h tom {shlex.quote(str(logs[0]))}`" in said
    run_as(monkeypatch, PERSON, owners={**theirs, **dict.fromkeys((*logs, wal, model), ROOT)})
    said = sudo.left_in(data)
    given = " ".join(shlex.quote(str(path)) for path in (wal, data / "logs", model))  # a folder of Latet's as a whole
    assert said is not None and f"`sudo chown -hR tom {given}`" in said and "3 more" in said


@pytest.mark.parametrize("more", [False, True], ids=["one-thing", "two-things"])
@pytest.mark.parametrize("name", ["backups", "models/shared", "exchanges.db"], ids=["folder", "deeper", "file"])
def test_what_lies_past_a_link_in_the_data_folder_is_neither_named_nor_given_back(
    home, tmp_path_factory, monkeypatch, name, more
):
    """The person's copies on another disk, whose `lost+found` is root's: it is not Latet's, nor in Latet's folder."""
    data, disk = home / "latet", tmp_path_factory.mktemp("disk")
    (data / "models").mkdir(parents=True)
    log = data / "logs" / "daemon.log"
    log.parent.mkdir()
    log.write_text("")
    if name == "exchanges.db":
        (disk / "one").write_text("")
        (disk / "two").write_text("")
        link, past = _linked(data / name, disk / "one"), [disk / "one", disk / "two"]
        _linked(data / "latet.db", disk / "two")
    else:
        for folder in ("lost+found", "other"):
            (disk / folder).mkdir()
        link = _linked(data / name, disk)
        past = [where / folder for folder in ("lost+found", "other") for where in (disk, link)]
    roots = dict.fromkeys(past if more else past[: len(past) // 2], ROOT)
    monkeypatch.setenv("LATET_DATA_DIR", str(data))
    run_as(monkeypatch, PERSON, owners=roots)
    assert sudo.left_in(data) is None
    for its_own in (log, link):  # a link root made is in Latet's folder itself
        run_as(monkeypatch, PERSON, owners={**roots, its_own: ROOT})
        said = sudo.left_in(data)
        assert said is not None and said.startswith(f"{its_own} is root's")
        assert f"`sudo chown -h tom {shlex.quote(str(its_own))}` gives it back to you" in said


def test_each_name_latet_gives_in_its_data_folder_is_known_as_latets():
    """One left out is root's for good: no command would name it."""
    from latet.doctor import checks
    from latet.engine.reviewer import certificate
    from latet.server import connection
    from latet.service import reservation
    from latet.state import local
    from latet.storage import backup, keys, upgrade_copies

    made = {
        *upgrade_copies.NAMES, upgrade_copies.FOLDER, backup.RESTORE_JOURNAL, local.REVIEWED_FILE,
        local.REPOSITORIES_FILE, daemon.PID_FILE, daemon.START_LOCK, reservation.RECORD, checks.NEW_PARTS_TOLD,
        connection._CONNECTION_DIR, connection._TOKEN_FILE, keys._REVIEWER_FILE, certificate._FOLDER,
        "upgrade-0.11-checked", "latet.db-wal", ".exchanges.db.412.backup", ".latet.db.restoring", ".config.yaml.459.tmp",
        "before-restore-20270101T120000Z", "before-restore-20270101T120000Z.latet",
    }  # fmt: skip
    source = Path(sudo.__file__).parent
    literal = re.compile(r"""\b(?:data_dir\(\)|data_dir|self\.data|data)\)? / ["']([^"'{}]+)["']""")
    for file in source.rglob("*.py"):
        if "ee" not in file.relative_to(source).parts:
            made |= set(literal.findall(file.read_text("utf-8")))
    made.discard("auth.json")  # OpenCode's own, in a data folder of OpenCode's
    assert {"bridge.token", "logs", "claude-settings", "integrations.json"} <= made
    assert [name for name in sorted(made) if not sudo._LATETS.fullmatch(name)] == []


def test_a_folder_above_latets_that_cannot_be_looked_in_is_given_back_alone(home, monkeypatch):
    """`LATET_DATA_DIR=~/apps/latet` with neither there before: sudo made both, for root alone."""
    above, own = home / "apps", home / "apps" / "latet"
    own.mkdir(parents=True)
    monkeypatch.setenv("LATET_DATA_DIR", str(own))
    run_as(monkeypatch, PERSON, owners={above: ROOT, own: ROOT})

    def closed(path, real=sudo.os.lstat):
        if above in Path(path).parents:
            raise PermissionError(errno.EACCES, "Permission denied", str(path))
        return real(path)

    def closed_to_all(path, real=Path.lstat):
        if above in path.parents:
            raise PermissionError(errno.EACCES, "Permission denied", str(path))
        return real(path)

    monkeypatch.setattr(sudo.os, "lstat", closed)
    monkeypatch.setattr(Path, "lstat", closed_to_all)
    monkeypatch.setattr("latet.storage.folders.namespace_folder_problem", lambda *args, **kwargs: None)
    alone = f"`sudo chown -h tom {shlex.quote(str(above))}`"
    for path in (own, own / "bridge.token"):
        said = sudo.left_by_root(path)
        assert said is not None and said.startswith(f"{above} is root's") and alone in said
    result = CliRunner().invoke(app, ["start"])
    assert result.exit_code == 2 and alone in result.output and "private data folder of your own" not in result.output


def test_a_log_folder_of_roots_is_said_without_a_traceback(home, monkeypatch):
    data = home / "latet"
    (data / "logs").mkdir(parents=True)
    monkeypatch.setenv("LATET_DATA_DIR", str(data))
    monkeypatch.setattr("latet.wrappers.connected", lambda: None)
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(False))
    monkeypatch.setattr("latet.service.ports.probe", lambda port: SimpleNamespace(usable=True, reason=None))
    run_as(monkeypatch, PERSON, owners={data / "logs": ROOT})
    result = CliRunner().invoke(app, ["start"])
    assert (result.output, result.exit_code) == (f"{_words(data / 'logs')}.\n", 1)


def _words(path: Path) -> str:
    return (
        f"{path} is root's, as an earlier `sudo` may have left it; `sudo chown -hR tom {shlex.quote(str(path))}` gives "
        "it back to you"
    )


def test_a_folder_of_roots_for_latets_data_stays_refused_and_is_said_with_what_gives_it_back(home, monkeypatch):
    folder = home / ".config" / "latet"
    run_as(monkeypatch, PERSON, owners={folder: ROOT})
    assert private_folder_problem(folder) == _words(folder)
    with pytest.raises(OSError, match=f"^{re.escape(_words(folder))}$"):
        make_private_folder(folder)


def test_a_folder_of_another_account_or_of_roots_outside_the_home_keeps_its_words(home, tmp_path_factory, monkeypatch):
    theirs, outside = home / ".config" / "latet", tmp_path_factory.mktemp("outside")
    run_as(monkeypatch, PERSON, owners={theirs: 502, outside: ROOT})
    for folder in (theirs, outside):
        problem = private_folder_problem(folder)
        assert problem is not None and "belongs to another user of this computer: use a data folder" in problem
        with pytest.raises(OSError, match="belongs to another account of this computer"):
            make_private_folder(folder)


def _refused(path: Path) -> PermissionError:
    return PermissionError(errno.EACCES, "Permission denied", str(path))


@pytest.mark.parametrize("name", ["bridge.token", ".config.yaml.459.tmp"], ids=["read", "written-whole"])
def test_a_command_that_meets_what_root_left_says_it_without_a_traceback(home, monkeypatch, name):
    folder = home / ".config"

    def stop():
        raise _refused(folder / "latet" / name)

    monkeypatch.setattr(daemon, "stop", stop)
    run_as(monkeypatch, PERSON, owners={folder: ROOT})
    result = CliRunner().invoke(app, ["stop"])
    assert (result.output, result.exit_code) == (f"Permission denied: {_words(folder)}.\n", 1)


def test_a_refusal_that_is_not_of_roots_is_raised_as_it_is(home, monkeypatch):
    def stop():
        raise _refused(home / ".config" / "latet" / "bridge.token")

    monkeypatch.setattr(daemon, "stop", stop)
    run_as(monkeypatch, PERSON)
    result = CliRunner().invoke(app, ["stop"])
    assert isinstance(result.exception, PermissionError)


def test_an_agents_settings_of_roots_are_said_with_what_gives_them_back(home, monkeypatch):
    from latet.integrations.agents import ALL

    folder = home / ".config"

    def apply(*args):
        raise _refused(folder / "opencode" / "opencode.jsonc")

    monkeypatch.setattr("latet.cli.admin._records_trusted", lambda: None)
    monkeypatch.setattr(type(ALL["opencode"]), "apply", apply)
    run_as(monkeypatch, PERSON, owners={folder: ROOT})
    result = CliRunner().invoke(app, ["agents", "apply", "opencode"])
    assert result.exit_code == 1
    assert result.output.endswith(f"`latet agents revert opencode` undoes what it changed. {_words(folder)}.\n")


no_root = pytest.mark.skipif(
    getattr(os, "geteuid", lambda: 0)() == 0, reason="a mode refuses nobody on Windows, and never root"
)


@no_root
def test_settings_of_roots_in_a_folder_of_the_persons_are_replaced(home):
    """An earlier `sudo latet config set` left them: a change moves a new file over them, whoever owns them."""
    file = home / ".config" / "latet" / "config.yaml"
    file.chmod(0o444)
    write_atomic(file, "profile: balanced\n")
    assert load_config(file).profile == "balanced"


@no_root
def test_a_data_folder_that_cannot_be_made_in_a_folder_of_roots_is_said_with_what_gives_it_back(home, monkeypatch):
    """What `latet global-install` and `latet agents apply` ask before anything."""
    folder = home / ".local"
    folder.mkdir()
    folder.chmod(0o555)
    monkeypatch.delenv("LATET_DATA_DIR", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(folder))
    monkeypatch.setattr("latet.config.platformdirs.user_data_dir", lambda *a, **k: str(folder / "latet"))
    run_as(monkeypatch, os.getuid(), owners={folder: ROOT})  # the folders above are checked as they are
    said = f"{folder / 'latet'} cannot be made (Permission denied): {_words(folder)}"
    try:
        with pytest.raises(RecordsUnavailable, match=re.escape(said)):
            records_preflight(write=True)
    finally:
        folder.chmod(0o755)


@no_root
def test_what_sudo_left_is_undone_by_the_command_it_says_and_the_persons_own(home, monkeypatch):
    """`sudo latet service install` left the folder and the unit root's: each of the person's commands says the chown,
    and once it is run, installing and removing go on. Nothing is given back before."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setattr(autostart.sys, "platform", "linux")
    monkeypatch.setattr(autostart, "_daemon_command", lambda: ["/opt/latet-daemon"])
    monkeypatch.setattr(shutil, "which", lambda name: None)  # no systemctl is asked
    monkeypatch.setattr("latet.cli.agent.agent_name", lambda: None)  # whoever runs these tests
    folder = home / ".config" / "systemd"
    unit = folder / "user" / "latet.service"
    unit.parent.mkdir(parents=True)
    unit.write_text("[Unit]\n")
    owners = {folder: ROOT, unit.parent: ROOT, unit: ROOT}
    for each in (unit.parent, folder):
        each.chmod(0o555)
    run_as(monkeypatch, PERSON, owners=owners)
    try:
        for command in ("install", "uninstall"):
            result = CliRunner().invoke(app, ["service", command])
            assert result.exit_code == 1 and _words(folder) in result.output
            assert unit.read_text() == "[Unit]\n"
    finally:
        for each in (folder, unit.parent):  # what the chown it says does, as far as the person's rights go
            each.chmod(0o755)
    run_as(monkeypatch, PERSON)
    installed = CliRunner().invoke(app, ["service", "install"])
    assert installed.exit_code == 0 and "/opt/latet-daemon" in unit.read_text()
    assert CliRunner().invoke(app, ["service", "uninstall"]).output == "removed\n" and not unit.exists()
