"""What Latet refuses of this computer's requests, as its settings and its local history tell: those of projects with
Latet off, and the calls it does not support, by destination. And the launchers whose requests were decided as claimed:
launched without their key, or by a carrier that is not verified. `latet doctor` lists them by category and count:
never a value, a folder, a command line or a request's path."""

from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from latet.config import Config, data_dir

# The newest rows of the history read, at most: a history of 14 days is far smaller, a bound all the same.
_ROWS_MOST = 20_000
_AGENTS = {
    "claude-code": "Claude Code",
    "codex": "Codex",
    "opencode": "OpenCode",
    "gemini-cli": "Gemini CLI",
    "tutorial-agent": "Tutorial Agent",
}


@dataclass(frozen=True)
class Finding:
    """One thing seen here, by its category and how many: what it is (``title``), what happens and what to do
    (``detail``) and, for some, where (``lines``: a destination, an agent and its version)."""

    category: str
    count: int
    title: str
    detail: str
    lines: tuple[str, ...] = ()


def _n(count: int, one: str) -> str:
    return f"{count} {one if count == 1 else one + 's'}"


def findings(config: Config, data: Path | None = None) -> list[Finding]:
    """What Latet refuses here: the requests of projects with Latet off, and those of the local history that asked for a
    call it does not support. Empty: nothing seen."""
    from latet.storage.exchanges import safe_summary

    data = data_dir() if data is None else data
    out: list[Finding] = []
    off = sum(1 for project in config.projects if not project.enabled)
    if off:
        out.append(
            Finding(
                "projects-off",
                off,
                "Projects with Latet off",
                f"{_n(off, 'project')}: {'its' if off == 1 else 'their'} agents' requests are refused, never sent "
                "unmasked. The dashboard's Rules page names them, `latet project show` says it of a folder, `latet "
                "project on` turns Latet back on there; or start the agent without Latet, pointed at its provider, to "
                "reach the provider directly",
            )
        )
    refused = Counter(
        safe_summary(summary)["upstream"] for summary in _rows(data) if summary.get("block_reason") == "envelope-route"
    )
    if refused:
        count = refused.total()
        out.append(
            Finding(
                "ancillary",
                count,
                "Calls Latet does not support",
                f"{_n(count, 'request')} in your history asked for a call Latet does not support, such as files, "
                f"batches or audio, or one with a mistake in its address, and {'was' if count == 1 else 'were'} "
                "refused. Where the agent works all the same there is nothing to do (Claude Code makes one as it "
                "starts, to a company's gateway); else change the agent or its settings so that it does not make it",
                tuple(
                    f"{name} ({seen})" for name, seen in sorted(refused.items(), key=lambda each: (-each[1], each[0]))
                ),
            )
        )
    return out


def launches(data: Path | None = None) -> list[Finding]:
    """The launchers whose sessions Latet launched without the key it gave them: each agent with its version, from
    the history's rows, and how many requests. Those requests were decided as claimed: their project's rules that
    add protection applied, its loosenings and exceptions did not."""
    from latet.storage.exchanges import _history_version

    rows = _rows(data_dir() if data is None else data)
    carriers = _carriers(rows)
    seen: Counter[tuple[str, str | None]] = Counter()
    for summary in rows:
        if summary.get("launch") == "launched-key-missing":
            agent = summary.get("agent")
            name = _AGENTS.get(agent, "another agent") if type(agent) is str else "another agent"
            seen[(name, _history_version(summary.get("agent_version")))] += 1
    if not seen:
        return [carriers] if carriers is not None else []
    ordered = sorted(seen.items(), key=lambda item: (-item[1], item[0][0], item[0][1] is None, item[0][1] or ""))
    return [
        *([carriers] if carriers is not None else []),
        Finding(
            "launched-key-missing",
            sum(seen.values()),
            "Launched by Latet without their key",
            "their requests were decided as claimed: the project's rules that add protection applied, its "
            "loosenings and exceptions did not. Update the agent, or start it again with its `latet` command",
            tuple(
                f"{name}{f' {version}' if version else ''} ({_n(count, 'request')})"
                for (name, version), count in ordered
            ),
        ),
    ]


def _release(version: str | None) -> tuple[int, ...] | None:
    """A release number's parts (``0.114.0`` is (0, 114, 0)); None for no version or one past its grammar."""
    found = re.match(r"([0-9]{1,6})\.([0-9]{1,6})(?:\.([0-9]{1,6}))?", version or "")
    return tuple(int(part or 0) for part in found.groups()) if found else None


def _no_carrier(agent: str, version: str | None, upstream: Any) -> str | None:
    """Why the launcher of ``agent`` passes it no launch key, from the pinned carrier table (R-119; P2-8a's
    ``latet.launch_carriers``, in the launchers' own sentences of ``launch_session``): a version below its carrier's
    floor (Codex 0.115, OpenCode 1.19.5, Gemini CLI 0.19), and Codex on its built-in providers (ChatGPT sign-in
    included). None where the table says the launcher's carrier is verified, for a version the history did not read,
    or for an agent the table says nothing of."""
    from latet.launch_carriers import floor
    from latet.launch_session import _WHY

    release = _release(version)
    below = release is not None and (pinned := floor(agent)) is not None and release < pinned
    if agent == "codex":
        if below:
            return _WHY["older-codex"]
        return _WHY["builtin-provider"] if upstream in ("openai", "chatgpt") else None
    if agent == "opencode":
        return _WHY["older-opencode"] if below else None
    if agent == "gemini-cli":
        return _WHY["older-gemini"] if below else None
    return None


def _carriers(rows: list[dict[str, Any]]) -> Finding | None:
    """The launchers whose carrier is not verified, for each agent and version the history saw decided as claimed:
    named by the static carrier table, with how many requests. Their sessions stay claimed."""
    from latet.storage.exchanges import _history_version

    seen: Counter[tuple[str, str | None, str]] = Counter()
    for summary in rows:
        agent = summary.get("agent")
        if summary.get("launch") != "claimed" or type(agent) is not str or agent not in _AGENTS:
            continue
        version = _history_version(summary.get("agent_version"))
        why = _no_carrier(agent, version, summary.get("upstream"))
        if why is not None:
            seen[(_AGENTS[agent], version, why)] += 1
    if not seen:
        return None
    ordered = sorted(seen.items(), key=lambda item: (item[0][0], _release(item[0][1]) or (), item[0][2]))
    return Finding(
        "carrier-unverified",
        sum(seen.values()),
        "Launchers whose carrier is not verified",
        "these agents were started by hand, or by a Latet launcher that gives them no launch key, so their "
        "requests were decided as claimed: the project's rules that add protection applied, its loosenings and "
        "exceptions did not",
        tuple(
            f"{name}{f' {version}' if version else ''}: {why} ({_n(count, 'request')})"
            for (name, version, why), count in ordered
        ),
    )


def _rows(data: Path) -> list[dict[str, Any]]:
    """The summaries of the newest rows of the local history, as they were written; read only, never written. Empty when
    there is none, or it cannot be read."""
    path = data / "exchanges.db"
    if not path.exists():
        return []
    try:
        db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
        try:
            found = db.execute("SELECT summary FROM exchanges ORDER BY ts DESC LIMIT ?", (_ROWS_MOST,)).fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return []
    out = []
    for (raw,) in found:
        try:
            summary = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if type(summary) is dict:
            out.append(summary)
    return out
