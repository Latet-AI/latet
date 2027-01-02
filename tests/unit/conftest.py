"""Fixtures of the unit tests that meet a Latet server as a computer does (tests/unit/fake_latet_server.py), and the
ones several unit test modules share."""

import base64
import os
from pathlib import Path

import keyring.core
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import KeyringLocked, PasswordDeleteError

from latet.cli.agent import MARKERS, PREFIXES
from latet.config import IdentityConfig
from latet.service.daemon import Status

from ..conftest import ROOT_KEY
from .fake_latet_server import FakeLatetServer

LAPTOP = IdentityConfig(
    usernames=["emily"], hostname="emily-laptop", full_name="Emily Carter", emails=["emily.carter@acme.com"]
)
_AGENT_VARIABLES = {marker for markers in MARKERS.values() for marker in markers} | {"AGENT"}


@pytest.fixture(autouse=True)
def isolated_machine_defaults(isolated_homes):
    """Machine discovery must never inspect a real installed service from a unit test."""
    from latet.server import service

    root = Path.home() / "machine"
    # Keep each test's shared monkeypatch teardown order independent of this autouse isolation.
    with pytest.MonkeyPatch.context() as isolation:
        isolation.setattr(service, "windows_folder", lambda: root / "windows" / "Latet")
        isolation.setattr(service, "LINUX_CONFIG", root / "linux" / "server.yaml")
        yield


class MemoryKeyring(KeyringBackend):
    """A keyring in memory: what a test keeps there is the test's alone, and the system's is never asked."""

    priority = -10  # never the one keyring would pick by itself

    def __init__(self) -> None:
        super().__init__()
        self.kept: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.kept.get((service, username))

    def set_password(self, service, username, password):
        self.kept[(service, username)] = password

    def delete_password(self, service, username):
        if self.kept.pop((service, username), None) is None:
            raise PasswordDeleteError(username)


class LockedKeyring(KeyringBackend):
    """A keyring that does not answer: a login keyring not unlocked yet, a session without D-Bus."""

    priority = -10

    def get_password(self, service, username):
        raise KeyringLocked("the keyring is locked")

    def set_password(self, service, username, password):
        raise KeyringLocked("the keyring is locked")

    def delete_password(self, service, username):
        raise KeyringLocked("the keyring is locked")


@pytest.fixture
def computer(tmp_path, monkeypatch):
    """This computer's Latet in folders of its own: its keyring off (LATET_KEYRING) and, for what asks it all the same,
    one in memory; no connection, no server named by a variable. Its home and its agents' settings are the test's too
    (`latet disconnect` puts the agents back): an agent whose own variable a fixture removes (`quiet` removes every
    CODEX_*) finds its settings in the test's home, never in yours."""
    monkeypatch.setenv("LATET_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("LATET_CONFIG", str(tmp_path / "config" / "config.yaml"))
    monkeypatch.setenv("LATET_KEYRING", "off")
    monkeypatch.setattr(keyring.core, "_keyring_backend", MemoryKeyring())
    for name in ("LATET_CONNECTION", "LATET_SERVER_URL", "LATET_SERVER_FINGERPRINT", "LATET_SERVER_ADMIN_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "home").mkdir(exist_ok=True)
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path / "home"))
    for name, folder in (("CLAUDE_CONFIG_DIR", ".claude"), ("CODEX_HOME", ".codex"), ("XDG_CONFIG_HOME", ".config")):
        monkeypatch.setenv(name, str(tmp_path / "home" / folder))
    return tmp_path


@pytest.fixture
def keyring_on(computer, monkeypatch):
    """The computer's keyring on: the one in memory, which a test may replace (``keyring.core._keyring_backend``)."""
    monkeypatch.setenv("LATET_KEYRING", "on")
    return keyring.core.get_keyring()


@pytest.fixture
def latet_server(computer):
    """A Latet server as a computer meets it, over HTTPS on 127.0.0.1 with a self-signed certificate."""
    server = FakeLatetServer(computer / "tls").start()
    yield server
    server.stop()


@pytest.fixture
def strict(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every body walk of a request's preparation without the new rule (``unknown_members="refuse"``): a member no
    profile declares refused as before the rule, where D6's string case and no exception take it."""
    from latet.gateway import mediate

    real_inspect, real_declared = mediate.inspect_body, mediate.declared_body_safe

    def inspect(*args, **kwargs):
        return real_inspect(*args, **{**kwargs, "unknown_members": "refuse"})

    def declared(*args, **kwargs):
        return real_declared(*args, **{**kwargs, "unknown_members": "refuse"})

    monkeypatch.setattr(mediate, "inspect_body", inspect)
    monkeypatch.setattr(mediate, "declared_body_safe", declared)


@pytest.fixture
def quiet(monkeypatch):
    """No agent of this computer applied again, no daemon running here, and this computer's identity known; and no
    agent around (the one these tests may run in): `latet connect` and `latet disconnect` refuse to run in one."""
    monkeypatch.setattr("latet.cli.admin.refresh_applied", lambda skip=None: [])
    monkeypatch.setattr("latet.config.detect_identity", lambda: LAPTOP)
    monkeypatch.setattr("latet.service.daemon.status", lambda port=None: Status(False))
    for name in list(os.environ):
        if name in _AGENT_VARIABLES or name.startswith(tuple(PREFIXES)):
            monkeypatch.delenv(name)


@pytest.fixture
def daemon_files(tmp_path, monkeypatch):
    """A computer's daemon in folders of its own, as ``test_exceptions_api``'s."""
    monkeypatch.setenv("LATET_ROOT_KEY", base64.b64encode(ROOT_KEY).decode())
    monkeypatch.setenv("LATET_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("LATET_CONFIG", str(tmp_path / "config.yaml"))
    return tmp_path


GOOGLE_VARS = (
    "GOOGLE_GENAI_USE_GCA",
    "GOOGLE_GENAI_USE_VERTEXAI",
    "GEMINI_DEFAULT_AUTH_TYPE",
    "GEMINI_CLI_HOME",
    "GEMINI_CLI_AUTH_OVERRIDE",
)


@pytest.fixture
def gemini_home(tmp_path, monkeypatch):
    """Gemini CLI's folder, here; and none of this shell's Google variables."""
    for name in GOOGLE_VARS:
        monkeypatch.delenv(name, raising=False)
    home = tmp_path / "gemini-home"
    (home / ".gemini").mkdir(parents=True)
    monkeypatch.setenv("GEMINI_CLI_HOME", str(home))
    monkeypatch.setenv("GEMINI_CLI_SYSTEM_SETTINGS_PATH", str(tmp_path / "system" / "settings.json"))
    monkeypatch.setenv("GEMINI_CLI_SYSTEM_DEFAULTS_PATH", str(tmp_path / "system" / "system-defaults.json"))
    monkeypatch.chdir(tmp_path)  # a folder with no .gemini of its own
    return home


def run_cli(*args, input=None):
    from typer.testing import CliRunner

    import latet.cli.admin  # noqa: F401 - registers the commands
    from latet.cli.main import app

    return CliRunner().invoke(app, list(args), input=input)


def connect_to(server):
    """`latet connect` to a FakeLatetServer, as a script of yours runs it where no terminal is there: with its
    fingerprint, its code on standard input (never on the command line), and --yes."""
    return run_cli(
        "connect", server.url, "--fingerprint", server.fingerprint, "--code", "-", "--yes", input=f"{server.code}\n"
    )
