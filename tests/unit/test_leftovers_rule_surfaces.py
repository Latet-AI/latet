"""The rule "hold"'s other surfaces (plan 2's Task 12b): `leftovers`, a rule as the others are. A project sets it in
your config.yaml (either value, a move to `report` weighed as any lowering) and in its repository's latet.yaml (only
`hold`: a `report` there is ignored and said); a rules file carries it and its import adds `hold` at once and holds back
`report`; a move from `hold` to `report` is a loosening, at the top, in a project of yours and in a repository's file;
the dashboard reads and saves it; and what holds a conversation's tool calls is the value of its project, its latet.yaml
and your settings for it laid over the global one, on the gateway and in the Claude Code plugin's bridge alike."""

from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError
from starlette.testclient import TestClient

from latet.config import Config, IdentityConfig, Profile, ProjectEntry, ProjectSettings
from latet.engine.pipeline import Scope
from latet.gateway.app import create_app
from latet.gateway.mediate import Mediator
from latet.project_file import PROJECT_FILE, REPO_KEYS, _project_settings
from latet.projects import effective_config, read_project_file, repo_settings
from latet.protection import LEFTOVERS_REPORTED, _repositories, loosened, lowered_in_project
from latet.runtime import make_runtime
from latet.transfer import PROTECTING, export_rules, merge_rules, read_rules

from ..conftest import ROOT_KEY
from .test_conversation_loose import SESSION
from .test_exchange_leftovers import _answered
from .test_leftover_hold import _plugin
from .test_projects import FALCON, _engine

SHOP = "C:/work/shop"
HOLD, REPORT = Config(leftovers="hold"), Config()
LOWERED = "tool calls where a fake may be left: no longer held"


# --- a project's settings and its repository's latet.yaml ----------------------------------------------------------


def test_a_project_of_yours_sets_either_value():
    assert LEFTOVERS_REPORTED == LOWERED
    assert ProjectSettings().leftovers is None
    assert ProjectSettings(leftovers="hold").leftovers == "hold"
    with pytest.raises(ValidationError):
        ProjectSettings.model_validate({"leftovers": "stop"})
    assert effective_config(REPORT, None, ProjectEntry(path=SHOP, leftovers="hold"))[0].leftovers == "hold"
    assert effective_config(HOLD, None, ProjectEntry(path=SHOP))[0].leftovers == "hold"  # not set: the global one
    # Yours may set `report` where the global settings hold: a lowering of that project, which waits for approval.
    assert effective_config(HOLD, None, ProjectEntry(path=SHOP, leftovers="report"))[0].leftovers == "report"


def test_a_repository_file_may_hold_and_its_report_is_ignored_and_said(tmp_path):
    assert "leftovers" in REPO_KEYS
    settings, notices = repo_settings({"leftovers": "hold"})
    assert settings.leftovers == "hold" and notices == []
    applied, more = effective_config(REPORT, settings, None)
    assert applied.leftovers == "hold" and more == []
    (tmp_path / PROJECT_FILE).write_text("leftovers: hold\nprofile: max\n", "utf-8")
    read, said = read_project_file(tmp_path / PROJECT_FILE)
    assert read is not None and read.leftovers == "hold" and said == []
    sent, _ = _project_settings(b"leftovers: hold\n")  # as the helper that reads the repositories remembered sends it
    assert sent is not None and sent.model_dump(mode="json")["leftovers"] == "hold"
    # `report` over the global `hold`: a repository file only adds protection, so it is ignored there, and said.
    loose, _ = repo_settings({"leftovers": "report"})
    applied, [notice] = effective_config(HOLD, loose, None)
    assert applied.leftovers == "hold"
    assert (notice.source, notice.key, notice.level) == ("repo", "leftovers", "ignored")
    assert "hold" in notice.message
    # Over the global `report`, it changes nothing and says nothing.
    assert effective_config(REPORT, loose, None) == (REPORT, [])


# --- lowering protection ---------------------------------------------------------------------------------------------


def test_moving_from_hold_to_report_is_a_loosening_and_to_hold_is_not():
    assert loosened(HOLD, REPORT) == [LOWERED]
    assert loosened(REPORT, HOLD) == loosened(HOLD, HOLD) == loosened(REPORT, REPORT) == []
    assert lowered_in_project(HOLD, REPORT) == [LOWERED] and lowered_in_project(REPORT, HOLD) == []


def test_a_project_of_yours_that_stops_holding_lowers_that_project():
    holding = Config(projects=[ProjectEntry(path=SHOP, leftovers="hold")])
    plain = Config(projects=[ProjectEntry(path=SHOP)])
    assert loosened(holding, plain) == [f"project shop: {LOWERED}"]
    assert loosened(plain, holding) == []
    # Yours set to `report` under a global `hold`: that project lowered, said for it.
    reporting = HOLD.model_copy(update={"projects": [ProjectEntry(path=SHOP, leftovers="report")]})
    assert loosened(HOLD.model_copy(update={"projects": [ProjectEntry(path=SHOP)]}), reporting) == [
        f"project shop: {LOWERED}"
    ]


def test_a_repositorys_latet_yaml_is_weighed_as_it_applies_there():
    holding = ("C:/repos/billing", ProjectSettings(leftovers="hold"))
    silent = ("C:/repos/shop", ProjectSettings(profile=Profile.MAX))
    assert _repositories(HOLD, REPORT, [holding, silent], top=()) == [f"project shop: {LOWERED}"]
    assert loosened(HOLD, REPORT, [holding, silent]) == [LOWERED]


@pytest.mark.parametrize(("old", "new", "waits"), [("hold", "report", True), ("report", "hold", False)])
def test_a_move_to_report_waits_for_approval_and_a_move_to_hold_applies_at_once(tmp_path, old, new, waits):
    mine = Config(identity=IdentityConfig(enabled=False), ner="off", leftovers=old)
    rt = make_runtime(mine, data=tmp_path / "data", config_file=tmp_path / "config.yaml")
    try:
        change = rt.propose(rt.config.model_copy(update={"leftovers": new}), "command")
        assert (change is not None) == waits and rt.config.leftovers == old
        if change is not None:
            assert change.loosened == [LOWERED] and rt.mediator.leftovers == old
            assert rt.decide_change(change.id, True) == "approved"
        else:
            rt.apply_config(rt.config.model_copy(update={"leftovers": new}), save=False)
        assert rt.config.leftovers == new == rt.mediator.leftovers
    finally:
        rt.close()


# --- a rules file -----------------------------------------------------------------------------------------------------


def test_a_rules_file_carries_hold_and_its_import_adds_it_at_once_and_holds_report_back():
    assert "leftovers" in PROTECTING
    text, _ = export_rules(HOLD)
    assert "leftovers: hold" in text
    assert "leftovers" not in export_rules(REPORT)[0]  # the default, left out as every default is
    imported, notices = read_rules(text)
    assert imported.leftovers == "hold" and notices == []
    merged = merge_rules(REPORT, imported)
    assert merged.protective.leftovers == "hold" and merged.report.held == []
    assert merged.report.added == ["tool calls where a fake may be left: hold (yours: report)"]
    loose, _ = read_rules("latet_rules: 1\nleftovers: report\n")
    kept = merge_rules(HOLD, loose)
    assert kept.protective.leftovers == "hold" and kept.report.added == []
    assert kept.report.held == ["tool calls where a fake may be left: report (yours: hold)"]
    assert kept.full.leftovers == "report"
    # Into your settings for a project too.
    into = merge_rules(REPORT, imported, root=SHOP)
    assert into.protective.projects[0].leftovers == "hold" and into.protective.leftovers == "report"


# --- what holds a conversation: its project's value -----------------------------------------------------------------


def test_a_projects_scope_carries_its_value_and_the_mediator_holds_by_it():
    engine, projects, verifier = _engine(Config(projects=[ProjectEntry(path=FALCON, leftovers="hold")]))
    mediator = Mediator(engine, verifier)
    try:
        inside, outside = engine.session("cc:s1"), engine.session("cc:s2")
        projects.attach(inside, FALCON)
        scope = engine.scope(inside)
        assert scope is not None and scope.leftovers == "hold" and engine.scope(outside) is None
        assert mediator.leftovers == "report"
        assert mediator.holds(inside) and not mediator.holds(outside)
        held, reported = mediator.restore_context(inside).guard, mediator.restore_context(outside).guard
        assert held is not None and held.hold and reported is not None and not reported.hold
        mediator.leftovers = "hold"  # the global settings hold: a conversation with no project of its own is held
        assert mediator.holds(outside)
    finally:
        mediator.executor.shutdown(wait=True)
        mediator.close()
    engine, projects, verifier = _engine(
        HOLD.model_copy(update={"projects": [ProjectEntry(path=FALCON, leftovers="report")]})
    )
    mediator = Mediator(engine, verifier)
    mediator.leftovers = "hold"
    try:
        reporting = engine.session("cc:s3")
        projects.attach(reporting, FALCON)
        assert not mediator.holds(reporting) and mediator.holds(engine.session("cc:s4"))
    finally:
        mediator.executor.shutdown(wait=True)
        mediator.close()


def _scoped(mediator: Mediator, leftovers: str) -> Scope:
    return Scope(key="shop", tag="shop", masker=mediator.engine.masker, leftovers=leftovers)  # type: ignore[arg-type]


@pytest.mark.parametrize(("top", "project", "held"), [("report", "hold", True), ("hold", "report", False)])
def test_the_plugins_tool_input_is_held_by_its_projects_value(tmp_path, monkeypatch, top, project, held):
    bridge, mediator, store, recorder, regrouped = _plugin(tmp_path, top == "hold")
    monkeypatch.setattr(mediator.engine, "scope", lambda session: _scoped(mediator, project))
    try:
        given = [json.dumps({"command": f"call {regrouped}"})]
        answer: dict[str, Any] = _answered(bridge, {"session": SESSION, "items": given, "json": True, "model": True})
        assert answer["leftovers"] == {"ambiguous": 1}
        assert ("held" in answer) == held
        assert recorder.drain(30)
        [row] = store.list()[0]
        assert ("blocked" in row["flags"]) == held
    finally:
        mediator.bridge_executor.shutdown(wait=True)
        mediator.executor.shutdown(wait=True)
        mediator.close()
        recorder.close()
        store.close()


# --- the dashboard's API ----------------------------------------------------------------------------------------------


def test_the_dashboard_reads_and_saves_it_and_a_projects_value_in_effect(tmp_path):
    mine = Config(
        identity=IdentityConfig(enabled=False), ner="off", projects=[ProjectEntry(path=FALCON, leftovers="hold")]
    )
    rt = make_runtime(mine, data=tmp_path / "data", config_file=tmp_path / "config.yaml", root_key=ROOT_KEY)
    try:
        with TestClient(create_app(rt.gateway), base_url="http://127.0.0.1:5283") as client:
            code = rt.gateway.dashboard.issue_code()
            assert client.get(f"/_latet/ui/login?code={code}", follow_redirects=False).status_code == 303
            headers = {"x-latet-ui": "1"}
            read = client.get("/_latet/api/v1/config", headers=headers).json()
            assert read["leftovers"] == "report"
            saved = client.put(
                "/_latet/api/v1/config", json={"leftovers": "hold", "etag": read["etag"]}, headers=headers
            )
            assert saved.status_code == 200, saved.text
            assert rt.config.leftovers == "hold" == rt.mediator.leftovers
            assert client.get("/_latet/api/v1/config", headers=headers).json()["leftovers"] == "hold"
            assert rt.projects is not None
            project = rt.projects.attach(rt.built.engine.session("cc:s1"), FALCON)
            assert project is not None
            detail = client.get(f"/_latet/api/v1/projects/{project.id}", headers=headers).json()
            assert detail["effective"]["leftovers"] == "hold" and detail["personal"]["leftovers"] == "hold"
    finally:
        rt.close()
