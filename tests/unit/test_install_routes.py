"""`global-install` and `agents apply` keep a company's endpoint and go in front of it, for good; undoing
gives every address back, even after you edited the file since. The address is saved in config.yaml behind
the daemon only when no daemon answers: one that answers and refuses is left alone."""

import errno
import io
import json
import os
import stat
import urllib.error
from email.message import Message
from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

import latet.cli.admin  # noqa: F401 - registers the agents commands
from latet import wrappers
from latet.cli.main import app
from latet.config import load_config
from latet.doctor import checks
from latet.integrations import agents as agents_module
from latet.integrations.agents import ClaudeCode, ClaudeOptions, Codex, OpenCode
from latet.integrations.base import FileEdit, Record, RecordsUnavailable, load_records, save_records
from latet.integrations.notes import coded_message
from latet.integrations.routes import ROUTE_VARS
from latet.state.local import UNRECORDED_SETTINGS
from latet.storage.folders import private_folder_problem

LATET = "http://127.0.0.1:5283"
COMPANY = {"env": {"ANTHROPIC_BASE_URL": "https://llm.acme.com", "ANTHROPIC_AUTH_TOKEN": "company-key"}}
AZURE = (
    '# my providers\nmodel_provider = "azure"\n\n[model_providers.azure]\nname = "Azure"\n'
    'base_url = "https://acme.openai.azure.com/openai/v1"\nenv_key = "AZURE_OPENAI_API_KEY"\n'
)
REAL_DESTINATION_FOR = wrappers.destination_for  # `home` puts a daemon that is down in its place
REAL_CLAUDE_CLI = ClaudeCode._claude  # and a claude CLI of its own


@pytest.fixture
def home(tmp_path, monkeypatch):
    for var in ROUTE_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LATET_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("LATET_CONFIG", str(tmp_path / "config.yaml"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    # Private, as Claude Code's settings folder must be for Latet to read it (on macOS also unreadable by others).
    (tmp_path / "claude").mkdir(mode=0o700)
    (tmp_path / "codex").mkdir(mode=0o700)

    def claude_cli(self, *args):  # what `claude plugin install` does to settings.json
        if args[:2] == ("plugin", "install"):
            path = self.settings_path()
            data = json.loads(path.read_text("utf-8")) if path.exists() else {}
            data.setdefault("enabledPlugins", {})["latet@latet"] = True
            path.write_text(json.dumps(data, indent=2), "utf-8")
        return {"outcome": "ok"}

    monkeypatch.setattr(ClaudeCode, "_claude", claude_cli)
    monkeypatch.setattr("latet.integrations.routes.MANAGED_SETTINGS", (tmp_path / "managed.json",))
    # A Codex that reads config.toml, signed in with an API key: the one installed on this computer is never asked.
    monkeypatch.setattr(wrappers, "codex_version", lambda exe="codex": (0, 161, 0))
    monkeypatch.setattr(wrappers, "codex_uses_chatgpt", lambda exe="codex": False)

    def daemon_down(url, agent, config=None):
        raise wrappers.DaemonError("the daemon did not answer")

    monkeypatch.setattr(wrappers, "destination_for", daemon_down)  # destinations go straight to config.yaml
    return tmp_path


def _settings(home: Path) -> dict:
    return json.loads((home / "claude" / "settings.json").read_text("utf-8"))


def _private_settings(home: Path) -> None:
    """Claude Code's settings.json its user's alone, as the doctor reads no other on Linux and macOS: Claude Code
    writes it 0644, and the person makes it private (no change on Windows, where its access list is checked)."""
    (home / "claude" / "settings.json").chmod(0o600)


def test_the_settings_that_hold_the_bridge_token_are_yours_alone_once_applied(home):
    """The local bridge token opens the daemon's engine (a value restored from the vault): Claude Code writes its
    settings.json 0644, so where Latet puts the token there the file becomes the person's alone, on this computer as
    on a connected one."""
    settings = home / "claude" / "settings.json"
    settings.write_text(json.dumps({"model": "opus"}), "utf-8")
    if os.name != "nt":
        settings.chmod(0o644)
    else:  # what 0644 is on Windows: the computer's users may read it
        from .test_eop_computer_namespace import _icacls

        _icacls(settings, "/grant", "*S-1-5-32-545:R")
        assert private_folder_problem(settings) is not None
    ClaudeCode().apply(ClaudeOptions(), load_config())
    assert _settings(home)["env"].get("LATET_BRIDGE_TOKEN")
    if os.name != "nt":
        assert stat.S_IMODE(settings.stat().st_mode) == 0o600
    else:
        assert private_folder_problem(settings) is None


def test_a_company_gateway_stays_behind_latet_for_good(home):
    original = json.dumps(COMPANY, indent=4) + "\n"
    (home / "claude" / "settings.json").write_text(original, "utf-8")
    ClaudeCode().apply(ClaudeOptions(), load_config())
    env = _settings(home)["env"]
    assert env["ANTHROPIC_BASE_URL"] == f"{LATET}/llm-acme-com" and env["ANTHROPIC_AUTH_TOKEN"] == "company-key"
    assert [(d.name, d.url, d.agent) for d in load_config().upstreams] == [
        ("llm-acme-com", "https://llm.acme.com", "claude")
    ]
    assert ClaudeCode().status() == "applied"
    assert ClaudeCode().revert() == "restored"
    assert (home / "claude" / "settings.json").read_text("utf-8") == original


def test_undoing_after_your_edits_gives_the_company_address_back(home):
    (home / "claude" / "settings.json").write_text(json.dumps(COMPANY), "utf-8")
    ClaudeCode().apply(ClaudeOptions(), load_config())
    edited = _settings(home)
    edited["model"] = "opus"
    (home / "claude" / "settings.json").write_text(json.dumps(edited), "utf-8")
    ClaudeCode().revert()
    after = _settings(home)
    assert after["model"] == "opus" and after["env"] == COMPANY["env"]


def test_an_older_install_is_undone_from_its_backup(home):
    settings = home / "claude" / "settings.json"
    saved = home / "backup-settings.json"
    saved.write_text(json.dumps(COMPANY), "utf-8")
    settings.write_text(json.dumps({"env": {"ANTHROPIC_BASE_URL": f"{LATET}/anthropic"}, "model": "opus"}), "utf-8")
    edit = FileEdit(str(settings), str(saved), "before", "not-the-current-file")
    save_records({"claude": Record("claude", 0.0, [edit], {"env": ["ANTHROPIC_BASE_URL"]})})
    ClaudeCode().revert()
    assert _settings(home)["env"]["ANTHROPIC_BASE_URL"] == "https://llm.acme.com"


def test_the_summary_reads_past_latet_own_values(home):
    (home / "claude" / "settings.json").write_text(json.dumps(COMPANY), "utf-8")
    ClaudeCode().apply(ClaudeOptions(), load_config())
    route = ClaudeCode().route(load_config())
    assert route.kind == "gateway" and "llm.acme.com" in route.summary


def test_codex_on_azure_for_good_and_back(home):
    config_toml = home / "codex" / "config.toml"
    config_toml.write_text(AZURE, "utf-8")
    assert Codex().status() == "not applied"
    Codex().apply(load_config(), chatgpt=False)
    text = config_toml.read_text("utf-8")
    assert f'base_url = "{LATET}/azure-acme"' in text and "# my providers" in text
    assert f'openai_base_url = "{LATET}/openai/v1"' in text and Codex().status() == "applied"
    Codex().revert()
    assert config_toml.read_text("utf-8") == AZURE


def test_codex_undone_after_your_edits_gives_azure_back(home):
    config_toml = home / "codex" / "config.toml"
    config_toml.write_text(AZURE, "utf-8")
    Codex().apply(load_config(), chatgpt=False)
    config_toml.write_text(config_toml.read_text("utf-8") + '\nmodel = "gpt-5.1"\n', "utf-8")
    Codex().revert()
    text = config_toml.read_text("utf-8")
    assert 'base_url = "https://acme.openai.azure.com/openai/v1"' in text and 'model = "gpt-5.1"' in text
    assert "openai_base_url" not in text


def test_a_profile_s_provider_is_changed_where_it_is_written(home):
    (home / "codex" / "config.toml").write_text("", "utf-8")
    work = '[model_providers.acme]\nname = "Acme"\nbase_url = "https://gw.acme.com/v1"\n'
    (home / "codex" / "work.config.toml").write_text(work, "utf-8")
    Codex().apply(load_config(), chatgpt=False)
    assert f'base_url = "{LATET}/gw-acme-com"' in (home / "codex" / "work.config.toml").read_text("utf-8")
    Codex().revert()
    assert (home / "codex" / "work.config.toml").read_text("utf-8") == work


OPENCODE = '{\n  // my OpenCode setup\n  "model": "openrouter/qwen/qwen3.8-flash",\n}\n'


def _no_space(*args, **kwargs):
    raise OSError(errno.ENOSPC, "No space left on device")


@pytest.mark.parametrize("agent", ["claude", "codex", "opencode"])
def test_an_apply_whose_undo_cannot_be_recorded_changes_none_of_the_agent_s_files(home, monkeypatch, agent):
    """The undo is recorded before what it undoes: written after, a record that could not be saved (a full disk, a
    records folder refused) would leave Latet's address in the agent's files with nothing that takes it out."""
    path, text = {
        "claude": (home / "claude" / "settings.json", json.dumps(COMPANY)),
        "codex": (home / "codex" / "config.toml", AZURE),
        "opencode": (OpenCode().config_path(), OPENCODE),
    }[agent]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, "utf-8")
    before = path.read_bytes()
    ran: list[tuple[str, ...]] = []
    monkeypatch.setattr(ClaudeCode, "_claude", lambda self, *args: ran.append(args) or {"outcome": "ok"})
    monkeypatch.setattr(agents_module, "save_records", _no_space)
    with pytest.raises(OSError, match="No space left"):
        {"claude": ClaudeCode(), "codex": Codex(), "opencode": OpenCode()}[agent].apply(config=load_config())
    assert path.read_bytes() == before and ran == []  # nor Claude Code's plugin installed


def test_an_apply_that_fails_on_its_second_file_leaves_an_undo_that_removes_latet_s_address(home):
    config_toml, work = home / "codex" / "config.toml", home / "codex" / "work.config.toml"
    config_toml.write_text('model = "gpt-5"\n', "utf-8")
    profile = '[model_providers.acme]\nname = "Acme"\nbase_url = "https://gw.acme.com/v1"\n'
    work.write_text(profile, "utf-8")
    work.chmod(stat.S_IREAD)  # its second file cannot be written
    try:
        with pytest.raises(PermissionError):
            Codex().apply(load_config(), chatgpt=False)
        assert f'openai_base_url = "{LATET}/openai/v1"' in config_toml.read_text("utf-8")  # the first one was
        Codex().revert()
    finally:
        work.chmod(stat.S_IREAD | stat.S_IWRITE)
    assert config_toml.read_text("utf-8") == 'model = "gpt-5"\n' and work.read_text("utf-8") == profile
    assert "codex" not in load_records()


def test_a_claude_code_apply_cut_short_after_its_plugin_leaves_an_undo_that_removes_the_plugin(home, monkeypatch):
    settings = home / "claude" / "settings.json"
    settings.write_text(json.dumps(COMPANY), "utf-8")
    ran: list[tuple[str, ...]] = []
    installs = ClaudeCode._claude  # the fixture's, which writes the plugin in settings.json as the claude CLI does
    monkeypatch.setattr(ClaudeCode, "_claude", lambda self, *args: ran.append(args) or installs(self, *args))
    with monkeypatch.context() as full:
        full.setattr(agents_module, "write_atomic", _no_space)  # the disk full when the env block is written
        with pytest.raises(OSError, match="No space left"):
            ClaudeCode().apply(ClaudeOptions(), load_config())
    assert ("plugin", "install", "latet@latet") in ran
    monkeypatch.setattr("shutil.which", lambda name, *args, **kwargs: f"/usr/bin/{name}")  # the claude CLI there
    ClaudeCode().revert()
    assert ("plugin", "uninstall", "latet@latet") in ran and ("plugin", "marketplace", "remove", "latet") in ran
    assert _settings(home) == COMPANY and "claude" not in load_records()


def test_the_undo_of_a_claude_code_apply_cut_short_before_its_plugin_leaves_settings_json_as_it_is(home, monkeypatch):
    settings = home / "claude" / "settings.json"
    settings.write_text(json.dumps(COMPANY), "utf-8")  # on one line, as Claude Code never writes it
    before = settings.read_bytes()
    monkeypatch.setattr(ClaudeCode, "_claude", _no_space)  # the claude CLI fails at its first step
    with pytest.raises(OSError, match="No space left"):
        ClaudeCode().apply(ClaudeOptions(), load_config())
    monkeypatch.setattr(ClaudeCode, "_claude", lambda self, *args: {"outcome": "ok"})
    monkeypatch.setattr("shutil.which", lambda name, *args, **kwargs: f"/usr/bin/{name}")
    ClaudeCode().revert()
    assert settings.read_bytes() == before and "claude" not in load_records()


def test_agents_apply_says_a_file_it_cannot_write_in_a_sentence(home):
    (home / "codex" / "config.toml").write_text('model = "gpt-5"\n', "utf-8")
    work = home / "codex" / "work.config.toml"
    work.write_text('[model_providers.acme]\nname = "Acme"\nbase_url = "https://gw.acme.com/v1"\n', "utf-8")
    work.chmod(stat.S_IREAD)
    try:
        result = CliRunner().invoke(app, ["agents", "apply", "codex"])
    finally:
        work.chmod(stat.S_IREAD | stat.S_IWRITE)
    assert result.exit_code == 1 and isinstance(result.exception, SystemExit)  # no traceback
    said = " ".join(result.output.split())
    assert "Codex: not applied (PermissionError (Permission denied)" in said and str(work) in said
    assert "`latet agents revert codex` undoes what it changed" in said


def test_agents_apply_names_the_file_a_refused_temporary_file_was_to_become(home, monkeypatch):
    (home / "codex" / "config.toml").write_text('model = "gpt-5"\n', "utf-8")
    data, opened = home / "data", os.open

    def folder_refused(path, flags, *args, **kwargs):  # Latet's data folder takes no new file
        if flags & os.O_CREAT and Path(path).parent == data:
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(path))
        return opened(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", folder_refused)
    result = CliRunner().invoke(app, ["agents", "apply", "codex"])
    said = " ".join(result.output.split())
    assert result.exit_code == 1 and f"(PermissionError (Permission denied): {data / 'integrations.json'})" in said
    assert ".tmp" not in said  # gone once the write failed


def test_agents_apply_names_the_claude_cli_it_cannot_find(home, monkeypatch):
    (home / "claude" / "settings.json").write_text(json.dumps(COMPANY), "utf-8")
    monkeypatch.setattr(ClaudeCode, "_claude", REAL_CLAUDE_CLI)
    monkeypatch.setattr("shutil.which", lambda name, *args, **kwargs: None)
    result = CliRunner().invoke(app, ["agents", "apply", "claude"])
    said = " ".join(result.output.split())
    assert result.exit_code == 1
    assert "Claude Code: not applied (FileNotFoundError (No such file or directory): claude)" in said


def _plugin_refused(monkeypatch) -> None:
    """A claude CLI that answers, and does not install Latet's plugin, in words of its own."""

    def refused(self, *args):
        if args[:2] == ("plugin", "install"):
            return {"outcome": "error", "message": "marketplace of anna.bianchi not trusted"}
        return {"outcome": "ok"}

    monkeypatch.setattr(ClaudeCode, "_claude", refused)


def test_agents_apply_goes_on_past_an_agent_that_fails_and_ends_with_exit_code_1(home, monkeypatch):
    _plugin_refused(monkeypatch)
    result = CliRunner().invoke(app, ["agents", "apply", "claude", "codex"])
    assert result.exit_code == 1 and isinstance(result.exception, SystemExit)  # no traceback
    said = " ".join(result.output.split())
    assert (
        "Claude Code: not applied (claude plugin install failed: `claude plugin install latet@latet` says why)" in said
    )
    assert "`latet agents revert claude` undoes what it changed" in said and "anna" not in said
    assert "Codex: applied" in said and Codex().status() == "applied"


def test_agents_apply_that_leaves_an_agent_as_it_is_did_not_fail(home, monkeypatch):
    monkeypatch.setattr(wrappers, "codex_version", lambda exe="codex": (0, 110, 0))  # one that reads no openai_base_url
    result = CliRunner().invoke(app, ["agents", "apply", "codex"])
    assert result.exit_code == 0 and "Codex: left as it is (Codex 0.110.0 ignores openai_base_url" in result.output


@pytest.mark.parametrize("already", [False, True])
def test_a_settings_json_that_is_not_json_is_named_and_nothing_is_changed(home, monkeypatch, already):
    settings = home / "claude" / "settings.json"
    if already:
        ClaudeCode().apply()
    settings.write_text('{"env": {"A": "sk-mine"', "utf-8")
    before = load_records()
    monkeypatch.setattr(ClaudeCode, "_claude", lambda *args: pytest.fail("the plugin was touched"))
    result = CliRunner().invoke(app, ["agents", "apply", "claude"])
    assert result.exit_code == 1 and isinstance(result.exception, SystemExit)
    assert f"Claude Code: not applied ({settings} is not valid JSON: correct it)" in result.output
    assert "sk-mine" not in result.output and settings.read_text("utf-8") == '{"env": {"A": "sk-mine"'
    assert load_records() == before


def test_a_settings_json_the_claude_cli_leaves_broken_is_named_too(home, monkeypatch):
    settings = home / "claude" / "settings.json"

    def broken(self, *args):
        settings.write_text("{bad", "utf-8")
        return {"outcome": "ok"}

    monkeypatch.setattr(ClaudeCode, "_claude", broken)
    result = CliRunner().invoke(app, ["agents", "apply", "claude"])
    assert result.exit_code == 1 and f"({settings} is not valid JSON: correct it)" in result.output


@pytest.mark.parametrize("command", [["agents", "revert"], ["global-uninstall"]], ids=["revert", "uninstall"])
def test_an_undo_over_a_settings_json_that_is_not_json_names_it_and_undoes_the_rest(home, monkeypatch, command):
    from latet.service import autostart, daemon

    did: list[str] = []
    monkeypatch.setattr("latet.cli.agent.agent_name", lambda strict=False: None)  # a person's terminal
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}" if name == "claude" else None)
    monkeypatch.setattr(autostart, "uninstall", lambda: did.append("autostart") or "removed")
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(True))
    monkeypatch.setattr(daemon, "stop", lambda timeout=10.0: did.append("daemon") or daemon.Stopped(True))
    monkeypatch.setattr("latet.cli.admin._offer_to_unreserve", lambda: None)
    settings = home / "claude" / "settings.json"
    settings.write_text(json.dumps(COMPANY), "utf-8")
    ClaudeCode().apply()
    Codex().apply()
    routed = settings.read_text("utf-8")
    settings.write_text(routed + "sk-mine,", "utf-8")
    with monkeypatch.context() as broken:
        broken.setattr(ClaudeCode, "_claude", lambda *args: pytest.fail("the plugin was touched"))
        result = CliRunner().invoke(app, command)
    assert result.exit_code == 1 and isinstance(result.exception, SystemExit)  # no traceback
    assert (
        f"Claude Code: not undone ({settings} is not valid JSON: correct it); "
        "`latet agents revert claude` then undoes it\n"
    ) in result.output
    assert "sk-mine" not in result.output and settings.read_text("utf-8") == routed + "sk-mine,"
    assert "claude" in load_records() and "codex" not in load_records() and Codex().status() == "not applied"
    assert did == (["autostart", "daemon"] if command == ["global-uninstall"] else [])
    settings.write_text(routed.replace("{", '{"mine": 1,', 1), "utf-8")  # corrected, with an edit of the person's
    again = CliRunner().invoke(app, ["agents", "revert", "claude"])
    assert again.exit_code == 0 and "Claude Code: edited since: removed Latet settings only" in again.output
    assert json.loads(settings.read_text("utf-8")) == {"mine": 1, **COMPANY} and load_records() == {}


def test_an_undo_over_an_emptied_settings_json_leaves_it_empty(home):
    ClaudeCode().apply()
    settings = home / "claude" / "settings.json"
    settings.write_text("\n", "utf-8")
    assert ClaudeCode().revert() == "edited since: removed Latet settings only"
    assert settings.read_text("utf-8") == "\n" and load_records() == {}


@pytest.fixture
def installing(home, monkeypatch):
    """A computer with Claude Code and Codex, for `latet global-install`, and what it did beside them, in order."""
    from latet.service import autostart, daemon, ports

    did: list[str] = []
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}" if name in ("claude", "codex") else None)
    monkeypatch.setattr(agents_module, "_version", lambda exe: "1.0")
    monkeypatch.setattr(ports, "probe", lambda port: ports.PortState(port, True, "free"))
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(False, port=port or 5283))
    monkeypatch.setattr(daemon, "start", lambda: did.append("daemon") or daemon.Status(True, "1", port=5283))
    monkeypatch.setattr(autostart, "install", lambda: did.append("autostart") or autostart.Installed("at login"))
    monkeypatch.setattr("latet.cli.main.dashboard", lambda: did.append("dashboard"))
    return did


def test_global_install_goes_on_past_an_agent_that_fails_and_lists_it_at_the_end(home, installing, monkeypatch):
    settings = home / "claude" / "settings.json"
    settings.write_text(json.dumps(COMPANY), "utf-8")

    def refused(path, *args, **kwargs):  # settings.json takes no change
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(path))

    monkeypatch.setattr(agents_module, "write_atomic", refused)
    result = CliRunner().invoke(app, ["global-install", "--yes", "--no-ner", "--port", "6799", "--dashboard"])
    assert result.exit_code == 1 and isinstance(result.exception, SystemExit)
    assert installing == ["autostart", "daemon", "dashboard"]  # the other steps, all of them
    assert "Codex: done" in result.output and Codex().status() == "applied" and load_config().port == 6799
    why = f"PermissionError (Permission denied): {settings}"
    assert f"Claude Code: not applied ({why})\n" in result.output  # when it happened
    assert result.output.endswith(
        f"Not applied:\n  Claude Code: {why}\n"
        "Until it is applied, it may go to its provider without Latet.\n"
        "`latet agents apply claude` tries again; `latet agents revert claude` undoes what it changed.\n"
    )


@pytest.mark.parametrize("failing", [True, False])
def test_a_daemon_that_cannot_start_hides_no_agent_that_was_not_applied(home, installing, monkeypatch, failing):
    """A folder of root's stops the daemon after the agents were tried: which of them may go without Latet is said all
    the same, and then why the daemon did not start."""
    from latet.service import daemon

    error = OSError("the folder logs is root's")

    def no_folder():
        raise error

    if failing:
        _plugin_refused(monkeypatch)
    monkeypatch.setattr(daemon, "start", no_folder)
    result = CliRunner().invoke(app, ["global-install", "--yes", "--no-ner"])
    assert result.exit_code == 1 and result.exception is error  # worded, with what gives the folder back, past here
    assert ("Not applied:\n  Claude Code: claude plugin install failed" in result.output) is failing
    assert ("`latet agents apply claude` tries again" in result.output) is failing


@pytest.mark.parametrize(
    ("old_port", "said"),
    [
        ("in use by another account's Latet", "which is in use by another account's Latet: do not use it until"),
        ("free", "where its requests fail until"),
    ],
    ids=["another-accounts", "free"],
)
def test_global_install_lists_an_agent_that_could_not_follow_to_a_new_port(
    home, installing, monkeypatch, old_port, said
):
    first = CliRunner().invoke(app, ["global-install", "--yes", "--no-ner", "--agents", "claude,codex"])
    assert first.exit_code == 0 and "Not applied" not in first.output, first.output
    _plugin_refused(monkeypatch)
    from latet.service import ports

    state = ports.PortState(5283, old_port == "free", old_port)
    monkeypatch.setattr(ports, "probe", lambda port: state if port == 5283 else ports.PortState(port, True, "free"))
    moved = CliRunner().invoke(app, ["global-install", "--yes", "--no-ner", "--agents", "codex", "--port", "6799"])
    assert moved.exit_code == 1 and "Codex: done" in moved.output
    assert "`latet agents apply claude` tries again" in moved.output.splitlines()[-1]
    assert moved.output.count("Claude Code: not applied (") == 1
    assert (
        f"Claude Code still goes to port 5283, {said} it is applied.\n" in moved.output
        and "its provider" not in moved.output
    )
    assert ":5283" in (home / "claude" / "settings.json").read_text("utf-8")


def test_global_install_says_records_it_cannot_read_where_the_port_moves_and_goes_on(home, installing, monkeypatch):
    def unread(skip):
        raise RecordsUnavailable("Integration records unavailable (invalid manifest).")

    monkeypatch.setattr("latet.cli.admin._applied_before", unread)
    moved = CliRunner().invoke(app, ["global-install", "--yes", "--no-ner", "--port", "6799"])
    assert moved.exit_code == 1 and isinstance(moved.exception, SystemExit)
    assert installing == ["autostart", "daemon"] and "Codex: done" in moved.output  # the other steps, all of them
    said = " ".join(moved.stderr.split())
    assert "Integration records unavailable (invalid manifest)." in said and "port 5283" in said
    assert "`latet agents apply`" in said and "Not applied:" not in said


def test_global_install_and_agents_refresh_name_the_chown_that_gives_back_what_root_left(home, installing, monkeypatch):
    back = "/home/tom/x is root's, as an earlier `sudo` may have left it; `sudo chown -h tom /home/tom/x` gives it back"
    assert CliRunner().invoke(app, ["global-install", "--yes", "--no-ner"]).exit_code == 0

    def refused(self, *args):
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), "/home/tom/x")

    monkeypatch.setattr(Codex, "apply", refused)
    monkeypatch.setattr("latet.sudo.left_by_root", lambda path: back)
    listed = CliRunner().invoke(app, ["global-install", "--yes", "--no-ner"]).output.partition("Not applied:")[2]
    assert f"/home/tom/x. {back}.\n" in listed
    refreshed = CliRunner().invoke(app, ["agents", "refresh"])
    assert refreshed.exit_code == 1 and f"`latet agents apply codex`. {back}.\n" in refreshed.output


def test_global_install_tries_an_agent_once_where_the_port_moves_too(home, installing, monkeypatch):
    assert CliRunner().invoke(app, ["global-install", "--yes", "--no-ner"]).exit_code == 0
    _plugin_refused(monkeypatch)
    moved = CliRunner().invoke(app, ["global-install", "--yes", "--no-ner", "--port", "6799"])
    assert moved.exit_code == 1 and moved.output.count("Claude Code: not applied (") == 1
    assert moved.output.count("  Claude Code: claude plugin install failed") == 1


@pytest.mark.parametrize(
    ("opencode_text", "said"),
    [
        (  # a gateway of its own, which Latet would go around
            '{"provider": {"openai": {"options": {"baseURL": "https://gw.acme.com/v1"}}}}\n',
            "provider.openai.options.baseURL in OpenCode's opencode.jsonc sends to gw.acme.com",
        ),
        ('{"provider": {"openai": }}\n', "OpenCode's opencode.jsonc cannot be read ("),  # a mistake left by a hand edit
    ],
    ids=["its-own-gateway", "unreadable"],
)
def test_global_install_says_what_stays_and_what_is_left_alone(home, monkeypatch, opencode_text, said):
    (home / "claude" / "settings.json").write_text(json.dumps(COMPANY), "utf-8")
    opencode = OpenCode().config_path()
    opencode.parent.mkdir(parents=True)
    opencode.write_text(opencode_text, "utf-8")
    monkeypatch.setattr(
        "shutil.which", lambda name: f"/usr/bin/{name}" if name in ("claude", "codex", "opencode") else None
    )
    monkeypatch.setattr(agents_module, "_version", lambda exe: "1.0")
    monkeypatch.setattr(wrappers, "codex_version", lambda exe="codex": (0, 161, 0))
    monkeypatch.setattr(wrappers, "codex_uses_chatgpt", lambda exe="codex": False)
    from latet.service import autostart, daemon, ports

    # The port below is free whatever this computer holds: Windows reserves ranges of its own for a while.
    monkeypatch.setattr(ports, "probe", lambda port: ports.PortState(port, True, "free"))
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(False, port=port or 5283))
    monkeypatch.setattr(daemon, "start", lambda: daemon.Status(False, port=5283, said="its key is not read"))
    monkeypatch.setattr(autostart, "install", lambda: None)
    monkeypatch.setenv("CLAUDE_CODE_USE_MANTLE", "1")  # Claude Code: one Latet cannot stand in front of
    result = CliRunner().invoke(app, ["global-install", "--yes", "--no-autostart", "--no-ner", "--port", "6799"])
    assert result.exit_code == 0, result.output
    assert "left as it is" in result.output and "Mantle" in result.output
    assert "NOT running on 127.0.0.1:5283\nLatet did not start: its key is not read.\n" in result.output
    plan = " ".join(result.output.split("`latet global-uninstall` takes all of it away")[0].split())
    assert f"left as it is: {said}" in plan and opencode.read_text("utf-8") == opencode_text
    assert "claude" not in load_records() and "codex" in load_records() and "opencode" not in load_records()


def test_a_codex_that_ignores_config_toml_is_left_as_it_is(home, monkeypatch):
    config_toml = home / "codex" / "config.toml"
    config_toml.write_text(AZURE, "utf-8")
    monkeypatch.setattr(wrappers, "codex_version", lambda exe="codex": (0, 110, 0))
    with pytest.raises(agents_module.RouteProblem) as refused:
        Codex().apply(load_config(), chatgpt=False)
    said = str(refused.value)
    assert said.startswith("Codex 0.110.0 ignores openai_base_url in config.toml: update it")
    assert "`npm i -g @openai/codex`" in said and "`latet codex`" in said
    assert config_toml.read_text("utf-8") == AZURE and "codex" not in load_records()
    assert load_config().upstreams == []  # no destination for a route it would not take


def test_a_codex_whose_version_cannot_be_read_is_left_as_it_is(home, monkeypatch):
    config_toml = home / "codex" / "config.toml"
    config_toml.write_text(AZURE, "utf-8")
    monkeypatch.setattr("shutil.which", lambda name, *args, **kwargs: f"/usr/bin/{name}")
    monkeypatch.setattr(wrappers, "codex_version", lambda exe="codex": None)  # `codex --version` failed
    with pytest.raises(agents_module.RouteProblem) as refused:
        Codex().apply(load_config(), chatgpt=False)
    said = str(refused.value)
    assert said.startswith("`codex --version` gave no version, and a Codex older than 0.115 ignores openai_base_url")
    assert "check that `codex --version` works" in said and "`npm i -g @openai/codex`" in said
    assert config_toml.read_text("utf-8") == AZURE and "codex" not in load_records()
    assert load_config().upstreams == []  # no destination for a route it may not take


@pytest.mark.parametrize(
    ("version", "said"),
    [
        ((0, 110, 0), "Codex older than 0.115 ignores openai_base_url: update it (`npm i -g @openai/codex`)."),
        (
            None,
            "`codex --version` gave no version, and a Codex older than 0.115 ignores openai_base_url: check that "
            "`codex --version` works, or update Codex (`npm i -g @openai/codex`).",
        ),
    ],
    ids=["older", "cannot-be-read"],
)
def test_the_doctor_warns_about_a_codex_that_may_ignore_config_toml(home, monkeypatch, version, said):
    # `agents apply`, `global-install` and `latet codex` treat a Codex whose version cannot be read as one that may be
    # older than 0.115: the doctor warns about it too, as it does about an older one.
    monkeypatch.setattr("shutil.which", lambda name, *args, **kwargs: f"/usr/bin/{name}" if name == "codex" else None)
    monkeypatch.setattr(agents_module, "_version", lambda exe: None)
    monkeypatch.setattr(wrappers, "codex_version", lambda exe="codex": version)
    monkeypatch.setattr(wrappers, "codex_uses_chatgpt", lambda exe="codex": False)
    monkeypatch.setattr(
        ClaudeCode, "detect", lambda self: agents_module.AgentInfo("claude", "Claude Code", False, None)
    )
    warned = [c for c in checks.check_agents() if c.title == "Codex" and "0.115" in c.detail]
    assert [(c.status, c.detail) for c in warned] == [(checks.WARN, said)]


_UPDATE = "npm i -g @openai/codex"


@pytest.mark.parametrize(
    ("version", "code", "params"),
    [
        ((0, 110, 0), "codex-outdated", {"version": "0.115", "command": _UPDATE}),
        (None, "codex-version-unknown", {"check": "codex --version", "version": "0.115", "command": _UPDATE}),
    ],
    ids=["older", "cannot-be-read"],
)
def test_the_note_on_a_codex_that_may_ignore_config_toml_has_its_code_for_the_dashboard(
    home, tmp_path, monkeypatch, version, code, params
):
    """The dashboard words the note in the reader's language from its code and parameters; its English is the doctor's
    (the test above), unchanged."""
    monkeypatch.setattr("shutil.which", lambda name, *args, **kwargs: f"/usr/bin/{name}" if name == "codex" else None)
    monkeypatch.setattr(agents_module, "_version", lambda exe: None)
    monkeypatch.setattr(wrappers, "codex_version", lambda exe="codex": version)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))  # no Codex Desktop
    [note] = Codex().detect().notes
    assert (getattr(note, "code", None), getattr(note, "params", None)) == (code, params)


def test_codex_s_files_are_still_written_for_good_when_no_codex_is_installed(home, monkeypatch):
    config_toml = home / "codex" / "config.toml"
    config_toml.write_text(AZURE, "utf-8")
    monkeypatch.setattr("shutil.which", lambda name, *args, **kwargs: None)  # Codex Desktop reads the same file
    monkeypatch.setattr(wrappers, "codex_version", lambda exe="codex": None)
    Codex().apply(load_config(), chatgpt=False)
    assert f'openai_base_url = "{LATET}/openai/v1"' in config_toml.read_text("utf-8") and "codex" in load_records()


def test_agents_apply_and_global_install_say_a_codex_that_ignores_config_toml_is_left_as_it_is(home, monkeypatch):
    config_toml = home / "codex" / "config.toml"
    config_toml.write_text(AZURE, "utf-8")
    monkeypatch.setattr("shutil.which", lambda name, *args, **kwargs: f"/usr/bin/{name}" if name == "codex" else None)
    monkeypatch.setattr(agents_module, "_version", lambda exe: "codex-cli 0.110.0")
    monkeypatch.setattr(wrappers, "codex_version", lambda exe="codex": (0, 110, 0))
    monkeypatch.setattr(wrappers, "codex_uses_chatgpt", lambda exe="codex": False)
    from latet.service import autostart, daemon, ports

    # The port below is free whatever this computer holds: Windows reserves ranges of its own for a while.
    monkeypatch.setattr(ports, "probe", lambda port: ports.PortState(port, True, "free"))
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(False, port=port or 5283))
    monkeypatch.setattr(daemon, "start", lambda: daemon.Status(False, port=5283))
    monkeypatch.setattr(autostart, "install", lambda: None)
    applied = CliRunner().invoke(app, ["agents", "apply", "codex"])
    assert applied.exit_code == 0, applied.output
    assert "Codex: left as it is (Codex 0.110.0 ignores openai_base_url in config.toml" in applied.output
    installed = CliRunner().invoke(app, ["global-install", "--yes", "--no-autostart", "--no-ner", "--port", "6799"])
    assert installed.exit_code == 0, installed.output
    assert "left as it is: Codex 0.110.0 ignores openai_base_url in config.toml" in installed.output
    assert "Codex: done" not in installed.output  # what it plans is what it does
    assert config_toml.read_text("utf-8") == AZURE and "codex" not in load_records()


def test_the_doctor_reads_each_agent_s_route(home, monkeypatch):
    (home / "claude" / "settings.json").write_text(json.dumps(COMPANY), "utf-8")
    ClaudeCode().apply(ClaudeOptions(), load_config())
    _private_settings(home)
    monkeypatch.setattr(ClaudeCode, "detect", lambda self: agents_module.AgentInfo("claude", "Claude Code", True, "1"))
    monkeypatch.setattr(Codex, "detect", lambda self: agents_module.AgentInfo("codex", "Codex", False, None))
    found = {c.title: c for c in checks.check_agents()}
    assert "llm.acme.com" in found["Claude Code route"].detail
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://other.acme.com")
    differs = [c for c in checks.check_agents() if "your shell" in c.detail]
    assert differs and differs[0].status == checks.WARN


@pytest.mark.parametrize(
    ("shell", "var"),
    [
        ({"ANTHROPIC_BASE_URL": "https://llm.example.com"}, "ANTHROPIC_BASE_URL"),
        (
            {"CLAUDE_CODE_USE_BEDROCK": "1", "ANTHROPIC_BEDROCK_BASE_URL": "https://llm.example.com"},
            "ANTHROPIC_BEDROCK_BASE_URL",
        ),
        (
            {"CLAUDE_CODE_USE_VERTEX": "1", "ANTHROPIC_VERTEX_BASE_URL": "https://llm.example.com"},
            "ANTHROPIC_VERTEX_BASE_URL",
        ),
        (
            {"CLAUDE_CODE_USE_FOUNDRY": "1", "ANTHROPIC_FOUNDRY_BASE_URL": "https://llm.example.com"},
            "ANTHROPIC_FOUNDRY_BASE_URL",
        ),
    ],
    ids=["gateway", "bedrock", "vertex", "foundry"],
)
def test_the_doctor_does_not_warn_about_a_shell_address_latet_already_stands_in_front_of(home, monkeypatch, shell, var):
    for name, value in shell.items():
        monkeypatch.setenv(name, value)
    ClaudeCode().apply(ClaudeOptions(), load_config())  # no settings.json: the company's address is only in the shell
    assert _settings(home)["env"][var] == f"{LATET}/llm-example-com"
    _private_settings(home)
    monkeypatch.setattr(ClaudeCode, "detect", lambda self: agents_module.AgentInfo("claude", "Claude Code", True, "1"))
    monkeypatch.setattr(Codex, "detect", lambda self: agents_module.AgentInfo("codex", "Codex", False, None))
    assert not [c for c in checks.check_agents() if "your shell" in c.detail]  # it put its own there, on purpose
    monkeypatch.setenv(var, "https://other.example.com")  # a shell that changed since is still said
    changed = [c for c in checks.check_agents() if "now say" in c.detail]
    assert changed and changed[0].status == checks.WARN


def test_the_doctor_still_warns_when_the_settings_were_changed_since_the_install(home, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://llm.example.com")
    ClaudeCode().apply(ClaudeOptions(), load_config())
    edited = _settings(home)
    edited["env"]["ANTHROPIC_BASE_URL"] = "https://mine.example.com"  # no longer what Latet wrote
    (home / "claude" / "settings.json").write_text(json.dumps(edited), "utf-8")
    _private_settings(home)
    monkeypatch.setattr(ClaudeCode, "detect", lambda self: agents_module.AgentInfo("claude", "Claude Code", True, "1"))
    monkeypatch.setattr(Codex, "detect", lambda self: agents_module.AgentInfo("codex", "Codex", False, None))
    differs = [c for c in checks.check_agents() if "your shell" in c.detail]
    assert differs and differs[0].status == checks.WARN


def test_the_doctor_says_when_the_aws_cli_is_missing(home, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    monkeypatch.setenv("AWS_PROFILE", "work")
    ClaudeCode().apply(ClaudeOptions(), load_config())
    _private_settings(home)
    monkeypatch.setattr(ClaudeCode, "detect", lambda self: agents_module.AgentInfo("claude", "Claude Code", True, "1"))
    monkeypatch.setattr(Codex, "detect", lambda self: agents_module.AgentInfo("codex", "Codex", False, None))
    monkeypatch.setattr(checks, "find_aws_cli", lambda name="aws": None)
    missing = [c for c in checks.check_agents() if "AWS CLI" in c.detail]
    assert missing and missing[0].status == checks.WARN


@pytest.fixture
def on_bedrock(home, monkeypatch):
    """Real host trust checks and the AWS CLI's POSIX search places, with no `aws` on PATH. Only files under the
    test's folder exist: an AWS CLI in /usr/local/bin on the machine running the tests is not seen."""
    from latet.gateway import aws

    monkeypatch.setenv("CLAUDE_CODE_USE_BEDROCK", "1")
    monkeypatch.setenv("AWS_PROFILE", "work")
    ClaudeCode().apply(ClaudeOptions(), load_config())
    _private_settings(home)
    monkeypatch.setattr(ClaudeCode, "detect", lambda self: agents_module.AgentInfo("claude", "Claude Code", True, "1"))
    monkeypatch.setattr(Codex, "detect", lambda self: agents_module.AgentInfo("codex", "Codex", False, None))
    real_is_file = Path.is_file
    monkeypatch.setattr(aws, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(Path, "is_file", lambda self, **kw: real_is_file(self, **kw) and self.is_relative_to(home))
    monkeypatch.setattr("shutil.which", lambda name, *args, **kwargs: None)
    return home


def _observed_aws_doctor(monkeypatch):
    """Forward the real route/finder and require the intended profile branch, even for the no-warning control."""
    route, find = ClaudeCode.route, checks.find_aws_cli
    routes, finds = [], []

    def observed_route(self, *args, **kwargs):
        result = route(self, *args, **kwargs)
        routes.append((result.problem, "/profile/" in result.env.get("ANTHROPIC_BEDROCK_BASE_URL", "")))
        return result

    def observed_find(*args, **kwargs):
        result = find(*args, **kwargs)
        finds.append(result)
        return result

    with monkeypatch.context() as scoped:
        scoped.setattr(ClaudeCode, "route", observed_route)
        scoped.setattr(checks, "find_aws_cli", observed_find)
        result = checks.check_agents()
    assert routes == [(None, True)], "intended AWS profile branch was not reached"
    return result, finds


def test_the_doctor_finds_the_aws_cli_where_the_daemon_looks_for_it(on_bedrock, monkeypatch):
    cli = on_bedrock / ".local" / "bin" / "aws"
    cli.parent.mkdir(parents=True)
    cli.write_text("#!/bin/sh\n", "utf-8")
    cli.chmod(0o755)
    result, finds = _observed_aws_doctor(monkeypatch)
    assert finds == [str(cli)], "real AWS finder did not return the owned candidate exactly once"
    assert not [c for c in result if "AWS CLI" in c.detail]


def test_the_doctor_says_where_it_looked_for_the_aws_cli(on_bedrock, monkeypatch):
    result, finds = _observed_aws_doctor(monkeypatch)
    assert finds == [None], "real AWS finder did not report absence exactly once"
    [missing] = [c for c in result if "AWS CLI" in c.detail]
    assert missing.status == checks.WARN
    assert "PATH" in missing.detail and "~/.local/bin" in missing.detail and "/snap/bin" in missing.detail


def _bedrock_at(address: str) -> dict:
    env = {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": "eu-west-1", "AWS_PROFILE": "work"}
    return {"env": {**env, "ANTHROPIC_BEDROCK_BASE_URL": address}}


def test_bedrock_s_public_address_written_out_is_signed_by_latet_for_good_and_comes_back(home):
    public = "https://bedrock-runtime.eu-west-1.amazonaws.com"
    original = json.dumps(_bedrock_at(public), indent=4) + "\n"
    (home / "claude" / "settings.json").write_text(original, "utf-8")
    ClaudeCode().apply(ClaudeOptions(), load_config())
    env = _settings(home)["env"]
    assert env["ANTHROPIC_BEDROCK_BASE_URL"].startswith(f"{LATET}/bedrock/eu-west-1/profile/work/")
    assert env["CLAUDE_CODE_SKIP_BEDROCK_AUTH"] == "1" and load_config().upstreams == []  # Amazon's, not a destination
    assert ClaudeCode().status() == "applied" and ClaudeCode().route(load_config()).kind == "bedrock"
    assert ClaudeCode().revert() == "restored"
    assert (home / "claude" / "settings.json").read_text("utf-8") == original


def test_bedrock_through_a_vpc_endpoint_is_refused_for_good_and_the_settings_stay(home):
    original = json.dumps(_bedrock_at("https://vpce-0abc1234.bedrock-runtime.eu-west-1.vpce.amazonaws.com")) + "\n"
    (home / "claude" / "settings.json").write_text(original, "utf-8")
    with pytest.raises(agents_module.RouteProblem, match="VPC endpoint"):
        ClaudeCode().apply(ClaudeOptions(), load_config())
    assert (home / "claude" / "settings.json").read_text("utf-8") == original and "claude" not in load_records()
    assert load_config().upstreams == []  # no destination was made for it


def test_an_address_on_the_internet_over_http_is_said_never_a_crash(home):
    plain = {"env": {"ANTHROPIC_BASE_URL": "http://llm.corp.acme.com"}}
    (home / "claude" / "settings.json").write_text(json.dumps(plain), "utf-8")
    (home / "codex" / "config.toml").write_text(AZURE.replace("https://acme.openai.azure", "http://acme.corp"), "utf-8")
    assert "https" in ClaudeCode().route(load_config()).problem
    assert "https" in Codex().route(load_config(), chatgpt=False).problem
    assert ClaudeCode().status() and Codex().status() == "not applied"
    with pytest.raises(agents_module.RouteProblem):
        Codex().apply(load_config(), chatgpt=False)
    assert load_config().upstreams == []


def test_the_route_the_page_shows_is_coded_through_each_agent_as_it_reads_its_files(home):
    """What `GET /integrations` gives: the summary of a gateway Latet stands in front of, and an address refused
    because it is plain http, the destination's reason a message of its own inside it (in Codex's file around both)."""
    (home / "claude" / "settings.json").write_text(json.dumps(COMPANY), "utf-8")
    ClaudeCode().apply(ClaudeOptions(), load_config())
    summary = coded_message(ClaudeCode().route(load_config()).summary)
    assert summary == {
        "code": "route-gateway",
        "params": {"host": "llm.acme.com"},
        "text": "your company's gateway llm.acme.com: Latet goes in front of it",
    }
    ClaudeCode().revert()
    plain = {"env": {"ANTHROPIC_BASE_URL": "http://llm.corp.acme.com"}}
    (home / "claude" / "settings.json").write_text(json.dumps(plain), "utf-8")
    (home / "codex" / "config.toml").write_text(AZURE.replace("https://acme.openai.azure", "http://acme.corp"), "utf-8")
    claude = coded_message(ClaudeCode().route(load_config()).problem)
    codex = coded_message(Codex().route(load_config(), chatgpt=False).problem)
    assert claude is not None and codex is not None
    assert claude["code"] == "route-refused"
    assert claude["params"]["var"] == "ANTHROPIC_BASE_URL" and claude["params"]["host"] == "llm.corp.acme.com"
    assert claude["params"]["reason"]["code"] == "destination-http"
    assert codex["code"] == "codex-in-file" and codex["params"]["name"] == "config.toml"
    inside = codex["params"]["problem"]
    assert inside["code"] == "route-refused" and inside["params"]["reason"]["code"] == "destination-http"
    assert codex["text"] == f"in Codex's config.toml, {inside['text']}"


def test_a_profile_s_address_for_openai_is_changed_in_its_file(home):
    (home / "codex" / "config.toml").write_text("", "utf-8")
    work = 'openai_base_url = "https://gw.acme.com/v1"\n'
    (home / "codex" / "work.config.toml").write_text(work, "utf-8")
    assert Codex().status() == "not applied"
    Codex().apply(load_config(), chatgpt=False)
    assert f'openai_base_url = "{LATET}/gw-acme-com"' in (home / "codex" / "work.config.toml").read_text("utf-8")
    assert Codex().status() == "applied"
    Codex().revert()
    assert (home / "codex" / "work.config.toml").read_text("utf-8") == work


# The real call that asks the daemon to add a company's address: what answers on Latet's port decides
# whether config.yaml is written behind it.
UNAUTHORIZED = (401, b'{"error":"unauthorized"}')  # how a Latet made with another token answers


def _daemon_replies(monkeypatch, answer: tuple[int, bytes] | Exception) -> list[str]:
    """The real call to the daemon, with ``answer`` from whatever listens on Latet's port: a refusal (its
    status and body), or the error of no answer at all. The addresses it was made to."""
    asked: list[str] = []

    def urlopen(request, timeout=None):
        asked.append(request.full_url)
        if isinstance(answer, Exception):
            raise answer
        status, body = answer
        raise urllib.error.HTTPError(request.full_url, status, HTTPStatus(status).phrase, Message(), io.BytesIO(body))

    monkeypatch.setattr(wrappers, "destination_for", REAL_DESTINATION_FOR)
    monkeypatch.setattr("latet.service.daemon.local_urlopen", urlopen)  # every call of the CLI's to the daemon
    return asked


@pytest.mark.parametrize(
    ("status", "body", "said"),
    [
        (401, b'{"error":"unauthorized"}', "unauthorized"),  # a Latet made with another token
        (500, b'{"error":"disk full"}', "disk full"),  # a Latet that failed
        (403, b"<h1>Forbidden</h1>", "Forbidden"),  # a program that is not Latet, in its own words
    ],
    ids=["unauthorized", "failed", "another-program"],
)
def test_a_daemon_that_answers_and_refuses_is_not_gone_round(home, monkeypatch, status, body, said):
    original = json.dumps(COMPANY, indent=4) + "\n"
    (home / "claude" / "settings.json").write_text(original, "utf-8")
    asked = _daemon_replies(monkeypatch, (status, body))
    with pytest.raises(agents_module.RouteProblem) as refused:
        ClaudeCode().apply(ClaudeOptions(), load_config())
    reason = str(refused.value)
    assert "port 5283" in reason and "https://llm.acme.com" in reason and f"{status}: {said}" in reason
    assert asked == [f"{LATET}/_latet/admin/destinations"]  # the daemon was asked, once
    assert not (home / "config.yaml").exists()  # nothing was written behind the one that answered
    assert (home / "claude" / "settings.json").read_text("utf-8") == original and "claude" not in load_records()


def test_codex_is_left_as_it_is_when_a_daemon_refuses(home, monkeypatch):
    (home / "codex" / "config.toml").write_text(AZURE, "utf-8")
    _daemon_replies(monkeypatch, UNAUTHORIZED)
    with pytest.raises(agents_module.RouteProblem, match=r"refused to add https://acme\.openai\.azure\.com"):
        Codex().apply(load_config(), chatgpt=False)
    assert (home / "codex" / "config.toml").read_text("utf-8") == AZURE and "codex" not in load_records()
    assert not (home / "config.yaml").exists()


def test_agents_apply_says_a_refusal_in_plain_words_and_leaves_the_agent_as_it_is(home, monkeypatch):
    (home / "claude" / "settings.json").write_text(json.dumps(COMPANY), "utf-8")
    _daemon_replies(monkeypatch, UNAUTHORIZED)
    result = CliRunner().invoke(app, ["agents", "apply", "claude"])
    assert result.exit_code == 0, result.output
    assert "Claude Code: left as it is (what answers on port 5283 refused to add https://llm.acme.com" in result.output
    assert "(401: unauthorized)" in result.output and "`latet doctor`" in result.output
    assert _settings(home) == COMPANY and not (home / "config.yaml").exists()


def test_agents_apply_says_the_daemons_words_when_it_cannot_record_the_destination(home, monkeypatch):
    """The daemon refuses with 503 while config.reviewed.json is held (``settings_unrecorded``): its words say why and
    what to do, never a hint that another program may answer on the port."""
    (home / "claude" / "settings.json").write_text(json.dumps(COMPANY), "utf-8")
    body = json.dumps({"error": UNRECORDED_SETTINGS, "reason": "settings_unrecorded"}).encode()
    _daemon_replies(monkeypatch, (503, body))
    result = CliRunner().invoke(app, ["agents", "apply", "claude"])
    assert result.exit_code == 0, result.output
    said = " ".join(result.output.split())
    assert f"Claude Code: left as it is (Latet did not add https://llm.acme.com: {UNRECORDED_SETTINGS})" in said
    assert "`latet doctor`" not in said and "port 5283" not in said
    assert _settings(home) == COMPANY and not (home / "config.yaml").exists()


def test_a_refused_re_apply_leaves_claude_code_as_it_was_through_latet(home, monkeypatch):
    settings, saved = home / "claude" / "settings.json", home / "config.yaml"
    settings.write_text(json.dumps(COMPANY), "utf-8")
    ClaudeCode().apply(ClaudeOptions(), load_config())  # no daemon: the address goes to config.yaml
    applied, record, upstreams = settings.read_bytes(), load_records()["claude"], saved.read_bytes()
    _daemon_replies(monkeypatch, UNAUTHORIZED)
    with pytest.raises(agents_module.RouteProblem, match=r"refused to add https://llm\.acme\.com"):
        ClaudeCode().apply(ClaudeOptions(), load_config())
    assert settings.read_bytes() == applied and load_records()["claude"] == record  # not undone
    assert saved.read_bytes() == upstreams and ClaudeCode().status() == "applied"


def test_a_refused_re_apply_leaves_codex_as_it_was_through_latet(home, monkeypatch):
    config_toml, saved = home / "codex" / "config.toml", home / "config.yaml"
    config_toml.write_text(AZURE, "utf-8")
    Codex().apply(load_config(), chatgpt=False)  # no daemon: the address goes to config.yaml
    applied, record, upstreams = config_toml.read_bytes(), load_records()["codex"], saved.read_bytes()
    _daemon_replies(monkeypatch, UNAUTHORIZED)
    with pytest.raises(agents_module.RouteProblem, match=r"refused to add https://acme\.openai\.azure\.com"):
        Codex().apply(load_config(), chatgpt=False)
    assert config_toml.read_bytes() == applied and load_records()["codex"] == record  # not undone
    assert saved.read_bytes() == upstreams and Codex().status() == "applied"


@pytest.mark.parametrize(
    ("managed", "shell", "said"),
    [
        ({"ANTHROPIC_BASE_URL": "https://llm.it.acme.com"}, {}, "managed settings"),  # rolled out since the install
        ({}, {"CLAUDE_CODE_USE_MANTLE": "1"}, "Mantle"),
        ({}, {"CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDE_CODE_USE_VERTEX": "1"}, "keep one"),
    ],
    ids=["managed-settings", "mantle", "two-clouds"],
)
def test_a_re_apply_latet_can_no_longer_stand_in_front_of_leaves_claude_code_as_it_was(
    home, monkeypatch, managed, shell, said
):
    settings = home / "claude" / "settings.json"
    settings.write_text(json.dumps(COMPANY), "utf-8")
    ClaudeCode().apply(ClaudeOptions(), load_config())
    applied, record = settings.read_bytes(), load_records()["claude"]
    (home / "managed.json").write_text(json.dumps({"env": managed}), "utf-8")
    for name, value in shell.items():
        monkeypatch.setenv(name, value)
    ran: list[tuple[str, ...]] = []  # what the claude CLI was asked: an undo uninstalls the plugin
    monkeypatch.setattr("shutil.which", lambda name, *args, **kwargs: f"/usr/bin/{name}")
    monkeypatch.setattr(ClaudeCode, "_claude", lambda self, *args: ran.append(args) or {"outcome": "ok"})
    with pytest.raises(agents_module.RouteProblem, match=said):
        ClaudeCode().apply(ClaudeOptions(), load_config())
    assert settings.read_bytes() == applied and load_records()["claude"] == record  # not undone
    assert ran == []  # the plugin stays: it stops the prompts that would go around Latet


@pytest.mark.parametrize(
    ("profile", "said"),
    [
        ("model_provider = \n", "work.config.toml cannot be read"),
        ('[model_providers.lan]\nname = "LAN"\nbase_url = "http://llm.corp.acme.com/v1"\n', "https"),
    ],
    ids=["unreadable", "http"],
)
def test_a_re_apply_latet_can_no_longer_stand_in_front_of_leaves_codex_as_it_was(home, profile, said):
    config_toml = home / "codex" / "config.toml"
    config_toml.write_text(AZURE, "utf-8")
    Codex().apply(load_config(), chatgpt=False)
    applied, record = config_toml.read_bytes(), load_records()["codex"]
    (home / "codex" / "work.config.toml").write_text(profile, "utf-8")  # a profile's file, written since
    with pytest.raises(agents_module.RouteProblem, match=said):
        Codex().apply(load_config(), chatgpt=False)
    assert config_toml.read_bytes() == applied and load_records()["codex"] == record  # not undone


def test_a_refresh_goes_on_past_an_agent_latet_can_no_longer_stand_in_front_of(home, monkeypatch):
    claude, config_toml = home / "claude" / "settings.json", home / "codex" / "config.toml"
    claude.write_text(json.dumps(COMPANY), "utf-8")
    config_toml.write_text(AZURE, "utf-8")
    ClaudeCode().apply(ClaudeOptions(), load_config())
    Codex().apply(load_config(), chatgpt=False)
    applied = claude.read_bytes()
    monkeypatch.setenv("CLAUDE_CODE_USE_MANTLE", "1")  # Claude Code, refreshed first: refused since
    monkeypatch.setattr(wrappers, "codex_uses_chatgpt", lambda exe="codex": False)
    config_toml.write_text(AZURE, "utf-8")  # Codex, undone by hand: the refresh routes it again
    result = CliRunner().invoke(app, ["agents", "refresh"])  # what `latet upgrade` runs
    assert result.exit_code == 0, result.output
    assert "Claude Code: left as it is (" in result.output and "Mantle" in result.output
    assert "Codex: refreshed" in result.output
    assert f'base_url = "{LATET}/azure-acme"' in config_toml.read_text("utf-8")
    assert claude.read_bytes() == applied and "claude" in load_records()


def test_a_re_apply_follows_the_address_you_set_since_not_the_one_it_installed(home):
    settings = home / "claude" / "settings.json"
    settings.write_text(json.dumps(COMPANY), "utf-8")
    ClaudeCode().apply(ClaudeOptions(), load_config())
    moved = _settings(home)
    moved["env"]["ANTHROPIC_BASE_URL"] = "https://llm.other.com"  # you moved to another gateway
    settings.write_text(json.dumps(moved), "utf-8")
    ClaudeCode().apply(ClaudeOptions(), load_config())
    assert _settings(home)["env"]["ANTHROPIC_BASE_URL"] == f"{LATET}/llm-other-com"
    assert sorted(d.name for d in load_config().upstreams) == ["llm-acme-com", "llm-other-com"]


def test_a_re_apply_after_a_hand_edit_to_a_refused_address_leaves_claude_code_as_it_was(home, monkeypatch):
    settings = home / "claude" / "settings.json"
    settings.write_text(json.dumps(COMPANY), "utf-8")
    ClaudeCode().apply(ClaudeOptions(), load_config())
    moved = _settings(home)
    moved["env"]["ANTHROPIC_BASE_URL"] = "http://llm.other.com"  # by hand, over Latet's: plain http, refused
    settings.write_text(json.dumps(moved), "utf-8")
    edited, record = settings.read_bytes(), load_records()["claude"]
    ran: list[tuple[str, ...]] = []  # what the claude CLI was asked: an undo uninstalls the plugin
    monkeypatch.setattr("shutil.which", lambda name, *args, **kwargs: f"/usr/bin/{name}")
    monkeypatch.setattr(ClaudeCode, "_claude", lambda self, *args: ran.append(args) or {"outcome": "ok"})
    with pytest.raises(agents_module.RouteProblem, match="https"):
        ClaudeCode().apply(ClaudeOptions(), load_config())
    assert settings.read_bytes() == edited and load_records()["claude"] == record  # not undone
    assert ran == []  # the plugin stays: it stops the prompts that would go to llm.other.com


def test_a_re_apply_is_not_refused_for_the_address_it_installed_once_you_set_another(home, monkeypatch):
    settings = home / "claude" / "settings.json"
    settings.write_text(json.dumps(COMPANY), "utf-8")
    ClaudeCode().apply(ClaudeOptions(), load_config())
    moved = _settings(home)
    moved["env"]["ANTHROPIC_BASE_URL"] = "https://llm.other.com"  # you moved to another gateway
    settings.write_text(json.dumps(moved), "utf-8")

    def daemon(url, agent, config=None):  # it refuses the old gateway now, and adds the one you use
        if "llm.acme.com" in url:
            raise wrappers.DaemonError("not a destination of this space", 403)
        raise wrappers.DaemonError("the daemon did not answer")

    monkeypatch.setattr(wrappers, "destination_for", daemon)
    ClaudeCode().apply(ClaudeOptions(), load_config())
    assert _settings(home)["env"]["ANTHROPIC_BASE_URL"] == f"{LATET}/llm-other-com"
    assert load_records()["claude"].data["previous"]["ANTHROPIC_BASE_URL"] == "https://llm.other.com"


def test_an_older_daemon_without_the_route_still_gets_the_address_in_config_yaml(home, monkeypatch):
    (home / "claude" / "settings.json").write_text(json.dumps(COMPANY), "utf-8")
    asked = _daemon_replies(monkeypatch, (404, b"Not Found"))
    ClaudeCode().apply(ClaudeOptions(), load_config())
    assert asked == [f"{LATET}/_latet/admin/destinations"]
    assert [(d.name, d.url, d.agent) for d in load_config().upstreams] == [
        ("llm-acme-com", "https://llm.acme.com", "claude")
    ]
    assert _settings(home)["env"]["ANTHROPIC_BASE_URL"] == f"{LATET}/llm-acme-com"


@pytest.mark.parametrize(
    "silence", [urllib.error.URLError(ConnectionRefusedError()), TimeoutError()], ids=["refused", "timeout"]
)
def test_no_daemon_that_answers_leaves_the_address_in_config_yaml(home, monkeypatch, silence):
    (home / "claude" / "settings.json").write_text(json.dumps(COMPANY), "utf-8")
    asked = _daemon_replies(monkeypatch, silence)
    ClaudeCode().apply(ClaudeOptions(), load_config())
    assert asked == [f"{LATET}/_latet/admin/destinations"]
    assert [d.name for d in load_config().upstreams] == ["llm-acme-com"]
    assert _settings(home)["env"]["ANTHROPIC_BASE_URL"] == f"{LATET}/llm-acme-com"


@pytest.mark.parametrize(
    ("answer", "status", "reason"),
    [
        (UNAUTHORIZED, 401, "unauthorized"),
        ((502, b"<h1>Bad Gateway</h1>"), 502, "Bad Gateway"),
        (urllib.error.URLError(ConnectionRefusedError()), None, "the daemon did not answer (URLError)"),
        (TimeoutError(), None, "the daemon did not answer (TimeoutError)"),
    ],
    ids=["unauthorized", "bad-gateway", "refused", "timeout"],
)
def test_the_error_says_the_status_the_daemon_refused_with_and_none_when_nothing_answered(
    home, monkeypatch, answer, status, reason
):
    _daemon_replies(monkeypatch, answer)
    with pytest.raises(wrappers.DaemonError) as raised:
        wrappers.destination_for("https://llm.acme.com", "claude")
    assert raised.value.status == status and str(raised.value) == reason
    assert wrappers.DaemonError("the daemon did not answer").status is None
