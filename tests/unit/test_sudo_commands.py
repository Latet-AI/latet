"""Every command of the person's own refuses to run as root in their home, with `sudo`: what it wrote there would be
root's, which their Latet can no longer change. The few let through are `as_root.AS_ROOT`, and leave nothing of root's
there. Who runs Latet and whose the folders are is told by a stand-in (``owners``), on every system."""

import functools
import importlib.util
import io
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

import latet.cli.admin  # noqa: F401 - registers every command
from latet.cli.as_root import AS_ROOT
from latet.cli.main import app
from latet.service import daemon
from tests.unit.owners import PERSON, ROOT, run_as


def _commands() -> list[tuple[str, ...]]:
    """Every command the person's Latet has, and every group that does something without one."""

    def within(command, path):
        inner = getattr(command, "commands", None)
        if inner is None or command.invoke_without_command:
            yield path
        for name, each in (inner or {}).items():
            yield from within(each, (*path, name))

    return [path for path in within(typer.main.get_command(app), ()) if path]


def _typed(path: tuple[str, ...]) -> list[str]:
    """The command with a word for each argument and option it cannot do without."""
    command = typer.main.get_command(app)
    for name in path:
        command = command.commands[name]
    words = list(path)
    for param in command.params:
        if param.required:
            words += [param.opts[0], "1"] if param.param_type_name == "option" else ["1"]
    return words


def _tree() -> dict[str, bytes | None]:
    return {str(p): p.read_bytes() if p.is_file() else None for p in sorted(Path.home().rglob("*"))}


def _refusal(path: tuple[str, ...]) -> str:
    return f"`latet {' '.join(path)}` works in your own home: run it as yourself, without sudo.\n"


# Every command of `latet server`, by what is typed after it.
SERVER = (
    """
admin-token issue, admin-token list, admin-token revoke, certificate, config add, config get, config remove,
config reset, config set, init, keys add, keys add-token, keys check-every-unmask, keys disable, keys enable,
keys forget, keys limit, keys list, keys remove, keys rotate, keys tokens, log, log verify, migrate, new-parts approve,
new-parts approved, new-parts list, new-parts refuse, new-parts revoke, people add, people code, people disable,
people enable, people list, people remove, people tokens, ready, rules add, rules export, rules forget, rules import,
rules list, rules remove, run, service install, status
""".replace("\n", " ")
    .strip()
    .split(", ")
)
# Those Latet Enterprise adds, which are not there in the Community Edition alone.
ENTERPRISE = (
    """
approvals reopen, approvals set, approvals show, controllers add, controllers list, controllers remove, groups add,
groups join, groups leave, groups list, groups remove, groups rename, license install, license remove, license show,
people link, people unlink, policy remove, policy set, policy show, reports export, reports settings, roles grant,
roles list, roles revoke, siem secret, siem set, siem show, siem skip, siem test, sign-in off, sign-in scim-token,
sign-in secret, sign-in set, sign-in show, sign-in test, terms gone, terms remove, terms run, terms secret,
terms sources set, terms sources show, terms status
""".replace("\n", " ")
    .strip()
    .split(", ")
)


_NAMED = [
    "LATET_DATA_DIR",
    "LATET_CONFIG",
    "LATET_CONNECTION",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "CLAUDE_CONFIG_DIR",
    "CODEX_HOME",
    "GEMINI_CLI_HOME",
    "OPENCODE_CONFIG",
    "OPENCODE_CONFIG_DIR",
    "COPILOT_HOME",
]


@pytest.fixture
def ran(monkeypatch) -> list[str]:
    """No command does anything: each one's own work is a stand-in that says it ran. A command the rule missed would
    otherwise install, start or remove something on the computer that runs the tests."""
    done: list[str] = []

    def stand_in(work):
        return functools.wraps(work)(lambda *args, **kwargs: done.append(work.__name__))

    def within(of):
        for each in of.registered_commands:
            monkeypatch.setattr(each, "callback", stand_in(each.callback))
        if of.registered_callback is not None and of.registered_callback.callback is not None:
            monkeypatch.setattr(of.registered_callback, "callback", stand_in(of.registered_callback.callback))
        for each in of.registered_groups:
            within(each.typer_instance)

    within(app)
    return done


@pytest.fixture
def with_sudo(monkeypatch):
    """`sudo -E latet ...` on Linux: root, in the person's home, where Latet's folders are too."""
    monkeypatch.setenv("SUDO_UID", str(PERSON))
    monkeypatch.delenv("LATET_CONTAINER", raising=False)
    monkeypatch.delenv("LATET_BRIDGE_TOKEN", raising=False)
    monkeypatch.setenv("LATET_DATA_DIR", str(Path.home() / ".local" / "share" / "latet"))
    monkeypatch.setenv("LATET_CONFIG", str(Path.home() / ".config" / "latet" / "config.yaml"))
    run_as(monkeypatch, ROOT)


@pytest.mark.parametrize("path", [p for p in _commands() if p[0] not in AS_ROOT], ids=" ".join)
def test_with_sudo_a_command_refuses_before_it_does_anything(ran, with_sudo, path):
    before = _tree()
    result = CliRunner().invoke(app, _typed(path))
    alone = ("repositories",)  # this group lists them without a command: it refuses for the one in it too
    assert (result.output, result.exit_code) == (_refusal(alone if path[0] in alone else path), 2)
    assert ran == [] and _tree() == before


@pytest.mark.parametrize("path", [p for p in _commands() if p[0] in AS_ROOT], ids=" ".join)
def test_what_is_let_through_runs_with_sudo(ran, with_sudo, path):
    assert CliRunner().invoke(app, _typed(path)).exit_code == 0 and ran != []


def test_without_sudo_every_command_runs(ran, monkeypatch):
    run_as(monkeypatch, PERSON)
    for path in _commands():
        ran.clear()
        result = CliRunner().invoke(app, _typed(path))
        assert result.exit_code == 0 and ran != [], (path, result.output)


def test_what_is_let_through_is_this_short_list():
    """A command added later is refused until it is put here on purpose, once it is seen to write nothing in the
    home."""
    assert set(AS_ROOT) == {"server", "stop", "env", "version", "upgrade"}
    assert set(AS_ROOT) <= {path[0] for path in _commands()}


def test_the_commands_of_a_server_are_this_list():
    """`latet server` is let through whole: a command added to it is put here on purpose, once it is seen neither to
    write in the home of who runs it with `sudo` nor to read what it holds as root."""
    expected = {*SERVER, *(ENTERPRISE if importlib.util.find_spec("latet.ee") is not None else ())}
    assert {" ".join(path[1:]) for path in _commands() if path[0] == "server"} == expected


@pytest.mark.parametrize(
    ("uid", "platform", "environment", "home_of", "refused"),
    [
        (ROOT, "linux", {"SUDO_UID": "501"}, PERSON, True),
        (ROOT, "linux", {"DOAS_USER": "tom"}, PERSON, True),
        (ROOT, "linux", {"SUDO_UID": "501"}, ROOT, False),  # `sudo`, whose home is root's
        (ROOT, "linux", {}, PERSON, False),  # a container job's root, with a home of the runner's
        (ROOT, "linux", {"SUDO_UID": "501", "LATET_CONTAINER": "1"}, PERSON, False),
        (ROOT, "darwin", {}, PERSON, True),
        (ROOT, "darwin", {}, ROOT, True),
        (PERSON, "linux", {"SUDO_UID": "0"}, PERSON, False),  # `sudo -u tom latet`
        (PERSON, "darwin", {}, PERSON, False),
        (ROOT, "win32", {"SUDO_UID": "501"}, PERSON, False),
    ],
)
def test_who_is_refused(monkeypatch, uid, platform, environment, home_of, refused):
    for name in ("SUDO_UID", "DOAS_USER", "LATET_CONTAINER", *_NAMED):
        monkeypatch.delenv(name, raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    run_as(monkeypatch, uid, platform, {Path.home(): home_of}, tom=Path.home() / "elsewhere")
    result = CliRunner().invoke(app, ["config", "path"])
    assert (result.output == _refusal(("config", "path"))) is refused
    assert result.exit_code == (2 if refused else 0), result.output


@pytest.mark.parametrize("who", [{"SUDO_UID": str(PERSON)}, {"DOAS_USER": "tom"}], ids=["sudo", "doas"])
@pytest.mark.parametrize(
    "name", ["LATET_DATA_DIR", "LATET_CONFIG", "LATET_CONNECTION", "XDG_CONFIG_HOME", "CLAUDE_CONFIG_DIR", "CODEX_HOME"]
)
def test_a_folder_of_the_persons_that_a_variable_names_is_refused_with_roots_own_home(
    ran, monkeypatch, tmp_path, name, who
):
    """sudo's `always_set_home` with `sudo -E`: HOME is root's, and the variables still lead into the person's."""
    for each in ("SUDO_UID", "DOAS_USER", "LATET_CONTAINER", *_NAMED):
        monkeypatch.delenv(each, raising=False)
    for each, value in who.items():
        monkeypatch.setenv(each, value)
    tom = tmp_path / "tom"
    monkeypatch.setenv(name, str(tom / ".config"))
    run_as(monkeypatch, ROOT, owners={Path.home(): ROOT}, tom=tom)
    result = CliRunner().invoke(app, ["config", "set", "profile", "max"])
    assert (result.output, result.exit_code) == (_refusal(("config", "set")), 2) and ran == []
    monkeypatch.setenv(name, str(tmp_path / "srv"))  # no home of anyone's: root's to use
    assert CliRunner().invoke(app, ["config", "set", "profile", "max"]).exit_code == 0 and ran != []


def test_a_data_folder_outside_the_home_changes_nothing(ran, with_sudo, monkeypatch, tmp_path):
    """The agents' settings are in the home all the same."""
    monkeypatch.setenv("LATET_DATA_DIR", str(tmp_path / "data"))
    result = CliRunner().invoke(app, ["global-install", "--yes"])
    assert (result.output, result.exit_code) == (_refusal(("global-install",)), 2)
    assert ran == [] and not (tmp_path / "data").exists()


@pytest.mark.parametrize("words", [["claude", "-p", "hi"], ["codex", "--help"], ["run", "claude"]])
def test_a_wrapper_with_sudo_starts_no_agent(ran, with_sudo, words):
    """Its own `--help` is the agent's, which would start it."""
    result = CliRunner().invoke(app, words)
    assert (result.output, result.exit_code) == (_refusal((words[0],)), 2)
    assert ran == []


@pytest.mark.parametrize(
    "words", [["--help"], ["global-install", "--help"], ["config", "--help"], ["config", "set", "-h"]]
)
def test_help_is_printed_with_sudo_too(with_sudo, words):
    result = CliRunner().invoke(app, words)
    assert result.exit_code == 0 and "Usage:" in result.output


def test_stop_asks_the_daemon_with_sudo_and_writes_nothing(with_sudo, monkeypatch):
    """A daemon an earlier `sudo` started is root's: only root can end it. With no token there, none is made."""
    asked: list[object] = []

    def accepts(request, timeout):
        asked.append(request)
        return io.BytesIO(b"{}")

    monkeypatch.setattr(daemon, "local_urlopen", accepts)
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(not asked))
    before = _tree()
    result = CliRunner().invoke(app, ["stop"])
    assert (result.output, result.exit_code) == ("Latet stopped.\n", 0)
    assert len(asked) == 1 and _tree() == before


@pytest.mark.parametrize("agent", ["generic", "claude"])
def test_env_answers_with_sudo_and_writes_nothing(with_sudo, agent):
    """A shell's profile evaluates what it prints: refused, it would set nothing, and the agents that shell starts would
    go to their provider without Latet."""
    before = _tree()
    result = CliRunner().invoke(app, ["env", "--shell", "bash", "--agent", agent])
    assert result.exit_code == 0 and "export ANTHROPIC_BASE_URL='http://127.0.0.1:" in result.output
    assert _tree() == before


def test_env_with_a_key_says_with_sudo_that_the_server_was_not_asked(with_sudo, monkeypatch, tmp_path):
    monkeypatch.setenv("LATET_SERVER_FINGERPRINT", "sha256:" + "a" * 64)
    monkeypatch.setattr("latet.server.connection.read_key", lambda path: "ltk_" + "b" * 40)
    monkeypatch.setattr("latet.server.tokens.route_key", lambda key: "route")
    words = ["env", "--shell", "bash", "--key-file", str(tmp_path / "key"), "--server", "https://latet.example.com"]
    said = " ".join(CliRunner().invoke(app, words).stderr.split())
    assert "The server was not asked whether this token has these addresses" in said and "not reached" not in said


def test_env_with_a_key_keeps_no_certificate_with_sudo(with_sudo, monkeypatch, tmp_path):
    """Asking the server would keep its certificate in the person's data folder: the addresses are made without."""
    from latet.server import client

    def kept(*args):
        raise AssertionError("the certificate would be kept")

    monkeypatch.setattr(client, "pin_certificate", kept)
    monkeypatch.setenv("LATET_SERVER_FINGERPRINT", "sha256:" + "a" * 64)
    monkeypatch.setattr("latet.server.connection.read_key", lambda path: "ltk_" + "b" * 40)
    monkeypatch.setattr("latet.server.tokens.route_key", lambda key: "route")
    words = ["env", "--shell", "bash", "--key-file", str(tmp_path / "key"), "--server", "https://latet.example.com"]
    result = CliRunner().invoke(app, words)
    assert result.exit_code == 0, result.output
    assert "https://latet.example.com/u/route" in result.output


def test_the_daemons_own_entry_refuses_with_sudo_before_its_log(with_sudo, monkeypatch, capsys):
    """What launchd, systemd or a person runs: no folder, no log, and an exit no service manager starts again."""
    monkeypatch.setattr("latet.cli.main.run_server", lambda **kwargs: None)
    monkeypatch.setattr(daemon, "configure_file_logging", lambda: (Path.home() / "logs").mkdir())
    before = _tree()
    with pytest.raises(SystemExit) as ended:
        daemon.main()
    assert ended.value.code == 0
    assert capsys.readouterr().err == "`latet-daemon` works in your own home: run it as yourself, without sudo.\n"
    assert _tree() == before


@pytest.fixture
def asked(monkeypatch):
    """The server's side of `latet server people list`: what would reach it, and what of the person's is read."""
    from latet.engine.reviewer import certificate as certificates
    from latet.server import client, connection

    seen: list[str] = []
    monkeypatch.setenv("LATET_SERVER_ADMIN_TOKEN", "latet_adm_" + "a" * 43)
    monkeypatch.delenv("LATET_SERVER_URL", raising=False)
    monkeypatch.delenv("LATET_SERVER_FINGERPRINT", raising=False)
    monkeypatch.setattr(connection, "load_connection", lambda *a, **k: seen.append("connection read"))
    monkeypatch.setattr(certificates, "load", lambda *a: seen.append("certificate read"))
    monkeypatch.setattr(certificates, "save", lambda *a: seen.append("certificate kept"))
    monkeypatch.setattr(certificates, "fetch", lambda url: seen.append("connected") or (_ for _ in ()).throw(OSError()))

    def request(self, *args, **kwargs):
        seen.append("connected")
        raise client.ServerError(0, "nothing answered")

    monkeypatch.setattr(client.ServerClient, "request", request)
    return seen


_THERE = "https://latet.example.com"
_PIN = ["--fingerprint", "sha256:" + "a" * 64]


@pytest.mark.parametrize("command", [["people", "list"], ["status"]], ids=["people", "status"])
@pytest.mark.parametrize(
    ("address", "pinned", "connected"),
    [(_THERE, _PIN, False), (_THERE, [], True), ("", [], True), ("", [], False)],
    ids=["a-fingerprint", "a-connection-that-may-hold-one", "the-connections-address", "no-address"],
)
def test_with_sudo_a_server_is_not_reached_with_what_is_kept_in_the_persons_home(
    with_sudo, asked, monkeypatch, address, pinned, connected, command
):
    """As root it would read the person's connection and certificates, and keep a new one that only root can change."""
    from latet.server.connection import connection_path

    monkeypatch.setenv("LATET_SERVER_URL", address)
    if connected:
        connection_path().parent.mkdir(parents=True, exist_ok=True)
        connection_path().write_text("url: https://latet.example.com\n")
    before = sorted(Path.home().rglob("*"))
    result = CliRunner().invoke(app, ["server", *pinned, *command])
    said = " ".join(result.output.replace("\N{BOX DRAWINGS LIGHT VERTICAL}", " ").split())
    assert result.exit_code == 2 and "`sudo -H`" in said and "as yourself" in said, result.output
    assert asked == [] and sorted(Path.home().rglob("*")) == before


def test_with_sudo_an_address_whose_certificate_the_system_trusts_is_reached_as_ever(with_sudo, asked, monkeypatch):
    monkeypatch.setenv("LATET_SERVER_URL", _THERE)
    result = CliRunner().invoke(app, ["server", "people", "list"])
    assert "connected" in asked and "sudo" not in result.output
    assert not {"connection read", "certificate read", "certificate kept"} & set(asked)


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_with_roots_own_home_a_server_is_reached_with_what_root_keeps_there(monkeypatch, asked, platform):
    """`sudo -H`: on macOS too, where root always refuses what is the person's."""
    monkeypatch.setenv("SUDO_UID", str(PERSON))
    for name in _NAMED:
        monkeypatch.delenv(name, raising=False)
    run_as(monkeypatch, ROOT, platform, {Path.home(): ROOT}, tom=Path.home() / "elsewhere")
    monkeypatch.setenv("LATET_SERVER_URL", _THERE)
    CliRunner().invoke(app, ["server", *_PIN, "people", "list"])
    assert asked == ["connection read", "certificate read", "connected"]
