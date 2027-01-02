import contextlib
import errno
import json
import os
import shutil
import tomllib
from pathlib import Path

import pytest

from latet import wrappers
from latet.integrations import agents, jsonc, merge
from latet.integrations.agents import ClaudeCode, ClaudeOptions, Codex, OpenCode
from latet.integrations.base import write_agent_file
from latet.integrations.routes import ROUTE_VARS

CODEX_TOML = """model = "gpt-6-sol" # my model
model_reasoning_effort = "medium"

[windows]
sandbox = "unelevated"

[mcp_servers.node_repl]
command = "node"
"""

OPENCODE_JSONC = """{
  // my OpenCode setup
  "$schema": "https://opencode.ai/config.json",
  "model": "openrouter/qwen/qwen3.8-flash",
  "plugin": ["superpowers@git+https://github.com/obra/superpowers.git"],
}
"""


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("LATET_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("LATET_CONFIG", str(tmp_path / "config.yaml"))
    monkeypatch.setenv("LATET_BRIDGE_TOKEN", "t-123")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    for var in ROUTE_VARS:  # where the agents go is read from the shell too: none of this one's
        monkeypatch.delenv(var, raising=False)
    # A Codex that reads config.toml: the one installed on this computer is never asked.
    monkeypatch.setattr(wrappers, "codex_version", lambda exe="codex": (0, 161, 0))
    return tmp_path


def test_codex_apply_and_byte_identical_revert(isolated):
    path = isolated / "codex" / "config.toml"
    path.parent.mkdir(parents=True)
    path.write_bytes(CODEX_TOML.encode())
    codex = Codex()
    codex.apply(chatgpt=True)
    data = tomllib.loads(path.read_text())
    assert data["openai_base_url"] == "http://127.0.0.1:5283/backend-api/codex"
    assert data["windows"]["sandbox"] == "unelevated"
    assert "# my model" in path.read_text()
    assert codex.status() == "applied"
    assert codex.revert() == "restored"
    assert path.read_bytes() == CODEX_TOML.encode()


def test_codex_revert_after_user_edit_removes_only_latet_key(isolated):
    path = isolated / "codex" / "config.toml"
    path.parent.mkdir(parents=True)
    path.write_text(CODEX_TOML)
    codex = Codex()
    codex.apply(chatgpt=False)
    path.write_text(path.read_text().replace('"medium"', '"high"'))
    assert codex.revert().startswith("drifted")
    data = tomllib.loads(path.read_text())
    assert "openai_base_url" not in data
    assert data["model_reasoning_effort"] == "high"


class _FillsUp:
    """A file on a disk that fills up halfway through what is written to it."""

    def __init__(self, stream):
        self.stream = stream

    def write(self, data):
        self.stream.write(data[: len(data) // 2])
        self.stream.flush()
        raise OSError(errno.ENOSPC, "No space left on device")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.stream.close()

    def __getattr__(self, name):
        return getattr(self.stream, name)


def _disk_fills_up(patch):
    opened, fdopened = Path.open, os.fdopen

    def path_open(self, mode="r", *args, **kwargs):
        stream = opened(self, mode, *args, **kwargs)
        return _FillsUp(stream) if "w" in mode else stream

    def fd_open(fd, mode="r", *args, **kwargs):
        stream = fdopened(fd, mode, *args, **kwargs)
        return _FillsUp(stream) if "w" in mode else stream

    patch.setattr(Path, "open", path_open)
    patch.setattr(os, "fdopen", fd_open)


def test_an_undo_cut_short_by_a_full_disk_leaves_codex_s_file_whole_and_can_be_run_again(isolated, monkeypatch):
    path = isolated / "codex" / "config.toml"
    path.parent.mkdir(parents=True)
    path.write_bytes(CODEX_TOML.encode())
    codex = Codex()
    codex.apply(chatgpt=False)
    applied = path.read_bytes()
    with monkeypatch.context() as full:
        _disk_fills_up(full)
        with pytest.raises(OSError, match="No space left"):
            codex.revert()
    assert path.read_bytes() == applied  # never half of it, which Codex could not read
    assert codex.revert() == "restored" and path.read_bytes() == CODEX_TOML.encode()


def test_codex_s_file_linked_from_a_dotfiles_folder_stays_a_link_through_apply_and_undo(isolated):
    real = isolated / "dotfiles" / "config.toml"
    real.parent.mkdir()
    real.write_bytes(CODEX_TOML.encode())
    path = isolated / "codex" / "config.toml"
    path.parent.mkdir(parents=True)
    try:
        path.symlink_to(real)
    except OSError:
        pytest.skip("this system makes no links for this account")
    codex = Codex()
    codex.apply(chatgpt=False)
    assert path.is_symlink() and "127.0.0.1:5283" in real.read_text("utf-8")
    assert codex.revert() == "restored"
    assert path.is_symlink() and real.read_bytes() == CODEX_TOML.encode()


def test_an_agent_s_file_that_cannot_be_replaced_is_written_into_in_place(isolated, monkeypatch):
    path = isolated / "codex" / "config.toml"
    path.parent.mkdir()
    path.write_bytes(CODEX_TOML.encode())

    def refused(*args):
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))

    with contextlib.ExitStack() as held:
        if os.name == "nt":  # a program holds it open without FILE_SHARE_DELETE, as Python does: no rename over it
            held.enter_context(path.open("rb"))
        else:
            monkeypatch.setattr(os, "replace", refused)
        write_agent_file(path, b'model = "gpt-6-sol"\n')
    assert path.read_bytes() == b'model = "gpt-6-sol"\n' and [p.name for p in path.parent.iterdir()] == ["config.toml"]


def test_opencode_apply_keeps_comments_and_reverts(isolated):
    path = isolated / "xdg" / "opencode" / "opencode.jsonc"
    path.parent.mkdir(parents=True)
    path.write_bytes(OPENCODE_JSONC.encode())
    opencode = OpenCode()
    opencode.apply()
    text = path.read_text()
    assert "// my OpenCode setup" in text
    providers = jsonc.loads(text)["provider"]
    assert providers["openrouter"]["options"]["baseURL"] == "http://127.0.0.1:5283/openrouter/api/v1"
    assert providers["anthropic"]["options"]["baseURL"] == "http://127.0.0.1:5283/anthropic/v1"
    assert opencode.status() == "applied"
    opencode.revert()
    assert path.read_bytes() == OPENCODE_JSONC.encode()


def _base_url(text: str, provider: str):
    return jsonc.loads(text).get("provider", {}).get(provider, {}).get("options", {}).get("baseURL")


def _with_base_url(text: str, provider: str, url: str) -> str:
    return jsonc.set_path(text, ["provider", provider, "options", "baseURL"], url)


def test_opencode_with_a_gateway_of_its_own_is_left_as_it_is(isolated):
    """Latet sends OpenCode's requests to the provider itself: written over a gateway's address, it would send them
    around the gateway, with the gateway's key, and the undo would take the address away."""
    path = isolated / "xdg" / "opencode" / "opencode.jsonc"
    path.parent.mkdir(parents=True)
    original = _with_base_url(OPENCODE_JSONC, "openai", "https://gateway.example/v1")
    path.write_bytes(original.encode())
    with pytest.raises(agents.RouteProblem) as refused:
        OpenCode().apply()
    said = str(refused.value)
    assert "provider.openai.options.baseURL in OpenCode's opencode.jsonc sends to gateway.example" in said
    assert path.read_bytes() == original.encode() and OpenCode().revert() == "not applied"


def test_opencode_with_a_config_file_it_cannot_read_is_left_as_it_is(isolated):
    path = isolated / "xdg" / "opencode" / "opencode.jsonc"
    path.parent.mkdir(parents=True)
    path.write_bytes(b'{"provider": {"openai": }}\n')  # a mistake left by a hand edit
    with pytest.raises(agents.RouteProblem, match=r"OpenCode's opencode\.jsonc cannot be read"):
        OpenCode().apply()
    assert path.read_bytes() == b'{"provider": {"openai": }}\n' and OpenCode().revert() == "not applied"


def test_opencode_s_undo_after_your_edits_gives_back_what_it_replaced_and_keeps_what_you_set_since(isolated):
    path = isolated / "xdg" / "opencode" / "opencode.jsonc"
    path.parent.mkdir(parents=True)
    yours = "http://127.0.0.1:5283/openai/v1"  # OpenCode pointed at Latet by hand, before it was applied
    path.write_bytes(_with_base_url(OPENCODE_JSONC, "openai", yours).encode())
    opencode = OpenCode()
    opencode.apply()
    text = _with_base_url(path.read_text("utf-8"), "anthropic", "https://llm.acme.com/v1")  # yours since
    path.write_text(jsonc.set_path(text, ["mcp"], {"x": {"type": "local"}}), "utf-8")
    assert opencode.revert() == "drifted-undone"
    text = path.read_text("utf-8")
    assert _base_url(text, "openai") == yours and _base_url(text, "anthropic") == "https://llm.acme.com/v1"
    assert _base_url(text, "openrouter") is None and jsonc.loads(text)["mcp"] == {"x": {"type": "local"}}


def test_a_re_apply_after_you_set_a_gateway_in_opencode_is_refused_and_changes_nothing(isolated):
    path = isolated / "xdg" / "opencode" / "opencode.jsonc"
    path.parent.mkdir(parents=True)
    path.write_bytes(OPENCODE_JSONC.encode())
    OpenCode().apply()
    path.write_text(_with_base_url(path.read_text("utf-8"), "openai", "https://gateway.example/v1"), "utf-8")
    edited, record = path.read_bytes(), agents.load_records()["opencode"]
    with pytest.raises(agents.RouteProblem, match=r"gateway\.example"):
        OpenCode().apply()  # what `latet agents refresh` runs after an upgrade
    assert path.read_bytes() == edited and agents.load_records()["opencode"] == record  # not undone


def test_an_older_opencode_install_without_what_it_replaced_is_undone_as_it_was():
    """A record without ``previous`` (an older Latet's): every provider's baseURL goes, as that Latet's undo takes
    them all."""
    text = OPENCODE_JSONC
    for provider in merge.OPENCODE_PROVIDERS:
        text = _with_base_url(text, provider, "https://llm.acme.com/v1")
    left = merge.opencode_unmerge(text)
    assert all(_base_url(left, provider) is None for provider in merge.OPENCODE_PROVIDERS)


def test_opencode_s_undo_takes_out_only_the_addresses_its_install_wrote():
    """A provider its record does not name (one added to Latet's list since) keeps its baseURL, whatever it holds."""
    latet = "http://127.0.0.1:5283/openai/v1"
    text = _with_base_url(_with_base_url(OPENCODE_JSONC, "anthropic", "https://llm.acme.com/v1"), "openai", latet)
    left = merge.opencode_unmerge(text, previous={"openai": None}, written={"openai": latet})
    assert _base_url(left, "openai") is None and _base_url(left, "anthropic") == "https://llm.acme.com/v1"


def test_opencode_desktop_is_found_where_its_installer_puts_it(tmp_path):
    local, home = tmp_path / "local", tmp_path / "home"
    assert agents._opencode_desktop_paths("win32", str(local), home) == [
        local / "Programs" / "@opencode-aidesktop" / "OpenCode.exe"
    ]
    assert agents._opencode_desktop_paths("darwin", None, home) == [
        Path("/Applications/OpenCode.app"),
        home / "Applications" / "OpenCode.app",
    ]
    assert agents._opencode_desktop_paths("linux", None, home) == []


def test_opencode_desktop_alone_counts_as_opencode_installed(isolated, monkeypatch):
    """OpenCode Desktop reads the same global configuration as the command line: `latet agents status`, `doctor` and
    `global-install` said it was not installed when the `opencode` command was not there."""
    app = isolated / "OpenCode.exe"
    app.write_bytes(b"")
    monkeypatch.setattr(agents.shutil, "which", lambda name: None)
    monkeypatch.setattr(agents, "_opencode_desktop", lambda: app)
    info = OpenCode().detect()
    assert info.installed and info.version == "desktop app"
    assert any("OpenCode Desktop" in note and "latet opencode" in note for note in info.notes)
    monkeypatch.setattr(agents, "_opencode_desktop", lambda: None)
    assert not OpenCode().detect().installed


def test_opencodes_chatgpt_sign_in_is_said_to_be_on_the_roadmap_not_in_a_version(isolated, monkeypatch):
    """The note named a version (v1.1) for OpenCode's ChatGPT sign-in, which no release plan holds: it says that the
    sign-in is on the roadmap, as the OpenCode guide does."""
    monkeypatch.setattr(agents.shutil, "which", lambda name: None)
    monkeypatch.setattr(agents, "_opencode_desktop", lambda: None)
    [note] = [note for note in OpenCode().detect().notes if "ChatGPT" in note]
    assert note == "API-key providers only: OpenCode's ChatGPT sign-in plugin cannot be routed (on the roadmap)."


def _coded(notes: list[str]) -> list[tuple[str, str | None, dict | None]]:
    return [(str(note), getattr(note, "code", None), getattr(note, "params", None)) for note in notes]


def test_opencode_s_notes_have_their_codes_for_the_dashboard_and_the_same_english(isolated, monkeypatch):
    """The dashboard words each note in the reader's language from its code and parameters, the commands among them as
    they are; the command line says the same English as before."""
    app = isolated / "OpenCode.exe"
    app.write_bytes(b"")
    monkeypatch.setattr(agents.shutil, "which", lambda name: None)
    monkeypatch.setattr(agents, "_opencode_desktop", lambda: app)
    assert _coded(OpenCode().detect().notes) == [
        (
            "OpenCode Desktop reads this configuration: `latet agents apply opencode` routes it once the app is "
            "restarted; `latet opencode` starts the command-line OpenCode only.",
            "opencode-desktop",
            {"apply": "latet agents apply opencode", "start": "latet opencode"},
        ),
        (
            "API-key providers only: OpenCode's ChatGPT sign-in plugin cannot be routed (on the roadmap).",
            "opencode-api-keys-only",
            {},
        ),
    ]


@pytest.mark.skipif(os.name != "nt", reason="Codex Desktop is looked for on Windows alone")
def test_codex_desktop_s_note_has_its_code_for_the_dashboard_and_the_same_english(isolated, monkeypatch):
    (isolated / "local" / "OpenAI" / "Codex").mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(isolated / "local"))
    monkeypatch.setattr(agents.shutil, "which", lambda name: f"C:/bin/{name}.cmd" if name == "codex" else None)
    monkeypatch.setattr(agents, "_version", lambda exe: "codex-cli 0.161.0")
    assert _coded(Codex().detect().notes) == [
        ("Codex Desktop found: it reads the same config.toml.", "codex-desktop", {})
    ]


@pytest.mark.e2e
@pytest.mark.skipif(shutil.which("claude") is None, reason="Claude Code is not installed")
def test_claude_code_plugin_and_env_round_trip(isolated):
    settings = isolated / "claude" / "settings.json"
    settings.parent.mkdir(parents=True)
    original = json.dumps({"outputStyle": "Concise", "permissions": {"defaultMode": "default"}}, indent=2) + "\n"
    settings.write_text(original)
    claude = ClaudeCode()
    claude.apply(ClaudeOptions(disable_classifier_context=True))
    data = json.loads(settings.read_text())
    assert data["env"]["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:5283/anthropic"
    assert data["env"]["LATET_BRIDGE_TOKEN"] == "t-123"
    assert data["env"]["CLAUDE_CODE_AUTO_MODE_SERVER"] == "0"
    assert data["enabledPlugins"]["latet@latet"] is True
    assert data["outputStyle"] == "Concise"
    assert claude.status() == "applied"
    assert claude.revert() == "restored"
    assert settings.read_text() == original


@pytest.mark.parametrize(
    ("agent", "name", "text"),
    [
        (ClaudeCode, "claude/settings.json", '{"env": {"ANTHROPIC_BASE_URL": "https://api.anthropic.com",}}\n'),
        (ClaudeCode, "claude/settings.json", '{"env": ["ANTHROPIC_BASE_URL"]}\n'),
        (ClaudeCode, "claude/settings.json", "[]\n"),
        (OpenCode, "xdg/opencode/opencode.json", '{"provider": {"anthropic": {"options": \n'),
        (OpenCode, "xdg/opencode/opencode.json", '{"provider": {"anthropic": "https://api.anthropic.com"}}\n'),
    ],
    ids=["trailing-comma", "env-a-list", "not-an-object", "cut-short", "provider-a-text"],
)
def test_a_settings_file_with_a_mistake_is_said_unreadable_and_agents_status_goes_on(
    isolated, monkeypatch, agent, name, text
):
    """A hand edit that left a mistake in an agent's settings: its status says so, and the screens that show every
    agent's status (`latet agents status`, the dashboard's agents, `latet doctor`) show the others too."""
    from typer.testing import CliRunner

    import latet.cli.admin  # noqa: F401 - registers the commands
    from latet.cli.main import app
    from latet.integrations.base import AgentInfo

    path = isolated / name
    path.parent.mkdir(parents=True)
    path.write_text(text, "utf-8")
    assert agent().status() == "unreadable"
    for each in (ClaudeCode, Codex, OpenCode):
        monkeypatch.setattr(each, "detect", lambda self: AgentInfo(self.id, self.name, True, "1.0"))
    shown = CliRunner().invoke(app, ["agents", "status"])
    assert shown.exit_code == 0, shown.output
    assert "unreadable" in shown.output and "Codex" in shown.output and "OpenCode" in shown.output


def test_the_doctor_says_what_to_do_with_an_opencode_settings_file_with_a_mistake(isolated, monkeypatch):
    from latet.doctor import checks
    from latet.integrations.base import AgentInfo

    path = isolated / "xdg" / "opencode" / "opencode.json"
    path.parent.mkdir(parents=True)
    path.write_text('{"provider": {"anthropic": {"options": \n', "utf-8")
    monkeypatch.setattr(agents, "ALL", {"opencode": OpenCode()})
    monkeypatch.setattr(OpenCode, "detect", lambda self: AgentInfo(self.id, self.name, True, "1.0"))
    found = {c.title: c for c in checks.check_agents()}
    assert found["OpenCode"].status == checks.WARN
    assert found["OpenCode"].detail == "1.0 - unreadable: correct its settings file"
