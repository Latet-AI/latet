"""`latet env` where it cannot tell the addresses: a shell's profile evaluates what it prints, so an agent that shell
starts goes to this computer's own address, where nothing answers or its own Latet does, and never to its provider."""

import pytest
from starlette.responses import JSONResponse

from latet.config import config_path
from latet.server import connection as connections

from .conftest import connect_to, run_cli

KEY = "latet_key_" + "k" * 43
OPENED = {"bash": "export ", "powershell": "$env:", "cmd": "set "}
ADDRESSES = {
    "OPENAI_BASE_URL": "/openai/v1",
    "OPENAI_API_BASE": "/openai/v1",
    "ANTHROPIC_BASE_URL": "/anthropic",
    "GOOGLE_GEMINI_BASE_URL": "/gemini",
    "GOOGLE_VERTEX_BASE_URL": "/vertex",
}


def _set_by(printed: str, shell: str = "bash") -> dict[str, str]:
    """The variables a shell holds once it has evaluated ``printed``: every line of it sets one."""
    values = {}
    for line in printed.splitlines():
        assert line.startswith(OPENED[shell]), line
        name, _, value = line.removeprefix(OPENED[shell]).partition("=")
        values[name.strip()] = value.strip().strip("'\"")
    return values


def _closed(done, shell: str = "bash", port: int = 5283) -> dict[str, str]:
    """The command failed, said why on stderr alone, and every address it printed is this computer's own."""
    assert done.exit_code != 0 and (done.stderr or done.exception is not None), done.output
    values = _set_by(done.stdout, shell)
    assert values.get("ANTHROPIC_BASE_URL") == f"http://127.0.0.1:{port}/anthropic"
    assert all(value.startswith(f"http://127.0.0.1:{port}") for value in values.values() if "://" in value)
    return values


@pytest.fixture
def unreadable(computer, quiet, monkeypatch):
    """A config.yaml that is not valid YAML."""
    monkeypatch.delenv("LATET_PORT", raising=False)
    config_path().parent.mkdir(parents=True, exist_ok=True)
    config_path().write_text("profile: [\n", "utf-8")


@pytest.mark.parametrize("shell", ["bash", "powershell", "cmd"])
def test_settings_that_cannot_be_read_leave_every_client_on_this_computers_address(unreadable, shell):
    values = _closed(run_cli("env", "--shell", shell), shell)
    assert values == {name: f"http://127.0.0.1:5283{path}" for name, path in ADDRESSES.items()}


@pytest.mark.parametrize("shell", ["bash", "powershell", "cmd"])
def test_settings_that_cannot_be_read_leave_claude_code_there_with_a_token_that_opens_nothing(unreadable, shell):
    """Empty, which Latet's own commands in that shell take for none: a made up one would be the token of a daemon
    started there, and the agents set up for good would no longer reach it."""
    values = _closed(run_cli("env", "--shell", shell, "--agent", "claude"), shell)
    assert values["LATET_BRIDGE_URL"] == "http://127.0.0.1:5283" and values["LATET_BRIDGE_TOKEN"] == ""
    assert values["CLAUDE_CODE_AUTO_MODE_SERVER"] == "0"


def test_the_port_latet_port_names_is_kept_where_the_settings_cannot_be_read(unreadable, monkeypatch):
    monkeypatch.setenv("LATET_PORT", "6001")
    _closed(run_cli("env", "--shell", "bash"), port=6001)
    monkeypatch.setenv("LATET_PORT", "not a port")
    _closed(run_cli("env", "--shell", "bash"))


@pytest.mark.parametrize("agent", ["generic", "claude"])
def test_a_connection_that_cannot_be_used_leaves_them_there_too(computer, quiet, agent):
    """As root by `sudo` on a connected computer, whose connection is the person's, it ends the same way."""
    path = connections.connection_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("url: []\nuser: invalid\nuser_name: Tom\n", "utf-8")
    config_path().parent.mkdir(parents=True, exist_ok=True)
    config_path().write_text("port: 6002\n", "utf-8")
    done = run_cli("env", "--shell", "bash", "--agent", agent)
    _closed(done, port=6002)
    assert done.exit_code == 2 and "connection" in done.stderr


@pytest.mark.parametrize("agent", ["generic", "claude"])
def test_a_connection_whose_token_is_gone_prints_no_address_of_the_server(latet_server, quiet, agent):
    assert connect_to(latet_server).exit_code == 0
    (connections.data_dir() / "server.token").unlink()
    done = run_cli("env", "--shell", "bash", "--agent", agent)
    _closed(done)
    assert done.exit_code == 2 and latet_server.url not in done.stdout


def _with_key(tmp_path, *words: str, key: str | None = KEY):
    file = tmp_path / "key"
    if key is not None:
        file.write_text(key, "utf-8")
    return run_cli("env", "--shell", "bash", "--key-file", str(file), *words)


@pytest.mark.parametrize("key", [None, "", "latet_pat_" + "t" * 43], ids=["no-file", "empty", "another-token"])
def test_a_key_file_that_gives_no_key(computer, quiet, tmp_path, key):
    done = _with_key(tmp_path, "--server", "https://latet.acme.lan", key=key)
    assert _closed(done).keys() == ADDRESSES.keys() and done.exit_code == 2
    assert not key or key not in done.output


@pytest.mark.parametrize("words", [(), ("--server", "http://latet.acme.lan")], ids=["no-server", "not-an-address"])
def test_a_key_whose_server_is_not_known(computer, quiet, tmp_path, words):
    assert _closed(_with_key(tmp_path, *words)).keys() == ADDRESSES.keys()


@pytest.mark.parametrize(
    "answer",
    [
        JSONResponse({"error": "unauthorized"}, status_code=401),
        JSONResponse({"id": "k_logsxxxxxx", "name": "Logs", "kind": "key", "version": "test"}),
    ],
    ids=["refused", "no-address"],
)
def test_a_key_the_server_gives_no_address(latet_server, quiet, tmp_path, monkeypatch, answer):
    latet_server.answers["whoami"] = answer
    monkeypatch.setenv("LATET_SERVER_FINGERPRINT", latet_server.fingerprint)
    done = _with_key(tmp_path, "--server", latet_server.url)
    _closed(done)
    assert done.exit_code == 1 and latet_server.url not in done.stdout and "/u/" not in done.stdout


def test_a_server_that_shows_another_certificate(latet_server, quiet, tmp_path, monkeypatch):
    monkeypatch.setenv("LATET_SERVER_FINGERPRINT", "sha256:" + "a" * 64)
    done = _with_key(tmp_path, "--server", latet_server.url)
    _closed(done)
    assert latet_server.asked == [] and latet_server.url not in done.stdout


@pytest.mark.parametrize(
    "words", [("--shell", "fish"), ("--agent", "other"), ("--server", "https://latet.acme.lan"), ("--nothing",)]
)
def test_a_wrong_option_prints_no_variable(computer, quiet, words):
    """Whoever types it reads the error there: a profile never worked with it."""
    done = run_cli("env", *words)
    assert done.exit_code == 2 and done.stdout == ""
