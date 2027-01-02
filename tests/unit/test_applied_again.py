"""An agent applied again (an upgrade, a new port) is undone first: whatever fails then, none of its files is left going
straight to its provider."""

import json
import os
import stat
from pathlib import Path

import pytest

from latet import wrappers
from latet.config import load_config
from latet.integrations import agents, base
from latet.integrations.agents import ClaudeCode, ClaudeOptions, Codex, OpenCode
from latet.integrations.base import load_records
from latet.integrations.routes import ROUTE_VARS

LATET = "http://127.0.0.1:5283"
PROFILE = '[model_providers.acme]\nname = "Acme"\nbase_url = "https://{}.acme.example/v1"\n'


@pytest.fixture
def home(tmp_path, monkeypatch):
    for var in ROUTE_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LATET_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("LATET_CONFIG", str(tmp_path / "config.yaml"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    for folder in ("claude", "codex"):
        (tmp_path / folder).mkdir(mode=0o700)
    monkeypatch.setattr(ClaudeCode, "_claude", lambda self, *args: {"outcome": "ok"})
    monkeypatch.setattr("latet.integrations.routes.MANAGED_SETTINGS", (tmp_path / "managed.json",))
    monkeypatch.setattr(wrappers, "codex_version", lambda exe="codex": (0, 161, 0))

    def daemon_down(url, agent, config=None):
        raise wrappers.DaemonError("the daemon did not answer")

    monkeypatch.setattr(wrappers, "destination_for", daemon_down)  # destinations go straight to config.yaml
    yield tmp_path
    for path in (tmp_path / "codex").iterdir():
        path.chmod(stat.S_IREAD | stat.S_IWRITE)


def _codex(home: Path, **profiles: str) -> dict[str, Path]:
    """config.toml and ``profiles``, each with a provider of the company's own."""
    files = {"config": home / "codex" / "config.toml"}
    files |= {name: home / "codex" / f"{name}.config.toml" for name in profiles}
    for name, path in files.items():
        path.write_text(PROFILE.format(name), "utf-8")
    return files


def _held(files) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in files}


@pytest.mark.parametrize("stuck", ["config", "work"])
@pytest.mark.parametrize("why", ["read-only", "no-backup"])
def test_codex_is_not_undone_where_one_of_its_files_cannot_be(home, monkeypatch, stuck, why):
    files = _codex(home, work="")
    Codex().apply(load_config(), chatgpt=False)
    applied, record = _held(files.values()), load_records()["codex"]
    assert all(LATET.encode() in text for text in applied.values())
    edit = next(edit for edit in record.files if Path(edit.path) == files[stuck])
    if why == "read-only":
        files[stuck].chmod(stat.S_IREAD)
    else:
        assert edit.backup is not None
        Path(edit.backup).unlink()
    wrote = []
    monkeypatch.setattr(base, "write_atomic", lambda path, *args, **kwargs: wrote.append(path))
    with pytest.raises((PermissionError, base.RecordsUnavailable)):
        Codex().apply(load_config(), chatgpt=False)
    assert _held(files.values()) == applied and load_records()["codex"] == record
    assert wrote == []  # never, not for a moment


def test_a_profile_that_cannot_be_written_leaves_the_others_through_latet(home):
    files = _codex(home, work="")
    Codex().apply(load_config(), chatgpt=False)
    applied, record = _held(files.values()), load_records()["codex"]
    since = [home / "codex" / "a.config.toml", home / "codex" / "b.config.toml"]  # written since, before work's
    for path in since:
        path.write_text(PROFILE.format("since"), "utf-8")
    before = _held(since)
    since[1].chmod(stat.S_IREAD)
    with pytest.raises(PermissionError):
        Codex().apply(load_config(), chatgpt=False)
    assert _held(files.values()) == applied and load_records()["codex"] == record
    assert _held(since) == before  # nothing of Latet's in a file the record does not name


@pytest.mark.parametrize("fails", ["the-plugin", "the-user-s-fake", "stopped"])
@pytest.mark.parametrize("had", [True, False], ids=["a-settings-json", "none"])
def test_claude_code_stays_through_latet_where_it_cannot_be_applied_again(home, monkeypatch, fails, had):
    settings = home / "claude" / "settings.json"
    if had:
        settings.write_text(json.dumps({"model": "opus"}), "utf-8")
    ClaudeCode().apply(ClaudeOptions(), load_config())
    applied, record = settings.read_bytes(), load_records()["claude"]
    assert f'"{LATET}"'.encode() in applied
    config, raised = load_config(), agents.PluginRefused
    if fails == "the-plugin":
        monkeypatch.setattr(ClaudeCode, "_claude", lambda self, *args: {"outcome": "error"})
    elif fails == "stopped":
        raised = KeyboardInterrupt

        def stopped(self, *args):
            raise KeyboardInterrupt

        monkeypatch.setattr(ClaudeCode, "prepare_marketplace", stopped)
    else:
        raised, config.auto_mode_review.user_name = agents.RouteProblem, "surrogate"

        def refused(*args, **kwargs):
            raise wrappers.DaemonError("it refused")

        monkeypatch.setattr(wrappers, "user_name_surrogate", refused)
    with pytest.raises(raised):
        ClaudeCode().apply(ClaudeOptions(), config)
    assert settings.read_bytes() == applied and load_records()["claude"] == record
    if os.name != "nt":  # it holds the bridge token
        assert stat.S_IMODE(settings.stat().st_mode) == 0o600


def test_opencode_stays_through_latet_where_it_cannot_be_applied_again(home, monkeypatch):
    path = home / "xdg" / "opencode" / "opencode.json"
    path.parent.mkdir(parents=True)
    path.write_text('{"theme": "dark"}', "utf-8")
    OpenCode().apply(load_config())
    applied, record = path.read_bytes(), load_records()["opencode"]
    assert LATET.encode() in applied

    def full(*args, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(agents, "edit_text", full)
    with pytest.raises(OSError, match="No space left"):
        OpenCode().apply(load_config())
    assert path.read_bytes() == applied and load_records()["opencode"] == record
