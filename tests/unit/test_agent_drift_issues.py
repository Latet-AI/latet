"""The canary's issues (`scripts/agent_drift/issues.py`): what the daily check's second job files from the report's
findings, with no agent code and no Latet. Every untrusted string inert in a code span; the canary's own issues found by
their author and a marker, never by labels or titles; one breakage issue per agent family, one news issue per family and
run for the names no earlier issue of the canary's holds; bounded.

No network: `gh` is reached only through `issues.Gh`, built here on a fake `run`, and a guard fails any test that would
reach `subprocess.run`."""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "agent_drift" / "issues.py"
_SPEC = importlib.util.spec_from_file_location("agent_drift_issues", SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
issues = importlib.util.module_from_spec(_SPEC)
sys.modules["agent_drift_issues"] = issues  # its dataclasses look their module up there
_SPEC.loader.exec_module(issues)


@pytest.fixture(autouse=True)
def _no_real_gh(monkeypatch):
    """A `Gh` built without a fake `run` would reach `subprocess.run`: that fails the test, never GitHub."""

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("subprocess.run reached from the issues tests")

    monkeypatch.setattr(issues.subprocess, "run", forbidden)


BOT = {"login": "github-actions[bot]", "type": "Bot"}
PERSON = {"login": "someone", "type": "User"}
FINGERPRINT = "3f2a9c0d1e4b5a67"
COMMIT = "9920fc81" + "0" * 32
OTHER_COMMIT = "1f477ddc" + "1" * 32
BREAKAGE_MARKER = (
    f"<!-- latet-agent-drift v1 breakage family=codex state=open fingerprint={FINGERPRINT}"
    f" versions=latest:0.175.0 latet={COMMIT} -->"
)
NEWS_MARKER = (
    f"<!-- latet-agent-drift v1 news family=codex channel=latest latet={COMMIT}"
    " keys=0123456789abcdef,fedcba9876543210 -->"
)


def _issue(number: int, body: str, *, state: str = "open", user: dict[str, str] = BOT, **extra: Any) -> dict:
    """An issue as the REST list gives it (`GET repos/{owner}/{repo}/issues`)."""
    return {"number": number, "state": state, "title": "any", "body": body, "user": dict(user), **extra}


# code_span


HOSTILE = [
    "back`tick``s",
    "@owner",
    "#1",
    "owner/repo#1",
    "<!-- x -->",
    "-->",
    "\r\n# heading",
    "a | b",
    "\u202eevil",
    "zero\u200bwidth",
    "caf\u00e9 \U0001f600",
    "x" * 10_000,
]


@pytest.mark.parametrize("text", HOSTILE)
def test_a_code_span_is_one_line_of_ascii_with_no_backtick_inside_and_capped(text):
    span = issues.code_span(text)
    assert span.isascii() and "\n" not in span and "\r" not in span
    assert span.startswith("`") and span.endswith("`") and span.count("`") == 2
    assert all(" " <= char <= "~" for char in span)
    assert len(span) <= 2 + issues.SPAN_MOST * 10 + 3


def test_a_code_span_escapes_what_is_not_printable_ascii_and_cuts_before_escaping():
    assert issues.code_span("a`b") == "`a\\u0060b`"
    assert issues.code_span("\u202e") == "`\\u202e`"
    assert issues.code_span("\U0001f600") == "`\\U0001f600`"
    assert issues.code_span("\r\n") == "`\\u000d\\u000a`"
    assert issues.code_span("abcdef", limit=3) == "`abc...`"
    assert issues.code_span("\u00e9" * 5, limit=2) == "`\\u00e9\\u00e9...`"
    assert issues.code_span("@owner #1") == "`@owner #1`"
    assert issues.code_span("") == "` `"  # never two backticks in a row, which open a longer span


# keys


def test_a_news_key_is_sixteen_hex_of_the_family_kind_path_and_shown_and_names_no_channel():
    key = issues.news_key("codex", "member", "$.input[*].role", "role")
    assert re.fullmatch(r"[0-9a-f]{16}", key)
    assert key == issues.news_key("codex", "member", "$.input[*].role", "role")  # stable
    assert key != issues.news_key("claude-code", "member", "$.input[*].role", "role")
    assert key != issues.news_key("codex", "value", "$.input[*].role", "role")
    # The same name met on `latest` and on `next` is one key: a name met first on `next` is not news again on `latest`.
    latest = issues.Run("codex-latest", "codex", "latest", "0.175.0", 1, True, (), (), {})
    following = issues.Run("codex-next", "codex", "next", "0.176.0", 1, True, (), (), {})
    entry = {"kind": "model", "path": "$.model", "shown": "gpt-6.3-sol", "count": 1}
    assert issues.entry_key(latest, entry) == issues.entry_key(following, entry)
    # The spec's formula, verbatim.
    expected = hashlib.sha256(b"v1\x1fcodex\x1fmember\x1f$.input[*].role\x1frole").hexdigest()[:16]
    assert key == expected


def _refused(code: str = "envelope-header-unknown", **named: str) -> dict[str, Any]:
    return {"kind": "refused", "reading": "envelope", "code": code, "request": "POST /openai/v1/responses", **named}


def test_a_fingerprint_is_sixteen_hex_of_what_breaks_by_channel_and_not_of_counts():
    breaks = [("latest", _refused(header="x-codex-new") | {"count": 2}), ("latest", {"kind": "hung", "seconds": 300})]
    fingerprint = issues.fingerprint("codex", breaks)
    assert re.fullmatch(r"[0-9a-f]{16}", fingerprint)
    # Stable, whatever the order, the count or the request it was met in.
    again = [("latest", {"kind": "hung", "seconds": 300}), ("latest", _refused(header="x-codex-new") | {"count": 7})]
    assert issues.fingerprint("codex", again) == fingerprint
    # Two new headers are two breakages; a header and a query parameter of one name too.
    assert issues.fingerprint("codex", [("latest", _refused(header="x-codex-a"))]) != issues.fingerprint(
        "codex", [("latest", _refused(header="x-codex-b"))]
    )
    assert issues.fingerprint("codex", [("latest", _refused(header="beta"))]) != issues.fingerprint(
        "codex", [("latest", _refused(query="beta"))]
    )
    # The reading and the code count, and so does the channel.
    asked = {"kind": "refused", "reading": "ask", "code": "body-new-value", "request": "POST /openai/v1/responses"}
    both = asked | {"reading": "both"}
    assert issues.fingerprint("codex", [("latest", asked)]) != issues.fingerprint("codex", [("latest", both)])
    assert issues.fingerprint("codex", [("latest", asked)]) != issues.fingerprint("codex", [("next", asked)])
    # A part held for approval on a released version (N3) is in it, by its kind, place and what a card shows.
    held = {"kind": "value", "path": "$.reasoning.effort", "shown": "ultra", "count": 1}
    assert issues.fingerprint("codex", [("latest", asked), ("latest", held)]) != issues.fingerprint(
        "codex", [("latest", asked)]
    )
    assert issues.fingerprint("codex", [("latest", held)]) == issues.fingerprint(
        "codex", [("latest", held | {"count": 9})]
    )
    exits = [issues.fingerprint("codex", [("latest", {"kind": "exit", "status": status})]) for status in (1, 2)]
    turns = [issues.fingerprint("codex", [("latest", {"kind": "turn", "what": what})]) for what in ("no-result", "x")]
    assert exits[0] != exits[1] and turns[0] != turns[1]
    numbers = [issues.fingerprint("codex", [("latest", {"kind": "number", "what": what})]) for what in ("history", "x")]
    assert numbers[0] != numbers[1] and numbers[0] not in turns
    assert issues.fingerprint("codex", [("latest", {"kind": "number", "what": "history", "count": 1})]) == numbers[0]


# trusted


def test_only_the_canary_s_own_issues_with_a_marker_that_parses_are_trusted():
    listed = [
        _issue(1, "text\n\n" + BREAKAGE_MARKER),
        _issue(2, "text\n\n" + NEWS_MARKER, state="closed"),
        _issue(3, "a person's issue pasting the marker\n\n" + BREAKAGE_MARKER, user=PERSON),
        _issue(
            4, "a bot's name, a person's account\n" + NEWS_MARKER, user={"login": "github-actions[bot]", "type": "User"}
        ),
        _issue(5, "a pull request\n\n" + BREAKAGE_MARKER, pull_request={"url": "x"}),
        _issue(6, "a marker that does not parse\n\n" + BREAKAGE_MARKER.replace("state=open", "state=gone")),
        _issue(7, BREAKAGE_MARKER + "\n\nthe marker is not last"),
        _issue(8, None),  # type: ignore[arg-type]
        _issue(9, "another bot\n\n" + BREAKAGE_MARKER, user={"login": "dependabot[bot]", "type": "Bot"}),
        "not an issue",
        _issue(10, "crlf\r\n\r\n" + NEWS_MARKER + "\r\n"),  # a body edited on the web keeps CR LF
        {"number": "11", "state": "open", "body": BREAKAGE_MARKER, "user": BOT},
        _issue(12, "keys=" + "x" * 10 + "\n" + NEWS_MARKER.replace("keys=0123456789abcdef", "keys=0123456789ABCDEF")),
    ]
    found = issues.trusted(listed)
    assert [issue.number for issue in found] == [1, 2, 10]
    breakage, news, crlf = found
    assert breakage.kind == "breakage" and breakage.family == "codex" and breakage.open
    assert breakage.state == "open" and breakage.fingerprint == FINGERPRINT and breakage.commit == COMMIT
    assert breakage.versions == (("latest", "0.175.0"),)
    assert news.kind == "news" and not news.open and news.keys == frozenset({"0123456789abcdef", "fedcba9876543210"})
    assert news.channels == ("latest",)
    assert crlf.kind == "news"


# imports


def test_the_script_imports_the_standard_library_alone():
    """The issues job has no virtual environment: `python3` of the runner, nothing of Latet's."""
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "no relative import"
            imported.add((node.module or "").split(".")[0])
    assert imported and imported <= set(sys.stdlib_module_names), imported - set(sys.stdlib_module_names)


def test_the_fixed_texts_hold_no_long_dash():
    text = SCRIPT.read_text(encoding="utf-8")
    assert "\u2014" not in text and " \u2013 " not in text


# plan: breakage

RUN_URL = "https://github.com/Latet-AI/latet/actions/runs/47662286883"
NEXT_RUN = "https://github.com/Latet-AI/latet/actions/runs/47662286999"
CONTEXT = issues.Context(commit=COMMIT, run_url=RUN_URL, labels=frozenset({"bug", "agent-drift", "documentation"}))
ENVELOPE = _refused(header="x-codex-new") | {"count": 2}
HUNG = {"kind": "hung", "seconds": 300}
HELD_VALUE = {"kind": "value", "path": "$.reasoning.effort", "shown": "ultra", "count": 1}


def _run(
    name: str,
    version: str | None = "0.175.0",
    *,
    complete: bool | None = None,
    breakage: Any = (),
    canary: Any = (),
    news: Any = (),
    requests: int = 2,
    omitted: dict[str, int] | None = None,
) -> dict[str, Any]:
    """A run as report.py's findings list it; whole unless it says otherwise or something hid part of it (the report's
    ``complete`` does not weigh what its bounds left out, ``omitted``)."""
    if complete is None:
        complete = not canary and not any(entry["kind"] in issues.BREAKAGE for entry in breakage)
    found: dict[str, Any] = {"name": name, "requests": requests, "complete": complete}
    if version is not None:
        found["version"] = version
    found |= {"breakage": list(breakage), "canary": list(canary), "news": list(news)}
    return found | ({"omitted": omitted} if omitted is not None else {})


def _findings(*runs: dict[str, Any]) -> dict[str, Any]:
    classes = [name for name in ("breakage", "canary", "news") if any(run[name] for run in runs)]
    return {"schema": 1, "verdict": classes[0] if classes else "clean", "runs": list(runs)}


BROKEN = _findings(_run("codex-latest", breakage=[ENVELOPE]))


def _opened(actions: list[Any], number: int = 7, state: str = "open") -> dict[str, Any]:
    """The issue the plan's one opening would be, as the REST list gives it back."""
    [opened] = [action for action in actions if isinstance(action, issues.Open)]
    return _issue(number, opened.body, state=state)


def _marker(body: str) -> Any:
    """The issue ``body``'s marker tells, as ``trusted`` reads it."""
    [issue] = issues.trusted([_issue(99, body)])
    return issue


def test_breakage_with_no_issue_opens_one_with_both_labels_and_its_marker():
    [opened] = issues.plan(BROKEN, [], CONTEXT)
    assert isinstance(opened, issues.Open)
    assert opened.title == "Agent drift: Latet stops Codex 0.175.0"
    assert opened.labels == ("agent-drift", "bug") and opened.assignee is None
    issue = _marker(opened.body)
    assert (issue.kind, issue.family, issue.state, issue.commit) == ("breakage", "codex", "open", COMMIT)
    assert issue.fingerprint == issues.fingerprint("codex", [("latest", ENVELOPE)])
    assert issue.versions == (("latest", "0.175.0"),)
    assert RUN_URL in opened.body and "`x-codex-new`" in opened.body and "`envelope-header-unknown`" in opened.body


def test_breakage_that_stays_the_same_is_one_silent_edit():
    first = _opened(issues.plan(BROKEN, [], CONTEXT))
    [edited] = issues.plan(BROKEN, [first], issues.Context(COMMIT, NEXT_RUN, CONTEXT.labels))
    assert isinstance(edited, issues.Edit) and edited.number == 7
    assert NEXT_RUN in edited.body and _marker(edited.body).state == "open"


@pytest.mark.parametrize(
    ("findings", "commit"),
    [
        (_findings(_run("codex-latest", breakage=[ENVELOPE, HUNG])), COMMIT),  # what breaks changed
        (_findings(_run("codex-latest", "0.175.1", breakage=[ENVELOPE])), COMMIT),  # the agent's version
        (BROKEN, OTHER_COMMIT),  # Latet's commit: a release came
    ],
)
def test_breakage_that_changes_is_commented_and_edited(findings, commit):
    first = _opened(issues.plan(BROKEN, [], CONTEXT))
    comment, edited = issues.plan(findings, [first], issues.Context(commit, NEXT_RUN, CONTEXT.labels))
    assert isinstance(comment, issues.Comment) and isinstance(edited, issues.Edit)
    assert comment.number == edited.number == 7
    assert NEXT_RUN in comment.body and "`x-codex-new`" in comment.body
    issue = _marker(edited.body)
    assert issue.state == "open" and issue.commit == commit
    run = findings["runs"][0]
    assert issue.versions == (("latest", run["version"]),)
    assert issue.fingerprint == issues.fingerprint("codex", [("latest", entry) for entry in run["breakage"]])


def test_breakage_after_a_resolved_issue_opens_a_new_one_naming_it():
    first = _opened(issues.plan(BROKEN, [], CONTEXT))
    _, _, resolved = issues.plan(_findings(_run("codex-latest")), [first], CONTEXT)
    closed = _issue(7, resolved.body, state="closed")
    [opened] = issues.plan(BROKEN, [closed], issues.Context(COMMIT, NEXT_RUN, CONTEXT.labels))
    assert isinstance(opened, issues.Open) and "#7" in opened.body


def test_breakage_a_person_closed_is_left_alone_until_what_breaks_changes():
    closed = _opened(issues.plan(BROKEN, [], CONTEXT), state="closed")  # its marker still says state=open
    assert issues.plan(BROKEN, [closed], issues.Context(COMMIT, NEXT_RUN, CONTEXT.labels)) == []
    # Another version alone is not another breakage: the person closed it on purpose.
    assert issues.plan(_findings(_run("codex-latest", "0.175.1", breakage=[ENVELOPE])), [closed], CONTEXT) == []
    [opened] = issues.plan(_findings(_run("codex-latest", breakage=[ENVELOPE, HUNG])), [closed], CONTEXT)
    assert isinstance(opened, issues.Open) and "#7" in opened.body


def test_green_and_whole_closes_the_open_issue():
    first = _opened(issues.plan(BROKEN, [], CONTEXT))
    green = _findings(_run("codex-latest", "0.175.1"))
    # Commented and closed first, marked resolved last: a close that fails leaves the marker open.
    comment, close, edited = issues.plan(green, [first], issues.Context(OTHER_COMMIT, NEXT_RUN, CONTEXT.labels))
    assert isinstance(comment, issues.Comment) and isinstance(edited, issues.Edit) and isinstance(close, issues.Close)
    assert comment.number == edited.number == close.number == 7
    assert "Green again" in comment.body and NEXT_RUN in comment.body and OTHER_COMMIT in comment.body
    assert "Codex `0.175.1` (latest)" in comment.body
    issue = _marker(edited.body)
    assert issue.state == "resolved" and issue.fingerprint == _marker(first["body"]).fingerprint
    # Only the marker changed: what the issue said stays.
    assert edited.body.rpartition("\n")[0] == first["body"].rpartition("\n")[0]


@pytest.mark.parametrize(
    "today",
    [
        _run("codex-latest", complete=False, canary=[{"kind": "no-end"}]),  # the check could not see the whole run
        _run("codex-latest", complete=False),  # a run the report did not see whole
    ],
)
def test_green_but_a_run_not_whole_touches_nothing(today):
    first = _opened(issues.plan(BROKEN, [], CONTEXT))
    assert issues.plan(_findings(today), [first], CONTEXT) == []


def test_green_with_no_latest_run_touches_nothing():
    """A family closes only when its released version was run (its `latest` channel)."""
    broken = _findings(_run("claude-latest", "2.1.336", breakage=[HUNG]))
    first = _opened(issues.plan(broken, [], CONTEXT))
    assert issues.plan(_findings(_run("claude-next", "2.1.340")), [first], CONTEXT) == []


def test_next_broke_and_is_no_longer_run_while_latest_is_clean_closes_saying_so():
    broken = _findings(_run("claude-latest", "2.1.336"), _run("claude-next", "2.1.340", breakage=[HUNG]))
    [opened] = issues.plan(broken, [], CONTEXT)
    assert opened.title == "Agent drift: Latet stops Claude Code 2.1.340"
    first = _issue(7, opened.body)
    assert _marker(opened.body).versions == (("next", "2.1.340"),)
    comment, close, _ = issues.plan(_findings(_run("claude-latest", "2.1.340")), [first], CONTEXT)
    assert isinstance(close, issues.Close)
    assert "Claude Code `2.1.340` (latest)" in comment.body
    assert "The next run this issue named was not run" in comment.body


def test_what_the_check_could_not_see_opens_no_issue():
    """The red job's e-mail tells it, no public issue."""
    blind = _findings(
        _run("codex-latest", complete=False, canary=[{"kind": "no-record"}]),
        _run(
            "claude-latest", "2.1.336", complete=False, canary=[{"kind": "not-started", "error": "FileNotFoundError"}]
        ),
    )
    assert blind["verdict"] == "canary"
    assert issues.plan(blind, [], CONTEXT) == []


def test_each_family_has_its_own_breakage_issue():
    both = _findings(_run("claude-latest", "2.1.336", breakage=[HUNG]), _run("codex-latest", breakage=[ENVELOPE]))
    claude, codex = issues.plan(both, [], CONTEXT)
    assert claude.title == "Agent drift: Latet stops Claude Code 2.1.336"
    assert codex.title == "Agent drift: Latet stops Codex 0.175.0"
    open_codex = _issue(8, codex.body)
    again, edited = issues.plan(both, [open_codex], CONTEXT)
    assert isinstance(again, issues.Open) and again.title == claude.title
    assert isinstance(edited, issues.Edit) and edited.number == 8


def test_a_part_held_on_a_released_version_is_breakage_whose_body_says_a_release_is_the_fix():
    """Policy N3: a part a card holds, on `latest`, is in the breakage fingerprint, and its issue says what it costs a
    person and what fixes it."""
    held = _findings(_run("codex-latest", breakage=[HELD_VALUE]))
    [opened] = issues.plan(held, [], CONTEXT)
    assert isinstance(opened, issues.Open)
    assert issues.HELD_FIX in opened.body
    assert "Each person on the default `ask` setting meets a card once" in issues.HELD_FIX
    assert "A release that declares it is the fix." in issues.HELD_FIX
    assert "held for approval" in opened.body and "`ultra`" in opened.body and "`$.reasoning.effort`" in opened.body
    assert _marker(opened.body).fingerprint == issues.fingerprint("codex", [("latest", HELD_VALUE)])
    [plain] = issues.plan(BROKEN, [], CONTEXT)
    assert issues.HELD_FIX not in plain.body


def test_a_person_closed_issue_is_marked_resolved_when_green_so_that_a_return_is_a_new_issue():
    closed = _opened(issues.plan(BROKEN, [], CONTEXT), state="closed")
    [edited] = issues.plan(_findings(_run("codex-latest")), [closed], CONTEXT)
    assert isinstance(edited, issues.Edit) and _marker(edited.body).state == "resolved"
    [opened] = issues.plan(BROKEN, [_issue(7, edited.body, state="closed")], CONTEXT)
    assert isinstance(opened, issues.Open)


def test_only_the_latest_breakage_issue_of_the_family_is_acted_on():
    old = _issue(3, "old\n\n" + BREAKAGE_MARKER)
    first = _opened(issues.plan(BROKEN, [], CONTEXT))
    [edited] = issues.plan(BROKEN, [old, first], CONTEXT)
    assert isinstance(edited, issues.Edit) and edited.number == 7


def test_a_new_issue_is_assigned_when_the_repository_names_someone():
    [opened] = issues.plan(BROKEN, [], issues.Context(COMMIT, RUN_URL, CONTEXT.labels, assignee="owner-login"))
    assert opened.assignee == "owner-login"


def test_the_label_is_created_when_missing_and_bug_added_only_when_it_exists():
    ensure, opened = issues.plan(BROKEN, [], issues.Context(COMMIT, RUN_URL, frozenset()))
    assert ensure == issues.EnsureLabel("agent-drift", issues.LABEL_DESCRIPTION, issues.LABEL_COLOR)
    assert opened.labels == ("agent-drift",)
    assert issues.plan(_findings(_run("codex-latest")), [], issues.Context(COMMIT, RUN_URL, frozenset())) == []


# plan: news

MEMBER = {"kind": "member", "path": "$.thinking.display", "shown": "display", "count": 1}
MODEL = {"kind": "model", "path": "$.model", "shown": "claude-opus-9", "count": 2}
NEWS = _findings(_run("claude-latest", "2.1.336"), _run("claude-next", "2.1.340", news=[MEMBER, MODEL]))


def _keys(*entries: dict[str, Any], family: str = "claude-code") -> frozenset[str]:
    return frozenset(issues.news_key(family, entry["kind"], entry["path"], entry["shown"]) for entry in entries)


def test_news_with_no_issue_opens_one_for_the_family_listing_each_name():
    [opened] = issues.plan(NEWS, [], CONTEXT)
    assert isinstance(opened, issues.Open)
    assert opened.title == "Agent drift: Claude Code 2.1.340 sends 2 things Latet does not know yet"
    assert opened.labels == ("agent-drift",)
    issue = _marker(opened.body)
    assert (issue.kind, issue.family, issue.channels, issue.commit) == ("news", "claude-code", ("next",), COMMIT)
    assert issue.keys == _keys(MEMBER, MODEL)
    assert "`display`" in opened.body and "`$.thinking.display`" in opened.body and "`claude-opus-9`" in opened.body
    assert RUN_URL in opened.body


@pytest.mark.parametrize("state", ["open", "closed"])
def test_a_name_an_issue_of_the_canary_s_holds_is_not_news_again(state):
    first = _opened(issues.plan(NEWS, [], CONTEXT), state=state)
    assert issues.plan(NEWS, [first], issues.Context(COMMIT, NEXT_RUN, CONTEXT.labels)) == []
    more = {"kind": "value", "path": "$.effort", "shown": "max", "count": 1}
    later = _findings(_run("claude-latest", "2.1.336"), _run("claude-next", "2.1.341", news=[MEMBER, MODEL, more]))
    [opened] = issues.plan(later, [first], CONTEXT)
    assert _marker(opened.body).keys == _keys(more)
    assert opened.title == "Agent drift: Claude Code 2.1.341 sends 1 thing Latet does not know yet"
    assert "`claude-opus-9`" not in opened.body


def test_a_name_in_a_person_s_issue_is_news_all_the_same():
    pasted = _issue(5, _opened(issues.plan(NEWS, [], CONTEXT))["body"], user=PERSON)
    [opened] = issues.plan(NEWS, [pasted], CONTEXT)
    assert isinstance(opened, issues.Open)


def test_many_names_are_one_issue_showing_thirty_with_every_key_in_its_marker():
    many = [{"kind": "member", "path": f"$.extra{n}", "shown": f"extra{n}", "count": 1} for n in range(45)]
    [opened] = issues.plan(_findings(_run("claude-next", "2.1.340", news=many)), [], CONTEXT)
    assert opened.title == "Agent drift: Claude Code 2.1.340 sends 45 things Latet does not know yet"
    assert _marker(opened.body).keys == _keys(*many)
    assert sum(line.startswith("- a member no profile declares") for line in opened.body.splitlines()) == 30
    assert f"- and 15 more: see run {RUN_URL}" in opened.body


def test_a_name_met_on_two_channels_is_one_name():
    both = _findings(_run("claude-latest", "2.1.340", news=[MEMBER]), _run("claude-next", "2.1.341", news=[MEMBER]))
    [opened] = issues.plan(both, [], CONTEXT)
    assert "sends 1 thing" in opened.title and _marker(opened.body).keys == _keys(MEMBER)


def test_a_news_issue_whose_names_are_gone_after_a_release_is_closed():
    first = _opened(issues.plan(NEWS, [], CONTEXT))
    gone = _findings(_run("claude-latest", "2.1.340"), _run("claude-next", "2.1.341"))
    released = issues.Context(OTHER_COMMIT, NEXT_RUN, CONTEXT.labels)
    comment, close = issues.plan(gone, [first], released)
    assert isinstance(comment, issues.Comment) and isinstance(close, issues.Close)
    assert comment.number == close.number == 7
    assert "None of these is met any more with Latet" in comment.body and OTHER_COMMIT in comment.body
    # Without a release in between, absence proves nothing.
    assert issues.plan(gone, [first], issues.Context(COMMIT, NEXT_RUN, CONTEXT.labels)) == []
    # Nor when the check did not see the family whole.
    blind = _findings(_run("claude-latest", "2.1.340", complete=False, canary=[{"kind": "no-end"}]))
    assert issues.plan(blind, [first], released) == []
    # A closed one is left closed.
    assert issues.plan(gone, [_opened(issues.plan(NEWS, [], CONTEXT), state="closed")], released) == []


def test_a_news_name_now_held_on_the_released_version_keeps_its_news_issue_open():
    """N3: the next version became latest and the release did not declare the name: it is breakage now, and its news
    issue stays open."""
    first = _opened(issues.plan(NEWS, [], CONTEXT))
    promoted = _findings(_run("claude-latest", "2.1.340", breakage=[MODEL]))
    [opened] = issues.plan(promoted, [first], issues.Context(OTHER_COMMIT, NEXT_RUN, CONTEXT.labels))
    assert isinstance(opened, issues.Open) and opened.title == "Agent drift: Latet stops Claude Code 2.1.340"


def test_news_is_filed_whatever_the_verdict():
    both = _findings(_run("codex-latest", breakage=[ENVELOPE]), _run("claude-next", "2.1.340", news=[MEMBER]))
    breakage, news = issues.plan(both, [], CONTEXT)
    assert breakage.title == "Agent drift: Latet stops Codex 0.175.0"
    assert news.title == "Agent drift: Claude Code 2.1.340 sends 1 thing Latet does not know yet"


def test_a_forged_findings_file_gives_at_most_the_capped_writes():
    """Names in the table's runs and in 20 runs of families of the findings' own: the latter file nothing;
    the table's two families at most, one breakage set and one news issue each, within WRITES_MOST writes, every body
    within its bound."""
    runs = [
        _run(
            name,
            "1.0.0",
            breakage=[HUNG, *({"kind": "exit", "status": n} for n in range(60))],
            news=[
                {"kind": "member", "path": f"$.m{n}" + "\u202e" * 200, "shown": f"m{n}", "count": 1} for n in range(20)
            ],
        )
        for name in (*issues.RUNS, *(f"agent{family}-next" for family in range(20)))
    ]
    forged = _findings(*runs[: issues.RUNS_MOST])
    assert sum(len(run["news"]) for run in runs) == (len(issues.RUNS) + 20) * 20
    actions = issues.plan(forged, [], issues.Context(COMMIT, RUN_URL, frozenset(), assignee="owner-login"))
    assert sum(issues.writes(action) for action in actions) <= issues.WRITES_MOST
    opened = [action for action in actions if isinstance(action, issues.Open)]
    families = {_marker(action.body).family for action in opened}
    assert families == {"claude-code", "codex"}
    for family in families:
        kinds = [_marker(action.body).kind for action in opened if _marker(action.body).family == family]
        assert sorted(kinds) == ["breakage", "news", "news"][: len(kinds)] and "breakage" in kinds
    assert all(len(action.body) <= issues.BODY_MOST for action in opened)
    assert all(len(action.title) <= 256 for action in opened)


@pytest.mark.parametrize("name", ["evil-2-next", "gemini-cli-next", "claude-code-latest", "codex-nightly", "run"])
def test_a_run_past_the_report_s_table_files_nothing_and_is_counted_as_left_out(tmp_path, name):
    """Issues are filed for the families of the report's table of runs alone (Claude Code and Codex): a run of any
    other name, whatever family its name would give, files nothing, and the summary counts it as left out."""
    forged = _findings(_run(name, "1.2.3", breakage=[HUNG], news=[MEMBER]))
    assert issues.plan(forged, [], CONTEXT) == []
    fake = FakeRun(labels=["bug"])
    assert issues.main(_environ(tmp_path, forged), issues.Gh(fake)) == 0
    assert fake.writes() == []
    written = _summary(tmp_path)
    assert "Runs that are not among the canary's runs, left out: 1." in written and "Nothing to file." in written
    both = _findings(_run(name, "1.2.3", breakage=[HUNG]), _run("codex-latest", breakage=[ENVELOPE]))
    [opened] = issues.plan(both, [], CONTEXT)
    assert opened.title == "Agent drift: Latet stops Codex 0.175.0"


@pytest.mark.parametrize(
    ("versions", "named"),
    [
        (["2.1.336"], " 2.1.336"),
        (["0.172.0"], " 0.172.0"),
        (["2.1.336", "2.1.340"], " 2.1.336 and 2.1.340"),
        (["1.evil.example.com"], ""),
        (["2.1.336-evil"], ""),
        (["0.173.0-alpha.1"], ""),
        (["2.1.336", "2.1.340-beta.1"], ""),
        (["www.evil.example.com"], ""),
        (["2"], ""),
        (["v2.1.336"], ""),
        (["2.1.336", "evil.example"], ""),
    ],
)
def test_a_title_names_versions_only_when_each_is_digits_and_dots(versions, named):
    """A title is public and mailed as a subject: a version goes in it only when it is digits separated by dots, so that
    no word of the findings' does, a pre-release's included; where one is not, the title names none. The body still
    shows each in a code span."""
    channels = ["claude-latest", "claude-next"][: len(versions)]
    paired = zip(channels, versions, strict=True)
    held = _findings(*(_run(channel, version, breakage=[HUNG]) for channel, version in paired))
    [opened] = issues.plan(held, [], CONTEXT)
    assert opened.title == f"Agent drift: Latet stops Claude Code{named}"
    for version in versions:
        assert f"`{version}`" in opened.body
    if len(versions) == 1:  # a news issue is one run's: the same for its one version
        [news] = issues.plan(_findings(_run("claude-next", versions[0], news=[MEMBER])), [], CONTEXT)
        assert news.title == f"Agent drift: Claude Code{named} sends 1 thing Latet does not know yet"


# What goes into an issue

NUMBER = {"kind": "number", "what": "history", "count": 2}


def test_a_call_sent_back_with_a_number_the_model_did_not_write_is_breakage_whose_body_says_what_to_switch_off():
    """The turn with a number (the `claude-numbers` run, Claude Code's released version): a copy of the call sent back
    holding another number than the model's would carry the value the plugin put back to the provider. Its issue says
    so in fixed words, and that the plugin's numbers put back go off until Claude Code sends back what the model
    wrote."""
    found = _findings(_run("claude-numbers", "2.1.350", breakage=[NUMBER]))
    [opened] = issues.plan(found, [], CONTEXT)
    assert isinstance(opened, issues.Open)
    assert opened.title == "Agent drift: Latet stops Claude Code 2.1.350"
    assert issues._NUMBERS["history"] in opened.body and issues.NUMBER_FIX in opened.body
    assert "in 2 requests" not in opened.body  # a count of copies, never of requests
    assert _marker(opened.body).fingerprint == issues.fingerprint("claude-code", [("latest", NUMBER)])
    [plain] = issues.plan(BROKEN, [], CONTEXT)
    assert issues.NUMBER_FIX not in plain.body
    unknown = _findings(_run("claude-numbers", "2.1.350", breakage=[NUMBER | {"what": "copies"}]))
    [named] = issues.plan(unknown, [], CONTEXT)
    assert "`copies`" in named.body


def test_the_invoice_s_amount_sent_back_has_its_own_words():
    """The invoice's amount found in a request after the call (report.py's ``AMOUNT_SENT``): fixed words, and the
    same fix as a number sent back in the call."""
    found = _findings(_run("claude-numbers", "2.1.350", breakage=[NUMBER | {"what": "amount", "count": 1}]))
    [opened] = issues.plan(found, [], CONTEXT)
    assert issues._NUMBERS["amount"] in opened.body and issues.NUMBER_FIX in opened.body
    assert "`amount`" not in opened.body


def test_the_numbers_run_has_a_heading_of_its_own():
    """The run with Latet's plugin and the plain run are both Claude Code's released version: each has its own heading
    in the body, so that a person sees which of them stopped."""
    found = _findings(
        _run("claude-latest", "2.1.350", breakage=[{"kind": "exit", "status": 1}]),
        _run("claude-numbers", "2.1.350", breakage=[NUMBER]),
    )
    [opened] = issues.plan(found, [], CONTEXT)
    headings = [line for line in opened.body.splitlines() if line.startswith("### Claude Code")]
    assert headings == ["### Claude Code `2.1.350` (latest)", "### Claude Code `2.1.350` (latest, with Latet's plugin)"]


def test_a_number_turn_left_unfinished_has_its_own_words():
    found = _findings(_run("claude-numbers", "2.1.350", breakage=[{"kind": "turn", "what": "no-number-call"}]))
    [opened] = issues.plan(found, [], CONTEXT)
    assert issues._TURNS["no-number-call"] in opened.body and "`no-number-call`" not in opened.body


HOSTILE_BREAKAGE = [
    {
        "kind": "refused",
        "reading": "HOSTILE`reading",
        "code": "HOSTILE @owner",
        "request": "POST /x\r\n# HOSTILE heading",
        "header": "HOSTILE<!-- x -->",
        "query": "HOSTILE | a | b",
        "error": "HOSTILE-->",
        "count": 3,
    },
    {"kind": "turn", "what": "HOSTILE #1"},
    {"kind": "number", "what": "HOSTILE #2", "count": 1},
    {"kind": "member", "path": "$.HOSTILE\u202e", "shown": "HOSTILE owner/repo#1", "count": 1},
]
HOSTILE_NEWS = [
    {"kind": "member", "path": "$.a\u200bHOSTILE", "shown": "HOSTILE`@x`", "count": 1},
    {"kind": "value", "path": "$.HOSTILE", "shown": "HOSTILE [link](https://example.invalid)", "count": 1},
    {"kind": "model", "path": "$.model", "shown": "HOSTILE <img src=x>", "count": 1},
    {"kind": "id", "path": "$.HOSTILE" + "\u00e9" * 500, "shown": "HOSTILE\r\n<!-- latet-agent-drift", "count": 1},
]


def _bodies() -> list[tuple[str, str]]:
    """Every title and body the plan writes from hostile findings: a breakage issue and a news issue opened, a
    breakage comment, a green comment and a news issue's closing."""
    hostile = _findings(
        _run("codex-latest", "0.175.0\n@owner", breakage=HOSTILE_BREAKAGE),  # a version outside its grammar
        _run("claude-next", "2.1.340", news=HOSTILE_NEWS),
    )
    written: list[tuple[str, str]] = []
    first = issues.plan(hostile, [], CONTEXT)
    written += [(action.title, action.body) for action in first if isinstance(action, issues.Open)]
    breakage, news = (_issue(number, action.body) for number, action in zip((7, 8), first, strict=True))
    changed = issues.plan(hostile, [breakage, news], issues.Context(OTHER_COMMIT, NEXT_RUN, CONTEXT.labels))
    written += [("", action.body) for action in changed if isinstance(action, issues.Comment | issues.Edit)]
    green = _findings(_run("codex-latest", "0.175.1"), _run("claude-latest", "2.1.340"))
    closing = issues.plan(green, [breakage, news], issues.Context(OTHER_COMMIT, NEXT_RUN, CONTEXT.labels))
    written += [("", action.body) for action in closing if isinstance(action, issues.Comment | issues.Edit)]
    assert len(written) == 7  # two openings, a comment and an edit, a green comment and its edit, a closing
    return written


_SPAN = re.compile(r"`[^`\n]*`")


def test_untrusted_text_is_written_only_inside_code_spans_in_bullets():
    for title, body in _bodies():
        assert "HOSTILE" not in title and "@" not in title and "#" not in title, title
        outside = _SPAN.sub("", body)
        assert "HOSTILE" not in outside, outside
        assert "@" not in outside and "<img" not in outside and "](" not in outside and "|" not in outside
        assert outside.count("<!--") == outside.count("-->") == (1 if "latet-agent-drift" in body else 0)
        for line in body.splitlines():
            if "HOSTILE" in line:
                assert line.startswith("- "), line
            assert not line.startswith("#") or line.startswith("### "), line
        assert body.isascii() and "\r" not in body


def test_each_body_is_bounded_and_ends_with_its_marker():
    for _, body in _bodies():
        assert len(body) <= issues.BODY_MOST
        if "latet-agent-drift" in body:
            assert _marker(body).number == 99  # the last line, a marker that parses
    big = [{"kind": "refused", "reading": "envelope", "code": "\u202e" * 500, "request": "x" * 500} for _ in range(50)]
    both = _findings(*(_run(name, breakage=big) for name in ("claude-latest", "claude-next")))
    [opened] = issues.plan(both, [], CONTEXT)
    assert len(opened.body) <= issues.BODY_MOST and _marker(opened.body).kind == "breakage"
    assert "more: see run" in opened.body


def test_the_bodies_name_no_private_place_and_no_person():
    """Public text: no notes, no sync script, no mention."""
    written = [*_bodies(), ("", issues.plan(BROKEN, [], CONTEXT)[0].body)]
    for title, body in written:
        for word in ("notes/", "sync", "@"):
            assert word not in _SPAN.sub("", title + body), word
    for line in issues.CHECKLIST:
        assert line.startswith("- [ ] ")
    for fixed in (*issues.CHECKLIST, issues.HELD_FIX, issues.NUMBER_FIX, *issues._NUMBERS.values(), issues.NEWS_WORDS):
        assert "@" not in fixed and "notes/" not in fixed and "sync" not in fixed, fixed


def test_the_fixed_texts_hold_no_long_dash_once_rendered():
    for title, body in _bodies():
        assert "\u2014" not in title + body and " \u2013 " not in title + body


# gh, through one class; main


class FakeRun:
    """`subprocess.run` as gh would answer it, no network: each call recorded as (argv, stdin); what gh prints by the
    command; the commands in ``fail`` exit 1 with output that must never be shown."""

    def __init__(self, listed: Any = (), labels: Any = ("bug", "agent-drift"), fail: Any = (), raw: str | None = None):
        self.calls: list[tuple[list[str], str | None]] = []
        self.listed = list(listed)
        self.labels = list(labels)
        self.fail = set(fail)
        self.raw = raw
        self.number = 41

    def __call__(self, argv: Any, **options: Any) -> subprocess.CompletedProcess[str]:
        assert isinstance(argv, list) and all(isinstance(word, str) for word in argv)
        assert not options.get("shell") and options.get("check") is False and options.get("timeout")
        self.calls.append((argv, options.get("input")))
        if (argv[1], argv[2]) in self.fail:
            return subprocess.CompletedProcess(argv, 1, stdout="HOSTILE out", stderr="HOSTILE ghp_token")
        stdout = ""
        if argv[1] == "api":
            stdout = self.raw if self.raw is not None else json.dumps(self.listed)
        elif argv[1:3] == ["label", "list"]:
            stdout = json.dumps([{"name": name} for name in self.labels])
        elif argv[1:3] == ["issue", "create"]:
            self.number += 1
            stdout = f"https://github.com/Latet-AI/latet/issues/{self.number}\n"
        return subprocess.CompletedProcess(argv, 0, stdout=stdout, stderr="")

    def writes(self) -> list[list[str]]:
        return [argv for argv, _ in self.calls if argv[1] != "api" and argv[1:3] != ["label", "list"]]


def test_gh_builds_argument_lists_and_passes_bodies_on_stdin():
    fake = FakeRun()
    gh = issues.Gh(fake)
    body = "BODY `HOSTILE` text"
    assert gh.create("Agent drift: Latet stops Codex 0.175.0", body, ("agent-drift", "bug")) == 42
    gh.comment(7, body)
    gh.edit(7, body)
    gh.close(7)
    gh.assign(7, "owner-login")
    gh.create_label("agent-drift", issues.LABEL_DESCRIPTION, issues.LABEL_COLOR)
    assert gh.issues() == [] and gh.labels() == frozenset({"bug", "agent-drift"})
    title = "Agent drift: Latet stops Codex 0.175.0"
    labelled = ["--label", "agent-drift", "--label", "bug"]
    described = ["--description", issues.LABEL_DESCRIPTION, "--color", issues.LABEL_COLOR]
    listed = ["-f", "state=all", "-f", "per_page=100"]
    assert [argv for argv, _ in fake.calls] == [
        ["gh", "issue", "create", "--title", title, "--body-file", "-", *labelled],
        ["gh", "issue", "comment", "7", "--body-file", "-"],
        ["gh", "issue", "edit", "7", "--body-file", "-"],
        ["gh", "issue", "close", "7", "--reason", "completed"],
        ["gh", "issue", "edit", "7", "--add-assignee", "owner-login"],
        ["gh", "label", "create", "agent-drift", *described],
        ["gh", "api", "--paginate", "-X", "GET", "repos/{owner}/{repo}/issues", *listed],
        ["gh", "label", "list", "--json", "name", "--limit", "1000"],
    ]
    assert [stdin for _, stdin in fake.calls[:3]] == [body, body, body]
    assert all(stdin == "" for _, stdin in fake.calls[3:])  # never a terminal to wait on
    assert not any("HOSTILE" in word for argv, _ in fake.calls for word in argv)


@pytest.mark.parametrize("raw", ['[{"number": 1}, {"number": 2}]', '[{"number": 1}]\n[{"number": 2}]', "[][{}, {}]"])
def test_the_issue_list_reads_its_pages_merged_or_one_after_another(raw):
    assert len(issues.Gh(FakeRun(raw=raw)).issues()) == 2


@pytest.mark.parametrize("raw", ["{}", "[1] x", "["])
def test_an_issue_list_of_another_shape_is_a_failure(raw):
    with pytest.raises(issues.GhFailed):
        issues.Gh(FakeRun(raw=raw)).issues()


def test_a_failed_gh_call_is_named_by_what_it_did_never_by_its_output():
    with pytest.raises(issues.GhFailed) as failed:
        issues.Gh(FakeRun(fail={("issue", "comment")})).comment(7, "body")
    assert "HOSTILE" not in str(failed.value) and "ghp_" not in str(failed.value)

    def times_out(argv: Any, **options: Any) -> Any:
        raise subprocess.TimeoutExpired(argv, options["timeout"], output="HOSTILE")

    with pytest.raises(issues.GhFailed) as failed:
        issues.Gh(times_out).close(7)
    assert str(failed.value) == "closing an issue: TimeoutExpired"


def _environ(tmp_path: Path, findings: Any = BROKEN, **given: str) -> dict[str, str]:
    environ = {
        "FINDINGS": findings if isinstance(findings, str) else json.dumps(findings),
        "LATET_COMMIT": COMMIT,
        "RUN_URL": RUN_URL,
        "FILE_ISSUES": "true",
        "ASSIGNEE": "",
        "DRIFT_RESULT": "failure",
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"),
    }
    return environ | given


def _summary(tmp_path: Path) -> str:
    return (tmp_path / "summary.md").read_text(encoding="utf-8")


def test_a_manual_run_is_a_dry_run_that_writes_what_it_would_do_to_the_summary(tmp_path, capsys):
    fake = FakeRun(labels=["bug"])
    assert issues.main(_environ(tmp_path, FILE_ISSUES="false"), issues.Gh(fake)) == 0
    assert fake.writes() == []
    written = _summary(tmp_path)
    assert "A dry run" in written and "nothing was written" in written
    assert "Create the label agent-drift" in written
    assert "Open an issue: Agent drift: Latet stops Codex 0.175.0" in written
    assert "`x-codex-new`" in written and "latet-agent-drift v1 breakage" in written
    assert "The drift job's result: failure." in written
    assert written in capsys.readouterr().out


def test_a_scheduled_run_files_and_says_what_it_did(tmp_path):
    fake = FakeRun(labels=["bug"])
    assert issues.main(_environ(tmp_path), issues.Gh(fake)) == 0
    assert [argv[:3] for argv in fake.writes()] == [["gh", "label", "create"], ["gh", "issue", "create"]]
    assert fake.writes()[1][-4:] == ["--label", "agent-drift", "--label", "bug"]
    assert "Opened #42: Agent drift: Latet stops Codex 0.175.0" in _summary(tmp_path)


def test_an_issue_is_filed_without_the_label_when_it_cannot_be_created(tmp_path):
    fake = FakeRun(labels=[], fail={("label", "create")})
    assert issues.main(_environ(tmp_path), issues.Gh(fake)) == 0
    created = fake.writes()[-1]
    assert created[:3] == ["gh", "issue", "create"] and "--label" not in created
    assert "filed without it" in _summary(tmp_path) and "HOSTILE" not in _summary(tmp_path)


@pytest.mark.parametrize(
    ("given", "assigned"),
    [
        ("owner-login", True),
        ("A1", True),
        ("bad login", False),
        ("-dash", False),
        ("a" * 40, False),
        ("owner\n", False),
        ("owner@example.invalid", False),
    ],
)
def test_an_issue_is_assigned_after_it_opens_to_a_github_login_alone(tmp_path, given, assigned):
    fake = FakeRun()
    assert issues.main(_environ(tmp_path, ASSIGNEE=given), issues.Gh(fake)) == 0
    assigns = [argv for argv in fake.writes() if "--add-assignee" in argv]
    assert assigns == ([["gh", "issue", "edit", "42", "--add-assignee", given]] if assigned else [])
    written = _summary(tmp_path)
    assert given.strip() not in written
    assert ("names no GitHub login" in written) is (not assigned)


def test_no_findings_files_nothing_and_says_so(tmp_path):
    fake = FakeRun()
    assert issues.main(_environ(tmp_path, ""), issues.Gh(fake)) == 0
    assert fake.calls == []
    assert "No findings reached this job" in _summary(tmp_path)


@pytest.mark.parametrize(
    "findings",
    [
        "{",
        '{"schema": 2, "verdict": "clean", "runs": []}',
        json.dumps({"schema": 1, "verdict": "HOSTILE", "runs": []}),
        json.dumps(_findings(_run("codex-latest", breakage=[{"kind": "HOSTILE"}]))),
        json.dumps(_findings(_run("codex-latest", news=[{"kind": "member", "path": 1, "shown": "x"}]))),
        json.dumps(_findings(_run("codex-latest", breakage=[{"kind": "exit", "status": "1"}]))),
        json.dumps(_findings(*[_run(f"a-{n}") for n in range(issues.RUNS_MOST + 1)])),
        "[" * 200_000,
    ],
    ids=["not-json", "schema", "verdict", "kind", "path", "status", "runs", "long"],
)
def test_findings_not_of_the_report_s_shape_file_nothing(tmp_path, findings):
    fake = FakeRun()
    assert issues.main(_environ(tmp_path, findings), issues.Gh(fake)) == 1
    assert fake.calls == []
    written = _summary(tmp_path)
    assert "not of the report's shape" in written and "HOSTILE" not in written


@pytest.mark.parametrize(
    "given",
    [
        {"LATET_COMMIT": "9920fc81"},
        {"LATET_COMMIT": ""},
        {"RUN_URL": "https://example.invalid/@owner"},
        {"RUN_URL": ""},
    ],
)
def test_a_commit_or_run_url_out_of_its_form_files_nothing(tmp_path, given):
    fake = FakeRun()
    assert issues.main(_environ(tmp_path, **given), issues.Gh(fake)) == 1
    assert fake.calls == []


def test_a_failed_listing_files_nothing(tmp_path):
    fake = FakeRun(fail={("api", "--paginate")})
    assert issues.main(_environ(tmp_path), issues.Gh(fake)) == 1
    assert fake.writes() == []
    assert "nothing was filed" in _summary(tmp_path) and "HOSTILE" not in _summary(tmp_path)


def test_a_failed_write_fails_the_job_and_leaves_the_rest_of_that_issue(tmp_path):
    first = _opened(issues.plan(BROKEN, [], CONTEXT))
    fake = FakeRun(listed=[first], fail={("issue", "comment")})
    green = _findings(_run("codex-latest", "0.175.1"))
    assert issues.main(_environ(tmp_path, green), issues.Gh(fake)) == 1
    assert [argv[:3] for argv in fake.writes()] == [["gh", "issue", "comment"]]  # neither edited nor closed
    written = _summary(tmp_path)
    assert "Could not comment on #7" in written and "HOSTILE" not in written


def test_an_unexpected_error_is_named_by_its_type_alone(tmp_path, monkeypatch):
    def broken(*args: Any) -> Any:
        raise KeyError("HOSTILE")

    monkeypatch.setattr(issues, "plan", broken)
    assert issues.main(_environ(tmp_path), issues.Gh(FakeRun())) == 1
    written = _summary(tmp_path)
    assert "KeyError" in written and "HOSTILE" not in written


def test_a_run_writes_at_most_its_bound(tmp_path):
    runs = [
        _run(name, "1.0.0", breakage=[HUNG], news=[{**MEMBER, "path": f"$.m{n}"} for n in range(25)])
        for name in (*issues.RUNS, *(f"agent{family}-next" for family in range(20)))
    ]
    fake = FakeRun(labels=[])
    assert issues.main(_environ(tmp_path, _findings(*runs), ASSIGNEE="owner-login"), issues.Gh(fake)) == 0
    assert 0 < len(fake.writes()) <= issues.WRITES_MOST


def test_a_run_said_whole_that_lists_what_the_check_could_not_see_is_not_whole():
    """Fail closed on findings that contradict themselves: nothing is closed on them."""
    first = _opened(issues.plan(BROKEN, [], CONTEXT))
    odd = _findings(_run("codex-latest", "0.175.1", complete=True, canary=[{"kind": "no-end"}]))
    assert odd["runs"][0]["complete"] is True
    assert issues.plan(odd, [first], CONTEXT) == []


# Closing in order, runs cut short, code spans in bodies, reopened issues, the summary as writes happen


GREEN = _findings(_run("codex-latest", "0.175.1"))


def _kinds(actions: list[Any]) -> list[str]:
    return [type(action).__name__ for action in actions]


def test_a_close_that_failed_is_done_again_on_the_next_green_run(tmp_path):
    """The close comes before the resolve, so a failed close leaves the marker open and the next green run
    comments and closes again (a comment repeated, never a close lost)."""
    first = _opened(issues.plan(BROKEN, [], CONTEXT))
    fake = FakeRun(listed=[first], fail={("issue", "close")})
    assert issues.main(_environ(tmp_path, GREEN), issues.Gh(fake)) == 1
    assert [argv[:3] for argv in fake.writes()] == [["gh", "issue", "comment"], ["gh", "issue", "close"]]
    assert "Left #7 as it is: a write to it failed." in _summary(tmp_path)
    assert _kinds(issues.plan(GREEN, [first], CONTEXT)) == ["Comment", "Close", "Edit"]


def test_a_resolve_that_failed_after_the_close_is_done_on_the_next_green_run(tmp_path):
    """Closed, its marker still open: the next green run marks it resolved, as a person's close."""
    first = _opened(issues.plan(BROKEN, [], CONTEXT))
    fake = FakeRun(listed=[first], fail={("issue", "edit")})
    assert issues.main(_environ(tmp_path, GREEN), issues.Gh(fake)) == 1
    assert [argv[:3] for argv in fake.writes()] == [["gh", "issue", s] for s in ("comment", "close", "edit")]
    [edited] = issues.plan(GREEN, [_issue(7, first["body"], state="closed")], CONTEXT)
    assert isinstance(edited, issues.Edit) and _marker(edited.body).state == "resolved"


@pytest.mark.parametrize("cut", [{"news": 3}, {"breakage": 1}, {"canary": 2}])
def test_a_run_the_report_cut_short_is_not_whole_for_closing(cut):
    """What the report's bounds left out may hold a name a news issue lists, or a breakage: a run with any
    entry left out closes nothing, though the report calls it complete."""
    breakage = _opened(issues.plan(BROKEN, [], CONTEXT))
    news = _opened(issues.plan(NEWS, [], CONTEXT), number=8)
    cut_short = _findings(
        _run("codex-latest", "0.175.1", omitted=cut),
        _run("claude-latest", "2.1.340", omitted=cut),
        _run("claude-next", "2.1.341", omitted=cut),
    )
    assert all(run["complete"] for run in cut_short["runs"])
    released = issues.Context(OTHER_COMMIT, NEXT_RUN, CONTEXT.labels)
    assert issues.plan(cut_short, [breakage, news], released) == []
    whole = _findings(_run("codex-latest", "0.175.1"), _run("claude-latest", "2.1.340"), _run("claude-next", "2.1.341"))
    assert _kinds(issues.plan(whole, [breakage, news], released)) == ["Comment", "Close", "Edit", "Comment", "Close"]


def test_versions_are_code_spans_in_bodies_and_plain_in_titles_only_when_they_read_as_versions():
    """A validated version can still read as a reference (`GH-1`) or a link (`www.example.com`) in a body: there each
    is a code span. A title keeps a version plain only where it is digits separated by dots, and names none otherwise.
    The marker is an HTML comment, which GitHub neither renders nor links."""
    tricky = _findings(
        _run("codex-latest", "1.0.0-GH-1", breakage=[ENVELOPE]),
        _run("claude-latest", "www.example.com", breakage=[HUNG]),
        _run("claude-next", "2.0.0-GH-2", news=[MEMBER]),
    )
    opened = issues.plan(tricky, [], CONTEXT)
    assert [action.title for action in opened] == [
        "Agent drift: Latet stops Codex",
        "Agent drift: Latet stops Claude Code",
        "Agent drift: Claude Code sends 1 thing Latet does not know yet",
    ]
    listed = [_issue(number, action.body) for number, action in zip((7, 8, 9), opened, strict=True)]
    changed = _findings(
        _run("codex-latest", "1.0.1-GH-1", breakage=[ENVELOPE]),
        _run("claude-latest", "www.example.org", breakage=[HUNG]),
    )
    green = _findings(_run("codex-latest", "1.0.2-GH-3"), _run("claude-latest", "www.example.net"))
    later = [*issues.plan(changed, listed, CONTEXT), *issues.plan(green, listed, CONTEXT)]
    bodies = [action.body for action in opened] + [
        action.body for action in later if isinstance(action, issues.Comment)
    ]
    assert len(bodies) == 7
    for body in bodies:
        shown = "\n".join(line for line in body.splitlines() if not line.startswith("<!-- latet-agent-drift"))
        outside = _SPAN.sub("", shown)
        assert "GH-" not in outside and "www.example" not in outside, outside


def test_a_failed_assignment_leaves_the_issue_as_it_opened_and_says_so(tmp_path):
    """An assignment is its own write after the opening; its failure fails nothing."""
    fake = FakeRun(fail={("issue", "edit")})
    assert issues.main(_environ(tmp_path, ASSIGNEE="owner-login"), issues.Gh(fake)) == 0
    assert [argv[:3] for argv in fake.writes()] == [["gh", "issue", "create"], ["gh", "issue", "edit"]]
    written = _summary(tmp_path)
    assert "- Opened #42: Agent drift: Latet stops Codex 0.175.0" in written
    assert "- Could not assign #42 (assigning an issue: status 1)." in written and "HOSTILE" not in written


def test_an_issue_reopened_after_it_was_resolved_is_left_while_green_and_told_when_it_breaks_again():
    """A person reopened an issue the canary resolved. While green it is theirs; when the same thing breaks
    again it is commented, and its marker is open again."""
    first = _opened(issues.plan(BROKEN, [], CONTEXT))
    *_, resolved = issues.plan(GREEN, [first], CONTEXT)
    reopened = _issue(7, resolved.body)
    assert _marker(reopened["body"]).state == "resolved"
    assert issues.plan(GREEN, [reopened], CONTEXT) == []
    comment, edited = issues.plan(BROKEN, [reopened], CONTEXT)
    assert isinstance(comment, issues.Comment) and isinstance(edited, issues.Edit)
    assert comment.number == edited.number == 7
    assert "It stops a person again with Codex" in comment.body and "`x-codex-new`" in comment.body
    assert _marker(edited.body).state == "open"


class BreaksOnTheSecondWrite(FakeRun):
    """gh answering a second write with bytes that are not UTF-8: an error that is no GhFailed."""

    def __call__(self, argv: Any, **options: Any) -> subprocess.CompletedProcess[str]:
        if argv[1] != "api" and argv[1:3] != ["label", "list"] and len(self.writes()) == 1:
            raise UnicodeDecodeError("utf-8", bytes([255]), 0, 1, "HOSTILE")
        return super().__call__(argv, **options)


def test_the_writes_done_before_an_unexpected_error_are_in_the_summary(tmp_path):
    """Each write is told as it is done, so a failure part-way leaves the summary saying what was written."""
    both = _findings(_run("claude-latest", "2.1.336", breakage=[HUNG]), _run("codex-latest", breakage=[ENVELOPE]))
    fake = BreaksOnTheSecondWrite()
    assert issues.main(_environ(tmp_path, both), issues.Gh(fake)) == 1
    written = _summary(tmp_path)
    assert "- Opened #42: Agent drift: Latet stops Claude Code 2.1.336" in written
    assert "(UnicodeDecodeError)" in written and "HOSTILE" not in written


def test_names_past_what_a_marker_holds_wait_for_the_next_run_s_issue():
    """An issue counts and lists the names its marker records; the rest are news of the next run."""
    many = [{"kind": "member", "path": f"$.extra{n}", "shown": f"extra{n}", "count": 1} for n in range(450)]
    findings = _findings(_run("claude-next", "2.1.340", news=many))
    [opened] = issues.plan(findings, [], CONTEXT)
    assert opened.title == "Agent drift: Claude Code 2.1.340 sends 400 things Latet does not know yet"
    assert _marker(opened.body).keys == _keys(*many[:400])
    assert f"- and 370 more: see run {RUN_URL}" in opened.body and len(opened.body) <= issues.BODY_MOST
    [following] = issues.plan(findings, [_issue(7, opened.body)], CONTEXT)
    assert following.title == "Agent drift: Claude Code 2.1.340 sends 50 things Latet does not know yet"
    assert _marker(following.body).keys == _keys(*many[400:])
