"""Latet comes from its releases on GitHub, never from PyPI: the wheel of the latest release (it carries the
dashboard), with local name detection and the text in images. What `latet upgrade` installs, and what the
commands say when those two are missing."""

import contextlib
import errno
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

import latet.cli.admin as admin  # registers upgrade
import latet.cli.agent as agent_module
from latet import releases, sudo
from latet.cli.main import app
from latet.service import daemon

from ..conftest import ROOT_KEY
from .owners import PERSON, ROOT, run_as

WHEEL = "https://github.com/Latet-AI/latet/releases/download/v1.2.0/latet-1.2.0-py3-none-any.whl"
LATEST = {
    "tag_name": "v1.2.0",
    "assets": [
        {"name": "install.sh", "browser_download_url": WHEEL.replace("latet-1.2.0-py3-none-any.whl", "install.sh")},
        {"name": "latet-1.2.0.tar.gz", "browser_download_url": WHEEL.replace("-py3-none-any.whl", ".tar.gz")},
        {"name": "latet-1.2.0-py3-none-any.whl", "browser_download_url": WHEEL},
    ],
}


TAG_PAGE = "https://github.com/Latet-AI/latet/releases/tag/v1.2.0"


def _github(status: int = 200, body: object = LATEST, page: str | None = None) -> httpx.Client:
    """GitHub's API answering ``status`` with ``body``; the page of the latest release redirecting to ``page``
    (None: not found)."""

    def answer(request: httpx.Request) -> httpx.Response:
        if str(request.url) == releases.LATEST_PAGE:
            return httpx.Response(302, headers={"location": page}) if page else httpx.Response(404)
        assert str(request.url) == releases.LATEST
        return httpx.Response(status, json=body)

    return httpx.Client(transport=httpx.MockTransport(answer))


def test_the_latest_release_is_the_wheel_on_github():
    release = releases.latest(_github())
    assert (release.version, release.wheel) == ("1.2.0", WHEEL)
    assert release.requirement() == f"latet[ner,ocr] @ {WHEEL}"
    assert release.requirement(extras=False) == f"latet @ {WHEEL}"


def test_a_release_with_no_tag_name_takes_its_version_from_its_wheel():
    release = releases.latest(_github(body={**LATEST, "tag_name": ""}))
    assert (release.version, release.wheel) == ("1.2.0", WHEEL)


ELSEWHERE = {"name": "latet-1.2.0-py3-none-any.whl", "browser_download_url": "https://evil.example/latet.whl"}
LIMIT = "GitHub's API answered 403 (it takes 60 requests an hour from one address)"


@pytest.mark.parametrize(
    ("status", "body", "said"),
    [
        (404, {"message": "Not Found"}, f"there is no release of Latet yet ({releases.PAGE})"),
        (200, {"tag_name": "v1.2.0", "assets": []}, f"the latest release has no wheel of Latet ({releases.PAGE})"),
        (200, {"tag_name": "v1.2.0", "assets": [ELSEWHERE]}, "no wheel"),  # only from Latet's own releases
        (200, ["not", "a", "release"], "could not be read"),
        (403, {"message": "API rate limit exceeded"}, LIMIT),  # and the page names no release either
        (502, {"message": "Bad Gateway"}, "GitHub's API answered 502"),
    ],
)
def test_no_release_says_why(status, body, said):
    with pytest.raises(releases.ReleaseError) as caught:
        releases.latest(_github(status, body))
    assert said in str(caught.value)


@pytest.mark.parametrize("status", [403, 429, 500])
def test_where_the_api_does_not_answer_the_page_of_the_latest_release_names_it(status):
    """GitHub's API takes 60 requests an hour from one address: its page is not counted, and GitHub redirects it to
    the release's tag. The wheel is named after the tag, as the release workflow makes it."""
    assert releases.latest(_github(status, {"message": "no"}, page=TAG_PAGE)) == releases.Release("1.2.0", WHEEL)


@pytest.mark.parametrize(
    "page",
    [
        "https://github.com/Latet-AI/latet/releases",  # no release: GitHub sends the list
        "https://github.com/someone/else/releases/tag/v1.2.0",  # not Latet's own
        "https://github.com/Latet-AI/latet/releases/tag/latest-build",  # not a version
    ],
)
def test_a_page_that_names_no_release_of_latet_is_not_followed(page):
    with pytest.raises(releases.ReleaseError, match=r"GitHub's API answered 403"):
        releases.latest(_github(403, {"message": "API rate limit exceeded"}, page=page))


def test_github_out_of_reach_says_so():
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no network")

    with pytest.raises(releases.ReleaseError, match="GitHub could not be reached"):
        releases.latest(httpx.Client(transport=httpx.MockTransport(fail)))


# --- the extras the installed Latet has ---------------------------------------------------------------
# uv installs a tool with exactly the extras its requirement names, and uninstalls those it leaves out: a server
# installed with `latet[server]`, as Server operations says, lost psycopg and redis on `latet upgrade`, which named
# only ner and ocr, and `latet server run` then refused to start. The upgrade names every extra the installed Latet
# has, beside name detection and the text in images.

INSTALLED_WHEEL = "https://github.com/Latet-AI/latet/releases/download/v1.1.0/latet-1.1.0-py3-none-any.whl"


def _receipt(
    folder: Path, extras: list[str] | None = None, text: str | bytes | None = None, commands: str = "/tools"
) -> Path:
    """uv's receipt in the folder of a Latet installed as a tool: its requirement with ``extras`` (None: with none), its
    commands in ``commands``; or ``text`` as it is."""
    folder.mkdir(parents=True, exist_ok=True)
    receipt = folder / "uv-receipt.toml"
    if text is None:
        named = f", extras = {json.dumps(extras)}" if extras is not None else ""
        latet, daemon = (json.dumps(f"{Path(commands).as_posix()}/{name}") for name in ("latet", "latet-daemon"))
        text = (
            f'[tool]\nrequirements = [{{ name = "latet"{named}, url = "{INSTALLED_WHEEL}" }}]\n'
            'python = ">=3.12, <3.14"\n'
            f'entrypoints = [\n    {{ name = "latet", install-path = {latet}, from = "latet" }},\n'
            f'    {{ name = "latet-daemon", install-path = {daemon}, from = "latet" }},\n]\n'
        )
    receipt.write_bytes(text if isinstance(text, bytes) else text.encode())
    return receipt


def test_a_requirement_names_the_extras_the_installed_latet_has_beside_names_and_images():
    release = releases.Release("1.2.0", WHEEL)
    assert release.requirement(keep={"server"}) == f"latet[ner,ocr,server] @ {WHEEL}"
    assert release.requirement(keep={"server", "ldap"}) == f"latet[ldap,ner,ocr,server] @ {WHEEL}"
    assert release.requirement(keep=["server", "ner"]) == f"latet[ner,ocr,server] @ {WHEEL}"
    assert release.requirement(keep=()) == f"latet[ner,ocr] @ {WHEEL}"
    # Without name detection and the text in images, where they cannot be installed: the other extras stay.
    assert release.requirement(extras=False, keep={"server"}) == f"latet[server] @ {WHEEL}"
    assert release.requirement(extras=False, keep={"ocr", "server"}) == f"latet[server] @ {WHEEL}"
    assert release.requirement(extras=False, keep={"ner"}) == f"latet @ {WHEEL}"
    # Exactly the extras given: the command a Latet was installed with.
    assert releases.named({"server"}, WHEEL) == f"latet[server] @ {WHEEL}"
    assert releases.named((), WHEEL) == f"latet @ {WHEEL}"


@pytest.mark.parametrize(
    "extra", ["server] @ https://evil.example/latet.whl", "a b", "-x", "server\n", "\N{CYRILLIC SMALL LETTER DZE}erver"]
)
def test_a_requirement_never_takes_what_is_no_name_of_an_extra(extra):
    with pytest.raises(ValueError, match="not the names of extras"):
        releases.Release("1.2.0", WHEEL).requirement(keep={extra})


def test_the_extras_installed_are_read_from_uvs_receipt_in_the_folder_of_the_latet_that_runs(tmp_path, monkeypatch):
    """The receipt is uv's own record of the requirement it installed, extras included: what it replaces."""
    import sys

    assert releases._tool_folder() == Path(sys.prefix)  # a tool's environment is its folder in uv's
    monkeypatch.setattr(releases, "_tool_folder", lambda: tmp_path)
    _receipt(tmp_path, ["server"])
    assert releases.installed_extras() == {"server"}
    _receipt(tmp_path, ["ner", "ocr", "server"])
    assert releases.installed_extras() == {"ner", "ocr", "server"}
    _receipt(tmp_path)  # installed with no extra: none, and none is taken from the packages installed here
    assert releases.installed_extras() == set()
    # An older uv wrote the requirement as it was given; names are compared as uv compares them.
    _receipt(tmp_path, text=f'[tool]\nrequirements = ["Latet[Server, ner] @ {WHEEL}"]\n')
    assert releases.installed_extras() == {"server", "ner"}
    # The packages installed beside it (`--with`) have extras of their own: Latet's alone count.
    _receipt(
        tmp_path,
        text='[tool]\nrequirements = [{ name = "rich", extras = ["jupyter"] }, { name = "latet", extras = ["server"] }]\n',
    )
    assert releases.installed_extras() == {"server"}
    # Latet named twice (`uv tool install latet --with "latet[server]"`): the extras of both.
    _receipt(
        tmp_path,
        text='[tool]\nrequirements = [{ name = "latet", url = "x" }, { name = "latet", extras = ["server"] }]\n',
    )
    assert releases.installed_extras() == {"server"}


# The server's packages (PyJWT for single sign-on, on the Enterprise branch), and the text in images'.
INSTALLED = {"psycopg", "redis", "numpy", "pyjwt", "onnxruntime", "pillow"}


@pytest.mark.parametrize(
    "receipt",
    [
        None,  # not installed by uv: no receipt
        "[tool\nrequirements = [",  # not TOML
        b'[tool]\nrequirements = [{ name = "latet", extras = ["\xff"] }]\n',  # not UTF-8
        '[tool]\nrequirements = "latet[server]"\n',  # of another form
        '[tool]\nrequirements = [{ name = "rich" }]\n',  # no Latet in it
        '[tool]\nrequirements = [{ name = "latet", extras = "server" }]\n',
        '[tool]\nrequirements = [{ name = "latet", extras = ["server] @ https://evil.example/latet.whl ; x"] }]\n',
        '[tool]\nrequirements = ["latet[server,ner;x] @ https://evil.example/latet.whl"]\n',
        '[tool]\nrequirements = ["latet[server @ https://evil.example/latet.whl"]\n',  # a bracket left open
    ],
)
def test_a_receipt_missing_or_unreadable_gives_the_extras_whose_packages_are_all_installed(
    tmp_path, monkeypatch, receipt
):
    """Read from Latet's own metadata: each extra with the packages it brings. Never an extra that is no name."""
    monkeypatch.setattr(releases, "_tool_folder", lambda: tmp_path)
    if receipt is not None:
        _receipt(tmp_path, text=receipt)
    monkeypatch.setattr(releases, "_installed", lambda name: name in INSTALLED)
    assert releases.installed_extras() == {"ocr", "server"}  # tokenizers, which ner needs, is not installed


def test_a_receipt_that_is_a_folder_gives_the_extras_whose_packages_are_installed(tmp_path, monkeypatch):
    monkeypatch.setattr(releases, "_tool_folder", lambda: tmp_path)
    (tmp_path / "uv-receipt.toml").mkdir()
    monkeypatch.setattr(releases, "_installed", lambda name: name in INSTALLED)
    assert releases.installed_extras() == {"ocr", "server"}


def test_the_packages_installed_here_agree_with_what_names_and_images_need(tmp_path, monkeypatch):
    """No receipt, the real metadata and packages of this environment: as `latet ner` and `latet ocr` find them."""
    from latet.engine.detectors import ner
    from latet.vision import models

    monkeypatch.setattr(releases, "_tool_folder", lambda: tmp_path)
    found = releases.installed_extras()
    assert ("ner" in found) == ner.runtime_available() and ("ocr" in found) == models.runtime_available()
    assert found <= {"ner", "ocr", "server", "ldap"}
    assert "ldap" not in found or importlib.util.find_spec("ldap3") is not None


def test_a_server_without_its_extra_is_told_an_install_that_keeps_the_others_and_the_folders():
    """What an operator whose upgrade took `server` away follows: the extras kept, the Pythons asked, the folders."""
    from latet.server import instance

    assert f'--python "{releases.PYTHONS}"' in instance.EXTRA and '"latet[ner,ocr,server] @ ' in instance.EXTRA
    assert "UV_" in instance.EXTRA and "--force" not in instance.EXTRA


def test_every_package_of_an_extra_is_named_for_that_extra_alone():
    """The packages are read for an extra whose markers name it alone (`extra == 'server'`): one under a further
    condition too (a platform) is not looked for, and an extra made of those only would never be found."""
    requires = releases._requires()
    if requires is None:
        pytest.skip("Latet has no metadata here")
    markers = [line.partition(";")[2] for line in requires if "extra" in line.partition(";")[2]]
    assert markers and all(releases._ONLY_EXTRA.fullmatch(marker) for marker in markers), markers


def test_a_latet_with_no_metadata_and_no_receipt_has_no_extra_to_keep(tmp_path, monkeypatch):
    monkeypatch.setattr(releases, "_tool_folder", lambda: tmp_path)
    monkeypatch.setattr(releases, "_requires", lambda: None)
    assert releases.installed_extras() == set()


# --- latet upgrade ------------------------------------------------------------------------------------


@pytest.fixture
def upgrade(monkeypatch, tmp_path):
    """`latet upgrade` with GitHub, uv and the daemon replaced: what it runs, in order. The Latet that runs it
    has neither name detection nor the text in images, unless a test says so: uv's receipt in its folder
    (``releases._tool_folder()``) names no extra."""
    from latet.engine.detectors import ner
    from latet.service import daemon
    from latet.vision import models

    tools = tmp_path / "tools"  # uv's tool folder
    _receipt(tools / "latet")
    monkeypatch.setattr(releases, "_tool_folder", lambda: tools / "latet")
    (tmp_path / "uv-tool-dir.txt").write_text(str(tools), encoding="utf-8")
    calls: list[list[str]] = []
    failing: set[str] = set()  # the requirements uv cannot install

    def run(argv, check=False, **kwargs):
        if [str(a) for a in argv[1:]] == ["tool", "dir"]:  # what uv-tool-dir.txt says; uv cannot say without it
            said = tmp_path / "uv-tool-dir.txt"
            if not said.exists():
                return subprocess.CompletedProcess(argv, 2, stdout="", stderr="error: no tool folder")
            return subprocess.CompletedProcess(argv, 0, stdout=said.read_text(encoding="utf-8") + "\n", stderr="")
        if argv[0] == "/usr/sbin/lsof":  # macOS is asked whose the port is: nothing listens there
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="")
        calls.append([str(a) for a in argv])
        return subprocess.CompletedProcess(argv, 1 if argv[-1] in failing else 0)

    monkeypatch.setattr(releases, "latest", lambda client=None: releases.Release("1.2.0", WHEEL))
    monkeypatch.setattr(shutil, "which", lambda name: f"/tools/{name}")
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(False, port=5283))  # none: never asked
    monkeypatch.setattr(daemon, "stop", lambda: calls.append(["daemon stop"]) or True)
    monkeypatch.setattr(daemon, "start", lambda: calls.append(["daemon start"]) or daemon.Status(True, port=5283))
    monkeypatch.setattr(ner, "runtime_available", lambda: False)
    monkeypatch.setattr(models, "runtime_available", lambda: False)
    monkeypatch.setattr(admin, "_running_files_stay", lambda: False)  # macOS and Linux; Windows has tests of its own
    for name in list(os.environ):  # no agent around, the one these tests may run in: a test sets one where it wants
        if name in {m for markers in agent_module.MARKERS.values() for m in markers} | {"AGENT"}:
            monkeypatch.delenv(name)
    return calls, failing


# The Pythons CI tests Latet on: on a newer one, dependencies such as google-re2 may have no wheel yet.
INSTALL = ["/tools/uv", "tool", "install", "--upgrade", "--python", ">=3.12,<3.15"]


def test_upgrade_installs_the_latest_release_with_names_and_images(upgrade):
    calls, _ = upgrade
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 0, result.output
    assert calls == [
        ["daemon stop"],
        [*INSTALL, f"latet[ner,ocr] @ {WHEEL}"],
        ["/tools/latet", "agents", "refresh"],  # the new version applies the new plugin
        ["/tools/latet", "start"],
    ]
    assert "1.2.0" in result.output


def test_with_sudo_a_persons_own_latet_is_not_upgraded(upgrade, monkeypatch):
    monkeypatch.setenv("SUDO_UID", str(PERSON))
    run_as(monkeypatch, ROOT)
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 2
    assert result.output == "`latet upgrade` works in your own home: run it as yourself, without sudo.\n"
    assert upgrade[0] == []


@pytest.mark.skipif(os.name == "nt", reason="sudo's root has a home of its own on macOS and Linux")
@pytest.mark.parametrize("fails", [False, True], ids=["installed", "uv-failed"])
def test_with_sudo_a_latet_of_the_whole_computer_is_upgraded_and_the_home_left_alone(upgrade, monkeypatch, fails):
    """Installed by root for everyone: root upgrades it. The person's daemon is stopped, which writes nothing, before
    its files are replaced; the copy of their data and their agents' settings are theirs to do: as root, each would
    leave files of root's in their home. uv itself works in root's."""
    calls, failing = upgrade
    home = Path.home()
    stopped_with: list[tuple[str | None, int]] = []
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(True, pid=4242, port=5283))
    monkeypatch.setattr(daemon, "stop", lambda: stopped_with.append((os.environ.get("LATET_DATA_DIR"), len(calls))))
    monkeypatch.setattr(daemon, "wait_exit", lambda pid, timeout=15.0: True)
    monkeypatch.setenv("SUDO_UID", str(PERSON))
    monkeypatch.setenv("UV_CACHE_DIR", str(home / ".cache" / "uv"))
    monkeypatch.setenv("UV_FIND_LINKS", os.pathsep.join(["/srv/wheels", str(home / "wheels")]))
    monkeypatch.setenv("LATET_TEST_KEPT", os.pathsep.join(["/srv/one", "home"]))
    monkeypatch.setenv("LATET_DATA_DIR", str(home / "latet"))
    monkeypatch.setenv("PATH", str(home / "bin"))
    for name, value in dict(os.environ).items():  # put back after the test: the command changes them
        monkeypatch.setenv(name, value)
    run_as(monkeypatch, ROOT, owners={Path(sudo.__file__): ROOT})
    if fails:
        failing.update({f"latet[ner,ocr] @ {WHEEL}", f"latet @ {WHEEL}"})
    seen: list[dict[str, str]] = []
    run = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: seen.append(dict(os.environ)) or run(*a, **k))
    before = sorted(home.rglob("*"))
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == (1 if fails else 0), result.output
    assert {call[0] for call in calls} == {"/tools/uv"}  # no daemon started, no agent's settings
    assert stopped_with == [(str(home / "latet"), 0)]  # the person's, before anything is installed
    said = " ".join(result.output.split())
    assert said.index("takes no copy of your vault") < said.index("installed." if not fails else "The upgrade failed")
    assert "`latet backup` as yourself" in said and "`latet start`" in said  # the daemon is the person's to start
    assert ("run `latet agents refresh` and `latet start`" in said) is not fails
    for environment in seen:
        assert environment["HOME"] == os.path.expanduser("~root")
        assert [n for n, value in environment.items() if n != "PATH" and str(home) in value] == []
        assert environment["LATET_TEST_KEPT"] == os.pathsep.join(["/srv/one", "home"])
    assert sorted(home.rglob("*")) == before


@pytest.mark.skipif(os.name == "nt", reason="sudo's root has a home of its own on macOS and Linux")
def test_an_upgrade_with_sudo_sees_through_a_home_reached_by_a_link(upgrade, monkeypatch, tmp_path):
    _calls, _ = upgrade
    home, linked = Path.home(), tmp_path / "tom"
    linked.symlink_to(home, target_is_directory=True)
    monkeypatch.setenv("SUDO_UID", str(PERSON))
    monkeypatch.setenv("UV_CACHE_DIR", str(home.resolve() / ".cache" / "uv"))
    monkeypatch.setenv("HOME", str(linked))
    monkeypatch.setattr(Path, "home", lambda: Path(os.environ["HOME"]))
    run_as(monkeypatch, ROOT, owners={Path(sudo.__file__): ROOT})
    seen: list[dict[str, str]] = []
    run = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: seen.append(dict(os.environ)) or run(*a, **k))
    assert CliRunner().invoke(app, ["upgrade"]).exit_code == 0
    assert seen and all("UV_CACHE_DIR" not in environment for environment in seen)


def test_an_upgrade_with_sudo_whose_daemon_does_not_end_installs_nothing(upgrade, monkeypatch):
    calls, _ = upgrade
    monkeypatch.setenv("SUDO_UID", str(PERSON))
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(True, pid=4242, port=5283))
    monkeypatch.setattr(daemon, "wait_exit", lambda pid, timeout=15.0: False)
    run_as(monkeypatch, ROOT, owners={Path(sudo.__file__): ROOT})
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 1 and "nothing installed" in result.output
    assert calls == [["daemon stop"]]


@pytest.mark.parametrize(
    ("home_of", "latet_of", "in_it", "refused"),
    [
        (ROOT, ROOT, True, False),  # macOS: root's own Latet, in /var/root
        (PERSON, ROOT, False, False),  # one for the whole computer
        (PERSON, ROOT, True, True),  # the person's, whose files an earlier sudo left root's
        (PERSON, PERSON, False, True),
    ],
)
def test_whose_latet_an_upgrade_as_root_upgrades(upgrade, monkeypatch, tmp_path, home_of, latet_of, in_it, refused):
    file = Path(sudo.__file__)
    home = file.parents[1] if in_it else tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: home)
    for name in ("SUDO_UID", "DOAS_USER"):
        monkeypatch.delenv(name, raising=False)
    run_as(monkeypatch, ROOT, "darwin", owners={home: home_of, file: latet_of}, tom=tmp_path / "tom")
    result = CliRunner().invoke(app, ["upgrade"])
    assert (result.exit_code, upgrade[0] == []) == ((2, True) if refused else (0, False)), result.output


def test_upgrade_waits_for_the_daemon_s_process_to_end_before_uv_replaces_its_files(upgrade, monkeypatch):
    """The daemon's port closes before its process ends (it still closes its vault and history), and on Windows uv
    replacing the files of a program that runs leaves the install half gone."""
    from latet.service import daemon

    calls, _ = upgrade
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(True, pid=4242, port=5283))
    monkeypatch.setattr(daemon, "wait_exit", lambda pid, timeout=15.0: calls.append(["wait", str(pid)]) or True)
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 0, result.output
    assert calls[:3] == [["daemon stop"], ["wait", "4242"], [*INSTALL, f"latet[ner,ocr] @ {WHEEL}"]]


@pytest.mark.parametrize("windows", [False, True], ids=["posix", "windows"])
def test_an_upgrade_whose_daemon_does_not_end_installs_nothing_and_copies_nothing(installation, monkeypatch, windows):
    """Each try would otherwise leave a copy, and push out the oldest, which may be the one that leads back."""
    from latet.service import daemon

    calls, data, _, _ = installation
    started: list[list[str]] = []
    monkeypatch.setattr(admin, "_running_files_stay", lambda: windows)
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **kwargs: started.append(list(argv)))
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(True, pid=4242, port=5283))
    monkeypatch.setattr(daemon, "wait_exit", lambda pid, timeout=15.0: False)
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 1, result.output
    assert "The daemon did not stop: nothing installed. Try again." in " ".join(result.output.split())
    assert calls == [["daemon stop"]] and started == []  # neither uv nor the window that runs it
    assert not (data / "backups").exists()


def test_an_upgrade_with_no_daemon_running_waits_for_no_process_an_old_pid_file_names(upgrade, monkeypatch):
    """A daemon.pid left by a daemon that did not stop on its own (the computer shut down) can name another program
    since: waited for, it would hold the upgrade, then stop it."""
    from latet.service import daemon

    calls, _ = upgrade
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(False, pid=4242, port=5283))
    waited: list[int] = []
    monkeypatch.setattr(daemon, "wait_exit", lambda pid, timeout=15.0: waited.append(pid) or False)
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 0, result.output
    assert waited == [] and [*INSTALL, f"latet[ner,ocr] @ {WHEEL}"] in calls


def test_upgrade_goes_on_without_names_and_images_where_they_cannot_be_installed(upgrade):
    calls, failing = upgrade
    failing.add(f"latet[ner,ocr] @ {WHEEL}")
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 0, result.output
    assert [c[-1] for c in calls if c[:3] == INSTALL[:3]] == [f"latet[ner,ocr] @ {WHEEL}", f"latet @ {WHEEL}"]
    assert "without them" in result.output
    # The run ends saying what is off, and how to try again.
    assert result.output.rstrip().splitlines()[-1] == (
        "Off: name detection and the text in images, which uv could not install here. `latet upgrade` tries again."
    )


@pytest.mark.parametrize("extra", ["ner", "ocr"])
def test_an_upgrade_never_takes_away_names_or_images_the_installed_latet_has(upgrade, monkeypatch, extra):
    """uv could not install the release with them (a network blip, a newer Python with no ONNX Runtime for it):
    installing it without them would uninstall what this Latet has. The upgrade fails instead, and the Latet
    that was there starts again."""
    from latet.engine.detectors import ner
    from latet.vision import models

    calls, failing = upgrade
    monkeypatch.setattr(ner if extra == "ner" else models, "runtime_available", lambda: True)
    failing.add(f"latet[ner,ocr] @ {WHEEL}")
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 1, result.output
    assert [c[-1] for c in calls if c[:3] == INSTALL[:3]] == [f"latet[ner,ocr] @ {WHEEL}"]  # never without them
    assert calls[-1] == ["daemon start"] and ["/tools/latet", "agents", "refresh"] not in calls
    assert "without them" not in result.output
    assert result.output.rstrip().splitlines()[-1] == (
        "The upgrade failed: uv could not install it with name detection and the text in images, which this "
        "Latet has. Latet is as it was."
    )


def _installs(calls: list[list[str]]) -> list[str]:
    return [call[-1] for call in calls if call[:3] == INSTALL[:3]]


def test_an_upgrade_keeps_every_extra_the_installed_latet_has(upgrade):
    """A server installed with `latet[server]` keeps psycopg and redis, and gets name detection and the text in
    images as every Latet does."""
    calls, _ = upgrade
    _receipt(releases._tool_folder(), ["server"])
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 0, result.output
    assert _installs(calls) == [f"latet[ner,ocr,server] @ {WHEEL}"]


def test_where_names_and_images_cannot_be_installed_the_other_extras_stay(upgrade):
    calls, failing = upgrade
    _receipt(releases._tool_folder(), ["server"])
    failing.add(f"latet[ner,ocr,server] @ {WHEEL}")
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 0, result.output
    assert _installs(calls) == [f"latet[ner,ocr,server] @ {WHEEL}", f"latet[server] @ {WHEEL}"]
    assert result.output.rstrip().splitlines()[-1].startswith("Off: name detection and the text in images")


@pytest.mark.parametrize("extra", ["ner", "ocr"])
def test_names_or_images_the_receipt_names_are_never_taken_away(upgrade, extra):
    """uv installed this Latet with them, and would uninstall them: the upgrade fails instead, whatever the packages
    found here say."""
    calls, failing = upgrade
    _receipt(releases._tool_folder(), [extra, "server"])
    failing.add(f"latet[ner,ocr,server] @ {WHEEL}")
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 1, result.output
    assert _installs(calls) == [f"latet[ner,ocr,server] @ {WHEEL}"]  # never without them
    assert calls[-1] == ["daemon start"]
    assert result.output.rstrip().endswith("Latet is as it was.")


@pytest.mark.parametrize(
    ("installed", "named"),
    [
        (set(), "ner,ocr"),
        # the server extra's packages (numpy since 0.11's index, PyJWT on the Enterprise branch)
        ({"numpy", "psycopg", "pyjwt", "redis"}, "ner,ocr,server"),
        (INSTALLED | {"tokenizers"}, "ner,ocr,server"),
    ],
)
def test_with_no_receipt_to_read_an_upgrade_names_no_fewer_extras_than_names_and_images(
    upgrade, monkeypatch, installed, named
):
    calls, _ = upgrade
    (releases._tool_folder() / "uv-receipt.toml").unlink()
    monkeypatch.setattr(releases, "_installed", lambda name: name in installed)
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 0, result.output
    assert _installs(calls) == [f"latet[{named}] @ {WHEEL}"]


def test_upgrade_that_cannot_look_up_the_release_says_why_and_where_to_go(upgrade, monkeypatch):
    calls, _ = upgrade

    def none(client=None):
        raise releases.ReleaseError(LIMIT)

    monkeypatch.setattr(releases, "latest", none)
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 1
    assert result.output.splitlines()[0] == f"Could not look up the latest release: {LIMIT}."
    assert releases.PAGE in result.output and "LATET_SOURCE" in result.output  # the way out
    assert calls == []  # not even stopped


def _unreachable(client=None):
    raise releases.ReleaseError(LIMIT)


def test_by_hand_the_installer_is_told_the_extras_the_installed_latet_has(upgrade, monkeypatch):
    calls, _ = upgrade
    _receipt(releases._tool_folder(), ["server"])
    monkeypatch.setattr(releases, "latest", _unreachable)
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 1 and calls == []
    assert 'LATET_SOURCE set to "latet[ner,ocr,server] @ <its wheel>"' in result.output, result.output


# --- a Latet installed in folders of its own ------------------------------------------------------------------
# uv installs a tool in the folders its UV_* variables name, its own by default: a server installed with
# UV_TOOL_DIR=/opt/latet/tools (Server operations) was never upgraded by `latet upgrade`, which installed a second
# Latet in root's home and started that. It stops instead, nothing changed, and says the command to run.


def _elsewhere(tmp_path: Path, monkeypatch, extras: list[str] | None = None) -> "releases.Folders":
    """The Latet that runs installed by uv in folders of its own (/opt/latet/...), with a Python uv installed there."""
    folder = tmp_path / "opt" / "tools" / "latet"
    _receipt(folder, extras, commands=str(tmp_path / "opt" / "bin"))
    monkeypatch.setattr(releases, "_tool_folder", lambda: folder)
    python = tmp_path / "opt" / "python" / "cpython-3.13.9-linux-x86_64-gnu"
    monkeypatch.setattr(releases, "_python_folder", lambda: python)
    return releases.Folders(folder.parent, tmp_path / "opt" / "bin", python.parent)


def test_the_folders_of_a_latet_installed_by_uv_are_read_from_where_it_runs(tmp_path, monkeypatch):
    import sys

    assert releases._python_folder() == Path(sys.base_prefix)
    folders = _elsewhere(tmp_path, monkeypatch, ["server"])
    assert releases.tool_folders() == folders
    monkeypatch.setattr(releases, "_python_folder", lambda: Path("/usr"))  # a Python uv did not install
    assert releases.tool_folders() == releases.Folders(folders.tools, folders.commands, None)
    _receipt(releases._tool_folder(), text='[tool]\nrequirements = [{ name = "latet" }]\n')  # no commands said
    assert releases.tool_folders() == releases.Folders(folders.tools, None, None)
    (releases._tool_folder() / "uv-receipt.toml").unlink()  # not installed by uv
    assert releases.tool_folders() is None


def test_an_upgrade_of_a_latet_installed_in_folders_of_its_own_stops_with_nothing_changed(
    installation, monkeypatch, tmp_path
):
    calls, data, _, _ = installation
    folders = _elsewhere(tmp_path, monkeypatch, ["server"])
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 1, result.output
    assert calls == [] and not (data / "backups").exists()  # no daemon stopped, no copy, nothing installed
    assert str(folders.tools) in result.output and str(tmp_path / "tools") in result.output
    assert "Nothing changed" in result.output
    # The command it was installed with, in its own folders: its extras as they are, the new release's wheel.
    assert admin._install_command(folders, f"latet[server] @ {WHEEL}") in result.output, result.output


def test_on_windows_a_latet_in_folders_of_its_own_is_never_handed_to_the_window(windows, monkeypatch, tmp_path):
    calls, started = windows
    _elsewhere(tmp_path, monkeypatch, ["server"])
    assert CliRunner().invoke(app, ["upgrade"]).exit_code == 1
    assert calls == [] and started == []


def test_where_the_release_cannot_be_looked_up_a_latet_in_folders_of_its_own_is_never_sent_to_the_installer(
    upgrade, monkeypatch, tmp_path
):
    calls, _ = upgrade
    folders = _elsewhere(tmp_path, monkeypatch, ["server"])
    monkeypatch.setattr(releases, "latest", _unreachable)
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 1 and calls == []
    assert "LATET_SOURCE" not in result.output
    assert admin._install_command(folders, "latet[server] @ <the release's wheel>") in result.output, result.output


@pytest.mark.parametrize("case", ["same folder spelled otherwise", "uv cannot say", "not installed by uv"])
def test_an_upgrade_goes_on_where_no_other_folder_is_known(upgrade, tmp_path, case):
    calls, _ = upgrade
    said = tmp_path / "uv-tool-dir.txt"
    if case == "same folder spelled otherwise":
        said.write_text(str(tmp_path / "tools" / "latet" / ".."), encoding="utf-8")
    elif case == "uv cannot say":
        said.unlink()
    else:  # pip's, say (Troubleshooting): uv installs a copy of its own, as before
        (releases._tool_folder() / "uv-receipt.toml").unlink()
        said.write_text(str(tmp_path / "elsewhere"), encoding="utf-8")
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 0, result.output
    assert len(_installs(calls)) == 1


def test_the_command_to_run_instead_names_each_folder_as_a_posix_shell_takes_it():
    from pathlib import PurePosixPath

    folders = releases.Folders(
        PurePosixPath("/opt/latet/tools"), PurePosixPath("/usr/local/bin"), PurePosixPath("/opt/my latet/python")
    )  # type: ignore[arg-type]
    assert admin._install_command(folders, f"latet[server] @ {WHEEL}", windows=False) == (
        "UV_TOOL_DIR=/opt/latet/tools UV_TOOL_BIN_DIR=/usr/local/bin UV_PYTHON_INSTALL_DIR='/opt/my latet/python' "
        f"uv tool install --upgrade --python '>=3.12,<3.15' 'latet[server] @ {WHEEL}'"
    )


def test_the_command_to_run_instead_names_each_folder_as_powershell_takes_it():
    from pathlib import PureWindowsPath

    folders = releases.Folders(PureWindowsPath("C:/ProgramData/O'Brien/tools"), None, None)  # type: ignore[arg-type]
    assert admin._install_command(folders, f"latet[server] @ {WHEEL}", windows=True) == (
        r"$env:UV_TOOL_DIR = 'C:\ProgramData\O''Brien\tools'; "
        f"uv tool install --upgrade --python '>=3.12,<3.15' 'latet[server] @ {WHEEL}'"
    )


@pytest.mark.parametrize(
    "quote",
    [
        "\N{LEFT SINGLE QUOTATION MARK}",
        "\N{RIGHT SINGLE QUOTATION MARK}",
        "\N{SINGLE LOW-9 QUOTATION MARK}",
        "\N{SINGLE HIGH-REVERSED-9 QUOTATION MARK}",
    ],
)
def test_powershell_quoting_doubles_every_quote_that_ends_its_strings(quote):
    """PowerShell ends a single-quoted string at these as at `'`: a folder named O'Brien with a typographic apostrophe
    would split the command in two. Each is doubled, as PowerShell's own escaping does."""
    from pathlib import PureWindowsPath

    folders = releases.Folders(PureWindowsPath(f"C:/Users/O{quote}Brien/tools"), None, None)  # type: ignore[arg-type]
    assert admin._install_command(folders, f"latet[server] @ {WHEEL}", windows=True).startswith(
        f"$env:UV_TOOL_DIR = 'C:\\Users\\O{quote}{quote}Brien\\tools'; uv tool install "
    )


def test_an_upgrade_that_fails_starts_the_old_latet_again(upgrade):
    calls, failing = upgrade
    failing.update({f"latet[ner,ocr] @ {WHEEL}", f"latet @ {WHEEL}"})
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 1 and "as it was" in result.output
    assert calls[-1] == ["daemon start"] and ["/tools/latet", "agents", "refresh"] not in calls


# --- latet upgrade on Windows ---------------------------------------------------------------------------
# Windows replaces no file of a program that runs, and `latet upgrade` runs from the Latet it replaces: run there,
# uv could not remove that Latet's folder and left it half gone (0.9.0, 2026-10-22). The upgrade goes on in a window
# of its own (upgrade.ps1), once the command and its launcher have ended.


@pytest.fixture
def windows(upgrade, monkeypatch):
    started: list[tuple[list[str], dict]] = []
    monkeypatch.setattr(admin, "_running_files_stay", lambda: True)
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **kwargs: started.append((list(argv), kwargs)))
    return upgrade[0], started


def _argument(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


def test_on_windows_the_upgrade_goes_on_in_a_window_of_its_own_once_this_command_has_ended(windows):
    calls, started = windows
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 0, result.output
    assert calls == [["daemon stop"]]  # never uv from here, nor a start
    [(argv, kwargs)] = started
    assert argv[:5] == ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
    script = Path(argv[5])
    assert script.read_bytes() == (Path(admin.__file__).parent / "upgrade.ps1").read_bytes()
    assert script.parent == Path(tempfile.gettempdir())  # never in the folder the upgrade replaces
    assert str(os.getpid()) in _argument(argv, "-WaitFor").split(",")
    assert _argument(argv, "-Uv") == "/tools/uv" and _argument(argv, "-Latet") == "/tools/latet"
    assert _argument(argv, "-Pythons") == releases.PYTHONS
    assert _argument(argv, "-Full") == f"latet[ner,ocr] @ {WHEEL}" and _argument(argv, "-Plain") == f"latet @ {WHEEL}"
    assert _argument(argv, "-Had") == "0" and _argument(argv, "-Version") == "1.2.0"
    assert kwargs.get("creationflags") == getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    assert "new window" in result.output
    script.unlink()


def test_on_windows_the_window_is_told_the_latet_that_runs_has_names_and_images(windows, monkeypatch):
    from latet.engine.detectors import ner

    _, started = windows
    monkeypatch.setattr(ner, "runtime_available", lambda: True)
    assert CliRunner().invoke(app, ["upgrade"]).exit_code == 0
    [(argv, _)] = started
    assert _argument(argv, "-Had") == "1"
    Path(argv[5]).unlink()


def test_on_windows_the_window_is_given_the_extras_the_latet_that_runs_has(windows):
    _, started = windows
    _receipt(releases._tool_folder(), ["ner", "server"])
    assert CliRunner().invoke(app, ["upgrade"]).exit_code == 0
    [(argv, _)] = started
    assert _argument(argv, "-Full") == f"latet[ner,ocr,server] @ {WHEEL}"
    assert _argument(argv, "-Plain") == f"latet[server] @ {WHEEL}"
    assert _argument(argv, "-Had") == "1"  # named in the receipt: never upgraded without them
    Path(argv[5]).unlink()


POWERSHELL = shutil.which("powershell") or shutil.which("pwsh")


def _stand_ins(tmp_path: Path, failing: tuple[str, ...] = ()) -> tuple[Path, Path, Path]:
    """uv and latet as PowerShell scripts that write each call they get, one a line; uv fails for ``failing``."""
    log = tmp_path / "calls.log"
    uv, latet = tmp_path / "uv.ps1", tmp_path / "latet.ps1"
    refused = ", ".join(f"'{item}'" for item in failing) or "''"
    uv.write_text(
        f"Add-Content -LiteralPath '{log}' ('uv ' + ($args -join ' '))\nif (@({refused}) -contains $args[-1]) {{ exit 1 }}\n"
        "exit 0\n",
        encoding="utf-8",
    )
    latet.write_text(f"Add-Content -LiteralPath '{log}' ('latet ' + ($args -join ' '))\n", encoding="utf-8")
    return log, uv, latet


def _window(
    tmp_path: Path,
    uv: Path,
    latet: Path,
    had: str = "0",
    wait: str = "none",
    full: str = f"latet[ner,ocr] @ {WHEEL}",
    plain: str = f"latet @ {WHEEL}",
) -> subprocess.CompletedProcess:
    assert POWERSHELL is not None
    script = Path(admin.__file__).parent / "upgrade.ps1"
    return subprocess.run(
        [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-WaitFor", wait,
         "-Uv", str(uv), "-Pythons", releases.PYTHONS, "-Full", full, "-Plain", plain, "-Had", had,
         "-Latet", str(latet), "-Version", "1.2.0", "-Quiet"],
        capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip


@pytest.mark.skipif(POWERSHELL is None, reason="PowerShell")
def test_the_window_installs_the_release_then_has_the_new_version_apply_the_integrations_and_start(tmp_path):
    log, uv, latet = _stand_ins(tmp_path)
    done = _window(tmp_path, uv, latet)
    assert done.returncode == 0, done.stdout + done.stderr
    assert log.read_text(encoding="utf-8").splitlines() == [
        f"uv tool install --upgrade --python {releases.PYTHONS} latet[ner,ocr] @ {WHEEL}",
        "latet agents refresh",
        "latet start",
    ]
    assert "Latet 1.2.0 installed." in done.stdout


@pytest.mark.skipif(POWERSHELL is None, reason="PowerShell")
def test_the_window_goes_on_without_names_and_images_where_they_cannot_be_installed(tmp_path):
    log, uv, latet = _stand_ins(tmp_path, failing=(f"latet[ner,ocr] @ {WHEEL}",))
    done = _window(tmp_path, uv, latet)
    calls = log.read_text(encoding="utf-8").splitlines()
    assert calls[1] == f"uv tool install --upgrade --python {releases.PYTHONS} latet @ {WHEEL}"
    assert calls[2:] == ["latet agents refresh", "latet start"]
    assert "Off: name detection and the text in images" in done.stdout


@pytest.mark.skipif(POWERSHELL is None, reason="PowerShell")
def test_the_window_never_takes_away_names_or_images_and_starts_the_latet_that_was_there(tmp_path):
    log, uv, latet = _stand_ins(tmp_path, failing=(f"latet[ner,ocr] @ {WHEEL}",))
    done = _window(tmp_path, uv, latet, had="1")
    assert log.read_text(encoding="utf-8").splitlines() == [
        f"uv tool install --upgrade --python {releases.PYTHONS} latet[ner,ocr] @ {WHEEL}",
        "latet start",
    ]
    assert "Latet is as it was." in done.stdout


@pytest.mark.skipif(POWERSHELL is None, reason="PowerShell")
def test_the_window_installs_the_requirements_it_is_given_with_every_extra_in_them(tmp_path):
    full, plain = f"latet[ner,ocr,server] @ {WHEEL}", f"latet[server] @ {WHEEL}"
    log, uv, latet = _stand_ins(tmp_path, failing=(full,))
    done = _window(tmp_path, uv, latet, full=full, plain=plain)
    assert log.read_text(encoding="utf-8").splitlines() == [
        f"uv tool install --upgrade --python {releases.PYTHONS} {full}",
        f"uv tool install --upgrade --python {releases.PYTHONS} {plain}",
        "latet agents refresh",
        "latet start",
    ], done.stdout + done.stderr


@pytest.mark.skipif(POWERSHELL is None, reason="PowerShell")
def test_the_window_waits_for_the_command_that_started_it_to_end(tmp_path):
    ended = tmp_path / "ended"
    command = subprocess.Popen(
        [sys.executable, "-c", f"import time, pathlib; time.sleep(2); pathlib.Path({str(ended)!r}).touch()"]
    )
    log, uv, latet = _stand_ins(tmp_path)
    uv.write_text(f"Add-Content -LiteralPath '{log}' ('ended before uv: ' + (Test-Path -LiteralPath '{ended}'))\n")
    _window(tmp_path, uv, latet, wait=f"{command.pid}")
    command.wait(10)
    assert log.read_text(encoding="utf-8").splitlines()[0] == "ended before uv: True"


# --- a copy before every upgrade, and a way back ------------------------------------------------------------
# What a new version may migrate as it opens it (the vault, the history, the settings) is copied before the daemon
# stops and anything is installed, into <data>/backups/before-<version>-<UTC time>/; `--to VERSION` installs that
# release, and going back to the version a copy was taken under offers to put it back.

TAGGED = "https://api.github.com/repos/Latet-AI/latet/releases/tags/v1.1.0"
OLD_WHEEL = WHEEL.replace("1.2.0", "1.1.0")


@pytest.fixture
def installation(upgrade, monkeypatch, tmp_path):
    """Latet 1.1.0 with a data folder of its own: a vault of two values, a history of one exchange, the settings in
    config.yaml and those you approved last. ``upgrade``'s calls, the data folder, config.yaml and the exchange's id."""
    import latet
    from latet.engine.types import EntityClass
    from latet.engine.vault import Vault
    from latet.storage.db import Store
    from latet.storage.exchanges import ExchangeRecord, ExchangeStore

    data, config = tmp_path / "data", tmp_path / "config.yaml"
    monkeypatch.setenv("LATET_DATA_DIR", str(data))
    monkeypatch.setenv("LATET_CONFIG", str(config))
    monkeypatch.setattr(latet, "__version__", "1.1.0")
    monkeypatch.setattr(releases, "tagged", lambda version, client=None: releases.Release("1.1.0", OLD_WHEEL))
    store = Store(data / "latet.db", ROOT_KEY)
    vault = Vault(ROOT_KEY, on_insert=store.save_entity)
    for value in ("mario.rossi@acme.it", "giulia@gmail.com"):
        vault.intern("EMAIL", EntityClass.PII, value, rule="pii:email")
    store.close()
    history = ExchangeStore(data / "exchanges.db", ROOT_KEY)
    exchange = history.record(ExchangeRecord(summary={"ts": 1.0, "session": "s1", "flags": []}))
    history.close()
    config.write_text("profile: max\n", encoding="utf-8")
    (data / "config.reviewed.json").write_text('{"profile": "max"}', encoding="utf-8")
    return upgrade[0], data, config, exchange


def _copies(data: Path) -> list[Path]:
    folder = data / "backups"
    return sorted(p for p in folder.iterdir() if p.name.startswith("before-")) if folder.exists() else []


def _values(path: Path) -> set[str]:
    from latet.storage.db import Store

    store = Store(path, ROOT_KEY)
    try:
        return {e.original for e in store.load_entities()}
    finally:
        store.close()


def test_an_upgrade_copies_the_vault_the_history_and_the_settings_before_anything_is_installed(
    installation, monkeypatch
):
    from latet.service import daemon
    from latet.storage.exchanges import ExchangeStore

    calls, data, _, exchange = installation
    seen: list[list[Path]] = []
    monkeypatch.setattr(daemon, "stop", lambda: seen.append(_copies(data)) or calls.append(["daemon stop"]) or True)
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 0, result.output
    [copy] = _copies(data)
    assert seen == [[]] and calls[0] == ["daemon stop"]  # taken once nothing writes the files, before uv ran
    assert re.fullmatch(r"before-1\.2\.0-\d{8}T\d{6}Z", copy.name)
    assert f"{copy}" in result.output and len([line for line in result.output.splitlines() if str(copy) in line]) == 1
    manifest = json.loads((copy / "manifest.json").read_text(encoding="utf-8"))
    assert (manifest["installed"], manifest["installing"]) == ("1.1.0", "1.2.0")
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", manifest["created"])
    assert sorted(manifest["files"]) == ["config.reviewed.json", "config.yaml", "exchanges.db", "latet.db"]
    # Readable with this computer's key, which is not in the copy: the values stay sealed as they are in the vault.
    assert _values(copy / "latet.db") == {"mario.rossi@acme.it", "acme.it", "giulia@gmail.com"}
    history = ExchangeStore(copy / "exchanges.db", ROOT_KEY)
    assert history.detail(exchange) is not None
    history.close()
    assert b"mario.rossi@acme.it" not in (copy / "latet.db").read_bytes()
    assert not [
        p for p in copy.iterdir() if p.name not in {*manifest["files"], "manifest.json"}
    ]  # no key, nothing else
    assert (copy / "config.yaml").read_text(encoding="utf-8") == "profile: max\n"
    if os.name != "nt":
        assert (copy.stat().st_mode & 0o077) == 0 and ((data / "backups").stat().st_mode & 0o077) == 0


def test_a_copy_that_cannot_be_made_stops_the_upgrade_with_nothing_changed(installation, monkeypatch):
    import sqlite3

    from latet.service import daemon
    from latet.storage import upgrade_copies

    calls, data, config, _ = installation
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(True, pid=4242, port=5283))
    monkeypatch.setattr(daemon, "wait_exit", lambda pid, timeout=15.0: True)
    copied = upgrade_copies._backup

    def refused(source: Path, target: Path) -> None:  # the vault copied, then the disk refuses the history
        copied(source, target)
        if source.name == "exchanges.db":
            raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(upgrade_copies, "_backup", refused)
    before = {p: p.read_bytes() for p in (data / "latet.db", data / "exchanges.db", config)}
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 1 and calls == [["daemon stop"], ["daemon start"]]  # running again, uv never ran
    assert "nothing changed" in result.output.lower()
    # No copy half made: the lock the copies are worked on under is all there is (a lock file stays, deleted it races)
    assert not (data / "backups").exists() or [p.name for p in (data / "backups").iterdir()] == [upgrade_copies.LOCK]
    assert {p: p.read_bytes() for p in before} == before


@pytest.mark.parametrize("back", [False, True], ids=["upgrade", "put-back"])
def test_an_upgrade_stopped_during_its_copy_starts_the_daemon_again(installation, monkeypatch, back):
    """A Ctrl+C while the vault and the history are copied (a large one takes seconds) ends the upgrade with nothing
    installed: the daemon stopped for the copy runs again, or the agents' requests would fail until `latet start`."""
    from latet.service import daemon
    from latet.storage import upgrade_copies

    calls, _, _, _ = installation
    argv = ["upgrade"]
    if back:  # going back to 1.1.0, the copy taken under it put back: yours are copied first
        _went_to_1_2_0(installation, monkeypatch)
        monkeypatch.setattr(agent_module, "at_your_terminal", lambda strict=False: True)
        argv = ["upgrade", "--to", "1.1.0"]
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(True, pid=4242, port=5283))
    monkeypatch.setattr(daemon, "wait_exit", lambda pid, timeout=15.0: True)

    def interrupted(source: Path, target: Path) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(upgrade_copies, "_backup", interrupted)
    result = CliRunner().invoke(app, argv, input="y\n")
    assert result.exit_code != 0 and calls == [["daemon stop"], ["daemon start"]]  # running again, uv never ran


@pytest.mark.parametrize("ends", [False, True], ids=["stays", "ends"])
def test_an_upgrade_installs_nothing_over_a_latet_that_does_not_answer(installation, monkeypatch, ends):
    """A busy one holds the vault open: nothing is copied, nor replaced, before it has ended."""
    from latet.service import daemon, listener
    from latet.storage import upgrade_copies

    calls, data, _, _ = installation
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(False, pid=4242, port=5283))
    monkeypatch.setattr(listener, "listens", lambda pid, port: pid == 4242)
    monkeypatch.setattr(daemon, "stop", lambda: calls.append(["daemon stop"]) or daemon.Stopped(ends))
    monkeypatch.setattr(daemon, "wait_exit", lambda pid, timeout=15.0: calls.append(["wait", str(pid)]) or ends)
    monkeypatch.setattr(upgrade_copies, "_free", lambda path: 1024)  # no room for the copy
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 1 and _copies(data) == []
    if ends:
        assert calls == [["daemon stop"], ["wait", "4242"], ["daemon start"]]  # as it was before
    else:
        assert calls == [["daemon stop"]] and "The daemon did not stop: nothing installed." in result.output


def test_an_upgrade_that_stops_says_so_when_the_daemon_does_not_start_again(installation, monkeypatch):
    from latet.service import daemon
    from latet.storage import upgrade_copies

    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(True, pid=4242, port=5283))
    monkeypatch.setattr(daemon, "wait_exit", lambda pid, timeout=15.0: True)
    monkeypatch.setattr(daemon, "start", lambda: daemon.Status(False, port=5283))  # the port taken meanwhile, say
    monkeypatch.setattr(upgrade_copies, "_free", lambda path: 1024)  # no room for the copy
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 1 and "The daemon did not start again: run `latet start`." in result.output


def test_the_three_newest_copies_are_kept_and_only_copies_of_their_kind_are_deleted(installation, monkeypatch):
    from latet.storage import upgrade_copies

    _, data, _, _ = installation
    backups = data / "backups"
    stamps = iter([1_700_000_000 + n * 3_600 for n in range(5)])
    monkeypatch.setattr(upgrade_copies, "_clock", lambda: next(stamps))
    (backups / "20240101-101010").mkdir(parents=True)  # what `agents apply` keeps there: never touched
    (backups / "20240101-101010" / "settings.json.1a2b3c4d").write_text("{}")
    (backups / "before-0.1.0-20200101T000000Z").mkdir()  # no manifest of a copy: not one of them
    for _ in range(5):
        assert CliRunner().invoke(app, ["upgrade"]).exit_code == 0
    kept = [p.name for p in _copies(data) if (p / "manifest.json").exists()]
    assert kept == [
        time.strftime("before-1.2.0-%Y%m%dT%H%M%SZ", time.gmtime(t))
        for t in [1_700_007_200, 1_700_010_800, 1_700_014_400]
    ]
    assert (backups / "20240101-101010" / "settings.json.1a2b3c4d").exists()
    assert (backups / "before-0.1.0-20200101T000000Z").exists()


def test_to_installs_the_release_of_that_tag():
    def answer(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == TAGGED
        return httpx.Response(200, json={**LATEST, "tag_name": "v1.1.0", "assets": [
            {"name": "latet-1.1.0-py3-none-any.whl", "browser_download_url": OLD_WHEEL}]})  # fmt: skip

    client = httpx.Client(transport=httpx.MockTransport(answer))
    assert releases.tagged("1.1.0", client) == releases.Release("1.1.0", OLD_WHEEL)
    assert releases.tagged("v1.1.0", client) == releases.Release("1.1.0", OLD_WHEEL)


def test_to_a_tag_with_no_release_says_so_and_where_the_api_does_not_answer_the_tags_page_names_it():
    def missing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "Not Found"})

    with pytest.raises(releases.ReleaseError, match=r"no release v1\.1\.0 of Latet"):
        releases.tagged("1.1.0", httpx.Client(transport=httpx.MockTransport(missing)))

    def limited(request: httpx.Request) -> httpx.Response:
        if str(request.url) == f"{releases.PAGE}/tag/v1.1.0":
            return httpx.Response(200, text="<html>Latet 1.1.0</html>")
        return httpx.Response(403, json={"message": "API rate limit exceeded"})

    assert releases.tagged("1.1.0", httpx.Client(transport=httpx.MockTransport(limited))) == releases.Release(
        "1.1.0", OLD_WHEEL
    )
    with pytest.raises(ValueError, match="not a version"):
        releases.tagged("../../evil")


def test_upgrade_to_a_version_installs_that_release(upgrade, monkeypatch):
    calls, _ = upgrade
    monkeypatch.setattr(releases, "tagged", lambda version, client=None: releases.Release(version, OLD_WHEEL))
    result = CliRunner().invoke(app, ["upgrade", "--to", "1.1.0"])
    assert result.exit_code == 0, result.output
    assert [*INSTALL, f"latet[ner,ocr] @ {OLD_WHEEL}"] in calls and "1.1.0" in result.output


def test_upgrade_to_a_version_keeps_the_extras_the_installed_latet_has(upgrade, monkeypatch):
    calls, _ = upgrade
    _receipt(releases._tool_folder(), ["server"])
    monkeypatch.setattr(releases, "tagged", lambda version, client=None: releases.Release(version, OLD_WHEEL))
    result = CliRunner().invoke(app, ["upgrade", "--to", "1.1.0"])
    assert result.exit_code == 0, result.output
    assert _installs(calls) == [f"latet[ner,ocr,server] @ {OLD_WHEEL}"]


def _went_to_1_2_0(installation, monkeypatch) -> Path:
    """The installation upgraded to 1.2.0 (its copy taken under 1.1.0), which then learnt three values."""
    import latet
    from latet.engine.types import EntityClass
    from latet.engine.vault import Vault
    from latet.storage.db import Store

    calls, data, _, _ = installation
    assert CliRunner().invoke(app, ["upgrade"]).exit_code == 0
    [copy] = _copies(data)
    monkeypatch.setattr(latet, "__version__", "1.2.0")
    store = Store(data / "latet.db", ROOT_KEY)
    vault = Vault(ROOT_KEY, store.load_entities(), on_insert=store.save_entity)
    for value in ("Emily Carter", "Daniel Okafor", "Ada Byron"):
        vault.intern("PERSON", EntityClass.NER, value)
    store.close()
    calls.clear()
    return copy


def test_going_back_offers_the_copy_says_how_many_values_would_be_lost_and_keeps_the_data_by_default(
    installation, monkeypatch
):
    calls, data, _, _ = installation
    copy = _went_to_1_2_0(installation, monkeypatch)
    monkeypatch.setattr(agent_module, "at_your_terminal", lambda strict=False: True)
    vault_before = (data / "latet.db").read_bytes()
    result = CliRunner().invoke(app, ["upgrade", "--to", "1.1.0"], input="\n")  # the default answer
    assert result.exit_code == 0, result.output
    assert str(copy) in result.output and "3 values" in result.output
    for name in ("Emily", "Daniel", "Ada"):
        assert name not in result.output  # counts, never values
    assert (data / "latet.db").read_bytes() == vault_before and len(_values(data / "latet.db")) == 6
    assert [*INSTALL, f"latet[ner,ocr] @ {OLD_WHEEL}"] in calls


def test_putting_a_copy_back_keeps_the_current_files_aside_first_then_puts_the_copys_in_their_place(
    installation, monkeypatch
):
    from latet.service import daemon

    calls, data, config, _ = installation
    copy = _went_to_1_2_0(installation, monkeypatch)
    config.write_text("profile: secrets\n", encoding="utf-8")
    monkeypatch.setattr(agent_module, "at_your_terminal", lambda strict=False: True)
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(True, pid=4242, port=5283))
    waited: list[int] = []
    monkeypatch.setattr(daemon, "wait_exit", lambda pid, timeout=15.0: waited.append(pid) or True)
    result = CliRunner().invoke(app, ["upgrade", "--to", "1.1.0"], input="y\n")
    assert result.exit_code == 0, result.output
    aside = [p for p in _copies(data) if p != copy]
    assert len(aside) == 1 and aside[0].name.startswith("before-1.1.0-")  # the files as they were, kept first
    assert len(_values(aside[0] / "latet.db")) == 6 and (aside[0] / "config.yaml").read_text() == "profile: secrets\n"
    assert _values(data / "latet.db") == {"mario.rossi@acme.it", "acme.it", "giulia@gmail.com"}  # the copy's
    assert config.read_text(encoding="utf-8") == "profile: max\n"
    assert waited == [4242] and calls.index(["daemon stop"]) < calls.index([*INSTALL, f"latet[ner,ocr] @ {OLD_WHEEL}"])
    assert str(aside[0]) in result.output


def test_a_copy_is_offered_back_only_at_a_terminal_of_your_own(installation, monkeypatch):
    _, data, _, _ = installation
    _went_to_1_2_0(installation, monkeypatch)
    monkeypatch.setattr(agent_module, "at_your_terminal", lambda strict=False: False)
    before = (data / "latet.db").read_bytes()
    result = CliRunner().invoke(app, ["upgrade", "--to", "1.1.0"], input="y\n")
    assert result.exit_code == 0, result.output
    assert (data / "latet.db").read_bytes() == before and "at a terminal" in result.output


def test_on_windows_the_copy_is_taken_before_the_window_takes_over(installation, windows):
    _, data, _, _ = installation
    _, started = windows
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 0, result.output
    [copy] = _copies(data)
    assert (copy / "latet.db").exists() and len(started) == 1
    Path(started[0][0][5]).unlink()


# --- round 1 of the review: what the copies keep, and the upgrade's own safety -----------------------------------


@pytest.fixture
def followed(tmp_path):
    """This computer's vault and history as the daemon opens them (``local_backends``), with a value to forget, an
    exchange past the retention and one within it, and an upgrade copy of all of it."""
    from latet.engine.types import EntityClass
    from latet.engine.vault import Vault
    from latet.state.local import local_backends
    from latet.storage import upgrade_copies
    from latet.storage.exchanges import ExchangeRecord

    data, config = tmp_path / "data", tmp_path / "config.yaml"
    config.write_text("profile: max\n", encoding="utf-8")
    backends = local_backends(data, config, ROOT_KEY)
    vault = Vault(ROOT_KEY, on_insert=backends.vault.save_entity)
    gone = vault.intern("EMAIL", EntityClass.PII, "mario.rossi@acme.it", rule="pii:email")
    vault.intern("PERSON", EntityClass.NER, "Emily Carter", rule="ner")
    assert backends.history is not None
    old = backends.history.record(
        ExchangeRecord(summary={"ts": time.time() - 30 * 86400, "session": "s0", "flags": []})
    )
    new = backends.history.record(ExchangeRecord(summary={"ts": time.time(), "session": "s1", "flags": []}))
    copy = upgrade_copies.take(data, config, "1.1.0", "1.2.0")
    assert copy is not None
    yield backends, data, copy, gone, old, new
    backends.vault.close()
    backends.history.close()


def _exchanges(path: Path) -> set[str]:
    from latet.storage.exchanges import ExchangeStore

    store = ExchangeStore(path, ROOT_KEY)
    try:
        items, _ = store.list(limit=100)
        return {item["id"] for item in items}
    finally:
        store.close()


def test_forget_takes_the_value_out_of_every_upgrade_copy_too(followed):
    """Forget removes a value from the vault, and so from the history: from the copies an upgrade took as well, so
    that putting one back brings back nothing forgotten. The copy stays one, its digests made again."""
    from latet.storage import upgrade_copies

    backends, _, copy, gone, _, _ = followed
    assert "mario.rossi@acme.it" in _values(copy.folder / "latet.db")
    backends.vault.forget_entity(gone.id)
    assert "mario.rossi@acme.it" not in _values(copy.folder / "latet.db")
    assert "Emily Carter" in _values(copy.folder / "latet.db")
    again = upgrade_copies.read(copy.folder)
    assert again is not None and again.files["latet.db"] == upgrade_copies._digest(copy.folder / "latet.db")


def test_clear_history_empties_the_history_of_every_upgrade_copy_too(followed):
    backends, _, copy, _, old, new = followed
    assert _exchanges(copy.folder / "exchanges.db") == {old, new}
    backends.history.clear()
    assert _exchanges(copy.folder / "exchanges.db") == set()


def test_the_retention_prunes_the_history_of_every_upgrade_copy_too(followed):
    backends, _, copy, _, old, new = followed
    assert _exchanges(copy.folder / "exchanges.db") == {old, new}
    backends.history.retention_days = 14
    backends.history.prune()
    assert _exchanges(copy.folder / "exchanges.db") == {new}


def test_a_copy_that_cannot_be_opened_to_forget_a_value_is_deleted_and_the_log_says_so(followed, caplog):
    backends, _, copy, gone, _, _ = followed
    (copy.folder / "latet.db").write_bytes(b"not a database " * 64)
    with caplog.at_level("WARNING"):
        backends.vault.forget_entity(gone.id)
    assert not copy.folder.exists()
    said = [r.getMessage() for r in caplog.records if "upgrade copy" in r.getMessage()]
    assert len(said) == 1 and "mario" not in said[0], said
    # named by its versions and its time, never by its path (a folder can hold a person's name: test_logging_calls)
    assert copy.installing in said[0] and copy.created in said[0], said
    assert str(copy.folder.parent) not in said[0], said


def test_an_upgrade_to_the_version_installed_takes_no_copy_and_deletes_none(installation, monkeypatch):
    """Running `latet upgrade` again at the version installed migrates nothing: it takes no copy, and so pushes out
    none of those that lead back (one 1.1.0 -> 1.2.0, then three runs at 1.2.0 left none taken under 1.1.0)."""
    import latet

    _, data, _, _ = installation
    assert CliRunner().invoke(app, ["upgrade"]).exit_code == 0
    [copy] = _copies(data)
    monkeypatch.setattr(latet, "__version__", "1.2.0")
    for _ in range(3):
        result = CliRunner().invoke(app, ["upgrade"])
        assert result.exit_code == 0, result.output
    assert _copies(data) == [copy] and "copied in" not in result.output


def test_an_agent_cannot_go_back_to_an_older_latet(installation, monkeypatch):
    """`--to` an older release takes protection away (the fixes of the releases after it): refused when an agent runs
    it, in the words of the other commands that lower protection. The latest, or a newer one, stays as it was."""
    import latet

    calls, data, _, _ = installation
    monkeypatch.setattr(latet, "__version__", "1.2.0")
    monkeypatch.setenv("CLAUDECODE", "1")
    refused = CliRunner().invoke(app, ["upgrade", "--to", "1.1.0"])
    assert refused.exit_code == 2 and calls == [] and not (data / "backups").exists()
    assert "run it yourself, in a terminal of your own (it was run by claude-code)" in refused.output
    monkeypatch.setattr(releases, "tagged", lambda version, client=None: releases.Release(version, WHEEL))
    assert CliRunner().invoke(app, ["upgrade", "--to", "1.3.0"]).exit_code == 0
    assert CliRunner().invoke(app, ["upgrade"]).exit_code == 0


def test_a_put_back_that_fails_half_way_puts_your_files_back_and_says_so(installation, monkeypatch):
    from latet.service import daemon
    from latet.storage import upgrade_copies

    calls, data, config, _ = installation
    _went_to_1_2_0(installation, monkeypatch)
    config.write_text("profile: secrets\n", encoding="utf-8")
    before = {p: p.read_bytes() for p in (data / "latet.db", data / "exchanges.db", config)}
    monkeypatch.setattr(agent_module, "at_your_terminal", lambda strict=False: True)
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(True, pid=4242, port=5283))
    monkeypatch.setattr(daemon, "wait_exit", lambda pid, timeout=15.0: True)
    real = os.replace

    def held(source, target):  # the history held open by another process, as Windows refuses to replace it
        if Path(target).name == "exchanges.db" and "putting-back" in Path(source).name:
            raise PermissionError(13, "The process cannot access the file because it is being used")
        return real(source, target)

    monkeypatch.setattr(upgrade_copies.os, "replace", held)
    result = CliRunner().invoke(app, ["upgrade", "--to", "1.1.0"], input="y\n")
    assert result.exit_code == 1, result.output
    assert {p: p.read_bytes() for p in before} == before  # yours, every one, as they were
    assert not [p.name for p in data.iterdir() if "putting-back" in p.name or "put-aside" in p.name]
    assert "nothing was put back" in result.output and "as they were" in result.output
    assert [*INSTALL, f"latet[ner,ocr] @ {OLD_WHEEL}"] not in calls and calls[-1] == ["daemon start"]


def test_the_values_learnt_since_a_copy_are_said_not_counted_when_the_vault_cannot_be_read(installation, monkeypatch):
    _, data, _, _ = installation
    _went_to_1_2_0(installation, monkeypatch)
    (data / "latet.db").write_bytes(b"not a database " * 64)
    monkeypatch.setattr(agent_module, "at_your_terminal", lambda strict=False: True)
    result = CliRunner().invoke(app, ["upgrade", "--to", "1.1.0"], input="\n")
    assert "0 values" not in result.output and "cannot be counted" in result.output


def test_a_copy_cut_off_by_a_crash_is_never_read_by_a_disconnect_and_the_next_upgrade_deletes_it(installation):
    from latet.storage import upgrade_copies

    _, data, _, _ = installation
    partial = data / "backups" / ".before-1.2.0-20261025T090000Z.partial"
    partial.mkdir(parents=True)
    (partial / "latet.db").write_bytes(b"latet_pat_" + b"Q" * 43)
    assert upgrade_copies.is_copied_database(partial / "latet.db", data)
    assert upgrade_copies.is_copied_database(partial / "latet.db-wal", data)
    assert CliRunner().invoke(app, ["upgrade"]).exit_code == 0
    assert not partial.exists() and len(_copies(data)) == 1


def test_an_upgrade_never_holds_more_than_three_copies_and_needs_room_for_the_next(installation, monkeypatch):
    from latet.storage import upgrade_copies

    calls, data, _, _ = installation
    stamps = iter(range(1_700_000_000, 1_700_000_000 + 3_600 * 10, 3_600))
    monkeypatch.setattr(upgrade_copies, "_clock", lambda: next(stamps))
    taken = upgrade_copies.take
    peaks: list[int] = []

    def counted(*args, **kwargs):
        peaks.append(len(upgrade_copies.copies(data)))
        return taken(*args, **kwargs)

    monkeypatch.setattr(upgrade_copies, "take", counted)
    for _ in range(4):
        assert CliRunner().invoke(app, ["upgrade"]).exit_code == 0
    # The new copy is taken first, the older ones deleted once it is whole: three are kept, a fourth for a moment.
    assert peaks == [0, 1, 2, 3] and len(_copies(data)) == 3
    monkeypatch.setattr(upgrade_copies, "_free", lambda path: 1024)
    calls.clear()
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 1 and calls == [["daemon stop"]] and len(_copies(data)) == 3  # nothing installed
    assert "free" in result.output and "MB" in result.output


# --- round 2 of the review: the copies are followed as they are, one at a time -----------------------------------


def _schema(path: Path) -> list[tuple]:
    """A database's tables, columns and indexes, as SQLite keeps them."""
    db = sqlite3.connect(path)
    try:
        return sorted(db.execute("SELECT type, name, tbl_name, sql FROM sqlite_master").fetchall(), key=repr)
    finally:
        db.close()


def _rows(path: Path, table: str) -> set[str]:
    """The ids in a table, read as they are (never through a store, which would bring the file to its schema)."""
    db = sqlite3.connect(path)
    try:
        return {str(row[0]) for row in db.execute(f"SELECT id FROM {table}")}
    finally:
        db.close()


def _as_made(folder: Path) -> bool:
    """Whether every file of the copy is as its manifest says: a copy that can be put back."""
    from latet.storage import upgrade_copies

    copy = upgrade_copies.read(folder)
    return copy is not None and all(upgrade_copies._digest(folder / n) == d for n, d in copy.files.items())


def _an_older_schema(copy) -> None:
    """The copy's files as an older Latet had them, as the next release meets this one's copies: the history without
    a column (exchanges.images), the vault without a table (image_decisions); its manifest made again to match."""
    from latet.storage import upgrade_copies

    for name, statement in (
        ("exchanges.db", "ALTER TABLE exchanges DROP COLUMN images"),
        ("latet.db", "DROP TABLE image_decisions"),
    ):
        db = sqlite3.connect(copy.folder / name, isolation_level=None)
        db.execute(statement)
        db.close()
        upgrade_copies._redigest(copy, name)


def test_a_copy_of_an_older_schema_is_followed_without_being_migrated_and_can_still_be_put_back(followed):
    """The copy exists for going back across a migration: Forget, Clear history and the retention act on it with plain
    deletions, which never add a column or a table to it, and its digests are made again whenever its file changed,
    so it can still be put back."""
    from latet.storage import upgrade_copies

    backends, data, copy, gone, _, new = followed
    _an_older_schema(copy)
    schemas = {name: _schema(copy.folder / name) for name in upgrade_copies.DATABASES}
    backends.history.retention_days = 14
    backends.history.prune()  # what the daemon does at its start, with nothing of the copy's past it but `old`
    assert _rows(copy.folder / "exchanges.db", "exchanges") == {new}
    backends.vault.forget_entity("no-such-id")  # a value learnt after the copy was taken
    backends.vault.forget_entity(gone.id)
    assert gone.id not in _rows(copy.folder / "latet.db", "entities")
    backends.history.clear()
    assert _rows(copy.folder / "exchanges.db", "exchanges") == set()
    assert {name: _schema(copy.folder / name) for name in upgrade_copies.DATABASES} == schemas  # never migrated
    assert _as_made(copy.folder)
    backends.vault.close()
    backends.history.close()
    again = upgrade_copies.read(copy.folder)
    assert again is not None
    upgrade_copies.put_back(again, data, data.parent / "config.yaml")
    assert _schema(data / "latet.db") == schemas["latet.db"] and gone.id not in _rows(data / "latet.db", "entities")


def test_a_prune_that_removes_only_a_review_makes_the_copys_digest_again(followed):
    """The retention deletes the reviews, blocks and images past it too, not only the exchanges: whatever it deletes
    in a copy, the copy's digest is made again."""
    from latet.storage import upgrade_copies

    backends, _, copy, _, old, _ = followed
    db = sqlite3.connect(copy.folder / "exchanges.db", isolation_level=None)
    db.execute("DELETE FROM exchanges WHERE id = ?", (old,))  # nothing but the review is past the retention
    db.execute(
        "INSERT INTO reviews (id, ts, session, project, block, kind, inline, summary) "
        "VALUES ('rv_old', ?, 's0', NULL, 'b0', 'text', 0, '{}')",
        (time.time() - 30 * 86400,),
    )
    db.close()
    upgrade_copies._redigest(copy, "exchanges.db")
    backends.history.retention_days = 14
    backends.history.prune()
    assert _rows(copy.folder / "exchanges.db", "reviews") == set() and _as_made(copy.folder)


@pytest.fixture
def held():
    """A database held by another connection in the middle of a write, as another process can hold it: ``held(path)``
    takes it, and every one taken is let go at the end."""
    holders: list[sqlite3.Connection] = []

    def hold(path: Path) -> sqlite3.Connection:
        db = sqlite3.connect(path, isolation_level=None)
        db.execute("BEGIN EXCLUSIVE")
        holders.append(db)
        return db

    yield hold
    for db in holders:
        with contextlib.suppress(sqlite3.ProgrammingError):  # let go already (``_let_go``)
            if db.in_transaction:
                db.execute("ROLLBACK")
            db.close()


def _let_go(db: sqlite3.Connection) -> None:
    db.execute("ROLLBACK")
    db.close()


def test_a_copy_in_use_is_never_deleted_and_what_was_removed_is_taken_out_of_it_the_next_time(
    followed, held, monkeypatch, caplog
):
    """A copy's database held by another process is no damaged copy: it is tried again, then left as it is, and what
    was removed is taken out of it at the next pass (the daemon's start, or the retention's, six hours on)."""
    from latet.storage import upgrade_copies

    backends, _, copy, gone, _, _ = followed
    monkeypatch.setattr(upgrade_copies, "_BUSY_SECONDS", 0.05, raising=False)
    vault, history = held(copy.folder / "latet.db"), held(copy.folder / "exchanges.db")
    with caplog.at_level("WARNING"):
        backends.vault.forget_entity(gone.id)
        backends.history.clear()
    assert upgrade_copies.read(copy.folder) is not None  # still a copy, still offered back
    said = [r.getMessage() for r in caplog.records if "upgrade copy" in r.getMessage()]
    assert said and all("in use" in line and "deleted" not in line for line in said), said
    _let_go(vault)
    _let_go(history)
    backends.history.retention_days = 14
    backends.history.prune()  # the next pass
    assert gone.id not in _rows(copy.folder / "latet.db", "entities")
    assert _rows(copy.folder / "exchanges.db", "exchanges") == set()  # cleared, not only pruned
    assert _as_made(copy.folder)


def test_a_copy_put_back_first_loses_what_was_removed_while_it_was_in_use(followed, held, monkeypatch):
    from latet.storage import upgrade_copies

    backends, data, copy, gone, _, _ = followed
    monkeypatch.setattr(upgrade_copies, "_BUSY_SECONDS", 0.05, raising=False)
    vault = held(copy.folder / "latet.db")
    backends.vault.forget_entity(gone.id)
    _let_go(vault)
    backends.vault.close()
    backends.history.close()
    again = upgrade_copies.read(copy.folder)
    assert again is not None
    upgrade_copies.put_back(again, data, data.parent / "config.yaml")
    assert gone.id not in _rows(data / "latet.db", "entities")


def test_a_copy_in_use_whose_forget_cannot_be_kept_for_later_is_never_offered_back_with_the_value(
    followed, held, monkeypatch, caplog
):
    """No room to keep beside the copies what could not be done to one in use: the copy is deleted, or set aside where
    it cannot be, rather than left to bring the forgotten value back once put back."""
    from latet.storage import upgrade_copies

    backends, data, copy, gone, _, _ = followed
    monkeypatch.setattr(upgrade_copies, "_BUSY_SECONDS", 0.05, raising=False)
    vault = held(copy.folder / "latet.db")
    written = upgrade_copies._write_whole

    def full(path: Path, text: str) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(upgrade_copies, "_write_whole", full)
    with caplog.at_level("WARNING"):
        backends.vault.forget_entity(gone.id)
    monkeypatch.setattr(upgrade_copies, "_write_whole", written)
    _let_go(vault)
    offered = upgrade_copies.copies(data)
    assert all(gone.id not in _rows(each.folder / "latet.db", "entities") for each in offered)
    said = [r.getMessage() for r in caplog.records if "upgrade cop" in r.getMessage()]
    assert said and not [line for line in said if "the next time" in line], said
    assert [line for line in said if "is in use and what was asked to forget a value could not be kept" in line], said
    assert not [line for line in said if "could not be opened" in line], said
    assert "mario" not in " ".join(said)


def test_a_forget_says_when_a_copy_in_use_could_not_be_cleaned_yet(followed, held, monkeypatch):
    from latet.storage import upgrade_copies

    backends, _, copy, gone, _, _ = followed
    monkeypatch.setattr(upgrade_copies, "_BUSY_SECONDS", 0.05)
    vault = held(copy.folder / "latet.db")
    assert backends.vault.forget_in_copies([gone.id]) == "later"
    _let_go(vault)
    assert backends.vault.forget_in_copies(["another"]) is None  # what was kept for later is done with it
    assert gone.id not in _rows(copy.folder / "latet.db", "entities")


@pytest.mark.parametrize("case", ["in use", "not opened", "not reached"])
def test_a_forget_says_when_a_copy_may_keep_the_value(followed, held, monkeypatch, case):
    """A copy in use for which nothing could be kept, or one that could not be opened, neither of them deleted; and the
    copies not reached at all."""
    from latet.storage import upgrade_copies

    backends, _, copy, gone, _, _ = followed
    monkeypatch.setattr(upgrade_copies, "_BUSY_SECONDS", 0.05)

    def refused(*args, **kwargs):
        raise PermissionError(13, "Access is denied")

    if case == "in use":
        held(copy.folder / "latet.db")
        monkeypatch.setattr(upgrade_copies, "_write_whole", refused)
    elif case == "not opened":
        (copy.folder / "latet.db").write_bytes(b"not a database " * 64)
    else:
        monkeypatch.setattr(upgrade_copies, "file_held", refused)
    with monkeypatch.context() as undeletable:  # let go before the test's own folder is deleted
        undeletable.setattr(upgrade_copies.shutil, "rmtree", refused)
        assert backends.vault.forget_in_copies([gone.id]) == "kept"


@pytest.mark.parametrize("manifest", ["says so", "gone"])
def test_a_forget_goes_on_saying_that_a_copy_set_aside_may_keep_the_value(followed, manifest):
    """A copy set aside where it could not be deleted: no pass cleans it, so it may hold what is forgotten later too,
    until the person deletes its folder."""
    from latet.storage import upgrade_copies

    backends, _, copy, gone, _, _ = followed
    assert upgrade_copies._withdraw(copy.folder)
    if manifest == "gone":
        (copy.folder / upgrade_copies.MANIFEST).unlink()
    assert backends.vault.forget_in_copies([gone.id]) == "kept"
    shutil.rmtree(copy.folder)
    assert backends.vault.forget_in_copies([gone.id]) is None


@pytest.fixture
def unreadable(followed, monkeypatch):
    """A copy's folder that this account may not look in, as `sudo latet upgrade` leaves one, beside the copy."""
    other = followed[1] / "backups" / "before-1.1.5-20261201T090000Z"
    other.mkdir()
    (other / "latet.db").write_bytes(b"root's")

    def refusing(real):
        def asking(self, *args, **kwargs):
            if self.parent == other:
                raise PermissionError(13, "Permission denied")
            return real(self, *args, **kwargs)

        return asking

    monkeypatch.setattr(Path, "stat", refusing(Path.stat))
    monkeypatch.setattr(Path, "lstat", refusing(Path.lstat))
    return other


def test_a_copy_in_use_loses_the_value_later_beside_a_copy_that_cannot_be_read(followed, held, unreadable, monkeypatch):
    from latet.storage import upgrade_copies

    backends, _, copy, gone, _, _ = followed
    monkeypatch.setattr(upgrade_copies, "_BUSY_SECONDS", 0.05)
    vault = held(copy.folder / "latet.db")
    assert backends.vault.forget_in_copies([gone.id]) == "kept"  # the one that cannot be read may keep it
    _let_go(vault)
    backends.vault.forget_in_copies(["another"])
    assert gone.id not in _rows(copy.folder / "latet.db", "entities")


def test_a_copy_in_use_loses_its_history_later_beside_a_copy_that_cannot_be_read(
    followed, held, unreadable, monkeypatch
):
    from latet.storage import upgrade_copies

    backends, _, copy, _, _, _ = followed
    monkeypatch.setattr(upgrade_copies, "_BUSY_SECONDS", 0.05)
    history = held(copy.folder / "exchanges.db")
    backends.history.clear()
    _let_go(history)
    backends.history.prune()
    assert _exchanges(copy.folder / "exchanges.db") == set()


def test_a_forget_says_that_a_copy_cut_off_by_a_crash_may_keep_the_value(followed):
    backends, data, copy, gone, _, _ = followed
    cut = copy.folder.rename(data / "backups" / f".{copy.folder.name}.partial")
    assert backends.vault.forget_in_copies([gone.id]) == "kept"
    shutil.rmtree(cut)
    assert backends.vault.forget_in_copies([gone.id]) is None


def test_a_forget_says_nothing_of_a_copy_cleaned_or_deleted_for_it(followed):
    backends, _, copy, gone, _, _ = followed
    assert backends.vault.forget_in_copies([gone.id]) is None
    (copy.folder / "latet.db").write_bytes(b"not a database " * 64)
    assert backends.vault.forget_in_copies([gone.id]) is None and not copy.folder.exists()


@pytest.mark.parametrize("kept", [True, False])
def test_a_forget_while_the_copies_are_all_held_says_what_becomes_of_it(followed, monkeypatch, kept):
    """Another of Latet's threads works on the copies past the wait: what was asked is done to them the next time, or,
    where it could not be kept, a copy may hold the value."""
    import threading

    from latet.storage import upgrade_copies

    backends, data, _, gone, _, _ = followed
    monkeypatch.setattr(upgrade_copies, "_FOLLOW_WAIT", 0.05)
    if not kept:

        def full(path: Path, text: str) -> None:
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(upgrade_copies, "_write_whole", full)
    entered, release = threading.Event(), threading.Event()

    def holding() -> None:
        with upgrade_copies.locked(data):
            entered.set()
            release.wait(30)

    thread = threading.Thread(target=holding)
    thread.start()
    try:
        assert entered.wait(10)
        assert backends.vault.forget_in_copies([gone.id]) == ("later" if kept else "kept")
    finally:
        release.set()
        thread.join()


def test_the_work_on_the_copies_is_done_one_at_a_time_here_and_across_processes(followed, monkeypatch, tmp_path):
    """Forget, Clear history and the retention run in threads of their own, and `latet upgrade` in a process of its
    own: the copies are worked on one at a time (a lock in the process, and a lock on a file beside the copies for the
    others), so none of them meets a database another holds, nor writes a manifest another is writing."""
    import threading

    from latet.storage import upgrade_copies

    backends, data, copy, _, _, _ = followed
    order: list[str] = []
    entered = threading.Event()

    def holding() -> None:
        with upgrade_copies.locked(data):
            entered.set()
            time.sleep(0.3)
            order.append("held")

    thread = threading.Thread(target=holding)
    thread.start()
    assert entered.wait(10)
    backends.history.clear()
    order.append("cleared")
    thread.join()
    assert order == ["held", "cleared"] and _as_made(copy.folder)
    assert not [p.name for p in copy.folder.iterdir() if p.name not in {*copy.files, "manifest.json"}]
    inside, release = tmp_path / "inside", tmp_path / "release"
    script = (
        "import pathlib, sys, time\nfrom latet.storage import upgrade_copies\n"
        "with upgrade_copies.locked(pathlib.Path(sys.argv[1])):\n"
        "    pathlib.Path(sys.argv[2]).write_text('in')\n"
        "    while not pathlib.Path(sys.argv[3]).exists():\n        time.sleep(0.02)\n"
    )
    other = subprocess.Popen([sys.executable, "-c", script, str(data), str(inside), str(release)])
    try:
        deadline = time.monotonic() + 60
        while not inside.exists():
            assert other.poll() is None and time.monotonic() < deadline
            time.sleep(0.05)
        monkeypatch.setattr(upgrade_copies, "_LOCK_WAIT", 0.3)
        with pytest.raises(upgrade_copies.CopyError, match="in use"):
            upgrade_copies.take(data, data.parent / "config.yaml", "1.1.0", "1.3.0")
    finally:
        release.write_text("go")
        other.wait(60)
    assert upgrade_copies.take(data, data.parent / "config.yaml", "1.1.0", "1.3.0") is not None


def _locks_refused(monkeypatch, error: int) -> None:
    """The system refuses each lock on a file with ``error``."""

    def refused(*args):
        raise OSError(error, os.strerror(error))

    if sys.platform == "win32":
        import msvcrt

        monkeypatch.setattr(msvcrt, "locking", refused)
    else:
        import fcntl

        monkeypatch.setattr(fcntl, "flock", refused)


@pytest.mark.parametrize("error", [errno.ENOLCK, errno.EOPNOTSUPP], ids=["no-locks", "not-supported"])
def test_a_disk_that_takes_no_locks_is_not_waited_for(monkeypatch, tmp_path, error):
    """A network disk may have none: it answers so at once, and for good."""
    from latet.storage import upgrade_copies

    _locks_refused(monkeypatch, error)
    started = time.monotonic()
    with pytest.raises(upgrade_copies.CopyError, match="takes no locks"), upgrade_copies.file_held(tmp_path / "l", 6):
        pass
    assert time.monotonic() - started < 4


@pytest.mark.parametrize("error", [errno.EAGAIN, errno.EACCES, errno.EDEADLK], ids=["again", "denied", "deadlock"])
def test_a_lock_another_holds_is_waited_for(monkeypatch, tmp_path, error):
    from latet.storage import upgrade_copies

    _locks_refused(monkeypatch, error)
    started = time.monotonic()
    with pytest.raises(upgrade_copies.CopyError, match="in use"), upgrade_copies.file_held(tmp_path / "l", 0.5):
        pass
    assert time.monotonic() - started >= 0.5


def test_an_upgrade_on_a_disk_that_takes_no_locks_installs_nothing_and_says_why(installation, monkeypatch):
    """Without its turn on the copies it would take none, and the vault would be migrated with no way back."""
    from latet.storage import upgrade_copies

    calls, data, _, _ = installation
    monkeypatch.setattr(daemon, "status", lambda port=None: daemon.Status(True, pid=4242, port=5283))
    monkeypatch.setattr(daemon, "wait_exit", lambda pid, timeout=15.0: True)
    monkeypatch.setattr(upgrade_copies, "_LOCK_WAIT", 6.0)
    _locks_refused(monkeypatch, errno.ENOLCK)
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 1 and calls == [["daemon stop"], ["daemon start"]] and _copies(data) == []
    said = " ".join(result.output.split())
    assert "takes no locks" in said and "nothing changed" in said and "another Latet process" not in said


def test_what_is_forgotten_where_the_copies_disk_takes_no_locks_is_kept_for_them_and_said(
    followed, monkeypatch, caplog
):
    backends, data, copy, gone, _, _ = followed
    with monkeypatch.context() as here:
        _locks_refused(here, errno.ENOLCK)
        backends.vault.forget_entity(gone.id)
    assert gone.id in _rows(copy.folder / "latet.db", "entities")
    assert list((data / "backups").glob(".asked-*.json"))
    said = [r.getMessage() for r in caplog.records if "upgrade copies" in r.getMessage()]
    assert len(said) == 1 and "takes no locks" in said[0] and "in use" not in said[0], said
    assert "once their folder is on a disk that takes them" in said[0] and "the next time" not in said[0], said
    backends.history.clear()  # the next pass, with locks again
    assert gone.id not in _rows(copy.folder / "latet.db", "entities")


@pytest.mark.parametrize(
    ("there", "answer"), [("a-copy", "kept"), ("no-copy", None), ("one-left-aside", "kept"), ("unread", "kept")]
)
def test_a_forget_on_a_disk_that_takes_no_locks_speaks_of_copies_only_where_one_may_hold_the_value(
    followed, monkeypatch, caplog, there, answer
):
    """`latet agents apply` makes the same folder for its own backups, and no upgrade copy can be taken there."""
    from latet.storage import upgrade_copies

    _, data, copy, gone, _, _ = followed
    if there == "no-copy":
        shutil.rmtree(copy.folder)
        (data / "backups" / "settings.json.20270101-120000.bak").write_text("{}")
    elif there == "one-left-aside":
        (copy.folder / upgrade_copies.MANIFEST).unlink()
    elif there == "unread":

        def closed(data):
            raise PermissionError(errno.EACCES, "Permission denied")

        monkeypatch.setattr(upgrade_copies, "copies", closed)
    _locks_refused(monkeypatch, errno.ENOLCK)
    assert upgrade_copies.Follow(data, ROOT_KEY).forget_entities([gone.id]) == answer
    assert bool(list((data / "backups").glob(".asked-*.json"))) is (answer is not None)
    assert bool([r for r in caplog.records if "upgrade copies" in r.getMessage()]) is (answer is not None)


def test_a_copy_that_can_be_neither_opened_nor_deleted_is_never_offered_back(followed, monkeypatch, caplog):
    """It holds the value forgotten: set aside (its manifest says so), it is no copy to put back any more, and the next
    upgrade deletes it."""
    from latet.storage import upgrade_copies

    backends, data, copy, gone, _, _ = followed
    (copy.folder / "latet.db").write_bytes(b"not a database " * 64)
    real = shutil.rmtree

    def refused(path, *args, **kwargs):
        raise PermissionError(13, "The process cannot access the file because it is being used by another process")

    monkeypatch.setattr(upgrade_copies.shutil, "rmtree", refused)
    with caplog.at_level("WARNING"):
        backends.vault.forget_entity(gone.id)
    assert copy.folder.exists() and upgrade_copies.copies(data) == []
    said = [r.getMessage() for r in caplog.records if "upgrade copy" in r.getMessage()]
    assert len(said) == 1 and "never offered back" in said[0], said
    monkeypatch.setattr(upgrade_copies.shutil, "rmtree", real)
    assert copy.folder in upgrade_copies.prune(data) and not copy.folder.exists()


def test_the_new_copy_is_taken_before_an_older_one_is_deleted_and_needs_room_beside_them(installation, monkeypatch):
    """Nothing changed means nothing deleted: a copy that cannot be made leaves the three there, and the disk needs room
    for the new one beside them (the older ones go only once it is whole)."""
    import sqlite3 as sqlite

    from latet.storage import upgrade_copies

    calls, data, config, _ = installation
    stamps = iter(range(1_700_000_000, 1_700_000_000 + 3_600 * 10, 3_600))
    monkeypatch.setattr(upgrade_copies, "_clock", lambda: next(stamps))
    for _ in range(3):
        assert CliRunner().invoke(app, ["upgrade"]).exit_code == 0
    three = _copies(data)
    copied = upgrade_copies._backup

    def refused(source: Path, target: Path) -> None:
        copied(source, target)
        if source.name == "exchanges.db":
            raise sqlite.OperationalError("disk I/O error")

    monkeypatch.setattr(upgrade_copies, "_backup", refused)
    calls.clear()
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 1 and "nothing changed" in result.output.lower() and calls == [["daemon stop"]]
    assert _copies(data) == three
    monkeypatch.setattr(upgrade_copies, "_backup", copied)
    short = upgrade_copies.needed(data, config) - 1  # the older copies' room is not counted: they go after
    monkeypatch.setattr(upgrade_copies, "_free", lambda path: short)
    calls.clear()
    result = CliRunner().invoke(app, ["upgrade"])
    assert result.exit_code == 1 and _copies(data) == three and calls == [["daemon stop"]]


def test_forgetting_many_values_at_once_opens_each_copy_once(followed, monkeypatch):
    """The start forgets the names today's filters reject all at once: each copy is opened once for all of them."""
    from latet.engine.types import EntityClass
    from latet.engine.vault import Vault
    from latet.storage import upgrade_copies

    backends, data, _, gone, _, _ = followed
    vault = Vault(ROOT_KEY, backends.vault.load_entities(), on_insert=backends.vault.save_entity)
    names = [vault.intern("PERSON", EntityClass.NER, f"Product Number {n}", rule="ner") for n in range(20)]
    second = upgrade_copies.take(data, data.parent / "config.yaml", "1.1.0", "1.3.0")
    assert second is not None
    opened: list[str] = []
    connect = sqlite3.connect

    def counted(path, *args, **kwargs):
        if "backups" in str(path):
            opened.append(Path(str(path)).parent.name)
        return connect(path, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", counted)
    backends.vault.forget_entities([gone.id, *(e.id for e in names)])
    monkeypatch.setattr(sqlite3, "connect", connect)
    assert sorted(set(opened)) == sorted(c.folder.name for c in upgrade_copies.copies(data))
    assert len(opened) == len(set(opened))  # once each
    held = _rows(second.folder / "latet.db", "entities")
    assert gone.id not in held and not {e.id for e in names} & held


# --- round 3 of the review: the daemon never waits on the copies, a Forget never rewrites them -------------------


def _another_process_holds(data: Path, inside: Path, release: Path) -> subprocess.Popen:
    """Another process holding the copies' lock (``upgrade_copies.locked``) until ``release`` exists."""
    script = (
        "import pathlib, sys, time\nfrom latet.storage import upgrade_copies\n"
        "with upgrade_copies.locked(pathlib.Path(sys.argv[1])):\n"
        "    pathlib.Path(sys.argv[2]).write_text('in')\n"
        "    while not pathlib.Path(sys.argv[3]).exists():\n        time.sleep(0.02)\n"
    )
    other = subprocess.Popen([sys.executable, "-c", script, str(data), str(inside), str(release)])
    deadline = time.monotonic() + 60
    while not inside.exists():
        assert other.poll() is None and time.monotonic() < deadline
        time.sleep(0.05)
    return other


def test_the_daemon_waits_no_more_than_a_moment_for_the_copies_and_keeps_its_work_for_later(
    followed, monkeypatch, tmp_path
):
    """A `latet upgrade` copying a large history holds the copies' lock for as long as its copy takes: the daemon's
    Forget (the runtime's lock held), its prune and its start take the lock for a moment only, then keep the work for
    the next pass (``.asked``), where it is done."""
    from latet.storage import upgrade_copies

    backends, data, copy, gone, _, _ = followed
    monkeypatch.setattr(upgrade_copies, "_LOCK_WAIT", 20.0)  # the CLI's wait: the daemon's is a moment of its own
    release = tmp_path / "release"
    other = _another_process_holds(data, tmp_path / "inside", release)
    try:
        started = time.monotonic()
        backends.vault.forget_entity(gone.id)
        assert time.monotonic() - started < 10
        assert gone.id in _rows(copy.folder / "latet.db", "entities")  # not done yet: kept for later
        assert list((data / "backups").glob(".asked-*.json"))
    finally:
        release.write_text("go")
        other.wait(60)
    backends.history.retention_days = 14
    backends.history.prune()  # the next pass
    assert gone.id not in _rows(copy.folder / "latet.db", "entities") and _as_made(copy.folder)
    assert not list((data / "backups").glob(".asked-*.json"))


def test_a_forget_overwrites_the_value_in_a_copy_without_rewriting_the_copy(followed, monkeypatch):
    """What a copy's Forget deletes is overwritten where it was (``secure_delete``): no VACUUM, which needs room for a
    second vault and, failing on a nearly full disk, would have the copy deleted for nothing. Its digest is made again."""
    from latet.storage import upgrade_copies

    backends, _, copy, gone, _, _ = followed
    db = sqlite3.connect(copy.folder / "latet.db")
    [(sealed,)] = db.execute("SELECT original FROM entities WHERE id = ?", (gone.id,)).fetchall()
    db.close()
    assert bytes(sealed) in (copy.folder / "latet.db").read_bytes()
    statements: list[str] = []
    connect = upgrade_copies._connect

    def traced(path: Path) -> sqlite3.Connection:
        db = connect(path)
        db.set_trace_callback(statements.append)
        return db

    monkeypatch.setattr(upgrade_copies, "_connect", traced)
    backends.vault.forget_entity(gone.id)
    assert not [s for s in statements if "VACUUM" in s.upper()], statements
    assert bytes(sealed) not in (copy.folder / "latet.db").read_bytes() and _as_made(copy.folder)


# --- round 5: the local reviewer's remembered answers follow a Forget, in the copies too ------------------------


def _reviews_holding(path: Path, value: str) -> list[bytes]:
    """The keys of the reviewer's remembered answers in a vault that hold ``value`` (opened with the test's key)."""
    from latet.storage.db import sealer

    aead = sealer(ROOT_KEY)
    db = sqlite3.connect(path)
    try:
        rows = db.execute("SELECT key, data FROM reviews").fetchall()
    finally:
        db.close()
    return [bytes(key) for key, data in rows if value in aead.decrypt(data[:12], data[12:], None).decode()]


def test_a_value_forgotten_leaves_the_reviewers_answers_in_every_copy_too(followed, held, monkeypatch, tmp_path):
    """A copy keeps the reviewer's remembered answers as the vault does: Forget takes out of every copy those that hold
    the value, as it does from the vault; a copy put back with a Forget still to do loses them all (no key there to tell
    which hold it: they are read again)."""
    from latet.storage import upgrade_copies

    backends, data, _, gone, _, _ = followed
    backends.vault.save_review(b"k" * 32, {"findings": [["mario.rossi@acme.it", "EMAIL"]], "block": False})
    backends.vault.save_review(b"o" * 32, {"findings": [["Emily Carter", "PERSON"]], "block": False})
    clock = iter(range(1_900_000_000, 1_900_100_000, 100))
    monkeypatch.setattr(upgrade_copies, "_clock", lambda: next(clock))
    kept, busy = (upgrade_copies.take(data, data.parent / "config.yaml", "1.1.0", v) for v in ("1.3.0", "1.4.0"))
    assert kept is not None and busy is not None
    for copy in (kept, busy):
        assert _reviews_holding(copy.folder / "latet.db", "mario.rossi") == [b"k" * 32]
    monkeypatch.setattr(upgrade_copies, "_BUSY_SECONDS", 0.05)
    holding = held(busy.folder / "latet.db")  # in use: its Forget is kept for later
    backends.vault.forget_entity(gone.id)
    assert _reviews_holding(kept.folder / "latet.db", "mario.rossi") == []
    assert _reviews_holding(kept.folder / "latet.db", "Emily Carter") == [b"o" * 32]
    assert _as_made(kept.folder)
    holding.execute("ROLLBACK")
    holding.close()
    backends.vault.close()
    backends.history.close()
    again = upgrade_copies.read(busy.folder)
    assert again is not None
    upgrade_copies.put_back(again, data, data.parent / "config.yaml")
    db = sqlite3.connect(data / "latet.db")
    try:
        assert db.execute("SELECT count(*) FROM reviews").fetchone()[0] == 0
    finally:
        db.close()


# --- the extras, when they are missing ------------------------------------------------------------------


def test_without_the_extras_the_models_point_at_upgrade_never_at_pypi(monkeypatch):
    from latet.engine.detectors import ner
    from latet.vision import models

    monkeypatch.setattr(ner, "runtime_available", lambda: False)
    monkeypatch.setattr(models, "runtime_available", lambda: False)
    for command in (["ner", "install", "--yes"], ["ocr", "install", "--yes"]):
        result = CliRunner().invoke(app, command)
        assert result.exit_code == 1, result.output
        assert "latet upgrade" in result.output and "uv tool install" not in result.output, result.output
        assert "pip install" not in result.output
