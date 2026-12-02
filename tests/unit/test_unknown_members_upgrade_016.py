"""The upgrade to 0.16.0 (notes/unknown-values-design.md, section 8): `ask` becomes the default of `unknown_members`,
and each settings record a release before 0.16.0 wrote (its `settings_revision` below 1) moves once: `check` and the
untouched default to `ask`, `refuse` kept, its projects untouched, at revision 1. A tightening: no approval. On a
computer, config.yaml and the settings approved last (config.reviewed.json) move together at the start, before they are
compared, so that no change waits and the dashboard's next save cannot carry `check` back. A `check` chosen after the
move stays; a 0.15 backup restored later moves too; a `refuse` that a release before 0.16.0 saved (set before going
back to it, since such a release cannot read `ask`) stays `refuse`, and an `ask` beside it waits for approval (Ruling
R42). `latet doctor` says it once, `latet server status` names an instance too old to meet `ask`."""

import json
import stat
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from latet.config import Config, IdentityConfig, Profile, config_path, data_dir, load_config
from latet.doctor import checks
from latet.protection import move_to_ask
from latet.runtime import make_runtime
from latet.state.local import LocalSettings

from ..conftest import ROOT_KEY
from .conftest import run_cli

BASE = {"identity": {"enabled": False}, "ner": "off", "history": "full"}
PROJECT = {"path": "C:/work/shop", "unknown_members": "refuse"}


def _of_0_15(**settings) -> dict:
    """Settings as a release before 0.16.0 dumped them (config.reviewed.json, a server's snapshot): every field it had,
    `settings_revision` none of them."""
    dumped = Config.model_validate({**BASE, **settings}).model_dump(mode="json")
    del dumped["settings_revision"]
    return dumped


def _files(tmp_path, written: dict, approved: dict | None) -> tuple[Path, Path]:
    """config.yaml holding ``written`` and config.reviewed.json holding ``approved`` (none when None), as they are."""
    path, data = tmp_path / "config.yaml", tmp_path / "data"
    path.write_text(yaml.safe_dump(written, sort_keys=False), "utf-8")
    if approved is not None:
        data.mkdir(parents=True, exist_ok=True)
        (data / "config.reviewed.json").write_text(json.dumps(approved, indent=1), "utf-8")
    return path, data


def _kept(path: Path, data: Path) -> tuple[dict, dict]:
    """config.yaml and config.reviewed.json as they are on disk now."""
    return yaml.safe_load(path.read_text("utf-8")), json.loads((data / "config.reviewed.json").read_text("utf-8"))


def _started(path: Path, data: Path):
    return make_runtime(data=data, config_file=path, root_key=ROOT_KEY)


# --- the move of one record --------------------------------------------------------------------------------------------


def test_a_record_below_revision_1_moves_once():
    assert move_to_ask({}) == {"unknown_members": "ask", "settings_revision": 1}  # the untouched default
    assert move_to_ask({"profile": "max", "unknown_members": "check"}) == {
        "profile": "max", "unknown_members": "ask", "settings_revision": 1,
    }  # fmt: skip
    assert move_to_ask({"unknown_members": "refuse", "settings_revision": 0}) == {
        "unknown_members": "refuse", "settings_revision": 1,
    }  # fmt: skip
    assert move_to_ask({"unknown_members": "ask"}) == {"unknown_members": "ask", "settings_revision": 1}
    moved = move_to_ask({"projects": [dict(PROJECT)]})
    assert moved is not None and moved["projects"] == [PROJECT]  # a project is never touched
    record = {"unknown_members": "check", "settings_revision": 1}
    assert move_to_ask(record) is None and record == {"unknown_members": "check", "settings_revision": 1}
    assert move_to_ask({"unknown_members": "refuse", "settings_revision": 1}) is None


def test_the_revision_names_no_setting():
    """The revision names the format a record is kept in: settings built at revision 0 and the same read back moved at
    revision 1 are the same settings, by equality, by their digest (etags, a change's approval, an engine's rules: the
    same as before 0.16.0 for the same settings) and by the keys a change names."""
    from latet.protection import changed_keys
    from latet.runtime import digest, rules_digest

    built, read = Config(profile=Profile.MAX), Config(profile=Profile.MAX, settings_revision=1)
    assert built == read and read == built and digest(built) == digest(read) == rules_digest(read)
    other = read.model_copy(update={"profile": Profile.SECRETS})
    assert changed_keys(built, read) == [] and changed_keys(built, other) == ["profile"]
    assert Config(unknown_members="check", settings_revision=1) != read


def test_ask_is_the_default_and_settings_written_before_read_as_moved(tmp_path):
    assert Config().unknown_members == "ask" and Config().settings_revision == 0
    described = Config.model_fields["settings_revision"].description
    assert described == (
        "Written by Latet: the revision of this file's format. A config.yaml written outside Latet that sets "
        "`unknown_members: check` also sets `settings_revision: 1` (without it, `check` is read as `ask`)."
    )
    path, _ = _files(tmp_path, {**BASE, "unknown_members": "check"}, None)
    loaded = load_config(path)  # read as 0.16.0 reads it, before any start writes it
    assert (loaded.unknown_members, loaded.settings_revision) == ("ask", 1)
    path.write_text(yaml.safe_dump({**BASE, "unknown_members": "check", "settings_revision": 1}), "utf-8")
    assert load_config(path).unknown_members == "check"  # chosen since the move


# --- on a computer ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("written", ["check", None])
def test_check_and_the_untouched_default_move_to_ask(tmp_path, written):
    """config.yaml on `check` (or with no `unknown_members` at all, as before 0.15.0) beside the `check` approved last:
    both files move to `ask` at the start, together, and no change waits."""
    yaml_of = {**BASE, "projects": [PROJECT]} | ({"unknown_members": written} if written else {})
    path, data = _files(tmp_path, yaml_of, _of_0_15(unknown_members="check", projects=[PROJECT]))
    rt = _started(path, data)
    try:
        assert rt.config.unknown_members == "ask" and rt.mediator.unknown_members == "ask"
        assert not rt.mediator.approvals.changes  # a tightening: nothing waits
        kept, approved = _kept(path, data)
        assert (kept["unknown_members"], kept["settings_revision"]) == ("ask", 1)
        assert (approved["unknown_members"], approved["settings_revision"]) == ("ask", 1)
        assert kept["history"] == approved["history"] == "full"  # nothing else moves
        assert kept["projects"] == [PROJECT] and approved["projects"][0]["unknown_members"] == "refuse"
    finally:
        rt.close()


HAND_WRITTEN = (
    "# my settings, by hand\nidentity:\n  enabled: false  # never mine\nner: 'off'\nunknown_members: refuse\n"
)


def test_refuse_is_kept(tmp_path):
    """`refuse` is kept, read at revision 1; config.yaml (a file you may have written by hand) gets the revision's line
    at its end and keeps everything else, its comments too (Ruling R43), so that a `check` written in it later is never
    moved. The settings approved are written by the start as at every start where nothing waits."""
    path, data = _files(tmp_path, {}, _of_0_15(unknown_members="refuse"))
    path.write_text(HAND_WRITTEN, "utf-8")
    rt = _started(path, data)
    try:
        assert rt.config.unknown_members == "refuse" and rt.config.settings_revision == 1
        assert not rt.mediator.approvals.changes
        assert path.read_text("utf-8") == HAND_WRITTEN + "settings_revision: 1\n"
        assert _kept(path, data)[1]["unknown_members"] == "refuse"
        rt.update_config(lambda c: c.model_copy(update={"dump_guard": 50}), from_dashboard=True)
        kept, approved = _kept(path, data)
        assert (kept["unknown_members"], kept["settings_revision"]) == ("refuse", 1)
        assert (approved["unknown_members"], approved["settings_revision"]) == ("refuse", 1)
    finally:
        rt.close()


def test_a_check_chosen_after_the_move_stays(tmp_path):
    """Moved once: a `check` the person sets again afterwards (a save in the dashboard, theirs) is kept at the next
    start, which moves nothing."""
    path, data = _files(tmp_path, {**BASE, "unknown_members": "check"}, _of_0_15(unknown_members="check"))
    rt = _started(path, data)
    try:
        assert rt.config.unknown_members == "ask"
        rt.update_config(lambda c: c.model_copy(update={"unknown_members": "check"}), from_dashboard=True)
        assert rt.config.unknown_members == "check"
    finally:
        rt.close()
    kept, approved = _kept(path, data)
    assert kept["unknown_members"] == approved["unknown_members"] == "check"
    rt = _started(path, data)
    try:
        assert rt.config.unknown_members == "check" and not rt.mediator.approvals.changes
        assert _kept(path, data) == (kept, approved)  # nothing written again
    finally:
        rt.close()


def test_a_check_written_by_hand_after_the_move_is_kept_and_waits(tmp_path):
    """Ruling R43: a config.yaml on `refuse`, which the start leaves at revision 1 though no value moved, then edited by
    hand to `check`: the next start reads `check` as written (never moving it to `ask`, never writing it), and it waits
    for the person's approval as any loosening written in config.yaml does, `refuse` in force meanwhile."""
    path, data = _files(tmp_path, {}, _of_0_15(unknown_members="refuse"))
    path.write_text(HAND_WRITTEN, "utf-8")
    _started(path, data).close()
    edited = path.read_text("utf-8").replace("unknown_members: refuse", "unknown_members: check")
    path.write_text(edited, "utf-8")
    rt = _started(path, data)
    try:
        assert rt.config.unknown_members == "refuse" and path.read_text("utf-8") == edited
        [change] = rt.mediator.approvals.pending_changes()
        assert change["source"] == "start" and change["keys"] == ["unknown_members"]
        assert load_config(path).unknown_members == "check"
    finally:
        rt.close()


def test_a_0_15_backup_restored_later_moves_too(tmp_path, monkeypatch):
    """The move is marked on each record, never on the installation: settings of 0.15 put back after the upgrade (a
    backup restored, files copied back) move at the next start, and `latet restore` moves a backup of 0.15 as it
    restores it."""
    from latet.cli import backup

    old_yaml, old_approved = {**BASE, "unknown_members": "check"}, _of_0_15(unknown_members="check")
    path, data = _files(tmp_path, old_yaml, old_approved)
    _started(path, data).close()
    _files(tmp_path, old_yaml, old_approved)  # put back as they were
    rt = _started(path, data)
    try:
        assert rt.config.unknown_members == "ask" and not rt.mediator.approvals.changes
        kept, approved = _kept(path, data)
        assert kept["unknown_members"] == approved["unknown_members"] == "ask"
    finally:
        rt.close()
    monkeypatch.setattr("latet.config.detect_identity", lambda: IdentityConfig())
    monkeypatch.setenv("LATET_CONFIG", str(tmp_path / "elsewhere" / "config.yaml"))
    restored = backup._restored_config(yaml.safe_dump(old_yaml).encode(), [])
    assert (restored.unknown_members, restored.settings_revision) == ("ask", 1)
    _files(tmp_path, old_yaml, old_approved)
    assert backup._current(data).unknown_members == "ask"  # what this computer runs, against which a restore weighs


def test_the_dashboard_s_next_save_keeps_ask(tmp_path):
    """Both files moved, the dashboard's next save (of anything) writes `ask`: it cannot carry `check` back."""
    path, data = _files(tmp_path, {**BASE, "unknown_members": "check"}, _of_0_15(unknown_members="check"))
    rt = _started(path, data)
    try:
        rt.update_config(lambda c: c.model_copy(update={"dump_guard": 50}), from_dashboard=True)
        kept, approved = _kept(path, data)
        assert kept["dump_guard"] == approved["dump_guard"] == 50
        assert kept["unknown_members"] == approved["unknown_members"] == "ask"
        assert kept["settings_revision"] == approved["settings_revision"] == 1
    finally:
        rt.close()


def test_a_refuse_saved_before_0_16_stays_refuse(tmp_path):
    """Review Focus 4: a release before 0.16.0, gone back to with `refuse` set first, saves `refuse` and drops the
    revision, a key its settings ignore; back on 0.16.0, that `refuse` is kept, never moved silently to `ask` or
    `check`."""
    path, data = _files(tmp_path, {**BASE, "unknown_members": "refuse"}, _of_0_15(unknown_members="refuse"))
    rt = _started(path, data)
    try:
        assert rt.config.unknown_members == "refuse" and not rt.mediator.approvals.changes
    finally:
        rt.close()


def test_ask_beside_a_refuse_approved_before_0_16_waits_for_approval(tmp_path):
    """Ruling R42: the settings approved written as `refuse` with no revision, as a release before 0.16.0 writes them,
    beside a config.yaml on `ask` at revision 1 (written over it since, by hand or by an agent), then 0.16.0: the
    `refuse` approved is kept, and config.yaml's `ask` waits for the person's approval, `refuse` in force meanwhile. An
    agent can write config.yaml, so an `ask` written over a `refuse` approved is never told from a loosening."""
    path, data = _files(
        tmp_path, {**BASE, "unknown_members": "ask", "settings_revision": 1}, _of_0_15(unknown_members="refuse")
    )
    rt = _started(path, data)
    try:
        assert rt.config.unknown_members == "refuse" and rt.mediator.unknown_members == "refuse"
        [change] = rt.mediator.approvals.pending_changes()
        assert change["source"] == "start" and change["keys"] == ["unknown_members"]
        kept, approved = _kept(path, data)
        assert (kept["unknown_members"], kept["settings_revision"]) == ("ask", 1)  # as 0.16.0 wrote it
        assert approved == _of_0_15(unknown_members="refuse")  # as the earlier release wrote it: nothing of it moves
    finally:
        rt.close()


def test_a_hand_written_file_with_no_value_gets_ask_and_the_revision_at_its_end(tmp_path):
    """Ruling R44: a config.yaml written by hand that names no `unknown_members` (the untouched default, as before
    0.15.0) moves to `ask` by the two lines it lacks, added at its end: its comments and its own lines stay."""
    untouched = HAND_WRITTEN.replace("unknown_members: refuse\n", "")
    path, data = _files(tmp_path, {}, _of_0_15(unknown_members="check"))
    path.write_text(untouched, "utf-8")
    rt = _started(path, data)
    try:
        assert rt.config.unknown_members == "ask" and not rt.mediator.approvals.changes
        assert path.read_text("utf-8") == untouched + "unknown_members: ask\nsettings_revision: 1\n"
        assert _kept(path, data)[1]["unknown_members"] == "ask"
    finally:
        rt.close()


def test_a_config_yaml_that_cannot_take_its_revision_says_so(tmp_path, monkeypatch, caplog):
    """Ruling R44: config.yaml on `refuse` that cannot be written (read-only: Windows refuses the replace) is said as
    what was tried, its format's revision, never as a move to `ask`; the settings approved are moved all the same, and
    config.yaml is left as it was."""
    from latet.state import local

    def refused(path, text, private=False):
        raise PermissionError("C:/Users/someone/private/config.yaml: access denied")

    monkeypatch.setattr(local, "write_atomic", refused)
    path, data = _files(tmp_path, {}, _of_0_15(unknown_members="check"))
    path.write_text(HAND_WRITTEN, "utf-8")
    with caplog.at_level("WARNING"):
        rt = _started(path, data)
    try:
        said = [record.getMessage() for record in caplog.records]
        assert any("could not take the revision of its format" in line and "(PermissionError)" in line for line in said)
        assert not any("moved to `unknown_members: ask`" in line for line in said)
        assert "someone" not in caplog.text and path.read_text("utf-8") == HAND_WRITTEN
        assert _kept(path, data)[1]["unknown_members"] == "ask"  # the approved copy moved, written
    finally:
        rt.close()


@pytest.mark.skipif(sys.platform == "win32", reason="a file's access follows its folder's on Windows")
def test_a_private_config_yaml_stays_private_when_it_is_written_again(tmp_path):
    """Ruling R44: on POSIX a config.yaml made readable by you alone (it holds your terms) keeps its permission bits
    when Latet writes it again, by a save or by the start's revision line, never the umask's."""
    from latet.config import save_config

    path, data = _files(tmp_path, {}, None)
    path.write_text(HAND_WRITTEN, "utf-8")
    path.chmod(0o600)
    _started(path, data).close()
    assert path.read_text("utf-8").endswith("settings_revision: 1\n") and stat.S_IMODE(path.stat().st_mode) == 0o600
    save_config(load_config(path), path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_the_doctor_s_marker_in_a_folder_it_cannot_read_fails_nothing(tmp_path, monkeypatch):
    """Ruling R44: a data folder that cannot be looked at (`exists` refused) never fails the doctor's checks: the upgrade
    is said, and said again next time."""
    real = Path.exists

    def refused(path, *args, **kwargs):
        if path.name == checks.NEW_PARTS_TOLD:
            raise PermissionError("refused")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(Path, "exists", refused)
    assert checks._told_once(tmp_path) is True and checks._told_once(tmp_path) is True  # said, and said again


def test_a_check_chosen_on_0_16_comes_back_from_an_earlier_release_waiting(tmp_path):
    """R42's twin: `check` chosen on 0.16.0 (config.yaml at revision 1), then a release before 0.16.0, whose start
    rewrote the settings approved as `check` with no revision (its settings ignore the key), then 0.16.0: the settings
    approved move to `ask` (written), and config.yaml's `check` waits for the person's approval, `ask` in force
    meanwhile: `check` comes back by an approval, never silently."""
    path, data = _files(
        tmp_path, {**BASE, "unknown_members": "check", "settings_revision": 1}, _of_0_15(unknown_members="check")
    )
    rt = _started(path, data)
    try:
        assert rt.config.unknown_members == "ask" and rt.mediator.unknown_members == "ask"
        [change] = rt.mediator.approvals.pending_changes()
        assert change["source"] == "start" and change["keys"] == ["unknown_members"]
        kept, approved = _kept(path, data)
        assert (kept["unknown_members"], kept["settings_revision"]) == ("check", 1)  # as 0.16.0 wrote it
        assert (approved["unknown_members"], approved["settings_revision"]) == ("ask", 1)
    finally:
        rt.close()


# --- what is said -------------------------------------------------------------------------------------------------------


@pytest.fixture
def no_daemon(monkeypatch):
    """No daemon answers here, whatever runs on this computer's port: the doctor's line says no count of cards."""
    from latet.service import daemon

    monkeypatch.setattr(daemon, "status", lambda port=None: SimpleNamespace(running=False))


TOLD = "the default since 0.16.0"


@pytest.mark.usefixtures("no_daemon")
def test_doctor_says_it_once(computer):
    """Once after the upgrade, beside the value in force: `ask` is the default since 0.16.0, settings on `check` moved
    to it, and how to have `check` again; then never again (the marker file `new-parts-told` in the data folder)."""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data_dir().mkdir(parents=True, exist_ok=True)  # as an installation has it
    path.write_text("profile: balanced\nunknown_members: check\n", "utf-8")  # as 0.15 left it
    [line] = checks.check_unknown_members()
    assert line.detail.startswith("`unknown_members: ask`") and TOLD in line.detail
    assert "`unknown_members: check`" in line.detail and (data_dir() / "new-parts-told").is_file()
    [again] = checks.check_unknown_members()
    assert again.detail.startswith("`unknown_members: ask`") and TOLD not in again.detail


@pytest.mark.usefixtures("no_daemon")
def test_doctor_tells_nobody_on_refuse_and_marks_it_told(computer):
    """On `refuse` nothing moved: the line says the value alone, and the upgrade is not told later either."""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data_dir().mkdir(parents=True, exist_ok=True)
    path.write_text("profile: balanced\nunknown_members: refuse\n", "utf-8")
    [line] = checks.check_unknown_members()
    assert line.detail.startswith("`unknown_members: refuse`") and TOLD not in line.detail
    assert (data_dir() / "new-parts-told").is_file()
    LocalSettings(None, data_dir()).save_reviewed(Config(unknown_members="ask", settings_revision=1))
    path.write_text("profile: balanced\nunknown_members: ask\nsettings_revision: 1\n", "utf-8")
    assert TOLD not in checks.check_unknown_members()[0].detail


def _status(instances):
    return {
        "url": "https://latet.acme.lan", "version": "0.16.0", "identities": {"people": 1, "keys": 0, "enabled": 1},
        "vault": {"limit": 200000, "near": []}, "audit": {"chain": "ok"}, "edition": [], "instances": instances,
    }  # fmt: skip


START_WITH_0_16 = "stop it and start it with 0.16.0"


def test_the_administrations_settings_never_carry_the_revision_to_a_server(computer, monkeypatch, request):
    """`latet` of 0.16.0 may administer a server of an earlier release (not upgraded yet, or gone back): `latet server
    config --key` never sends `settings_revision` back, even from an answer that holds it, since such a server refuses
    a key that is no setting; a 0.16.0 server keeps the revision in use."""
    request.getfixturevalue("quiet")  # no agent around (the one these tests may run in), after the computer's paths
    monkeypatch.setenv("LATET_SERVER_URL", "https://latet.acme.lan")
    monkeypatch.setenv("LATET_SERVER_ADMIN_TOKEN", "latet_adm_" + "r" * 43)
    sent = []
    key = {"id": "u_billingci2", "name": "Billing CI", "kind": "key"}
    settings = {**Config(identity=IdentityConfig(enabled=False)).model_dump(mode="json"), "settings_revision": 1}

    def answer(method, path, body=None, **kwargs):
        if method == "PUT":
            sent.append(body)
            return {"settings": settings, "etag": "e1"}
        if path.startswith("identities") and path.endswith("/settings"):
            return {"settings": settings, "etag": "e1"}
        return {"identities": [key], "identity": key, **key}

    monkeypatch.setattr("latet.cli.server.admin_call", answer)
    done = run_cli("server", "config", "--key", "u_billingci2", "set", "history", "metadata")
    assert done.exit_code == 0, done.output
    [body] = sent
    assert body["history"] == "metadata" and body["etag"] == "e1" and "settings_revision" not in body


def test_status_names_an_instance_older_than_0_16_0(computer, monkeypatch):
    """An instance of a release before 0.16.0 cannot read `ask`, and after 0.16.0's migration every instance runs one
    release: `latet server status` tells each older one to be stopped and started with 0.16.0 (one of 0.10 or older
    too), never one of 0.16.0 or later, nor one that says no version."""
    rows = [
        {"instance": "a1", "worker": 0, "version": "0.15.2", "ready": True},
        {"instance": "a2", "worker": 1, "version": "0.16.2", "ready": True},
        {"instance": "a3", "worker": 2, "version": "0.16.0", "ready": True},
        {"instance": "a4", "worker": 3, "version": "0.9.10", "ready": True},
        {"instance": "a5", "older": True},
        {"instance": "a6", "worker": 5, "ready": True},
        {"instance": "a7", "worker": 6, "version": "1.0.0", "ready": True},
    ]
    monkeypatch.setenv("LATET_SERVER_URL", "https://latet.acme.lan")
    monkeypatch.setenv("LATET_SERVER_ADMIN_TOKEN", "latet_adm_" + "r" * 43)
    monkeypatch.setattr("latet.cli.server.admin_call", lambda method, path, body=None, **kwargs: _status(rows))
    done = run_cli("server", "status")
    assert done.exit_code == 0, done.output
    lines = {line.split(":")[0].removeprefix("instance "): line for line in map(str.strip, done.output.splitlines())
             if line.startswith("instance ")}  # fmt: skip
    assert lines["a1"] == f"instance a1: worker 0, ready, memory unknown, Latet 0.15.2; {START_WITH_0_16}"
    assert lines["a5"] == f"instance a5: readiness unknown, memory unknown, Latet 0.10 or older; {START_WITH_0_16}"
    assert START_WITH_0_16 in lines["a4"]
    assert all(START_WITH_0_16 not in lines[name] for name in ("a2", "a3", "a6", "a7"))
    assert "0.15.3" not in done.output
