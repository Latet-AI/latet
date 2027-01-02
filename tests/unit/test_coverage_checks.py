"""`latet doctor` on what Latet refuses here, by category and count, never a value: projects with Latet off, and the
requests of the local history refused for a call Latet does not support, by destination. It also names each launcher
whose sessions were launched by Latet without their key, or whose carrier is not verified, with the agent and its
version."""

from __future__ import annotations

import json
import sqlite3

import pytest
from starlette.testclient import TestClient

from latet.config import Config, ProjectEntry, data_dir, load_config, save_config
from latet.doctor import checks, coverage
from latet.gateway.app import create_app
from latet.gateway.routes import Upstream
from latet.runtime import make_runtime
from latet.storage.exchanges import ExchangeStore

from ..conftest import ROOT_KEY


def _history(rows: list[dict]) -> None:
    """A local history holding ``rows``: their summaries as they are here."""
    data_dir().mkdir(parents=True, exist_ok=True)
    ExchangeStore(data_dir() / "exchanges.db", ROOT_KEY).close()
    db = sqlite3.connect(data_dir() / "exchanges.db")
    try:
        for n, row in enumerate(rows):
            summary = {"id": f"ex_{n}", "ts": 1_800_000_000.0 + n, "session": "s", "flags": []} | row
            db.execute(
                "INSERT INTO exchanges (id, ts, session, agent, flags, summary, body_bytes) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    summary["id"],
                    summary["ts"],
                    "s",
                    summary.get("agent", "other"),
                    " " + " ".join(summary["flags"]) + " ",
                    json.dumps(summary),
                    row.get("body_bytes", 0),
                ),
            )
        db.commit()
    finally:
        db.close()


def _text(findings) -> str:
    return "\n".join(line for finding in findings for line in (finding.title, finding.detail, *finding.lines))


def test_projects_with_latet_off_are_counted_never_named_by_their_folder(computer):
    config = Config(
        projects=[
            ProjectEntry(path=str(computer / "secret-client-acme"), enabled=False),
            ProjectEntry(path=str(computer / "billing"), enabled=False),
            ProjectEntry(path=str(computer / "shop")),
        ]
    )
    [finding] = coverage.findings(config)
    assert finding.category == "projects-off" and finding.count == 2
    assert "refused" in finding.detail and "latet project show" in finding.detail
    assert "acme" not in _text([finding]) and str(computer) not in _text([finding])


def _asked(*calls: tuple[str, str]) -> None:
    """Each call, its method and path, sent to this computer's Latet, which refuses or sends it and records it."""
    config = load_config()
    runtime = make_runtime(config)
    nowhere = "http://127.0.0.1:9"
    runtime.gateway.upstreams = [Upstream(name, f"/{name}", nowhere) for name in ("anthropic", "openai", "acme-gw")]
    try:
        with TestClient(create_app(runtime.gateway), base_url=f"http://127.0.0.1:{config.port}") as client:
            for method, path in calls:
                body = {"a": 1} if method == "POST" else None
                client.request(method, path, json=body, headers={"x-api-key": "sk-x"})
        assert runtime.recorder.drain()
    finally:
        runtime.close()


@pytest.mark.parametrize("level", ["full", "metadata"])
def test_calls_latet_does_not_support_are_counted_by_destination_as_the_gateway_recorded_them(computer, level):
    save_config(Config(history=level))
    _asked(
        ("POST", "/anthropic/v1/files"),
        ("GET", "/openai/v1/batches"),
        ("GET", "/openai/v1/files/file-Zq81secret/content"),
        ("POST", "/acme-gw/v1/audio/speech"),
        ("GET", "/anthropic/v1/models"),  # one it supports: sent
        ("GET", "/anthropic/v1/models?nope=1"),  # the same, refused for something else: a parameter it does not know
    )
    [finding] = coverage.findings(load_config())
    assert finding.category == "ancillary" and finding.count == 4
    assert finding.lines == ("openai (2)", "anthropic (1)", "custom (1)")
    assert "4 requests" in finding.detail and "were refused" in finding.detail
    assert "Zq81secret" not in _text([finding]) and "acme" not in _text([finding])


@pytest.mark.parametrize(
    ("call", "where"),
    [
        (("HEAD", "/acme-gw/api/hello"), "custom (1)"),  # Claude Code's own, as it starts: it does not read the answer
        (("POST", "/openai/chat/completions"), "openai (1)"),  # an address without its /v1
    ],
)
def test_a_call_that_needs_no_change_or_has_a_mistake_in_its_address_is_told_what_it_is(computer, call, where):
    save_config(Config(history="metadata"))
    _asked(call)
    [finding] = coverage.findings(load_config())
    assert finding.lines == (where,)
    assert "a mistake in its address" in finding.detail
    assert "Where the agent works all the same there is nothing to do" in finding.detail
    assert "Claude Code makes one as it starts, to a company's gateway" in finding.detail


def test_launchers_without_their_key_are_named_with_the_agent_and_its_version(computer):
    _history(
        [
            {"launch": "launched-key-missing", "agent": "claude-code", "agent_version": "2.1.312"},
            {"launch": "launched-key-missing", "agent": "claude-code", "agent_version": "2.1.312"},
            {"launch": "launched-key-missing", "agent": "codex", "agent_version": "0.114.0"},
            {"launch": "launched-key-missing", "agent": "codex", "agent_version": "a b c"},
            {"launch": "launched", "agent": "codex", "agent_version": "0.162.0"},
            {"launch": "claimed", "agent": "opencode", "agent_version": "1.2.3"},
        ]
    )
    [launch] = [f for f in coverage.launches() if f.category == "launched-key-missing"]
    assert launch.category == "launched-key-missing" and launch.count == 4
    assert launch.lines == ("Claude Code 2.1.312 (2 requests)", "Codex 0.114.0 (1 request)", "Codex (1 request)")


def test_doctor_says_what_latet_refuses_here_and_when_it_sees_nothing(computer):
    save_config(Config(projects=[ProjectEntry(path=str(computer / "a"), enabled=False)]))
    _history(
        [
            {"path": "/other", "upstream": "anthropic", "block_reason": "envelope-route"},
            {"launch": "launched-key-missing", "agent": "codex", "agent_version": "0.162.0"},
            {"launch": "claimed", "agent": "gemini-cli", "agent_version": "0.18.0"},
        ]
    )
    found = checks.check_coverage()
    assert [(c.status, c.title) for c in found] == [
        (checks.WARN, "Projects with Latet off"),
        (checks.WARN, "Calls Latet does not support"),
        (checks.WARN, "Launchers whose carrier is not verified"),
        (checks.WARN, "Launched by Latet without their key"),
    ]
    assert "1 project: its agents' requests are refused" in found[0].detail
    assert "1 request in your history asked for a call Latet does not support" in found[1].detail
    assert found[1].detail.endswith(": anthropic (1)") and "was refused" in found[1].detail
    said = " ".join(c.title + c.detail for c in found)
    assert "0.10" not in said and "0.11" not in said and "upgrade" not in said.lower()
    save_config(Config())
    (data_dir() / "exchanges.db").unlink()
    [ok] = checks.check_coverage()
    assert (ok.status, ok.title) == (checks.OK, "Refused requests")
    assert ok.detail == "no project is off, and your history shows no call Latet does not support"


def test_an_image_no_one_reads_is_said_once(computer, monkeypatch):
    """Text recognition has a check of its own (``check_ocr``), which says that such a request is refused."""
    from latet.vision import models

    monkeypatch.setattr(models, "runtime_available", lambda: True)
    monkeypatch.setattr(models, "installed", lambda folder: False)
    save_config(Config())
    [said] = [c for c in [*checks.check_ocr(), *checks.check_coverage()] if "image" in c.title + c.detail]
    assert said.title == "Text in images" and "is refused" in said.detail and "latet ocr install" in said.detail


def test_doctor_runs_the_coverage_checks_on_a_computer():
    assert "check_coverage" in checks.COMPUTER_GROUPS and callable(checks.check_coverage)


def test_launchers_whose_carrier_is_not_verified_are_named_by_agent_and_version(computer):
    """Root's ruling on P2-7's concern 4: the static carrier table (which launcher passes no key, R-119) read with the
    history's rows of that agent and version decided as claimed. The sessions stay claimed; nothing else is named."""
    _history(
        [
            {"launch": "claimed", "agent": "codex", "agent_version": "0.114.0", "upstream": "custom"},
            {"launch": "claimed", "agent": "codex", "agent_version": "0.114.0", "upstream": "custom"},
            {"launch": "claimed", "agent": "codex", "agent_version": "0.162.0", "upstream": "chatgpt"},
            {"launch": "claimed", "agent": "gemini-cli", "agent_version": "0.18.0", "upstream": "gemini"},
            {"launch": "claimed", "agent": "opencode", "agent_version": "1.2.3", "upstream": "anthropic"},
            # A verified carrier (Codex on a provider of its own, Gemini CLI from 0.19.0, OpenCode from 1.19.5, P2-8a's
            # pins in latet.launch_carriers), a launch with its key, an agent the table says nothing of: not named.
            {"launch": "claimed", "agent": "codex", "agent_version": "0.162.0", "upstream": "custom"},
            {"launch": "claimed", "agent": "gemini-cli", "agent_version": "0.21.0", "upstream": "gemini"},
            {"launch": "claimed", "agent": "opencode", "agent_version": "1.19.5", "upstream": "anthropic"},
            {"launch": "launched", "agent": "codex", "agent_version": "0.114.0", "upstream": "custom"},
            {"launch": "claimed", "agent": "claude-code", "agent_version": "2.1.312", "upstream": "anthropic"},
            {"launch": "claimed", "agent": "other", "agent_version": None, "upstream": "openai"},
        ]
    )
    found = {f.category: f for f in coverage.launches()}
    carriers = found["carrier-unverified"]
    assert carriers.count == 5
    assert carriers.lines == (
        "Codex 0.114.0: Codex older than 0.115 has no way to carry a launch key (2 requests)",
        "Codex 0.162.0: Codex's built-in providers (its OpenAI provider, ChatGPT sign-in included) have no verified "
        "way to carry a launch key (1 request)",
        "Gemini CLI 0.18.0: Gemini CLI older than 0.19 has no way to carry a launch key (1 request)",
        "OpenCode 1.2.3: OpenCode older than 1.19.5 has no verified way to carry a launch key (1 request)",
    )
    assert "claimed" in carriers.detail
    # Agents set up by hand look the same in the history: never said to be all launched by Latet (Minor 9).
    assert "by hand" in carriers.detail
    [check] = [c for c in checks.check_coverage() if "carrier" in c.title]
    assert check.status == checks.WARN and "Codex 0.114.0" in check.detail
