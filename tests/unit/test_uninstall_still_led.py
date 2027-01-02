"""`latet global-uninstall` and `latet agents revert` with no record of an agent whose settings lead to Latet: merged by
hand for a container, or written with another data folder. Nothing is undone there, and "not applied" would be taken for
done."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latet.cli.main import app
from latet.integrations import base
from latet.service import autostart, daemon


@pytest.fixture
def settings(tmp_path, monkeypatch) -> Path:
    for name, sub in (("LATET_DATA_DIR", "data"), ("CLAUDE_CONFIG_DIR", "claude"), ("CODEX_HOME", "codex"),
                      ("XDG_CONFIG_HOME", "xdg")):  # fmt: skip
        monkeypatch.setenv(name, str(tmp_path / sub))
    monkeypatch.setenv("LATET_CONFIG", str(tmp_path / "config.yaml"))
    monkeypatch.setattr("latet.cli.agent.agent_name", lambda strict=False: None)
    monkeypatch.setattr(base, "records_preflight", lambda *, write=False: {})
    monkeypatch.setattr("latet.integrations.agents.records_preflight", lambda *, write=False: {})
    monkeypatch.setattr(autostart, "uninstall", lambda: "not installed")
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(True))
    monkeypatch.setattr(daemon, "stop", lambda timeout=10.0: daemon.Stopped(True))
    monkeypatch.setattr("latet.cli.admin._offer_to_unreserve", lambda: None)
    return tmp_path


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


HERE = "http://127.0.0.1:5283"
commands = pytest.mark.parametrize("command", [["global-uninstall"], ["agents", "revert"]], ids=["uninstall", "revert"])


@commands
@pytest.mark.parametrize(
    ("name", "file", "text"),
    [
        ("Claude Code", "claude/settings.json", json.dumps({"env": {"ANTHROPIC_BASE_URL": f"{HERE}/anthropic"}})),
        ("Claude Code", "claude/settings.json", json.dumps({"enabledPlugins": {"latet@latet": True}})),
        ("Codex", "codex/config.toml", f'openai_base_url = "{HERE}/openai/v1"\n'),
        ("Codex", "codex/work.config.toml", f'[model_providers.acme]\nbase_url = "{HERE}/acme/v1"\n'),
        ("OpenCode", "xdg/opencode/opencode.jsonc",
         "{ // mine\n" + f'"provider": {{"openai": {{"options": {{"baseURL": "{HERE}/openai/v1"}}}}}}}}'),
    ],
    ids=["claude", "claude-plugin", "codex", "codex-profile", "opencode"],
)  # fmt: skip
def test_settings_that_still_lead_to_latet_with_no_record_are_said_with_their_file(settings, command, name, file, text):
    path = _write(settings / file, text)
    result = CliRunner().invoke(app, command)
    assert result.exit_code == 1, result.output
    line = next(line for line in result.output.splitlines() if line.startswith(f"{name}: "))
    assert "still lead to Latet" in line and str(path) in line and "sudo" not in result.output
    assert sum("not applied" in line for line in result.output.splitlines()) == 2  # the other agents
    assert path.read_text(encoding="utf-8") == text
    assert ("daemon: Latet stopped." in result.output) == (
        command == ["global-uninstall"]
    )  # the rest is done all the same


@commands
@pytest.mark.parametrize(
    ("file", "text"),
    [
        ("claude/settings.json", json.dumps({"env": {"ANTHROPIC_BASE_URL": "https://gateway.acme.lan/anthropic"}})),
        ("claude/settings.json", "{ not json"),
        ("codex/config.toml", f'# {HERE}/openai/v1\nopenai_base_url = "http://127.0.0.1:11434/v1"\n'),
        ("xdg/opencode/opencode.json", '{"provider": {"openai": {"options": {"baseURL": "http://127.0.0.1:1234"}}}}'),
    ],
    ids=["another-gateway", "unreadable", "a-local-model", "a-local-model-of-opencode"],
)
def test_settings_that_lead_elsewhere_are_not_applied(settings, command, file, text):
    _write(settings / file, text)
    result = CliRunner().invoke(app, command)
    assert result.exit_code == 0 and "still lead" not in result.output, result.output


def test_an_undo_of_one_agent_says_nothing_of_the_others(settings):
    _write(settings / "codex/config.toml", f'openai_base_url = "{HERE}/openai/v1"\n')
    result = CliRunner().invoke(app, ["agents", "revert", "claude"])
    assert result.exit_code == 0 and result.output == "Claude Code: not applied\n"
