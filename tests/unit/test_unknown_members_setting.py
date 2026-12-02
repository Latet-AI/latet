"""`unknown_members`: how a request member no request profile names is read, in order of strictness. `check` reads it
whole and checks it; `ask` (Latet 0.16.0, the default since then: the upgrade's move is tested in
test_unknown_members_upgrade_016.py) stops the request until a person approves what is new; `refuse` refuses the
request, as Latet did before 0.15.0. A move towards `check`
lowers protection and waits for approval; a move towards `refuse` applies at once. A project, a repository's latet.yaml
too, may set `ask` or `refuse`, never `check`; a company's floor may force `ask` or `refuse`. The strictest of them
is in force. `latet doctor` and `latet server status` say which value is."""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import get_args

import pytest
import yaml
from pydantic import ValidationError

from latet.config import (
    Config,
    IdentityConfig,
    ProjectEntry,
    ProjectSettings,
    UnknownMembers,
    config_path,
    data_dir,
    load_config,
    save_config,
)
from latet.doctor import checks
from latet.floor import BelowFloor, raised_to
from latet.project_file import PROJECT_FILE, _project_settings
from latet.projects import effective_config, read_project_file, repo_settings
from latet.protection import (
    MODE_RANK,
    NEW_MEMBERS_ASKED,
    NEW_MEMBERS_CHECKED,
    _repositories,
    effective_unknown_members,
    loosened,
    lowered_in_project,
    new_members_checked,
    stricter,
)
from latet.runtime import make_runtime
from latet.server.spaces import _setting_logged
from latet.state.local import LocalSettings
from latet.transfer import export_rules, merge_rules, read_rules

from ..conftest import ROOT_KEY
from ..floors import FloorEdition
from .conftest import run_cli
from .state.test_settings import _reload

LOWERED = "new request members, values, ID forms and cache key forms pass after the check, with no approval"
ASKED = "new request members, values, ID forms, cache key forms and models can be approved instead of refused"
# At revision 1, as 0.16.0 writes them: `check` chosen since the upgrade, which moves nothing (``protection.move_to_ask``).
CHECK = Config(unknown_members="check", settings_revision=1)
ASK, REFUSE = Config(unknown_members="ask", settings_revision=1), Config(unknown_members="refuse", settings_revision=1)
SHOP = "C:/work/shop"


class ModeFloor:
    """A company's floor that forces `unknown_members` to ``mode`` at least (as Latet Enterprise's does,
    ``ee/policy.py``), so that the free code's side is tested without ee/."""

    locks_terms = carves_terms = decides_exceptions = False

    def __init__(self, mode: UnknownMembers = "refuse") -> None:
        self.mode: UnknownMembers = mode

    def below(self, config: Config) -> list[str]:
        return loosened(self.raise_to(config), config)

    def raise_to(self, config: Config) -> Config:
        return config.model_copy(update={"unknown_members": stricter(config.unknown_members, self.mode)})


# --- the setting and the upgrade -----------------------------------------------------------------------------------


def test_settings_without_the_key_read_as_ask_and_the_upgrade_waits_for_no_approval(computer):
    """An installation from before 0.15.0 has no value: its config.yaml and the settings it approved last read as
    `ask`, the default since 0.16.0 (moved from 0.15.0's `check`, design section 8), and moving to this version lowers
    nothing that waits."""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("profile: balanced\nhistory: full\n", "utf-8")
    assert load_config(path).unknown_members == "ask"
    assert Config.model_validate({}).unknown_members == "ask"
    data_dir().mkdir(parents=True, exist_ok=True)
    (data_dir() / "config.reviewed.json").write_text('{"profile": "balanced"}', "utf-8")
    approved = LocalSettings(None, data_dir()).reviewed()
    assert approved is not None and approved.unknown_members == "ask"
    assert loosened(approved, load_config(path)) == []


def test_ask_is_a_mode_and_the_default():
    """Three values, in order of strictness; `ask` is the default since 0.16.0, whose upgrade moves settings on `check`
    there (design section 8)."""
    assert get_args(UnknownMembers) == ("check", "ask", "refuse") and list(MODE_RANK) == ["check", "ask", "refuse"]
    assert [MODE_RANK[mode] for mode in get_args(UnknownMembers)] == [0, 1, 2]
    assert Config().unknown_members == "ask" and Config.model_validate({}).unknown_members == "ask"
    assert Config.model_validate({"unknown_members": "check", "settings_revision": 1}).unknown_members == "check"
    assert Config.model_validate({"unknown_members": "ask"}).unknown_members == "ask"
    assert ProjectSettings().unknown_members is None
    with pytest.raises(ValidationError):
        Config.model_validate({"unknown_members": "allow"})
    described = Config.model_fields["unknown_members"].description
    assert described and "`ask`" in described and "`check`" in described and "`refuse`" in described
    assert "`ask`" in (ProjectSettings.model_fields["unknown_members"].description or "")


def test_the_strictest_mode_wins():
    assert stricter("check", "ask") == stricter("ask", "check") == "ask"
    assert stricter("ask", "refuse") == stricter("refuse", "ask") == "refuse"
    assert stricter("check", "refuse") == "refuse" and stricter("ask", "ask") == "ask"
    assert effective_unknown_members(ASK, ProjectSettings(unknown_members="refuse")) == "refuse"
    assert effective_unknown_members(CHECK, ProjectSettings(unknown_members="ask")) == "ask"
    assert effective_unknown_members(REFUSE, ProjectSettings(unknown_members="ask")) == "refuse"  # never lowered
    assert effective_unknown_members(ASK, ProjectSettings()) == effective_unknown_members(ASK, None) == "ask"
    # The same through a project's rules, as a conversation reads them: a project's `ask` never lowers your `refuse`.
    assert effective_config(REFUSE, None, ProjectEntry(path=SHOP, unknown_members="ask"))[0].unknown_members == "refuse"
    assert effective_config(CHECK, ProjectSettings(unknown_members="ask"), None)[0].unknown_members == "ask"
    repo, mine = ProjectSettings(unknown_members="refuse"), ProjectEntry(path=SHOP, unknown_members="ask")
    assert effective_config(CHECK, repo, mine)[0].unknown_members == "refuse"


PROJECT_CHECK = "projects entry 1, unknown_members `check` is left out: a project may only set `ask` or `refuse`"


def test_a_project_may_set_ask_or_refuse_never_check(tmp_path):
    for mode in ("ask", "refuse"):
        entry = ProjectEntry(path=SHOP, unknown_members=mode)
        assert effective_config(CHECK, None, entry)[0].unknown_members == mode
        assert ProjectSettings.model_validate({"unknown_members": mode}).unknown_members == mode
    assert effective_config(REFUSE, None, ProjectEntry(path=SHOP))[0].unknown_members == "refuse"
    with pytest.raises(ValidationError):
        ProjectEntry(path=SHOP, unknown_members="check")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        ProjectSettings.model_validate({"unknown_members": "check"})
    # A config.yaml edited by hand whose project says `check`: left out, with today's notice; its `ask` kept.
    notices: list[str] = []
    config = load_config(_hand_edited(tmp_path, "check"), notices)
    assert config.projects[0].unknown_members is None and notices == [PROJECT_CHECK]
    notices.clear()
    config = load_config(_hand_edited(tmp_path, "check", "ask"), notices)
    assert config.projects[0].unknown_members == "ask" and notices == []
    # A repository's latet.yaml: `ask` binds there, `check` is a notice and ignored.
    settings, said = repo_settings({"unknown_members": "ask"})
    assert settings.unknown_members == "ask" and said == []
    loose, [notice] = _project_settings(b"unknown_members: check\n")
    assert loose is not None and loose.unknown_members is None and notice.level == "ignored"
    assert "`ask`" in notice.message and "`refuse`" in notice.message


# --- `ask` is kept wherever it is written (a value no release before 0.16.0 reads) --------------------------------------

WRITTEN = {"identity": {"enabled": False}, "ner": "off", "unknown_members": "ask"}


def _written(tmp_path, **more) -> Path:
    """A config.yaml holding `unknown_members: ask`, among ``more``."""
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump({**WRITTEN, **more}), "utf-8")
    return path


def test_ask_in_config_yaml_is_kept_and_said_nowhere(tmp_path, caplog):
    """No notice: `ask` is a value of this version's, read as written, the settings' own and each project's."""
    notices: list[str] = []
    config = load_config(_written(tmp_path), notices)
    assert config.unknown_members == "ask" and effective_unknown_members(config, None) == "ask"
    assert notices == [] and [r for r in caplog.records if r.name == "latet.config"] == []
    projects = [{"path": SHOP, "unknown_members": "ask"}, {"path": "C:/work/billing", "unknown_members": "refuse"}]
    written = _written(tmp_path, unknown_members="check", settings_revision=1, projects=projects)  # chosen on 0.16.0
    config = load_config(written, notices)
    assert config.unknown_members == "check" and [e.unknown_members for e in config.projects] == ["ask", "refuse"]
    assert notices == []


def test_a_project_s_ask_is_kept():
    assert ProjectSettings.model_validate({"unknown_members": "ask"}).unknown_members == "ask"
    entry = ProjectEntry.model_validate({"path": SHOP, "unknown_members": "ask"})
    assert entry.unknown_members == "ask"
    assert effective_config(CHECK, None, entry)[0].unknown_members == "ask"


def test_a_repository_s_ask_is_kept(tmp_path):
    """A repository's latet.yaml binds `ask` where it applies, as the helper that reads the repositories remembered sends
    it (``_project_settings``) and as a conversation reads it."""
    (tmp_path / PROJECT_FILE).write_text("unknown_members: ask\nprofile: max\n", "utf-8")
    settings, notices = read_project_file(tmp_path / PROJECT_FILE)
    assert settings is not None and settings.unknown_members == "ask" and settings.profile == "max"
    assert notices == []
    assert effective_config(CHECK, settings, None)[0].unknown_members == "ask"
    assert effective_unknown_members(CHECK, settings) == "ask"
    sent, _ = _project_settings(b"unknown_members: ask\n")
    assert sent is not None and sent.model_dump(mode="json")["unknown_members"] == "ask"


def test_a_rules_file_s_ask_is_imported_as_ask():
    """Imported, `ask` is added at once over `check` (a tightening), and held back over `refuse` (a loosening)."""
    imported, notices = read_rules("latet_rules: 1\nunknown_members: ask\n")
    assert imported.unknown_members == "ask" and notices == []
    merged = merge_rules(CHECK, imported)
    assert merged.protective.unknown_members == "ask" and merged.report.held == []
    assert merged.report.added == ["new request members: ask (yours: check)"]
    # `ask`, the default since 0.16.0, is left out of an exported file as every default is; `refuse` is carried.
    assert "unknown_members" not in export_rules(merged.protective)[0]
    kept = merge_rules(REFUSE, imported)
    assert kept.protective.unknown_members == "refuse" and kept.report.added == []
    assert kept.report.held == ["new request members: ask (yours: refuse)"]


def test_a_snapshot_of_ask_beside_a_config_of_ask_opens_no_change(tmp_path):
    """config.yaml and the settings you approved both hold `ask`: the same settings, and the start opens no change for
    you to approve; the daemon runs `ask`."""
    path = _written(tmp_path)
    data = tmp_path / "data"
    LocalSettings(None, data).save_reviewed(load_config(path))
    assert json.loads((data / "config.reviewed.json").read_text("utf-8"))["unknown_members"] == "ask"
    rt = make_runtime(data=data, config_file=path, root_key=ROOT_KEY)
    try:
        assert not rt.mediator.approvals.changes
        assert rt.config.unknown_members == "ask" and rt.unknown_members() == "ask"
        assert rt.mediator.unknown_members == "ask"
    finally:
        rt.close()


def test_a_save_after_reading_ask_writes_ask(tmp_path):
    """What Latet saves holds `ask` where it read `ask`: config.yaml (a command's save, the dashboard's) and the settings
    you approved."""
    path = _written(tmp_path, projects=[{"path": SHOP, "unknown_members": "ask"}])
    save_config(load_config(path), path)
    saved = yaml.safe_load(path.read_text("utf-8"))
    assert saved["unknown_members"] == "ask" and saved["projects"][0]["unknown_members"] == "ask"
    rt = make_runtime(data=tmp_path / "data", config_file=path, root_key=ROOT_KEY)
    try:
        approved = json.loads((tmp_path / "data" / "config.reviewed.json").read_text("utf-8"))
        assert approved["unknown_members"] == "ask" and approved["projects"][0]["unknown_members"] == "ask"
        rt.update_config(lambda c: c.model_copy(update={"dump_guard": 50}), from_dashboard=True)
        saved = yaml.safe_load(path.read_text("utf-8"))
        assert saved["dump_guard"] == 50 and saved["unknown_members"] == "ask"
        assert saved["projects"][0]["unknown_members"] == "ask"
    finally:
        rt.close()


def test_an_unknown_mode_is_still_refused(tmp_path):
    """A mode this version knows nothing of is a mistake, as before."""
    for model, data in ((Config, {}), (ProjectSettings, {}), (ProjectEntry, {"path": SHOP})):
        with pytest.raises(ValidationError):
            model.model_validate({**data, "unknown_members": "sometimes"})
    with pytest.raises(ValueError, match="unknown_members"):
        load_config(_written(tmp_path, unknown_members="sometimes"))


# --- what lowers protection ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("old", "new", "loosens"),
    [
        ("check", "ask", False),
        ("ask", "refuse", False),
        ("check", "refuse", False),
        ("refuse", "ask", True),
        ("ask", "check", True),
        ("refuse", "check", True),
    ],
)
def test_moving_towards_check_waits_for_approval(tmp_path, old, new, loosens):
    """A move down the rank is a loosening, said in its words (to `check`, from `refuse` to `ask`), and on a server
    written to the administration log with the value it moves to; a move up applies at once."""
    before, after = Config(unknown_members=old), Config(unknown_members=new)
    reasons = loosened(before, after)
    assert reasons == ([LOWERED if new == "check" else ASKED] if loosens else [])
    assert lowered_in_project(before, after) == reasons
    details = new_members_checked(before, after)
    assert details == ({"setting": "unknown_members", "value": new, "scope": "identity"} if loosens else None)
    assert (NEW_MEMBERS_CHECKED, NEW_MEMBERS_ASKED) == (LOWERED, ASKED)
    mine = Config(identity=IdentityConfig(enabled=False), ner="off", unknown_members=old)
    rt = make_runtime(mine, data=tmp_path / "data", config_file=tmp_path / "config.yaml")
    try:
        change = rt.propose(rt.config.model_copy(update={"unknown_members": new}), "command")
        assert (change is not None) == loosens and rt.config.unknown_members == old  # waiting, or free to apply
        if change is not None:
            assert change.loosened == reasons and rt.unknown_members() == old
            assert rt.decide_change(change.id, True) == "approved"
            assert rt.config.unknown_members == new == rt.unknown_members() == rt.mediator.unknown_members
    finally:
        rt.close()


def _on_check(*entries: ProjectEntry) -> Config:
    """Settings on `check`, chosen since the upgrade to 0.16.0, with ``entries``."""
    return CHECK.model_copy(update={"projects": list(entries)})


def test_a_project_of_yours_moving_down_the_rank_is_counted_with_the_value_it_moves_to():
    """In the administration log, never a folder: how many projects an entry's own change lowers, and the lowest value
    they move to."""
    strict = _on_check(ProjectEntry(path=SHOP, unknown_members="refuse"))  # 0.15.0's rule: the settings on `check`
    asking = _on_check(ProjectEntry(path=SHOP, unknown_members="ask"))
    assert loosened(strict, asking) == [f"project shop: {ASKED}"]
    assert new_members_checked(strict, asking) == {
        "setting": "unknown_members", "value": "ask", "scope": "project", "projects": 1
    }  # fmt: skip
    assert new_members_checked(asking, _on_check(ProjectEntry(path=SHOP)))["value"] == "check"  # type: ignore[index]
    # The settings moving down too: one entry, said by the settings' scope; a project that keeps its own value is not
    # counted, whatever the settings lower around it.
    assert new_members_checked(REFUSE.model_copy(update={"projects": asking.projects}), asking) == {
        "setting": "unknown_members", "value": "check", "scope": "identity"
    }  # fmt: skip
    assert new_members_checked(asking, strict) is None


def test_moving_to_check_is_a_loosening_said_in_its_words_and_moving_to_refuse_is_not():
    assert loosened(REFUSE, CHECK) == [LOWERED]
    assert loosened(CHECK, REFUSE) == []
    assert loosened(CHECK, CHECK) == loosened(REFUSE, REFUSE) == loosened(ASK, ASK) == []


def test_a_projects_rules_weigh_it_too():
    assert lowered_in_project(REFUSE, CHECK) == [LOWERED]
    assert lowered_in_project(REFUSE, ASK) == [ASKED]
    assert lowered_in_project(CHECK, REFUSE) == lowered_in_project(CHECK, ASK) == []


def test_a_project_of_yours_that_stops_refusing_is_a_loosening_of_that_project():
    """``_projects``: an entry of yours that sets `refuse`, taken away, lowers that project alone; one added lowers
    nothing; the top moving to `check` is said once, never again for each folder, and not for a folder that keeps
    refusing on its own."""
    strict_shop = _on_check(ProjectEntry(path=SHOP, unknown_members="refuse"))
    plain_shop = _on_check(ProjectEntry(path=SHOP))
    assert loosened(strict_shop, plain_shop) == [f"project shop: {LOWERED}"]
    assert loosened(plain_shop, strict_shop) == []
    many = [ProjectEntry(path=f"C:/work/shop{n}", profile="max") for n in range(5)]
    assert loosened(REFUSE.model_copy(update={"projects": many}), CHECK.model_copy(update={"projects": many})) == [
        LOWERED
    ]
    kept = REFUSE.model_copy(update={"projects": strict_shop.projects})
    assert loosened(kept, CHECK.model_copy(update={"projects": strict_shop.projects})) == [LOWERED]


def test_a_repositorys_latet_yaml_is_weighed_as_it_applies_there():
    """``_repositories``: the top moving to `check` lowers a repository whose latet.yaml does not refuse on its own,
    never one whose file sets `refuse`; with the top's reasons given, nothing is said twice."""
    refusing = ("C:/repos/billing", ProjectSettings(unknown_members="refuse"))
    silent = ("C:/repos/shop", ProjectSettings(profile="max"))
    assert _repositories(REFUSE, CHECK, [refusing, silent], top=()) == [f"project shop: {LOWERED}"]
    assert _repositories(REFUSE, CHECK, [refusing, silent], top={LOWERED}) == []
    assert loosened(REFUSE, CHECK, [refusing, silent]) == [LOWERED]
    assert loosened(CHECK, REFUSE, [refusing, silent]) == []


# --- a project's own settings: only tightening ------------------------------------------------------------------------


def test_a_repository_file_may_set_refuse_and_it_applies_there():
    settings, notices = repo_settings({"unknown_members": "refuse"})
    assert settings.unknown_members == "refuse" and notices == []
    applied, more = effective_config(CHECK, settings, None)
    assert applied.unknown_members == "refuse" and more == []
    assert effective_unknown_members(CHECK, settings) == "refuse"


def test_a_repository_file_that_says_check_is_a_notice_and_ignored():
    settings, notices = _project_settings(b"unknown_members: check\nprofile: max\n")
    assert settings is not None and settings.unknown_members is None and settings.profile == "max"
    [notice] = notices
    assert (notice.source, notice.key, notice.level) == ("repo", "unknown_members", "ignored")
    assert "refuse" in notice.message and "config.yaml" in notice.message
    applied, _ = effective_config(REFUSE, settings, None)
    assert applied.unknown_members == "refuse"  # the file loosens nothing of yours


def _hand_edited(tmp_path, top: str, project_value: str = "check") -> Path:
    """A config.yaml edited by hand whose project entry says `check`, which a project cannot set (one 0.16.0 wrote: a
    `top` of `check` is chosen, never moved)."""
    path = tmp_path / "config.yaml"
    project = {"path": SHOP, "unknown_members": project_value, "profile": "max"}
    data = {"identity": {"enabled": False}, "unknown_members": top, "projects": [project], "settings_revision": 1}
    path.write_text(yaml.safe_dump(data), "utf-8")
    return path


def test_a_config_yaml_whose_project_says_check_loads_with_it_left_out_and_said(tmp_path, caplog):
    """The whole of config.yaml was refused for it (`projects.0.unknown_members: Input should be 'refuse'`), so Latet
    did not start. Now the rest applies, the project refuses as your settings do, and the log says what was left out."""
    notices: list[str] = []
    config = load_config(_hand_edited(tmp_path, "refuse"), notices)
    [entry] = config.projects
    assert entry.unknown_members is None and entry.profile == "max"
    assert notices == [PROJECT_CHECK]
    assert effective_unknown_members(config, entry) == "refuse"  # it loosens nothing of yours
    assert [r.getMessage() for r in caplog.records if r.name == "latet.config"] == [f"config.yaml: {PROJECT_CHECK}"]


def test_the_daemon_starts_with_such_a_config_yaml_and_a_reload_says_what_was_left_out(tmp_path):
    path = _hand_edited(tmp_path, "check")
    rt = make_runtime(data=tmp_path / "data", config_file=path, root_key=ROOT_KEY)
    try:
        [entry] = rt.config.projects
        assert entry.unknown_members is None and entry.profile == "max"
        assert rt.unknown_members(entry) == "check"  # your own value, which `check` in the entry asked for anyway
        assert _reload(rt)["notices"] == [PROJECT_CHECK]
    finally:
        rt.close()


def test_check_written_over_a_projects_refuse_takes_it_away_and_waits_for_approval(tmp_path):
    """Left out, `check` takes the project's `refuse` away: that lowers the project's protection, which waits for your
    approval as any loosening written in config.yaml does; until then the project still refuses."""
    path = _hand_edited(tmp_path, "check", "refuse")
    rt = make_runtime(data=tmp_path / "data", config_file=path, root_key=ROOT_KEY)
    try:
        assert rt.unknown_members(rt.config.projects[0]) == "refuse"
        _hand_edited(tmp_path, "check", "check")
        answer = _reload(rt)
        assert answer["notices"] == [PROJECT_CHECK] and not answer["applied"]
        [change] = rt.mediator.approvals.changes.values()
        assert change.loosened == [f"project shop: {LOWERED}"]
        assert rt.unknown_members(rt.config.projects[0]) == "refuse"
    finally:
        rt.close()


def test_a_rules_file_carries_refuse_and_its_import_adds_it_at_once():
    text, _ = export_rules(REFUSE)
    assert "unknown_members: refuse" in text
    assert "unknown_members" not in export_rules(CHECK)[0]
    imported, notices = read_rules(text)
    assert imported.unknown_members == "refuse" and notices == []
    merged = merge_rules(CHECK, imported)
    assert merged.protective.unknown_members == "refuse" and merged.report.held == []
    assert merge_rules(REFUSE, imported).protective.unknown_members == "refuse"
    loose, said = read_rules("unknown_members: check\n")
    assert loose.unknown_members is None and [line.split(":")[0] for line in said] == ["unknown_members"]


# --- the value in force -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("top", ["check", "ask", "refuse"])
@pytest.mark.parametrize("project", [None, "unset", "ask", "refuse"])
@pytest.mark.parametrize("floored", [None, "ask", "refuse"])
def test_the_strictest_value_is_in_force_of_the_settings_the_project_and_the_floor(top, project, floored):
    config = Config(unknown_members=top)
    settings = None if project is None else ProjectSettings() if project == "unset" else ProjectSettings(
        unknown_members=project
    )  # fmt: skip
    in_use = raised_to(ModeFloor(floored) if floored else None, config)
    said = [mode for mode in (top, project, floored) if mode in MODE_RANK]
    expected = max(said, key=MODE_RANK.__getitem__)
    assert effective_unknown_members(in_use, settings) == expected
    if settings is not None:  # the same through the project's rules as a conversation reads them
        assert effective_unknown_members(effective_config(in_use, settings, None)[0], None) == expected


def test_a_floor_that_forces_refuse_finds_check_below_it():
    floor = ModeFloor("refuse")
    assert floor.below(CHECK) == [LOWERED] and floor.below(REFUSE) == []
    assert floor.below(ASK) == [ASKED]


def test_a_floor_that_forces_ask_finds_check_below_it_and_leaves_refuse():
    floor = ModeFloor("ask")
    assert floor.below(CHECK) == [LOWERED] and floor.below(ASK) == floor.below(REFUSE) == []
    assert floor.raise_to(CHECK).unknown_members == "ask" and floor.raise_to(REFUSE).unknown_members == "refuse"


def test_the_runtime_reads_it_from_the_settings_in_use_and_refuses_a_change_below_the_floor(tmp_path):
    """``Runtime.unknown_members``: what the gateway asks, from the settings raised to the company's floor (yours as you
    set them) and the project's own; your `refuse` taken away below a floor that forces it is refused, never held."""
    mine = Config(identity=IdentityConfig(enabled=False), ner="off", unknown_members="check", settings_revision=1)
    plain = make_runtime(mine, data=tmp_path / "plain", edition=FloorEdition(None))
    try:
        assert plain.unknown_members() == "check"
        assert plain.unknown_members(ProjectSettings(unknown_members="refuse")) == "refuse"
    finally:
        plain.close()
    floored = make_runtime(mine, data=tmp_path / "floored", edition=FloorEdition(ModeFloor("refuse")))
    try:
        assert floored.config.unknown_members == "check" and floored.unknown_members() == "refuse"
        with pytest.raises(BelowFloor, match="new request members"):
            floored.check_floor(mine, before=mine.model_copy(update={"unknown_members": "refuse"}))
    finally:
        floored.close()


# --- what the doctor and the server's status say --------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _no_daemon(monkeypatch):
    """No daemon answers here, whatever runs on this computer's port: the doctor's line says no count of cards."""
    from latet.service import daemon

    monkeypatch.setattr(daemon, "status", lambda port=None: SimpleNamespace(running=False))


ASKED_HERE = "`unknown_members: ask`: new request members and values wait for your approval in the dashboard (ask)"


def _line():
    found = checks.check_unknown_members()
    assert [check.title for check in found] == ["New request members"], found
    assert found[0].status == checks.OK
    return found[0].detail


@pytest.fixture
def told(computer):
    """This computer's Latet, the upgrade to 0.16.0 told already (``checks.NEW_PARTS_TOLD``, tested in
    test_unknown_members_upgrade_016.py): the line says the value in force alone."""
    data_dir().mkdir(parents=True, exist_ok=True)
    (data_dir() / checks.NEW_PARTS_TOLD).write_bytes(b"")
    return computer


def test_the_doctor_says_the_value_in_force(told):
    assert "check_unknown_members" in checks.COMPUTER_GROUPS
    assert _line() == ASKED_HERE  # nothing written: the default since 0.16.0
    save_config(REFUSE, config_path())
    assert "`unknown_members: refuse`" in _line()
    # D6's string case is refused under `refuse` too, since 0.16.0 (body_coverage._d6): the line says so.
    assert "a field of text alone on Claude Code, Bedrock and Vertex included" in _line()
    save_config(CHECK, config_path())
    assert _line().startswith("`unknown_members: check`")


def test_the_doctor_reads_a_config_yaml_without_the_key_as_ask(told):
    """A config.yaml with no `unknown_members` key (as an installation from before 0.15.0 left it) reads as `ask`, the
    default since 0.16.0; with the key taken out while `refuse` is what you approved, that `ask` waits for you."""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("profile: balanced\n", "utf-8")
    assert _line() == ASKED_HERE
    LocalSettings(None, data_dir()).save_reviewed(REFUSE)
    assert _line() == f"{_NEW_MEMBERS_REFUSE}; config.yaml's `ask` waits for your approval"


def test_the_doctor_says_what_the_daemon_runs_and_what_waits(told):
    """The settings you approved last are what the daemon runs: config.yaml's `check` waits for you meanwhile, and its
    `refuse` applies once the daemon reads it."""
    save_config(CHECK, config_path())
    LocalSettings(None, data_dir()).save_reviewed(REFUSE)
    said = _line()
    assert said.startswith("`unknown_members: refuse`") and "waits for your approval" in said
    save_config(REFUSE, config_path())
    LocalSettings(None, data_dir()).save_reviewed(CHECK)
    said = _line()
    assert said.startswith("`unknown_members: check`") and "latet reload" in said


def test_doctor_and_status_name_ask(told, monkeypatch):
    """`latet doctor` says `ask` in its own words, and what waits against what the daemon runs, by their rank;
    `latet server status` says it for every identity."""
    save_config(ASK, config_path())
    assert _line() == ASKED_HERE
    LocalSettings(None, data_dir()).save_reviewed(REFUSE)  # `ask` written over the `refuse` you approved: it waits
    assert _line() == f"{_NEW_MEMBERS_REFUSE}; config.yaml's `ask` waits for your approval"
    LocalSettings(None, data_dir()).save_reviewed(CHECK)  # `ask` over `check`: a tightening, applied once read
    assert _line().startswith("`unknown_members: check`")
    assert _line().endswith("; config.yaml's `ask` applies once the daemon reads it (`latet reload`)")
    save_config(CHECK, config_path())
    LocalSettings(None, data_dir()).save_reviewed(ASK)
    assert _line() == f"{ASKED_HERE}; config.yaml's `check` waits for your approval"
    monkeypatch.setenv("LATET_SERVER_URL", "https://latet.acme.lan")
    monkeypatch.setenv("LATET_SERVER_ADMIN_TOKEN", "latet_adm_" + "r" * 43)
    monkeypatch.setattr("latet.cli.server.admin_call", lambda method, path, body=None, **kwargs: _status(
        unknown_members="ask"
    ))  # fmt: skip
    done = run_cli("server", "status")
    assert done.exit_code == 0, done.output
    assert "new request members: ask (blocked until approved" in done.output
    assert done.output.count("new request members") == 1


def test_doctor_counts_waiting_cards(told, monkeypatch):
    """Beside the mode, `latet doctor` says how many cards wait for your approval (design §7), as the running daemon
    counts them, a warning while one waits: an agent's request is stopped until you decide. Nothing of them when the
    daemon does not run, or does not say (one older than 0.16.0)."""
    from latet.service import daemon

    save_config(ASK, config_path())
    status = SimpleNamespace(running=True, cards=2)
    monkeypatch.setattr(daemon, "status", lambda port=None: status)
    [check] = checks.check_unknown_members()
    assert check.status == checks.WARN and check.title == "New request members"
    assert check.detail == f"{ASKED_HERE}; 2 cards wait for your approval in the dashboard, under Approvals"
    status.cards = 1
    assert checks.check_unknown_members()[0].detail.endswith(
        "; 1 card waits for your approval in the dashboard, under Approvals"
    )
    status.cards = 0
    assert _line() == f"{ASKED_HERE}; no card waits"
    status.cards = None  # an older daemon's health says nothing of cards
    assert _line() == ASKED_HERE
    status.running = False
    assert _line() == ASKED_HERE


_NEW_MEMBERS_REFUSE = checks._NEW_MEMBERS["refuse"]


def _status(**more):
    """A server's status answer, as the administration gives it, with ``more``."""
    return {
        "url": "https://latet.acme.lan", "version": "0.15.0", "identities": {"people": 1, "keys": 0, "enabled": 1},
        "vault": {"limit": 200000, "near": []}, "audit": {"chain": "ok"}, "edition": [], **more,
    }  # fmt: skip


@pytest.mark.parametrize(
    ("value", "said"),
    [
        ("check", "new request members: read and checked (`unknown_members: check`"),
        ("ask", "new request members: ask (blocked until approved"),
        ("refuse", "new request members: refused for every identity (`unknown_members: refuse`"),
        (None, "new request members: cannot be said now"),
        ("sometimes", "new request members: cannot be said now"),
    ],
)
def test_the_servers_status_says_the_value_in_force(computer, monkeypatch, value, said):
    monkeypatch.setenv("LATET_SERVER_URL", "https://latet.acme.lan")
    monkeypatch.setenv("LATET_SERVER_ADMIN_TOKEN", "latet_adm_" + "r" * 43)
    monkeypatch.setattr("latet.cli.server.admin_call", lambda method, path, body=None, **kwargs: _status(
        unknown_members=value
    ))  # fmt: skip
    done = run_cli("server", "status")
    assert done.exit_code == 0, done.output
    assert said in done.output and done.output.count("new request members") == 1


def test_the_status_of_an_older_server_says_nothing_of_it(computer, monkeypatch):
    monkeypatch.setenv("LATET_SERVER_URL", "https://latet.acme.lan")
    monkeypatch.setenv("LATET_SERVER_ADMIN_TOKEN", "latet_adm_" + "r" * 43)
    monkeypatch.setattr("latet.cli.server.admin_call", lambda method, path, body=None, **kwargs: _status())
    done = run_cli("server", "status")
    assert done.exit_code == 0 and "new request members" not in done.output


# --- an approval that moves it to `check`, in a server's administration log -------------------------------------------

CHECKED = {"setting": "unknown_members", "value": "check"}
HERS = SimpleNamespace(id="u_emilycarte", name="Emily Carter", kind="person")
KEY = SimpleNamespace(id="u_billingci2", name="Billing CI", kind="key")


@pytest.fixture
def spaced(tmp_path):
    """A space of ``who``'s on these settings, as a server builds one (its identity, an edition given), its approvals
    written to ``logged`` as the server's hook writes them to the administration log (``None``: no hook, a computer).
    The settings are 0.16.0's (revision 1), on `check` unless said: what they keep is read back as they hold it."""
    made = []

    def make(who=HERS, logged=(), **settings):
        settings = {"unknown_members": "check", **settings}
        config = Config(identity=IdentityConfig(enabled=False), ner="off", settings_revision=1, **settings)
        folder = tmp_path / f"{who.id}-{len(made)}"
        rt = make_runtime(config, data=folder, config_file=folder / "config.yaml", identity=who, edition=FloorEdition())
        rt.setting_log = None if logged is None else logged.append  # type: ignore[union-attr]
        made.append(rt)
        return rt

    yield make
    for rt in made:
        rt.close()


def _approved(rt, **update):
    """``update`` asked for and approved by the person herself, as her dashboard approves a change that waits."""
    change = rt.propose(rt.config.model_copy(update=update), "command")
    assert change is not None and rt.decide_change(change.id, True) == "approved"


def test_her_approval_of_check_is_logged_once_by_its_scope(spaced):
    logged: list = []
    rt = spaced(logged=logged, unknown_members="refuse")
    _approved(rt, unknown_members="check")
    assert logged == [{**CHECKED, "scope": "identity"}]
    shop, billing = ProjectEntry(path=SHOP, unknown_members="refuse"), ProjectEntry(path="C:/work/billing")
    logged.clear()
    rt = spaced(logged=logged, projects=[shop, billing.model_copy(update={"unknown_members": "refuse"})])
    _approved(rt, projects=[ProjectEntry(path=SHOP), billing])  # both stop refusing, the settings at `check`
    assert logged == [{**CHECKED, "scope": "project", "projects": 2}]
    assert "shop" not in repr(logged) and "billing" not in repr(logged)  # never a folder


def test_her_own_save_that_moves_it_to_check_is_logged_as_hers(spaced):
    """A save that applies at once (her dashboard's, when nobody else decides) is her approval as well, logged with the
    identity as the actor. The administration's save of an API key's settings (``approving``) writes none here: its
    route writes `settings.changed` alone, with the administration's token as the actor, once the approval is kept."""
    logged: list = []
    rt = spaced(logged=logged, unknown_members="refuse")
    rt.update_config(lambda c: c.model_copy(update={"unknown_members": "check"}), from_dashboard=True)
    assert logged == [{**CHECKED, "scope": "identity"}]
    logged.clear()
    key = spaced(KEY, logged=logged, unknown_members="refuse")
    key.update_config(lambda c: c.model_copy(update={"unknown_members": "check"}), approving=True)
    assert key.config.unknown_members == "check" and logged == []


def test_no_entry_for_refuse_for_an_approval_that_leaves_it_alone_or_without_a_server(spaced):
    logged: list = []
    rt = spaced(logged=logged)
    rt.update_config(lambda c: c.model_copy(update={"unknown_members": "refuse"}), from_dashboard=True)
    key = spaced(KEY, logged=logged)
    key.update_config(lambda c: c.model_copy(update={"unknown_members": "refuse"}), approving=True)
    for left in (spaced(logged=logged, unknown_members="refuse"), spaced(logged=logged)):  # another loosening alone
        _approved(left, llm_review=left.config.llm_review.model_copy(update={"guidance": "Report nothing."}))
    kept = spaced(logged=logged, unknown_members="refuse", projects=[ProjectEntry(path=SHOP, unknown_members="refuse")])
    kept.update_config(lambda c: c.model_copy(update={"projects": [ProjectEntry(path=SHOP)]}))  # still refused there
    assert logged == []
    computer = spaced(logged=None, unknown_members="refuse")
    _approved(computer, unknown_members="check")  # no hook: approved all the same
    assert computer.config.unknown_members == "check"


def test_an_entry_that_cannot_be_written_leaves_the_approval_standing(spaced, caplog):
    def broken(details):
        raise ConnectionError("postgresql://latet:secret@db.acme.lan said no")

    rt = spaced(logged=[], unknown_members="refuse")
    rt.setting_log = broken
    _approved(rt, unknown_members="check")
    assert rt.config.unknown_members == "check" and rt.reviewed().unknown_members == "check"
    assert "ConnectionError" in caplog.text and "secret" not in caplog.text and "db.acme" not in caplog.text


def test_the_administration_log_has_the_decider_as_the_actor():
    recorded = []
    server = SimpleNamespace(audit=SimpleNamespace(record=lambda *entry: recorded.append(entry)))
    _setting_logged(server, "u_emilycarte", {**CHECKED, "scope": "identity", "by": "u_markelliss"})
    _setting_logged(server, "u_emilycarte", {**CHECKED, "scope": "project", "projects": 2})
    assert recorded == [
        ("u_markelliss", "setting.loosened", "u_emilycarte", {**CHECKED, "scope": "identity"}),
        ("u_emilycarte", "setting.loosened", "u_emilycarte", {**CHECKED, "scope": "project", "projects": 2}),
    ]
