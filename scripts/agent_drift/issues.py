"""The canary's issues: the daily check's second job files and updates GitHub issues from the findings ``report.py``
wrote, with no agent code on its runner and nothing of Latet's (the standard library alone, and ``gh``).

- Breakage (what stops a person): one issue per agent family. It is opened when the family breaks, commented only when
  what breaks changes (its fingerprint, the agent's versions or Latet's commit), edited silently otherwise, and closed
  when every run of the family is whole and green again.
- News (a part a card can hold, on a version not released yet): one issue per family and run, for the names no earlier
  issue of the canary's holds, open or closed, so that each name is told once. Closed when a release came since and
  none of its names is met any more.
- What the check itself could not see opens no issue: the red job's e-mail tells it.

The canary's issues are found by their author (``github-actions[bot]``) and a marker at the end of their bodies, made
of fixed words, hex and validated versions alone; never by labels or titles, which anyone can set. Everything in an
issue is public: each untrusted string (a name, a path, a code, a request, anything the findings carry) is written only
inside a code span (``code_span``), in a bullet list, never in a title, a marker, a link or a table. The bounds: a body
of ``BODY_MOST`` characters, ``NAMES_SHOWN`` names shown in a news issue, ``FAMILIES_MOST`` families and
``WRITES_MOST`` writes a run.

    FINDINGS=<json> LATET_COMMIT=<sha> RUN_URL=<url> FILE_ISSUES=true|false [ASSIGNEE=<login>] python3 issues.py

A manual run is a dry run unless ``FILE_ISSUES`` is ``true``: what it would do goes to the step summary.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, TypeGuard

BOT = "github-actions[bot]"
# Each run's agent family and channel, by the run's name (report.py's ``RUNS``): issues are filed for these runs
# alone. A run of any other name is left out, so that no name the findings choose becomes a family's word in a title.
RUNS = {
    "claude-latest": ("claude-code", "latest"),
    "claude-next": ("claude-code", "next"),
    "codex-latest": ("codex", "latest"),
    "claude-numbers": ("claude-code", "latest"),
}
# A run's words after its channel in a body, where two runs share a family and a channel (``_labelled``).
RUN_WORDS = {"claude-numbers": "with Latet's plugin"}
DISPLAY = {"claude-code": "Claude Code", "codex": "Codex"}
_VERSION = re.compile(r"[0-9A-Za-z.+-]{1,64}\Z")
# A version a title may name (``_titled``): digits separated by dots, never a word of its own, nor a pre-release's.
_TITLED_VERSION = re.compile(r"[0-9]+(?:\.[0-9]+)+\Z")
_HEX = re.compile(r"[0-9a-f]{40}\Z")
# The kinds of the findings (report.py's ``BREAKAGE`` and ``HELD``): what stops a person, and a part a card can hold
# (in ``news``, or in ``breakage`` on a released version, where it stops each person on the default once). A
# ``number`` is the turn with a number's: a copy of its call sent back holding a number the model did not write, or
# the invoice's amount in a request after the call.
BREAKAGE = frozenset({"refused", "hung", "exit", "no-request", "turn", "number"})
HELD = frozenset({"member", "value", "id", "cache-key", "model"})
HELD_WORDS = {"member": "member", "value": "value", "id": "ID form", "cache-key": "cache key form", "model": "model"}

# The bounds of what one run files.
SPAN_MOST = 160  # characters of an untrusted string, before it is escaped
BODY_MOST = 20_000  # characters of a body or a comment; GitHub takes 65,536
NAMES_SHOWN = 30  # names a news issue lists; every key goes into its marker
KEYS_MOST = 400  # keys a news marker holds (the report lists 200 news a run at most)
FAMILIES_MOST = 8
RUNS_MOST = 32
WRITES_MOST = 50
NEWS_CLOSES_MOST = 5  # news issues of a family closed in one run
FINDINGS_MOST = 131_072  # characters of the findings (the report writes 64,000 at most)
VERSIONS_MOST = 8  # channels a breakage marker names

_BACKTICK = "`"


def code_span(text: str, limit: int = SPAN_MOST) -> str:
    """``text`` made inert for an issue: cut at ``limit`` characters, ``...`` added when cut; every character
    outside printable ASCII written ``\\uXXXX`` (``\\UXXXXXXXX`` past the BMP), the backtick ``\\u0060``; in single
    backticks, where GitHub resolves no mention, reference, link, HTML or emphasis. An empty text is one space."""
    cut = len(text) > limit
    pieces = []
    for char in text[:limit]:
        if " " <= char <= "~" and char != _BACKTICK:
            pieces.append(char)
        elif ord(char) > 0xFFFF:
            pieces.append(f"\\U{ord(char):08x}")
        else:
            pieces.append(f"\\u{ord(char):04x}")
    inside = "".join(pieces) + ("..." if cut else "")
    return _BACKTICK + (inside or " ") + _BACKTICK


def _hash(*parts: str) -> str:
    joined = "\x1f".join(parts)
    return hashlib.sha256(joined.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def news_key(family: str, kind: str, path: str, shown: str) -> str:
    """A part's key: 16 hex of its family, kind, path and what a card shows; never its channel, so a name met
    first on `next` is not news again on `latest`. A hash, so no name can close the marker it is written in."""
    return _hash("v1", family, kind, path, shown)


def _text(entry: Mapping[str, Any], name: str) -> str:
    value = entry.get(name)
    return value if isinstance(value, str) else ""


def breakage_key(channel: str, entry: Mapping[str, Any]) -> str:
    """What breaks, as it stays from one request to the next and one day to the next: its channel and kind;
    a refusal's reading, code, request, and the header, query parameter or error it names; an exit's status; an
    unfinished turn's word, and a number sent back's; a held part's kind, place and what a card shows. Never a count or
    a request's number."""
    kind = _text(entry, "kind")
    if kind == "refused":
        named = [f"{name}={_text(entry, name)}" for name in ("header", "query", "error") if name in entry]
        parts = [kind, _text(entry, "reading"), _text(entry, "code"), _text(entry, "request"), *named]
    elif kind == "exit":
        parts = [kind, str(entry.get("status"))]
    elif kind in ("turn", "number"):
        parts = [kind, _text(entry, "what")]
    elif kind in HELD:
        parts = ["held", kind, _text(entry, "path"), _text(entry, "shown")]
    else:
        parts = [kind]
    return json.dumps([channel, *parts], ensure_ascii=True)


def fingerprint(family: str, broken: Iterable[tuple[str, Mapping[str, Any]]]) -> str:
    """16 hex of the sorted set of a family's breakage keys, each by its channel."""
    return _hash("v1", "breakage", family, *sorted({breakage_key(channel, entry) for channel, entry in broken}))


def family_channel(name: str) -> tuple[str, str] | None:
    """A run's family and channel, as the report's table of runs gives them (``RUNS``); None for a run of any other
    name, which files nothing."""
    return RUNS.get(name)


class NotFindings(ValueError):
    """Findings that are not of the report's shape: nothing is filed from them."""


@dataclass(frozen=True)
class Run:
    """One run of the findings, validated: its name, family and channel, its version (validated, or None), the
    requests read, whether the check saw it whole, what stops a person and the news, each entry by its kind, and how
    many entries of a class the report left out."""

    name: str
    family: str
    channel: str
    version: str | None
    requests: int
    complete: bool
    breakage: tuple[Mapping[str, Any], ...]
    news: tuple[Mapping[str, Any], ...]
    omitted: Mapping[str, int]


def entry_key(run: Run, entry: Mapping[str, Any]) -> str:
    """A held part's news key, in its run's family."""
    return news_key(run.family, _text(entry, "kind"), _text(entry, "path"), _text(entry, "shown"))


def _count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


_STRINGS = {
    "refused": ("reading", "code", "request", "header", "query", "error"),
    "turn": ("what",),
    "number": ("what",),
    **{kind: ("path", "shown") for kind in HELD},
}
_NEEDED = {
    "refused": ("reading", "code"),
    "turn": ("what",),
    "number": ("what",),
    **{kind: ("path", "shown") for kind in HELD},
}


def _entry(entry: Any, kinds: frozenset[str]) -> Mapping[str, Any]:
    """An entry of the findings, checked: an object whose kind is one of ``kinds``, whose strings are strings and
    whose numbers are numbers."""
    if not isinstance(entry, dict) or entry.get("kind") not in kinds:
        raise NotFindings
    kind = entry["kind"]
    if any(not isinstance(entry.get(name), str) for name in _NEEDED.get(kind, ())):
        raise NotFindings
    if any(name in entry and not isinstance(entry[name], str) for name in _STRINGS.get(kind, ())):
        raise NotFindings
    if any(name in entry and _count(entry[name]) is None for name in ("count", "seconds")):
        raise NotFindings
    if kind == "exit" and not _int(entry.get("status")):
        raise NotFindings
    return entry


def _int(value: Any) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _run(found: Any) -> Run | None:
    """A run of the findings, checked (``NotFindings`` when it is not of the report's shape); None when it is not among
    the report's table of runs (``family_channel``), which the issues leave out."""
    if not isinstance(found, dict) or not isinstance(found.get("name"), str):
        raise NotFindings
    lists = {name: found.get(name) for name in ("breakage", "canary", "news")}
    if not all(isinstance(listed, list) for listed in lists.values()):
        raise NotFindings
    breakage = tuple(_entry(entry, BREAKAGE | HELD) for entry in found["breakage"])
    news = tuple(_entry(entry, HELD) for entry in found["news"])
    if not all(isinstance(entry, dict) and isinstance(entry.get("kind"), str) for entry in found["canary"]):
        raise NotFindings
    omitted = found.get("omitted", {})
    if not isinstance(omitted, dict) or any(_count(value) is None for value in omitted.values()):
        raise NotFindings
    named = family_channel(found["name"])
    if named is None:
        return None
    version = found.get("version")
    complete = found.get("complete")
    return Run(
        name=found["name"],
        family=named[0],
        channel=named[1],
        version=version if isinstance(version, str) and _VERSION.match(version) else None,
        requests=_count(found.get("requests")) or 0,
        # Anything else is not whole, nor is a run listing what the check could not see or one the report's bounds
        # cut (what was left out may hold a breakage, or a name a news issue lists): nothing is closed on it.
        complete=complete is True and not found["canary"] and not any(omitted.values()),
        breakage=breakage,
        news=news,
        omitted={name: omitted[name] for name in ("breakage", "news") if isinstance(omitted.get(name), int)},
    )


@dataclass(frozen=True)
class Findings:
    runs: tuple[Run, ...]
    left_out: int  # runs not among the report's table of runs (``RUNS``)


def parse(findings: Any) -> Findings:
    """The report's findings, checked: schema 1, a verdict among the report's words, at most ``RUNS_MOST``
    runs, each of the report's shape. Anything else raises ``NotFindings``: nothing is filed from it."""
    if isinstance(findings, Findings):
        return findings
    if isinstance(findings, str):
        if len(findings) > FINDINGS_MOST:
            raise NotFindings
        try:
            findings = json.loads(findings)
        except ValueError:
            raise NotFindings from None
    if not isinstance(findings, dict) or findings.get("schema") != 1:
        raise NotFindings
    if findings.get("verdict") not in ("breakage", "canary", "news", "clean"):
        raise NotFindings
    runs = findings.get("runs")
    if not isinstance(runs, list) or len(runs) > RUNS_MOST:
        raise NotFindings
    checked = [_run(found) for found in runs]
    kept = tuple(run for run in checked if run is not None)
    return Findings(kept, len(checked) - len(kept))


# The canary's own issues.

# A marker: fixed words, hex, words of lowercase letters, digits and dashes, and validated versions, nothing else.
_CHANNEL = r"[a-z0-9-]{1,32}"
_CHANNELS = rf"{_CHANNEL}(?:,{_CHANNEL}){{0,{VERSIONS_MOST - 1}}}"
_VERSIONED = rf"{_CHANNEL}:[0-9A-Za-z.+-]{{1,64}}"
_BREAKAGE_MARKER = re.compile(
    rf"<!-- latet-agent-drift v1 breakage family=(?P<family>{_CHANNEL}) state=(?P<state>open|resolved)"
    rf" fingerprint=(?P<fingerprint>[0-9a-f]{{16}})"
    rf" versions=(?P<versions>{_VERSIONED}(?:,{_VERSIONED}){{0,{VERSIONS_MOST - 1}}})"
    rf" latet=(?P<latet>[0-9a-f]{{40}}) -->"
)
_NEWS_MARKER = re.compile(
    rf"<!-- latet-agent-drift v1 news family=(?P<family>{_CHANNEL}) channel=(?P<channel>{_CHANNELS})"
    rf" latet=(?P<latet>[0-9a-f]{{40}}) keys=(?P<keys>[0-9a-f]{{16}}(?:,[0-9a-f]{{16}}){{0,{KEYS_MOST - 1}}}) -->"
)


@dataclass(frozen=True)
class Issue:
    """An issue of the canary's, as its marker tells it: its number, whether it is open, its body (up to the marker:
    ``text``), its kind (``breakage`` or ``news``), family and Latet's commit; a breakage issue's state (``open``, or
    ``resolved`` once the canary saw it green), fingerprint and versions by channel; a news issue's channels and
    keys."""

    number: int
    open: bool
    text: str
    kind: str
    family: str
    commit: str
    state: str = ""
    fingerprint: str = ""
    versions: tuple[tuple[str, str], ...] = ()
    channels: tuple[str, ...] = ()
    keys: frozenset[str] = frozenset()


def _marked(number: int, is_open: bool, body: str) -> Issue | None:
    """An issue by its body's last line, when that line is a marker of the canary's; None otherwise."""
    kept = body.rstrip()
    text, _, last = kept.rpartition("\n")
    if found := _BREAKAGE_MARKER.fullmatch(last):
        versions = tuple(
            (channel, version) for channel, _, version in (pair.partition(":") for pair in found["versions"].split(","))
        )
        return Issue(
            number,
            is_open,
            text,
            "breakage",
            found["family"],
            found["latet"],
            state=found["state"],
            fingerprint=found["fingerprint"],
            versions=versions,
        )
    if found := _NEWS_MARKER.fullmatch(last):
        return Issue(
            number,
            is_open,
            text,
            "news",
            found["family"],
            found["latet"],
            channels=tuple(found["channel"].split(",")),
            keys=frozenset(found["keys"].split(",")),
        )
    return None


def trusted(listed: Iterable[Any]) -> list[Issue]:
    """The canary's own issues among ``listed`` (the REST list's items, open and closed): pull requests left out,
    every issue whose author is not ``github-actions[bot]`` of type Bot left out (anyone can open an issue and paste a
    marker), and every issue whose body does not end with a marker that parses."""
    found: list[Issue] = []
    for item in listed:
        if not isinstance(item, dict) or "pull_request" in item:
            continue
        user = item.get("user")
        if not isinstance(user, dict) or user.get("login") != BOT or user.get("type") != "Bot":
            continue
        number, state, body = item.get("number"), item.get("state"), item.get("body")
        if not _int(number) or number <= 0 or state not in ("open", "closed") or not isinstance(body, str):
            continue
        issue = _marked(number, state == "open", body)
        if issue is not None:
            found.append(issue)
    return found


# What the canary files.

LABEL = "agent-drift"
LABEL_DESCRIPTION = "Found by the daily agent drift check"
LABEL_COLOR = "c5def5"
BUG = "bug"
# A part a card can hold is breakage on a released version: what it costs a person, and what fixes it.
HELD_FIX = (
    "Each person on the default `ask` setting meets a card once for each part held for approval, until a release"
    " declares the part. A release that declares it is the fix."
)
CHECKLIST = (
    "- [ ] Reproduce it: run the agent against `scripts/agent_drift/stand_in.py` and read its record with"
    " `scripts/agent_drift/report.py`, as the daily check does.",
    "- [ ] Make Latet read what the agent sends: declare it in Latet's request profiles, or fix what refuses it, with a"
    " test.",
    "- [ ] Release a patch version the same day.",
    "- [ ] This issue closes by itself once the daily check sees the agent whole and green again.",
)
_READINGS = {
    "envelope": "at the envelope (its headers, query or path), whatever the setting",
    "both": "whatever the setting",
    "ask": "on the default setting (`unknown_members: ask`)",
    "check": "under `unknown_members: check` alone",
}
_TURNS = {
    "no-shell-tool": "it called no shell tool: the stand-in found none it knows in its requests",
    "no-result": "no request brought the tool's result back",
    "no-number-call": "it made no call with a number: the stand-in found no invoice tool, or no amount in its result",
}
# The turn with a number (report.py's ``HISTORY`` and ``AMOUNT_SENT``): what was sent back of its call, or of the
# invoice's amount, and what to do about it.
_NUMBERS = {
    "history": "Claude Code sent back the call with a number the model did not write: the number Latet's plugin put"
    " back for the tool would reach the provider",
    "amount": "Claude Code sent the invoice's amount in a request after the call with a number: the number Latet's"
    " plugin put back for the tool would reach the provider",
}
NUMBER_FIX = (
    "Latet's plugin puts a number back in a tool call only while Claude Code sends back the number the model wrote:"
    " switch `NUMBERS_PUT` off in the plugin's `register.ts` and release a patch version the same day."
)


@dataclass(frozen=True)
class Context:
    """What the run knows besides the findings: Latet's commit (40 hex), the run's URL, the labels the repository has,
    and the login new issues are assigned to (None: nobody)."""

    commit: str
    run_url: str
    labels: frozenset[str] = frozenset()
    assignee: str | None = None


@dataclass(frozen=True)
class EnsureLabel:
    name: str
    description: str
    color: str


@dataclass(frozen=True)
class Open:
    title: str
    body: str
    labels: tuple[str, ...]
    assignee: str | None = None


@dataclass(frozen=True)
class Comment:
    number: int
    body: str


@dataclass(frozen=True)
class Edit:
    number: int
    body: str


@dataclass(frozen=True)
class Close:
    number: int


Action = EnsureLabel | Open | Comment | Edit | Close


def writes(action: Action) -> int:
    """The API writes an action takes: an opening and its assignment are two."""
    return 2 if isinstance(action, Open) and action.assignee else 1


_TABLE_CHANNELS = frozenset(channel for _, channel in RUNS.values())


def _display(family: str) -> str:
    """A family's name in a title: the table's, else its word (lowercase letters, digits and dashes alone)."""
    return DISPLAY.get(family, family)


def _named(family: str) -> str:
    """A family's name in a body: the table's, else its word in a code span. A validated word or version can still read
    as a reference (``gh-1``, ``1.0.0-GH-1``) or a link (``www.example.com``) in a body; a title links neither."""
    return DISPLAY[family] if family in DISPLAY else code_span(family)


def _channel(channel: str) -> str:
    return channel if channel in _TABLE_CHANNELS else code_span(channel)


def _labelled(run: Run) -> str:
    """``Codex `0.175.0` (latest)``, for a body: the family's name, the version in a code span, the channel's word, and
    the run's own words where it has some (``RUN_WORDS``: ``(latest, with Latet's plugin)``)."""
    version = f" {code_span(run.version)}" if run.version else ""
    words = f", {RUN_WORDS[run.name]}" if run.name in RUN_WORDS else ""
    return f"{_named(run.family)}{version} ({_channel(run.channel)}{words})"


def _titled(family: str, runs: Iterable[Run], *, in_body: bool = False) -> str:
    """The family's name and the versions of ``runs``, when there are one or two: plain for a title, the versions and
    a family word past the table in code spans for a body. A title names them only when each is digits separated by
    dots (``_TITLED_VERSION``), none otherwise: a title is public and mailed, and holds no word of the findings'."""
    versions = list(dict.fromkeys(run.version for run in runs if run.version))
    named = _named(family) if in_body else _display(family)
    if not 0 < len(versions) <= 2:
        return named
    if not in_body and not all(_TITLED_VERSION.match(version) for version in versions):
        return named
    return named + " " + " and ".join(code_span(version) if in_body else version for version in versions)


def _requests(count: int | None, of: int | None = None) -> str:
    if count is None:
        return ""
    if of is not None:
        return f", in {count} of {of} requests"
    return f", in {count} request" + ("" if count == 1 else "s")


def _part(entry: Mapping[str, Any], run: Run) -> str:
    """A part a card can hold, every name of it in a code span."""
    kind = entry["kind"]
    shown, path = code_span(entry["shown"]), code_span(entry["path"])
    if kind == "member":
        named = f"a member no profile declares, {shown} at {path}"
    elif kind == "model":
        named = f"a new model {shown}"
    else:
        named = f"a new {HELD_WORDS[kind]} {shown} at {path}"
    return named + _requests(_count(entry.get("count")), run.requests)


def _stop(entry: Mapping[str, Any], run: Run) -> str:
    """What stops a person, in fixed words, every string of the findings in a code span."""
    kind = entry["kind"]
    if kind in HELD:
        return "held for approval: " + _part(entry, run)
    if kind == "refused":
        reading = entry["reading"]
        line = f"refused {_READINGS.get(reading) or 'by the reading ' + code_span(reading)}: {code_span(entry['code'])}"
        for name, words in (("header", "header"), ("query", "query parameter"), ("error", "error")):
            if name in entry:
                line += f", {words} {code_span(entry[name])}"
        if "request" in entry:
            line += f", on {code_span(entry['request'])}"
        return line + _requests(_count(entry.get("count")))
    if kind == "hung":
        seconds = _count(entry.get("seconds"))
        return "it hung" + (f": stopped after {seconds} s" if seconds is not None else "")
    if kind == "exit":
        return f"it exited with status {entry['status']}"
    if kind == "turn":
        return _TURNS.get(entry["what"]) or f"its scripted turn was left unfinished: {code_span(entry['what'])}"
    if kind == "number":
        return _NUMBERS.get(entry["what"]) or f"its call with a number was sent back: {code_span(entry['what'])}"
    return "it sent no request"


def _body(
    head: list[str],
    sections: list[tuple[str, list[str]]],
    tail: list[str],
    left_out: int,
    run_url: str,
    most: int | None = None,
) -> str:
    """``head``, each section's heading and bullets as many as fit in ``BODY_MOST`` with ``tail`` (and ``most`` at
    most), then ``and n more`` for what was not shown or the report left out (``left_out``)."""
    fixed = len("\n".join(head)) + len("\n".join(tail)) + 400  # the closing words, the joins
    room = BODY_MOST - fixed
    lines: list[str] = []
    shown = 0
    total = sum(len(bullets) for _, bullets in sections)
    for heading, bullets in sections:
        if room < len(heading) + 4 or shown == most:
            break
        lines += ["", heading, ""]
        room -= len(heading) + 3
        for bullet in bullets:
            if len(bullet) + 1 > room or shown == most:
                break
            lines.append(bullet)
            room -= len(bullet) + 1
            shown += 1
    more = total - shown + left_out
    if more:
        lines.append(f"- and {more} more: see run {run_url}")
    return "\n".join([*head, *lines, *tail])


def breakage_marker(family: str, state: str, fingerprint: str, versions: Iterable[tuple[str, str]], commit: str) -> str:
    named = ",".join(f"{channel}:{version}" for channel, version in versions)
    return (
        f"<!-- latet-agent-drift v1 breakage family={family} state={state} fingerprint={fingerprint}"
        f" versions={named} latet={commit} -->"
    )


def _versions(runs: Iterable[Run]) -> tuple[tuple[str, str], ...]:
    """Each channel of ``runs`` and its version (``none`` when the workflow gave none), by channel."""
    found = {run.channel: run.version or "none" for run in runs}
    return tuple(sorted(found.items()))[:VERSIONS_MOST]


def _stops(broken: list[Run], context: Context, head: str, tail: list[str]) -> str:
    """A breakage body or comment: ``head``, what stops a person by run, the held parts' words when any and a number
    sent back's when any, ``tail``."""
    sections = [(f"### {_labelled(run)}", [f"- {_stop(entry, run)}" for entry in run.breakage]) for run in broken]
    kinds = {entry["kind"] for run in broken for entry in run.breakage}
    fixes = (["", HELD_FIX] if kinds & HELD else []) + (["", NUMBER_FIX] if "number" in kinds else [])
    left_out = sum(run.omitted.get("breakage", 0) for run in broken)
    return _body([head], sections, fixes + tail, left_out, context.run_url)


def _breakage_body(family: str, broken: list[Run], context: Context, previous: int | None, marker: str) -> str:
    head = (
        f"The daily agent drift check found what stops a person with {_named(family)}, in run {context.run_url}"
        f" with Latet {context.commit}."
    )
    tail = [] if previous is None else ["", f"An earlier breakage of {_named(family)}: #{previous}."]
    tail += [
        "",
        "### What to do",
        "",
        *CHECKLIST,
        "",
        f"Last seen in run {context.run_url}, with Latet {context.commit}.",
        "",
        marker,
    ]
    return _stops(broken, context, head, tail)


def _whole(runs: list[Run]) -> bool:
    """Whether the check saw the family whole: every run of it complete, its released version (`latest`) among them."""
    return all(run.complete for run in runs) and any(run.channel == "latest" for run in runs)


def _green(runs: list[Run], issue: Issue, context: Context) -> str:
    """The comment that closes a breakage issue: the run, Latet's commit and the runs seen green, and each channel
    the issue named that was not run."""
    ran = ", ".join(_labelled(run) for run in runs)
    lines = [f"Green again in run {context.run_url}, with Latet {context.commit}: {ran}."]
    gone = [channel for channel, _ in issue.versions if channel not in {run.channel for run in runs}]
    lines += [
        f"The {_channel(channel)} run this issue named was not run: the agent's {_channel(channel)} tag is gone or"
        " names the version already run."
        for channel in gone
    ]
    lines.append("The daily check closes this issue, and opens a new one if a person is stopped again.")
    return "\n\n".join(lines)


def _breakage(family: str, runs: list[Run], known: list[Issue], context: Context) -> list[Action]:
    """The family's breakage actions: at most one set a run."""
    mine = sorted((issue for issue in known if issue.kind == "breakage" and issue.family == family), key=_number)
    latest = mine[-1] if mine else None
    broken = [run for run in runs if run.breakage]
    if broken:
        found = fingerprint(family, [(run.channel, entry) for run in broken for entry in run.breakage])
        versions = _versions(broken)
        marker = breakage_marker(family, "open", found, versions, context.commit)
        if latest is not None and latest.open:
            previous = mine[-2].number if len(mine) > 1 else None
            edit = Edit(latest.number, _breakage_body(family, broken, context, previous, marker))
            seen = (latest.fingerprint, latest.versions, latest.commit)
            if latest.state == "open" and (found, versions, context.commit) == seen:
                return [edit]
            named, where = _titled(family, broken, in_body=True), f"in run {context.run_url} with Latet"
            if latest.state == "resolved":  # a person reopened it after the canary saw it green: it is back
                head = f"It stops a person again with {named}, {where}"
            elif found != latest.fingerprint:
                head = f"What stops a person with {_named(family)} changed, {where}"
            else:
                head = f"It still stops a person with {named}, {where}"
            comment = _stops(broken, context, f"{head} {context.commit}:", [])
            return [Comment(latest.number, comment), edit]
        if latest is not None and latest.state == "open" and latest.fingerprint == found:
            return []  # a person closed it on purpose: the job stays red, the issue closed
        body = _breakage_body(family, broken, context, latest.number if latest else None, marker)
        labels = (LABEL, BUG) if BUG in context.labels else (LABEL,)
        title = f"Agent drift: Latet stops {_titled(family, broken)}"
        return [Open(title, body, labels, context.assignee)]
    if latest is None or latest.state != "open" or not _whole(runs):
        return []  # nothing open of the canary's, or reopened by a person after it was resolved, or not seen whole
    resolved = breakage_marker(family, "resolved", latest.fingerprint, latest.versions, latest.commit)
    edit = Edit(latest.number, latest.text + "\n" + resolved)
    if not latest.open:
        return [edit]  # closed by a person: marked resolved, so that the same breakage again opens a new issue
    # Closed before it is marked resolved: a close that fails leaves the marker open, so the next green run closes it
    # again; a resolve that fails after the close leaves a closed issue marked open, resolved as a person's close.
    return [Comment(latest.number, _green(runs, latest, context)), Close(latest.number), edit]


def news_marker(family: str, channels: Iterable[str], commit: str, keys: Iterable[str]) -> str:
    return (
        f"<!-- latet-agent-drift v1 news family={family} channel={','.join(channels)} latet={commit}"
        f" keys={','.join(keys)} -->"
    )


NEWS_WORDS = (
    "Each person on the default `ask` setting who runs this version meets a card once for each of these, until they"
    " or their security team approve it, or a release declares it. Each name is listed once: a later run does not list"
    " it again."
)


def _news_body(family: str, new: dict[str, tuple[Run, Mapping[str, Any]]], context: Context) -> str:
    count = len(new)
    things = "thing" if count == 1 else "things"
    head = (
        f"The daily agent drift check found {count} {things} {_named(family)} sends that Latet does not know yet,"
        f" in run {context.run_url} with Latet {context.commit}."
    )
    sections: dict[str, tuple[str, list[str]]] = {}
    for run, entry in new.values():
        heading = f"### {_labelled(run)}"
        sections.setdefault(run.name, (heading, []))[1].append(f"- {_part(entry, run)}")
    channels = sorted({run.channel for run, _ in new.values()})[:VERSIONS_MOST]
    marker = news_marker(family, channels, context.commit, list(new))
    left_out = sum(run.omitted.get("news", 0) for run in {run.name: run for run, _ in new.values()}.values())
    tail = ["", NEWS_WORDS, "", marker]
    return _body([head], list(sections.values()), tail, left_out, context.run_url, NAMES_SHOWN)


def _news(
    family: str, runs: list[Run], known: list[Issue], seen: frozenset[str], context: Context
) -> list[list[Action]]:
    """The family's news actions: its open news issues none of whose names is met any more since a release,
    each commented and closed, when the check saw the family whole; one issue for the names no issue of the canary's
    holds."""
    met: dict[str, tuple[Run, Mapping[str, Any]]] = {}
    for run in runs:
        for entry in run.news:
            met.setdefault(entry_key(run, entry), (run, entry))
    # A part held on a released version (N3) is met too: its news issue stays open while it stops people.
    held = {entry_key(run, entry) for run in runs for entry in run.breakage if entry["kind"] in HELD}
    groups: list[list[Action]] = []
    if _whole(runs):
        gone = [
            issue
            for issue in sorted(known, key=_number)
            if issue.kind == "news"
            and issue.family == family
            and issue.open
            and issue.commit != context.commit
            and not issue.keys & (met.keys() | held)
        ]
        words = (
            f"None of these is met any more with Latet {context.commit}, in run {context.run_url}: the release declares"
            " them, or the agent no longer sends them."
        )
        groups += [[Comment(issue.number, words), Close(issue.number)] for issue in gone[:NEWS_CLOSES_MOST]]
    # The names a marker can record, in the order met: the rest are new again in the next run's issue.
    new = dict([(key, found) for key, found in met.items() if key not in seen][:KEYS_MOST])
    if new:
        count = len(new)
        runs_new = [run for run in runs if any(found[0] is run for found in new.values())]
        title = f"Agent drift: {_titled(family, runs_new)} sends {count} thing{'' if count == 1 else 's'} Latet does"
        title += " not know yet"
        groups.append([Open(title, _news_body(family, new, context), (LABEL,), context.assignee)])
    return groups


def _number(issue: Issue) -> int:
    return issue.number


def _families(runs: Iterable[Run]) -> list[tuple[str, list[Run]]]:
    """The runs by family, in the order met, ``FAMILIES_MOST`` families at most."""
    grouped: dict[str, list[Run]] = {}
    for run in runs:
        grouped.setdefault(run.family, []).append(run)
    return list(grouped.items())[:FAMILIES_MOST]


def _bounded(groups: list[list[Action]], context: Context) -> list[Action]:
    """The groups that fit in ``WRITES_MOST`` writes, whole, in order (breakage first); the label created first when
    the repository lacks it and an issue is to be opened."""
    missing = LABEL not in context.labels
    budget = WRITES_MOST - (1 if missing else 0)
    actions: list[Action] = []
    for group in groups:
        cost = sum(writes(action) for action in group)
        if group and cost <= budget:
            actions += group
            budget -= cost
    if missing and any(isinstance(action, Open) for action in actions):
        actions.insert(0, EnsureLabel(LABEL, LABEL_DESCRIPTION, LABEL_COLOR))
    return actions


def plan(findings: Any, listed: Iterable[Any], context: Context) -> list[Action]:
    """What to file from ``findings`` (the report's, as JSON text or parsed), given ``listed`` (the repository's issues
    as the REST list gives them) and ``context``. Raises ``NotFindings`` for findings not of the report's shape."""
    found = parse(findings)
    known = trusted(listed)
    seen = frozenset(key for issue in known if issue.kind == "news" for key in issue.keys)
    families = _families(found.runs)
    groups = [_breakage(family, runs, known, context) for family, runs in families]
    groups += [group for family, runs in families for group in _news(family, runs, known, seen, context)]
    return _bounded(groups, context)


# gh: every call in one class, its arguments a list, every body on stdin.

GH_SECONDS = 120


def _skipped(text: str, at: int) -> int:
    """The first place at or past ``at`` that is not white space."""
    while at < len(text) and text[at].isspace():
        at += 1
    return at


class GhFailed(Exception):
    """A gh call that failed, told by what it did and its exit status or error's type alone: never its output, which
    could quote a body or a token."""


class Gh:
    """GitHub through the ``gh`` command, with the token and repository the job's environment gives it (``GH_TOKEN``,
    ``GH_REPO``). ``run`` stands in for ``subprocess.run`` (looked up at each call, so that a test can forbid it)."""

    def __init__(self, run: Any = None) -> None:
        self._run = run

    def _call(self, what: str, argv: list[str], body: str = "") -> str:
        run = self._run if self._run is not None else subprocess.run
        try:
            done = run(argv, input=body, capture_output=True, encoding="utf-8", timeout=GH_SECONDS, check=False)
        except (OSError, subprocess.SubprocessError) as error:
            raise GhFailed(f"{what}: {type(error).__name__}") from None
        if done.returncode != 0:
            raise GhFailed(f"{what}: status {done.returncode}")
        return done.stdout or ""

    def issues(self) -> list[Any]:
        """Every issue and pull request of the repository, open and closed, by the REST list (consistent, where the
        search API lags): its pages merged, or one JSON array after another as an older gh prints them."""
        argv = ["gh", "api", "--paginate", "-X", "GET", "repos/{owner}/{repo}/issues", "-f", "state=all"]
        text = self._call("listing the issues", [*argv, "-f", "per_page=100"])
        decoder = json.JSONDecoder()
        found: list[Any] = []
        at = _skipped(text, 0)
        while at < len(text):
            try:
                page, at = decoder.raw_decode(text, at)
                at = _skipped(text, at)
            except ValueError:
                raise GhFailed("listing the issues: not a list") from None
            if not isinstance(page, list):
                raise GhFailed("listing the issues: not a list")
            found += page
        return found

    def labels(self) -> frozenset[str]:
        text = self._call("listing the labels", ["gh", "label", "list", "--json", "name", "--limit", "1000"])
        try:
            listed = json.loads(text)
        except ValueError:
            raise GhFailed("listing the labels: not a list") from None
        if not isinstance(listed, list):
            raise GhFailed("listing the labels: not a list")
        names = (item.get("name") for item in listed if isinstance(item, dict))
        return frozenset(name for name in names if isinstance(name, str))

    def create_label(self, name: str, description: str, color: str) -> None:
        """A label made (never ``--force``, which would undo a person's edit of it every day)."""
        argv = ["gh", "label", "create", name, "--description", description, "--color", color]
        self._call("creating the label", argv)

    def create(self, title: str, body: str, labels: Iterable[str]) -> int:
        """An issue opened, its number returned."""
        argv = ["gh", "issue", "create", "--title", title, "--body-file", "-"]
        for label in labels:
            argv += ["--label", label]
        text = self._call("opening an issue", argv, body)
        found = re.search(r"/issues/([0-9]{1,12})\s*\Z", text)
        if found is None:
            raise GhFailed("opening an issue: no number")
        return int(found[1])

    def assign(self, number: int, login: str) -> None:
        self._call("assigning an issue", ["gh", "issue", "edit", str(number), "--add-assignee", login])

    def comment(self, number: int, body: str) -> None:
        self._call("commenting", ["gh", "issue", "comment", str(number), "--body-file", "-"], body)

    def edit(self, number: int, body: str) -> None:
        self._call("editing an issue", ["gh", "issue", "edit", str(number), "--body-file", "-"], body)

    def close(self, number: int) -> None:
        self._call("closing an issue", ["gh", "issue", "close", str(number), "--reason", "completed"])


def execute(actions: Iterable[Action], gh: Gh, lines: list[str]) -> bool:
    """``actions`` done, in order, ``WRITES_MOST`` writes at most, each told in ``lines`` as it is done (so that an
    error part-way leaves them saying what was written); whether every write of an issue succeeded. A label that
    could not be made is left off the issues; an issue a write failed on gets no further write this run; an
    assignment that failed leaves the issue as it is."""
    ok = True
    spent = 0
    missing: set[str] = set()
    failed: set[int] = set()
    for action in actions:
        if spent + writes(action) > WRITES_MOST:
            lines.append("- Stopped at the run's bound of writes.")
            return False
        spent += writes(action)
        number = None if isinstance(action, EnsureLabel | Open) else action.number
        if number in failed:
            lines.append(f"- Left #{number} as it is: a write to it failed.")
            continue
        try:
            if isinstance(action, EnsureLabel):
                gh.create_label(action.name, action.description, action.color)
                lines.append(f"- Created the label {action.name}.")
            elif isinstance(action, Open):
                opened = gh.create(action.title, action.body, [name for name in action.labels if name not in missing])
                lines.append(f"- Opened #{opened}: {action.title}")
                if action.assignee:
                    try:
                        gh.assign(opened, action.assignee)
                    except GhFailed as error:
                        lines.append(f"- Could not assign #{opened} ({error}).")
            elif isinstance(action, Comment):
                gh.comment(action.number, action.body)
                lines.append(f"- Commented on #{action.number}.")
            elif isinstance(action, Edit):
                gh.edit(action.number, action.body)
                lines.append(f"- Edited #{action.number}.")
            else:
                gh.close(action.number)
                lines.append(f"- Closed #{action.number} as completed.")
        except GhFailed as error:
            if isinstance(action, EnsureLabel):
                missing.add(action.name)
                lines.append(f"- Could not create the label {action.name} ({error}): the issues are filed without it.")
                continue
            ok = False
            if number is not None:
                failed.add(number)
            verb = {Open: "open an issue", Comment: "comment on", Edit: "edit", Close: "close"}[type(action)]
            lines.append(f"- Could not {verb}" + (f" #{number}" if number is not None else "") + f" ({error}).")
    return ok


# main

_RUN_URL = re.compile(
    r"https://[A-Za-z0-9.-]{1,253}/[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}/actions/runs/[0-9]{1,20}"
)
_LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
_RESULT = re.compile(r"[a-z_]{1,20}")
SUMMARY_MOST = 500_000  # characters of bodies the step summary shows (GitHub takes 1 MiB a step)
_FENCE = "~~~~"


def _described(actions: list[Action]) -> list[str]:
    """What a run would do, for the step summary: each action, and each body in a fence (shown as text, never
    rendered), bodies past ``SUMMARY_MOST`` characters left out."""
    lines: list[str] = []
    room = SUMMARY_MOST
    for count, action in enumerate(actions, 1):
        body = None
        if isinstance(action, EnsureLabel):
            lines += [f"### {count}. Create the label {action.name}", ""]
        elif isinstance(action, Open):
            lines += [f"### {count}. Open an issue: {action.title}", ""]
            assigned = " Assigned to the login AGENT_DRIFT_ASSIGNEE names." if action.assignee else ""
            lines += [f"Labels: {', '.join(action.labels)}.{assigned}", ""]
            body = action.body
        elif isinstance(action, Comment):
            lines += [f"### {count}. Comment on #{action.number}", ""]
            body = action.body
        elif isinstance(action, Edit):
            lines += [f"### {count}. Edit #{action.number}", ""]
            body = action.body
        else:
            lines += [f"### {count}. Close #{action.number} as completed", ""]
        if body is not None and len(body) <= room:
            lines += [_FENCE + "text", body, _FENCE, ""]
            room -= len(body)
        elif body is not None:
            lines += ["(Its text is left out: the summary's bound.)", ""]
    return lines


def _filed(environ: Mapping[str, str], gh: Gh, lines: list[str]) -> int:
    result = environ.get("DRIFT_RESULT", "")
    if _RESULT.fullmatch(result):
        lines += [f"The drift job's result: {result}.", ""]
    text = environ.get("FINDINGS", "")
    if not text.strip():
        lines.append(
            "No findings reached this job: the report did not run. Nothing was filed; the drift job's red run tells it."
        )
        return 0
    commit, run_url = environ.get("LATET_COMMIT", ""), environ.get("RUN_URL", "")
    if not _HEX.match(commit) or not _RUN_URL.fullmatch(run_url):
        lines.append("Latet's commit or the run's URL is not of its form: nothing was filed.")
        return 1
    try:
        findings = parse(text)
    except NotFindings:
        lines.append("The findings are not of the report's shape: nothing was filed.")
        return 1
    if findings.left_out:
        lines += [f"Runs that are not among the canary's runs, left out: {findings.left_out}.", ""]
    assignee = environ.get("ASSIGNEE", "")
    if assignee and not _LOGIN.fullmatch(assignee):
        lines += ["The repository variable AGENT_DRIFT_ASSIGNEE names no GitHub login: nobody is assigned.", ""]
        assignee = ""
    try:
        listed = gh.issues()
        labels = gh.labels()
    except GhFailed as error:
        lines.append(f"The repository's issues or labels could not be read ({error}): nothing was filed.")
        return 1
    actions = plan(findings, listed, Context(commit, run_url, labels, assignee or None))
    if not actions:
        lines.append("Nothing to file.")
        return 0
    if environ.get("FILE_ISSUES") != "true":
        lines += [
            "A dry run (a manual run without `file_issues`): nothing was written. A scheduled run would do this:",
            "",
            *_described(actions),
        ]
        return 0
    return 0 if execute(actions, gh, lines) else 1


def main(environ: Mapping[str, str] | None = None, gh: Gh | None = None) -> int:
    """The canary's issues filed from the environment the job gives (``FINDINGS``, ``LATET_COMMIT``, ``RUN_URL``,
    ``FILE_ISSUES``, ``ASSIGNEE``, ``DRIFT_RESULT``); what was done, or would be, to the step summary and the standard
    output. Status 0 unless the findings, the listing or a write of an issue failed."""
    environ = os.environ if environ is None else environ
    lines = ["## The canary's issues", ""]
    try:
        status = _filed(environ, gh if gh is not None else Gh(), lines)
    except Exception as error:  # never its message, which could quote the findings
        lines.append(f"The canary's issues failed ({type(error).__name__}): nothing more was filed.")
        status = 1
    text = "\n".join(lines) + "\n"
    sys.stdout.write(text)
    if environ.get("GITHUB_STEP_SUMMARY"):
        with open(environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            out.write(text)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
