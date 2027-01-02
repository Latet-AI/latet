"""`latet agents revert` and `latet global-uninstall` over an agent's settings that Latet can no longer read: one
sentence names the file and what to do, never what it holds, the other agents are undone, the exit code says that one
was not, and the same undo finishes once the file is corrected."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from latet.cli.main import app
from latet.integrations.agents import ALL, ClaudeCode, Codex, OpenCode
from latet.integrations.base import load_records
from latet.service import autostart, daemon

from .test_install_routes import home  # noqa: F401 - agents' folders of the test's own, and a claude CLI

SECRET = "sk-mine"
commands = pytest.mark.parametrize("command", [["agents", "revert"], ["global-uninstall"]], ids=["revert", "uninstall"])


@pytest.fixture
def applied(home, monkeypatch) -> Path:  # noqa: F811
    """The three agents applied for good, at a person's own terminal."""
    monkeypatch.setattr("latet.cli.agent.agent_name", lambda strict=False: None)
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}" if name == "claude" else None)
    monkeypatch.setattr(autostart, "uninstall", lambda: "removed")
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(True))
    monkeypatch.setattr(daemon, "stop", lambda timeout=10.0: daemon.Stopped(True))
    monkeypatch.setattr("latet.cli.admin._offer_to_unreserve", lambda: None)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "xdg"))
    for agent in ALL.values():
        agent.apply()
    return home


def _file(agent) -> Path:
    return agent.settings_path() if isinstance(agent, ClaudeCode) else agent.config_path()


@commands
@pytest.mark.parametrize(
    ("agent", "broken", "said"),
    [
        (ClaudeCode(), f'["{SECRET}"]', "{file} is not a JSON object: correct it"),
        (ClaudeCode(), f'{{"env": ["{SECRET}"]}}', '{file}: its "env" is not a JSON object: correct it'),
        (ClaudeCode(), f'{{"enabledPlugins": "{SECRET}"}}', '{file}: its "enabledPlugins" is not a JSON object: '),
        (ClaudeCode(), '{"a": ' * 30_000, "{file} is not valid JSON: correct it"),
        (ClaudeCode(), f'{{"a": "{SECRET}\xe8"}}'.encode("cp1252"), "{file} is not valid JSON: correct it"),
        (Codex(), f'model = "{SECRET}', "{file} is not valid TOML: correct it"),
        (Codex(), f'model = "a"\nmodel = "{SECRET}"\n', "{file} is not valid TOML: correct it"),
        (Codex(), f'model = "{SECRET}\xe8"\n'.encode("cp1252"), "{file} is not valid TOML: correct it"),
        (OpenCode(), f'{{"model": "{SECRET}', "{file} is not valid JSON: correct it"),
        (OpenCode(), '{"provider": {', "{file} is not valid JSON: correct it"),
        (OpenCode(), f'{{"model": "{SECRET}\xe8"}}'.encode("cp1252"), "{file} is not valid JSON: correct it"),
    ],
    ids=["claude-list", "claude-env", "claude-plugins", "claude-deep", "claude-ansi", "codex-cut", "codex-twice",
         "codex-ansi", "opencode-cut", "opencode-open", "opencode-ansi"],
)  # fmt: skip
def test_an_undo_over_settings_it_cannot_read_names_the_file_and_undoes_the_rest(
    applied, monkeypatch, command, agent, broken, said
):
    file = _file(agent)
    routed = file.read_bytes()
    left = broken if isinstance(broken, bytes) else broken.encode()
    file.write_bytes(left)
    with monkeypatch.context() as untouched:
        if isinstance(agent, ClaudeCode):
            untouched.setattr(ClaudeCode, "_claude", lambda *args: pytest.fail("the plugin was touched"))
        result = CliRunner().invoke(app, command)
    assert result.exit_code == 1 and isinstance(result.exception, SystemExit), repr(result.exception)
    line = next(line for line in result.output.splitlines() if line.startswith(f"{agent.name}: "))
    assert line.startswith(f"{agent.name}: not undone ({said.format(file=file)}")
    assert line.endswith(f"; `latet agents revert {agent.id}` then undoes it")
    assert SECRET not in result.output and file.read_bytes() == left
    assert set(load_records()) == {agent.id}
    assert all(other.status() == "not applied" for other in ALL.values() if other.id != agent.id)
    file.write_bytes(routed + b"\n")  # corrected
    again = CliRunner().invoke(app, ["agents", "revert", agent.id])
    assert again.exit_code == 0 and load_records() == {} and ALL[agent.id].status() == "not applied", again.output


def test_a_broken_profile_of_codex_leaves_its_other_files_undone_and_is_finished_later(home, monkeypatch):  # noqa: F811
    monkeypatch.setattr("latet.cli.agent.agent_name", lambda strict=False: None)
    config, profile = home / "codex" / "config.toml", home / "codex" / "another.config.toml"
    acme = '[model_providers.acme]\nbase_url = "https://{host}.acme.example/v1"\n'
    config.write_text(acme.format(host="llm"), "utf-8")
    profile.write_text(acme.format(host="work"), "utf-8")
    Codex().apply()
    routed = [config.read_text("utf-8"), profile.read_text("utf-8")]
    assert all("127.0.0.1" in text for text in routed)
    for broken, other, text in ((config, profile, "work"), (profile, config, "llm")):
        broken.write_text(f'model = "{SECRET}', "utf-8")
        result = CliRunner().invoke(app, ["agents", "revert"])
        assert result.exit_code == 1 and f"Codex: not undone ({broken} is not valid TOML: correct it)" in result.output
        assert other.read_text("utf-8") == acme.format(host=text) and "codex" in load_records()
        broken.write_text(routed[broken == profile], "utf-8")
    again = CliRunner().invoke(app, ["agents", "revert"])
    assert again.exit_code == 0 and load_records() == {}
    assert [config.read_text("utf-8"), profile.read_text("utf-8")] == [acme.format(host=h) for h in ("llm", "work")]


@commands
@pytest.mark.parametrize("recorded", [["codex"], ["claude", "codex", "opencode"]], ids=["one", "all"])
def test_a_config_yaml_that_cannot_be_read_stops_no_undo_and_is_said_at_the_end(
    applied, monkeypatch, command, recorded
):
    """The undo does not need it; what looks for an agent that is still led to Latet does, for its port."""
    for agent in ALL.values():
        if agent.id not in recorded:
            agent.revert()
    (applied / "config.yaml").write_text(f'terms:\n  - value: !{SECRET} "x\n', "utf-8")
    monkeypatch.setattr(daemon, "stop", lambda timeout=10.0: daemon.load_config() and True)  # it asks for the port
    result = CliRunner().invoke(app, command)
    assert load_records() == {} and not Codex().config_path().exists()
    lines = result.output.strip().splitlines()
    for agent_id in recorded:
        assert any(line.startswith(f"{ALL[agent_id].name}: ") and "not undone" not in line for line in lines), lines
    assert SECRET not in result.output
    if command == ["agents", "revert"] and len(recorded) == 3:  # nothing was looked for
        assert result.exit_code == 0
        return
    assert result.exit_code == 1 and isinstance(result.exception, SystemExit), repr(result.exception)
    assert lines[-1].startswith(f"{applied / 'config.yaml'} is not valid YAML")
    if command == ["global-uninstall"]:
        assert "autostart: removed" in lines and "daemon: not stopped, as its port is in config.yaml" in lines


@commands
def test_an_undo_that_fails_for_another_reason_says_it_and_undoes_the_rest(applied, command):
    """A folder where Codex's file was: what the system says, and the file."""
    config = Codex().config_path()
    config.unlink()
    config.mkdir()
    result = CliRunner().invoke(app, command)
    assert result.exit_code == 1 and isinstance(result.exception, SystemExit), repr(result.exception)
    line = next(line for line in result.output.splitlines() if line.startswith("Codex: "))
    assert line.startswith("Codex: not undone (") and str(config) in line
    assert line.endswith("): once that is corrected, `latet agents revert codex` undoes it")
    assert set(load_records()) == {"codex"} and OpenCode().status() == ClaudeCode().status() == "not applied"


def test_a_codex_provider_that_is_no_table_any_more_holds_nothing_of_latets(home, monkeypatch):  # noqa: F811
    monkeypatch.setattr("latet.cli.agent.agent_name", lambda strict=False: None)
    config = home / "codex" / "config.toml"
    config.write_text('[model_providers.acme]\nbase_url = "https://llm.acme.example/v1"\n', "utf-8")
    Codex().apply()
    for text in ("model_providers = 5\n", "[model_providers]\nacme = 5\n"):
        config.write_text(text, "utf-8")
        records = (home / "data" / "integrations.json").read_bytes()
        result = CliRunner().invoke(app, ["agents", "revert", "codex"])
        assert result.exit_code == 0 and "Codex: drifted-undone" in result.output, result.output
        assert config.read_text("utf-8") == text and load_records() == {}
        (home / "data" / "integrations.json").write_bytes(records)


def test_a_codex_file_that_latet_changed_and_cannot_read_is_said_by_status_and_apply(applied, monkeypatch):
    """The record of what Latet wrote there is no reason to trace back: the file is named, as with no record."""
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}" if name == "codex" else None)
    monkeypatch.setattr("latet.integrations.agents._version", lambda exe: "0.161.0")
    Codex().config_path().write_text(f'model = "{SECRET}', "utf-8")
    for command in (["agents", "status"], ["agents", "apply", "codex"]):
        result = CliRunner().invoke(app, command)
        assert result.exception is None or isinstance(result.exception, SystemExit), repr(result.exception)
        said = " ".join(result.output.split())
        assert "Codex's config.toml cannot be read (" in said and "fix it, then try again" in said, said
        assert SECRET not in said and "codex" in load_records()
