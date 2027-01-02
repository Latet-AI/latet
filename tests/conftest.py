import atexit
import base64
import contextlib
import errno
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings

from latet.engine.detectors.gitleaks import GitleaksDetector
from latet.engine.detectors.pii import PiiDetector
from latet.engine.detectors.structural import AssignmentDetector, CredentialDetector, PrivateKeyDetector
from latet.engine.detectors.terms import IdentityDetector, LocalIdentity, Term, TermsDetector
from latet.engine.masker import Masker
from latet.engine.vault import Vault

ROOT_KEY = b"\x07" * 32

# The import-time baseline protects collection and module-scoped fixtures too. A fresh directory directly under
# the trusted checkout avoids a predictable scratch parent; runners can supply another owned root outside TEMP.
_ORIGINAL_HOME = os.path.normcase(os.path.abspath(Path.home()))
_PATH_HOME = Path.home
_HOME_OVERRIDE = os.environ.get("LATET_TEST_HOME_ROOT")
_HOME_ROOT = Path(_HOME_OVERRIDE).resolve() if _HOME_OVERRIDE else Path(__file__).resolve().parents[1]
if _HOME_ROOT.is_relative_to(Path(tempfile.gettempdir()).resolve()):
    raise RuntimeError("test home isolation requires LATET_TEST_HOME_ROOT outside system TEMP")
_HOMES = tempfile.mkdtemp(prefix="latet-test-homes-" if _HOME_OVERRIDE else ".latet-test-homes-", dir=_HOME_ROOT)
atexit.register(shutil.rmtree, _HOMES, ignore_errors=True)


def _home_environment(root: Path) -> dict[str, str]:
    paths = {
        "HOME": root,
        "USERPROFILE": root,
        "CLAUDE_CONFIG_DIR": root / ".claude",
        "CODEX_HOME": root / ".codex",
        "GEMINI_CLI_HOME": root,
        "XDG_CONFIG_HOME": root / ".config",
        "APPDATA": root / "roaming",
        "LOCALAPPDATA": root / "local",
    }
    for path in paths.values():
        path.mkdir(parents=True, exist_ok=True)
    environment = {name: str(path) for name, path in paths.items()}
    if os.name == "nt":
        environment.update(HOMEDRIVE=root.drive, HOMEPATH=str(root)[len(root.drive) :])
    return environment


os.environ.update(_home_environment(Path(_HOMES) / "collection"))

# Tests never touch the user's real configuration, data (a downloaded model, say) or OS keyring. Removed when the run
# ends, whatever its tests did: the keys the tests save are written in it.
_HERMETIC = tempfile.mkdtemp(prefix="latet-tests-")
if os.name != "nt":
    # macOS's TEMP is under /var, a link to /private/var, and Latet goes through no link to its data folder: the real
    # path. Not on Windows, where it would also spell out TEMP's short 8.3 names.
    _HERMETIC = os.path.realpath(_HERMETIC)
atexit.register(shutil.rmtree, _HERMETIC, ignore_errors=True)
os.environ["LATET_DATA_DIR"] = os.path.join(_HERMETIC, "data")
os.environ["LATET_CONFIG"] = os.path.join(_HERMETIC, "config.yaml")
# Nor Gemini CLI's settings of this machine, which its wrapper reads above yours.
os.environ["GEMINI_CLI_SYSTEM_SETTINGS_PATH"] = os.path.join(_HERMETIC, "gemini-cli", "settings.json")
os.environ["GEMINI_CLI_SYSTEM_DEFAULTS_PATH"] = os.path.join(_HERMETIC, "gemini-cli", "system-defaults.json")
os.environ.pop("GEMINI_CLI_AUTH_OVERRIDE", None)
# Nor your connection to a Latet server, nor your server: no test reads, changes or removes your connection file, or asks
# your server with your administration token (a test that needs a connection makes its own, tests/unit/conftest.py).
for _name in ("LATET_CONNECTION", "LATET_SERVER_URL", "LATET_SERVER_FINGERPRINT", "LATET_SERVER_ADMIN_TOKEN"):
    os.environ.pop(_name, None)
# Nor the accounts you trust in Latet's folder checks: a test that trusts one sets it.
os.environ.pop("LATET_TRUSTED_ACCOUNTS", None)
os.environ["LATET_ROOT_KEY"] = base64.b64encode(ROOT_KEY).decode()
os.environ["LATET_KEYRING"] = "off"  # keys saved by the tests go to files in the data folder above
# And what asks the keyring all the same (a server token's removal clears the keyring with LATET_KEYRING off too) asks
# one that keeps nothing, in this process and in the ones it starts; a test that needs a keyring puts one in memory.
os.environ["PYTHON_KEYRING_BACKEND"] = "keyring.backends.null.Keyring"

# Property-test depth: "dev" locally, "ci" in CI, "deep" for release checks (HYPOTHESIS_PROFILE).
_SLOW_OK = {"deadline": None, "suppress_health_check": [HealthCheck.too_slow]}
settings.register_profile("dev", max_examples=300, **_SLOW_OK)
settings.register_profile("ci", max_examples=3_000, **_SLOW_OK)
settings.register_profile("deep", max_examples=10_000, **_SLOW_OK)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))

EE_TESTS = Path(__file__).parent / "ee"


def pytest_addoption(parser):
    parser.addoption(
        "--without-ee",
        action="store_true",
        help="Run as the Community Edition alone: latet.ee cannot be imported, and tests/ee/ is not collected.",
    )


def pytest_configure(config):
    # A test still running LATET_TEST_HANG_SECONDS after it began is named with every thread's stack (CI sets it).
    config.pluginmanager.import_plugin("tests.hang_watch")
    if config.getoption("--without-ee"):
        sys.modules["latet.ee"] = None  # `import latet.ee` fails as if src/latet/ee/ were not there
        # A conftest of the files named on the command line (tests/server/'s) may have imported the server's database
        # before this: its migrations become what they are without src/latet/ee/.
        db = sys.modules.get("latet.server.db")
        if db is not None and "latet.ee.migrations" in db.MIGRATIONS:
            db.MIGRATIONS.remove("latet.ee.migrations")


def pytest_ignore_collect(collection_path, config):
    if config.getoption("--without-ee") and (collection_path == EE_TESTS or EE_TESTS in collection_path.parents):
        return True
    return None


def _no_events_left_by_a_tool_gone() -> None:
    """The events of every tool of ``sys.monitoring`` that nobody holds now turned off. After a property test fails,
    Hypothesis's explain phase traces lines as tool 3 and frees it (``hypothesis.internal.scrutineer.Tracer``, 6.168)
    without turning its line events off, which ``free_tool_id`` leaves on before Python 3.14: every line of Python run
    afterwards, by every later test of the run, goes through the instrumentation with nobody listening. In 0.19.0's
    whole suite the floor's property test failed at the 132nd file of 686, and later the step on a megabyte took 62.8 ms
    (44 alone), a change at the projects' cap 0.86 s (0.33) and a latet.yaml nested too deep more than the repository
    helper's 2 s (0.6): each failed. A tool still held (a debugger, coverage) is left as it is."""
    monitoring = sys.monitoring
    for tool in range(6):  # the tool ids there are
        if monitoring.get_tool(tool) is None and monitoring.get_events(tool) != monitoring.events.NO_EVENTS:
            monitoring.use_tool_id(tool, "latet tests")
            monitoring.set_events(tool, monitoring.events.NO_EVENTS)
            monitoring.free_tool_id(tool)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    """Each test, then whatever a failing property test's explanation left on (``_no_events_left_by_a_tool_gone``).

    A test bound on time runs with what the run held before it set aside (``as_a_server_is``): a full collection visits
    every object the process holds, those of every test before, and on GitHub's Linux runner with Python 3.12 one that
    came in a timed part held it for about a second. 0.19.0's merge failed three tests so, one at a time, on three runs:
    a line of commas split in 0.03 s here took 0.73 s against 0.5."""
    # Imported here: test_home_isolation runs this file alone, outside its package, and reads what it refuses.
    from .collected import as_a_server_is

    timed = item.get_closest_marker("timing") is not None
    try:
        with as_a_server_is() if timed else contextlib.nullcontext():
            return (yield)
    finally:
        _no_events_left_by_a_tool_gone()


@pytest.fixture(autouse=True)
def isolated_homes():
    """A fresh home for every test, before nested fixtures can remove an agent-specific override."""
    root = Path(tempfile.mkdtemp(prefix="case-", dir=_HOMES))
    # Owning this context avoids changing when a test's shared monkeypatch is undone relative to its other fixtures.
    with pytest.MonkeyPatch.context() as isolation:
        for name, value in _home_environment(root).items():
            isolation.setenv(name, value)

        def checked_home(cls):
            # Do not even ask the platform for its account-home fallback when a fixture drops its home variable.
            if not os.environ.get("USERPROFILE" if os.name == "nt" else "HOME"):
                raise RuntimeError("test home isolation lost its home variable")
            home = _PATH_HOME()
            if os.path.normcase(os.path.abspath(home)) == _ORIGINAL_HOME:
                raise RuntimeError("test home isolation reached the original home")
            return home

        isolation.setattr(Path, "home", classmethod(checked_home))
        try:
            checked_home(Path)
            yield
            checked_home(Path)
        finally:
            shutil.rmtree(root, ignore_errors=True)


@pytest.fixture(autouse=True)
def no_trusted_accounts_from_the_registry():
    """On Windows LATET_TRUSTED_ACCOUNTS is read from the registry's environments (R30): no test reads yours; one that
    trusts an account doubles the reader (tests/unit/test_folder_trust.py). The registry is never written."""
    from latet.storage import folders

    with pytest.MonkeyPatch.context() as isolation:
        isolation.setattr(folders, "environment_value", lambda scope: None, raising=False)
        yield


@pytest.fixture(autouse=True)
def stored_vault_texts_prefetched_first():
    """An API key's vault reads a text in a call leaving unasked the words of the fakes it holds, safe only where the
    call asked for its texts' words first (``StoredVault.prefetched_first``): in the tests, a call that did not fails."""
    from latet.engine.stored import StoredVault

    with pytest.MonkeyPatch.context() as checked:
        checked.setattr(StoredVault, "prefetched_first", True)
        yield


@pytest.fixture(autouse=True)
def repositories_read_in_this_process():
    """The repositories a computer remembers read by a helper in a thread of the test's process
    (``tests/repository_children.py``), where a test's monkeypatches reach it, in a place of the test's own: the
    daemon's helper process is the tests' that ask for it (``real_repository_helper``)."""
    from latet import repository_io

    from .repository_children import InProcessChild

    with pytest.MonkeyPatch.context() as reads:
        reads.setattr(repository_io, "launch", InProcessChild)
        reads.setattr(repository_io, "READER", repository_io.RepositoryReader())
        yield


@pytest.fixture
def real_repository_helper(repositories_read_in_this_process):
    """The daemon's own helper process reads the repositories remembered (``repository_io._launch``)."""
    from latet import repository_io

    with pytest.MonkeyPatch.context() as reads:
        reads.setattr(repository_io, "launch", repository_io._launch)
        reads.setattr(repository_io, "READER", repository_io.RepositoryReader())
        yield


@pytest.fixture
def chmod_refused(monkeypatch):
    """chmod as a mount that shows files as another owner's answers it: refused."""

    def refused(path, mode, *args, **kwargs):
        raise PermissionError(errno.EPERM, "Operation not permitted", os.fspath(path))

    monkeypatch.setattr(os, "chmod", refused)


@pytest.fixture
def launched(tmp_path, monkeypatch):
    """What the agent was started with: its arguments, its variables and its settings file (read while
    it runs: it is gone after)."""
    from latet import wrappers
    from latet.integrations.routes import ROUTE_VARS

    for var in ROUTE_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LATET_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("LATET_CONFIG", str(tmp_path / "config.yaml"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    (tmp_path / "claude").mkdir()
    (tmp_path / "codex").mkdir()
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr("latet.cli.main._ensure_daemon", lambda **_kwargs: None)
    monkeypatch.setattr(wrappers, "codex_version", lambda exe="codex": (0, 161, 0))
    monkeypatch.setattr(wrappers, "codex_uses_chatgpt", lambda exe="codex": False)
    # OpenCode at its verified carrier (P2-8a, `latet.launch_carriers`): never this computer's `opencode --version`.
    monkeypatch.setattr(wrappers, "opencode_version", lambda exe="opencode": (1, 19, 5), raising=False)
    monkeypatch.setattr(wrappers, "_codex_policy_paths", lambda: (tmp_path / "absent-policy.toml",))
    runs: list[dict] = []

    def run(argv, env, **_kwargs):
        settings = argv[argv.index("--settings") + 1] if "--settings" in argv else None
        content = json.loads(Path(settings).read_text("utf-8")) if settings else None
        profile_path = profile_text = None
        if argv[0] == "codex" and "--profile" in argv:
            name = argv[argv.index("--profile") + 1]
            if name.startswith("latet-"):
                profile_path = tmp_path / "codex" / f"{name}.config.toml"
                profile_text = profile_path.read_text("utf-8")
        runs.append(
            {
                "argv": argv,
                "env": env,
                "settings": settings,
                "content": content,
                "profile_path": profile_path,
                "profile_text": profile_text,
            }
        )
        return 0

    monkeypatch.setattr(wrappers, "run", run)

    def no_launch(*_args, **_kwargs):
        from latet.launch_session import LaunchControlUnavailable

        raise LaunchControlUnavailable()

    # Existing wrapper controls never dial a daemon after lifecycle wiring.
    # The two causal/green carrier rows override these exact thin adapters.
    monkeypatch.setattr(wrappers, "_launch_call", no_launch, raising=False)
    monkeypatch.setattr(
        wrappers, "_launch_hold", lambda *_args, **_kwargs: pytest.fail("nothing to hold"), raising=False
    )
    # No test dials a daemon: the one that hands AWS credentials over replaces this below.
    monkeypatch.setattr(wrappers, "hold_aws_session", lambda session, config=None: pytest.fail("nothing to hold"))
    added: list[tuple[str, str]] = []
    monkeypatch.setattr(
        wrappers, "destination_for", lambda url, agent, config=None, **_kwargs: added.append((url, agent)) or "acme"
    )
    return runs, added, tmp_path


@pytest.fixture
def vault():
    return Vault(ROOT_KEY)


@pytest.fixture
def masker(vault):
    detectors = [
        GitleaksDetector(),
        AssignmentDetector(),
        PrivateKeyDetector(),
        CredentialDetector(),
        PiiDetector(),
        TermsDetector([Term("Acme Corp", "CLIENT")]),
        IdentityDetector(LocalIdentity(username="marc", full_name="Marco Ferretti")),
    ]
    return Masker(vault, detectors)
