"""The daily check's report (`.github/workflows/agent-drift.yml`): every request an agent sent to the stand-in of its
provider (`stand_in.py`'s record, one JSON line each), read by Latet's inspection as the gateway reads it, and what it
finds sorted in three classes (``classify``): what stops a person (breakage), what the check itself could not see (the
canary's), and what is new but a card can hold (news).

A request is read as the gateway reads it. Its envelope, its method, raw path, query and headers, by Latet's own
admission under ``unknown_members: ask`` (``envelope``), each credential header the stand-in named a placeholder of its
form (it records none), and what the envelope's open list lets through refused on a request Latet does not only check,
as the gateway's preparation refuses it. Its route from its path (``RouteTable``), its protocol (``protocol_for``),
whether Latet only checks it (``verify_only``: Claude Code's, by its headers), the body scan of its protocol; and its
body by ``inspect_body`` twice, so that neither reading hides what the other finds: under ``unknown_members: check``, as
before 0.16.0, told the place of each member no profile declares (``observe``), and under ``ask``, the default, told
each new part (``observe_part``). Under ``ask`` the walk stops at the first part it refuses (a control value a card
cannot show), where under ``check`` it reads that value by the new rule and goes on to the members after it. A member is
named by its JSON path, every index ``[*]``, its name last; a new part by its kind, its place and what a card shows of
it (``NewPart.shown``), never by the request's own text: a known member's new value as it is (a short word, never a
text), an ID form or a cache key form by its shape, never an ID or a key, a model by its name; a member's leaves, parts
too under ``ask``, are left to the member's path.

The classes:

- breakage: a refusal, kept with the reading that refused (``envelope``: its headers, query or path, for everyone;
  ``both``: its body whatever the setting, the route, the decoding and the scan among them; ``ask``: everyone on the
  default; ``check``: those who chose it), an agent that hung, crashed, sent no request or left its scripted turn
  unfinished (the shell tool called, its result brought back; on the turn with a number, the call of a number made
  and its result brought back); on the turn with a number, a copy of its call sent back after it holding a number the
  model did not write (the value the hook put back, which would reach the provider in clear); and, by ``HELD_PARTS``, a
  part a card can hold on a released version, listed by the part's kind as news lists it;
- canary: no record, a line of it that is no entry of the stand-in's (one that is not ASCII among them: the stand-in
  writes nothing else), no end recorded, an agent that never started, a request or a record the report could not read
  (by the error's type alone); on the turn with a number, a number the model wrote that is the invoice's amount (the
  plugin did not mask it), a number the hook did not put back (the tool did not get the invoice's amount, so what is
  sent back of the call proves nothing), or a call sent back in no request, or in none `--resume` sends or none a
  compaction sends: the check is blind, Latet is not said to break;
- news: a part a card can hold (a member no profile declares, a new value, ID form, cache key form or model), on a
  version not released yet. Each person on the default meets a card for it once, until they or their security team
  approve it.

The turn with a number (``stand_in.py --turn numbers``, its record's first line ``{"turn": "numbers"}``) is Claude
Code's with Latet's plugin, its numbers put back switched on: the model calls a tool with a JSON number a tool's result
showed it (a fake), the hook writes the value back for the tool, and each request after the call is read for the copy
of the call Claude Code sends back. A copy holds the model's number when it is a JSON number of the value the stand-in
wrote (``2145.1`` is ``2145.10``), another otherwise; the request ``--resume`` sends (its line says ``resumed``) and the
compaction's (answered with the summary) must each hold one. Each request after the call is also swept for the invoice's
amount (invoices.py's ``AMOUNT``), as a JSON number anywhere in its body and in the forms a text writes it: found, it
stops people as a copy holding another number does. The summary says whether the hook put the number back and how many
copies held the model's number; the findings keep the counts (``numbers``), never a number.

The names are the canary's own traffic, never a person's. The summary (markdown, three sections a run) goes to
``--summary`` (by default the file ``$GITHUB_STEP_SUMMARY`` names) and to the standard output; ``--json PATH`` and
``--github-output NAME`` write the findings as one line of ASCII JSON (``document``), the latter as ``NAME=<json>`` and
``verdict=<word>`` in the file ``$GITHUB_OUTPUT`` names. The status is 0 unless the report itself failed: the job's
last step fails it on the verdict.

    uv run python scripts/agent_drift/report.py [--agent-version RUN=VERSION ...] RECORD.jsonl [RECORD.jsonl ...]
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from latet.gateway import request_profiles
from latet.gateway.body_coverage import _NEW_WORDS, BodyRefused, Ledger, UnknownMembers, inspect_body
from latet.gateway.cloud import shape_of
from latet.gateway.coverage import LIMITS, EnvelopeRefused, envelope_of, inventory, preflight_scope
from latet.gateway.mediate import _scan, protocol_for, verify_only  # the gateway's own reading of a request
from latet.gateway.new_parts import NewPart
from latet.gateway.routes import RouteTable, Upstream
from latet.protocols import codec
from latet.protocols.base import BodyScan

ROUTES = RouteTable()
# Where the stand-in takes each protocol (the routes of Latet's own), for a body read without its path.
PATHS = {
    "anthropic": "/anthropic/v1/messages",
    "responses": "/openai/v1/responses",
    "chat": "/openai/v1/chat/completions",
}
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_BACKTICK = "`"

# Where a part a card can hold is put (N3): it stops each person on the default once, until it is approved. On a
# released version (a run of the `latest` channel) that is breakage; on a pre-release (`next`) it is news, which a
# release can declare before the version reaches people. N1 (news on every channel) and N2 (breakage on every channel)
# are the other policies: this word alone chooses.
HELD_PARTS = "N3"
# Each run's agent family and channel, by the run's name; past this table, its name split at its last dash.
RUNS = {
    "claude-latest": ("claude-code", "latest"),
    "claude-next": ("claude-code", "next"),
    "codex-latest": ("codex", "latest"),
    "claude-numbers": ("claude-code", "latest"),  # the turn with a number, on the released version
}
_WORD = re.compile(r"[a-z0-9-]{1,32}\Z")
BREAKAGE = frozenset({"refused", "hung", "exit", "no-request", "turn", "number"})
CANARY = frozenset(
    {
        "no-record",
        "record-line",
        "no-end",
        "not-started",
        "report-error",
        "number-not-masked",
        "number-not-put",
        "number-unseen",
    }
)
HELD = frozenset({"member", *_NEW_WORDS})  # a member no profile declares, a new value, ID form, cache key form, model
CLASSES = ("breakage", "canary", "news")
# The readings a refusal is kept with (its envelope; its body whatever the setting; under check alone; under ask, the
# default) and the words of a turn left unfinished: issues.py has fixed words for each.
READINGS = ENVELOPE, BOTH, CHECK, ASK = ("envelope", "both", "check", "ask")
TURNS = NO_SHELL_TOOL, NO_RESULT, NO_NUMBER_CALL = ("no-shell-tool", "no-result", "no-number-call")
# The turn with a number: its record's word, and what a copy of its call sent back holding a number the model did not
# write is (issues.py has fixed words for it).
NUMBERS = "numbers"
HISTORY = "history"
# What the invoice's amount found in a request after the call is (issues.py has fixed words for it too).
AMOUNT_SENT = "amount"
_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?\Z")  # the number the stand-in wrote, as it wrote it
# The findings' bounds: entries a run, characters a string (escaped), and the whole line, which is one line of
# $GITHUB_OUTPUT and an environment value of the job that files the issues (Linux takes 128 KiB at most for one).
MOST = {"breakage": 50, "canary": 20, "news": 200}
STRING_MOST = 160
JSON_MOST = 64_000
# A version the workflow installed, as its agents step validates it; a Python type's name.
_VERSION = re.compile(r"[0-9A-Za-z.+-]{1,64}\Z")
_TYPE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}\Z")
_OUTPUT = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,63}\Z")
AGENT_MOST = 120  # characters of a user agent the summary shows
# A placeholder for each credential header the stand-in recorded by its name and the bucket of its value's length
# (``stand_in.length_bucket``), of the form the header takes and of that bucket: empty, an ordinary one, or one a byte
# past CREDENTIAL_MOST. The envelope's admission reads a credential's presence and length, never its value
# (``request_profiles._header``); the placeholder is written nowhere.
PLACEHOLDERS = {
    "authorization": "Bearer agent-drift-placeholder",
    "proxy-authorization": "Basic YWdlbnQtZHJpZnQ6cGxhY2Vob2xkZXI=",
    "cookie": "agent-drift=placeholder",
}
PLACEHOLDER = "agent-drift-placeholder"  # x-api-key, api-key, x-goog-api-key, and any other the stand-in names
BUCKETS = frozenset({"empty", "ok", "long"})
CREDENTIAL_MOST = 8192
# Of what ``read`` refuses, what the gateway's preparation refuses before it looks at what the open list let through
# (``mediate._prepare``): a body that is not an object (a body it does not read and one it cannot decode are refused
# before ``read`` is asked, ``_read_request``'s stops).
_BEFORE_OPEN = frozenset({"no route of Latet's", "not an object"})


def family_channel(name: str) -> tuple[str, str] | None:
    """A run's agent family and channel: the table's (``RUNS``), else its name split at its last dash, each part of
    lowercase letters, digits and dashes, 32 characters at most; None when the name gives neither."""
    if name in RUNS:
        return RUNS[name]
    family, _, channel = name.rpartition("-")
    return (family, channel) if _WORD.match(family) and _WORD.match(channel) else None


def held_class(channel: str | None, policy: str = HELD_PARTS) -> str:
    """The class of a part a card can hold on a run of ``channel``, by ``policy``. Under N3 only a run of the `next`
    channel gives news: one whose channel is unknown is counted as released, so that the job goes red rather than
    miss a stop."""
    if policy == "N1":
        return "news"
    if policy == "N2":
        return "breakage"
    if policy == "N3":
        return "news" if channel == "next" else "breakage"
    raise ValueError("no such policy for held parts")


def classify(kind: str, channel: str | None, policy: str = HELD_PARTS) -> str:
    """The class of a finding of ``kind`` on a run of ``channel``: ``breakage``, ``canary`` or ``news``. A kind the
    report does not know is the canary's: the check cannot tell, and the job goes red."""
    if kind in BREAKAGE:
        return "breakage"
    if kind in HELD:
        return held_class(channel, policy)
    return "canary"


def _safe(text: str, most: int = STRING_MOST) -> str:
    """``text`` for a code span of the summary and for the findings: printable ASCII but the backtick as it is, every
    other character written ``\\uXXXX``, cut at ``most`` characters (whole escapes only), ``...`` added when cut."""
    pieces: list[str] = []
    size = 0
    for char in text:
        piece = char if " " <= char <= "~" and char != _BACKTICK else f"\\u{ord(char):04x}"
        if size + len(piece) > most:
            return "".join(pieces) + "..."
        pieces.append(piece)
        size += len(piece)
    return "".join(pieces)


def _type(error: BaseException) -> str | None:
    """An exception's type by its name alone (its message could quote what the request carried)."""
    name = type(error).__name__
    return name if _TYPE.match(name) else None


@dataclass(frozen=True)
class Reading:
    """One request's body as the inspection read it: ``paths``, each member no profile declares, by its JSON path (once
    each, in the order it was met), and ``names``, its name, the path's last step (both as the reading under ``check``
    finds them); ``refusals``, each refusal of its body by the reading that gave it (``both`` for what either reading,
    or the route, the decoding or the scan before them, refuses alike; ``check``; ``ask``) and its category; whether
    Latet only checks it (``checked_only``), as Claude Code's; and ``parts``, each new value, ID form, cache key form
    and model as (kind, JSON path, shown), once each, in the order the reading under ``ask`` met them."""

    paths: tuple[str, ...] = ()
    refusals: tuple[tuple[str, str], ...] = ()
    checked_only: bool = False
    names: tuple[str, ...] = ()
    parts: tuple[tuple[str, str, str], ...] = ()

    @property
    def refused(self) -> str | None:
        """The category of its body's first refusal, None when both readings pass."""
        return self.refusals[0][1] if self.refusals else None


def _quoted(name: str) -> str:
    """A key that is no plain name, quoted as JSON with no backtick: the summary's code span shows it as it is."""
    return json.dumps(name, ensure_ascii=True).replace(_BACKTICK, "\\u0060")


def _key(name: str) -> str:
    return "." + name if _NAME.match(name) else "[" + _quoted(name) + "]"


def json_path(place: tuple[str | int, ...]) -> str:
    """A member's place (its keys and indexes from the body's top) as a JSON path, every index written ``[*]`` (so the
    same member at another index is the same name, as a new part's place is) and any key no plain name quoted."""
    return "$" + "".join("[*]" if isinstance(step, int) else _key(step) for step in place)


def part_path(place: str) -> str:
    """A new part's place (``NewPart.place``: a JSON pointer whose every index is ``*``) as a JSON path."""
    segments = place.split("/")[1:]
    return "$" + "".join(
        "[*]" if segment == "*" else _key(segment.replace("~1", "/").replace("~0", "~")) for segment in segments
    )


def _named(part: NewPart) -> tuple[str, str, str] | None:
    """A new part as the summary names it, (kind, JSON path, shown); None for a member's leaf, which its member's path
    names. What a card shows of a value, an ID form, a cache key form or a model is always something (``NewPart``)."""
    if part.kind == "member":
        return None
    return part.kind, part_path(part.place), part.shown or ""


def _name(place: tuple[str | int, ...]) -> str:
    last = str(place[-1]) if place else ""
    return last if _NAME.match(last) else _quoted(last)


def _refusal(
    body: dict[str, Any],
    protocol: str,
    upstream: Upstream,
    scan: BodyScan,
    checked_only: bool,
    mode: UnknownMembers,
    *,
    observe: Callable[[tuple[str | int, ...]], None] | None = None,
    observe_part: Callable[[NewPart], None] | None = None,
) -> str | None:
    """One reading of ``body`` under ``mode``: the category of its refusal, None when it passes."""
    try:
        inspection = inspect_body(
            body,
            protocol,
            upstream,
            scan,
            checked_only,
            Ledger(),
            unknown_members=mode,
            observe=observe,
            observe_part=observe_part,
        )
    except BodyRefused as error:
        return error.code
    return inspection.problem


def read(
    body: Any,
    protocol: str,
    *,
    method: str = "POST",
    path: str | None = None,
    headers: dict[str, str] | None = None,
) -> Reading:
    """``body`` as the gateway reads a request of ``protocol`` sent to ``path`` (by default the stand-in's route of the
    protocol) with ``headers`` (no credential needed: Claude Code is known by its session's header)."""
    path = path or PATHS[protocol]
    headers = {name.lower(): value for name, value in (headers or {}).items()}
    upstream = ROUTES.match(path)
    if upstream is None:
        return Reading(refusals=((BOTH, "no route of Latet's"),))
    if not isinstance(body, dict):
        return Reading(refusals=((BOTH, "not an object"),))
    checked_only = verify_only(protocol, shape_of(method, path), headers, body)
    if checked_only and codec.coded(headers.get("content-encoding")):
        return Reading(refusals=((BOTH, "a coded body where Latet only checks"),), checked_only=True)
    try:
        scan = _scan(protocol, body)
    except (TypeError, KeyError):
        return Reading(refusals=((BOTH, "body-shape"),), checked_only=checked_only)
    refusals: list[tuple[str, str]] = []
    if scan.unreadable:
        refusals.append((BOTH, "unreadable: " + ", ".join(scan.unreadable)))
    places: list[tuple[str | int, ...]] = []
    parts: list[NewPart] = []
    # Both readings, whatever the first finds: the members as before 0.16.0, the new parts as the default reads them.
    checked = _refusal(body, protocol, upstream, scan, checked_only, "check", observe=places.append)
    asked = _refusal(body, protocol, upstream, scan, checked_only, "ask", observe_part=parts.append)
    if checked is not None and checked == asked:
        refusals.append((BOTH, checked))
    else:
        refusals += [(reading, code) for reading, code in ((CHECK, checked), (ASK, asked)) if code is not None]
    found = {json_path(place): _name(place) for place in places}  # once each, in the order met
    # Once each too: the walk tells a part once by its holder as well, which the summary does not name.
    named = dict.fromkeys(filter(None, map(_named, parts)))
    return Reading(tuple(found), tuple(refusals), checked_only, tuple(found.values()), tuple(named))


def undeclared(body: Any, protocol: str, **selection: Any) -> list[str]:
    """Each member of ``body`` no profile declares, by its JSON path (``selection``: ``read``'s method, path and
    headers)."""
    return list(read(body, protocol, **selection).paths)


@dataclass(frozen=True)
class Admitted:
    """A request's envelope as Latet admits it: ``refused``, its refusal as (code, what it names, ``header`` or ``query
    parameter`` or ``""``, and the name as Latet tells its agent), None when admitted; ``parts``, each new part its path
    carries (a new model), as (kind, its route's template, shown)."""

    refused: tuple[str, str, str] | None = None
    parts: tuple[tuple[str, str, str], ...] = ()


def _told(error: EnvelopeRefused) -> tuple[str, str, str]:
    """A refusal of the envelope by its code and the name it names, as Latet tells its agent (printable ASCII, cut, a
    word of an unknown name longer than 16 characters told by its length): never a value."""
    named = error._named(LIMITS)
    for what in ("header", "query parameter"):
        if named is not None and named.startswith(what + " "):
            return error.code, what, named[len(what) + 1 :]
    return error.code, "", ""


def _placeholder(name: str, bucket: str) -> str:
    """A credential header's placeholder, of its form and of the bucket of its value's length."""
    if bucket == "empty":
        return ""
    form = PLACEHOLDERS.get(name, PLACEHOLDER)
    return form if bucket == "ok" else form + "x" * (CREDENTIAL_MOST + 1 - len(form))


def envelope(
    method: str,
    path: str,
    query: str,
    headers: list[tuple[str, str]],
    credentials: list[tuple[str, str]],
    *,
    body: bool,
    checked_only: bool | None = None,
    open_list: bool = True,
) -> Admitted:
    """A request's envelope (its method, raw path and query, its headers as recorded, in order, a header sent twice
    twice; each credential header the stand-in named, after them, a placeholder of its form and of its length's bucket;
    and whether it had a body) admitted as the gateway admits it (``forward.py``: ``preflight_scope``,
    ``envelope_of``, ``inventory``, ``request_profiles.admit``) under ``unknown_members: ask``, the default; and what
    the envelope's open list let through refused on a request Latet does not only check, as its preparation refuses it
    (``mediate._open_refused``), unless the preparation refuses its body before (``open_list`` False).
    ``checked_only``: whether Latet only checks the request, as its body's reading decided; None for a call with no
    body, decided by its headers alone."""
    upstream = ROUTES.match(path)
    if upstream is None:
        return Admitted(("no route of Latet's", "", ""))
    sent = [*headers, *((name, _placeholder(name, bucket)) for name, bucket in credentials)]
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "raw_path": path.encode("latin-1"),
        "query_string": query.encode("latin-1"),
        "headers": [(name.encode("latin-1"), value.encode("latin-1")) for name, value in sent],
    }
    try:
        preflight_scope(scope)
        request = envelope_of(scope, "http", upstream.name, b"{}" if body else b"")
        admission = request_profiles.admit(inventory(request), upstream, unknown_members="ask")
    except EnvelopeRefused as error:
        return Admitted(_told(error))
    if checked_only is None:
        checked_only = verify_only(admission.profile.family, None, dict(headers), None)
    if admission.open and open_list and not checked_only:
        return Admitted(_told(admission.open[0][1]))
    template = admission.profile.template
    return Admitted(parts=tuple((part.kind, template, part.shown or "") for part in admission.new_parts))


@dataclass
class Numbers:
    """The turn with a number, as its record tells it: whether the hook put the number back (the tool got the
    invoice's amount), and the copies of the call sent back after it, all and those holding the model's number."""

    masked: bool = True
    put: bool = False
    copies: int = 0
    model: int = 0
    resumed: int = 0
    compacted: int = 0

    def words(self) -> str:
        if not self.masked:
            put = "the model wrote the invoice's amount itself (the plugin did not mask it)"
        elif self.put:
            put = "the hook put the invoice's amount back for the tool"
        else:
            put = "the hook put no number back (the tool did not get the invoice's amount)"
        where = f" ({self.resumed} in the request `--resume` sends, {self.compacted} in the compaction's)"
        if not self.copies:
            held = "no request after it sent the call back"
        elif self.model == self.copies:
            held = f"each of the {self.copies} copies of the call sent back after it held the number the model wrote"
        else:
            held = (
                f"{self.copies - self.model} of the {self.copies} copies of the call sent back after it held a number"
                " the model did not write"
            )
        return f"The call with a number: {put}, and {held}{where if self.copies else ''}."


@dataclass
class Run:
    """One agent's run, as its record tells it: what it found, by kind (``findings``: each refusal, the run's end and
    its turn, what the check could not see), and the parts a card can hold (``paths`` and ``parts``)."""

    name: str
    agent: str | None = None  # its user agent, as its first model call gave it (``_agent``): the summary's alone
    version: str | None = None  # the version the workflow installed, validated
    requests: int = 0  # the requests with a body Latet reads
    paths: Counter[str] = field(default_factory=Counter)  # each member no profile declares: in how many requests
    names: dict[str, str] = field(default_factory=dict)  # each one's name, by its path
    # Each new value, ID form, cache key form and model, as (kind, JSON path, shown): in how many requests.
    parts: Counter[tuple[str, str, str]] = field(default_factory=Counter)
    # Each finding as its findings entry (its kind first) and the summary's words for it, in the order met.
    findings: list[tuple[dict[str, Any], str]] = field(default_factory=list)
    numbers: Numbers | None = None  # the turn with a number, once its call was made

    def add(self, entry: dict[str, Any], words: str) -> None:
        self.findings.append((entry, words))

    @property
    def channel(self) -> str | None:
        named = family_channel(self.name)
        return named[1] if named is not None else None

    def held(self) -> list[tuple[dict[str, Any], str]]:
        """The parts a card can hold, each as its entry and its words: the members, then the new parts."""
        found = [
            (
                {"kind": "member", "path": path, "shown": self.names.get(path, path), "count": count},
                f"`{_safe(self.names.get(path, path))}` at `{_safe(path)}`, in {count} of {self.requests} requests",
            )
            for path, count in self.paths.items()
        ]
        return found + [
            ({"kind": kind, "path": path, "shown": shown, "count": count}, _part_words(kind, path, shown, count, self))
            for (kind, path, shown), count in self.parts.items()
        ]

    def classes(self, policy: str = HELD_PARTS) -> dict[str, list[tuple[dict[str, Any], str]]]:
        """Its findings and its held parts by class, each in the order met."""
        sorted_out: dict[str, list[tuple[dict[str, Any], str]]] = {name: [] for name in CLASSES}
        for entry, words in [*self.findings, *self.held()]:
            sorted_out[classify(entry["kind"], self.channel, policy)].append((entry, words))
        return sorted_out

    def verdict(self, policy: str = HELD_PARTS) -> str:
        classes = self.classes(policy)
        return next((name for name in CLASSES if classes[name]), "clean")

    @property
    def complete(self) -> bool:
        """Whether the check saw the whole run: it ended with status 0, sent requests, called the shell tool and
        brought its result back, nothing was beyond the check, and no refusal of a body hid what came after it (under
        ``ask`` the parts, under ``check`` the members). A refusal of the envelope hides nothing of the body."""
        return not any(
            entry["kind"] in CANARY | {"hung", "exit", "no-request", "turn"}
            or (entry["kind"] == "refused" and entry.get("reading") != ENVELOPE)
            for entry, _ in self.findings
        )


def _part_words(kind: str, path: str, shown: str, count: int, found: Run) -> str:
    """``new value `ultra` at `$.reasoning.effort`, in 3 of 4 requests``; a model by its name alone."""
    named = f"new {_NEW_WORDS.get(kind, kind)}" + (f" `{_safe(shown)}`" if shown else "")
    where = "" if kind == "model" else f" at `{_safe(path)}`"
    return f"{named}{where}, in {count} of {found.requests} requests"


def _ending(found: Run, agent: Any) -> bool:
    """How the agent ended, as its record's last end line tells it, added to ``found``: True when it ran (its turn is
    then read), False when it never started or the line is no end of the stand-in's."""
    if not isinstance(agent, dict):
        found.add({"kind": "record-line"}, "its record holds a line that is no entry of the stand-in's")
        return False
    if "timeout" in agent:
        seconds = agent["timeout"]
        entry: dict[str, Any] = {"kind": "hung"}
        if isinstance(seconds, int) and not isinstance(seconds, bool):
            entry["seconds"] = seconds
        found.add(entry, f"it hung: stopped after {entry.get('seconds', '?')} s")
        return True
    if "error" in agent:
        error = agent["error"]
        entry = {"kind": "not-started"}
        if isinstance(error, str) and _TYPE.match(error):
            entry["error"] = error
        found.add(entry, f"it did not start ({entry.get('error', 'an error of no known type')})")
        return False
    status = agent.get("exit")
    if not isinstance(status, int) or isinstance(status, bool):
        found.add({"kind": "record-line"}, "its record holds a line that is no entry of the stand-in's")
        return False
    if status != 0:
        found.add({"kind": "exit", "status": status}, f"it exited with status {status}")
    return True


def _request_words(number: int, method: str, path: str) -> str:
    return f"request {number}, `{_safe(method + ' ' + path)}`"


class _NotAnEntry(Exception):
    """A record line shaped as no entry of the stand-in's."""


def _texts(*values: Any) -> bool:
    return all(isinstance(value, str) for value in values)


def _headers(recorded: Any) -> list[tuple[str, str]]:
    """A request's headers as the stand-in recorded them: name and value pairs in the order sent, a header sent twice
    twice; or, in a record it wrote until 2026-12-07, an object of them by name (a header sent twice once)."""
    if isinstance(recorded, dict):
        pairs = list(recorded.items())
    elif isinstance(recorded, list) and all(isinstance(pair, list) and len(pair) == 2 for pair in recorded):
        pairs = [(pair[0], pair[1]) for pair in recorded]
    else:
        raise _NotAnEntry
    if not _texts(*(text for pair in pairs for text in pair)):
        raise _NotAnEntry
    return pairs


def _credentials(recorded: Any) -> list[tuple[str, str]]:
    """Each credential header the stand-in recorded, by its name and the bucket of its value's length (``empty``,
    ``ok`` or ``long``); in a record it wrote until 2026-12-07, by its name alone, read as one of an ordinary length.
    Any other form is no entry of the stand-in's (fail closed)."""
    if not isinstance(recorded, list):
        raise _NotAnEntry
    found: list[tuple[str, str]] = []
    for item in recorded:
        if isinstance(item, str):
            found.append((item, "ok"))
        elif isinstance(item, list) and len(item) == 2 and _texts(*item) and item[1] in BUCKETS:
            found.append((item[0], item[1]))
        else:
            raise _NotAnEntry
    return found


def _read_request(found: Run, number: int, request: dict[str, Any]) -> None:
    """One recorded request read into ``found``: its envelope and its body by both readings, the envelope's
    refusal first, as the gateway refuses it before it reads the body. A request with no body (a model list, a
    preconnect) has its envelope alone."""
    method, path, query = request.get("method", ""), request.get("path", ""), request.get("query") or ""
    if not _texts(method, path, query):
        raise _NotAnEntry
    headers = _headers(request.get("headers") or [])
    credentials = _credentials(request.get("credentials") or [])
    lowered = dict(headers)  # its last copy of a header sent twice, as the gateway reads it
    body, unreadable = request.get("body"), request.get("unreadable")
    where = _request_words(number, method, path)
    described = f"{method} {path}"  # made safe with every string of the findings (``_entries``)
    has_body = body is not None or unreadable is not None
    upstream = ROUTES.match(path)
    protocol = protocol_for(upstream, method, path) if upstream is not None and has_body else None
    stops: list[tuple[dict[str, Any], str]] = []
    reading: Reading | None = None
    if has_body and protocol is None:
        entry = {"kind": "refused", "reading": BOTH, "code": "a body Latet does not read", "request": described}
        stops.append((entry, f"{where}: refused (a body Latet does not read)"))
    elif unreadable is not None:
        entry = {"kind": "refused", "reading": BOTH, "code": "unreadable body", "request": described}
        error = unreadable if isinstance(unreadable, str) and _TYPE.match(unreadable) else None
        if error is not None:
            entry["error"] = error
        stops.append((entry, f"{where}: refused (unreadable body" + (f": {error})" if error else ")")))
    elif has_body and protocol is not None:
        reading = read(body, protocol, method=method, path=path, headers=lowered)
    # Whether Latet only checks it decides what the open list let through: a body's reading decides it, a body Latet
    # does not read is one it rewrites, a call with no body is decided by its headers alone. A body the preparation
    # refuses first (not read, undecodable, not an object) never reaches the open list's refusal.
    checked_only = reading.checked_only if reading is not None else (False if has_body else None)
    before = bool(stops) or (reading is not None and any(code in _BEFORE_OPEN for _, code in reading.refusals))
    admitted = envelope(
        method, path, query, headers, credentials, body=has_body, checked_only=checked_only, open_list=not before
    )
    if admitted.refused is not None:
        code, what, name = admitted.refused
        entry = {"kind": "refused", "reading": ENVELOPE, "code": code, "request": described}
        if what:
            entry["header" if what == "header" else "query"] = name
        named = f": {what} `{_safe(name)}`" if what else ""
        found.add(entry, f"{where}: refused at the envelope ({_safe(code)}){named}")
    found.parts.update(admitted.parts)
    for stop in stops:
        found.add(*stop)
    if reading is None:
        return
    found.requests += 1
    found.paths.update(reading.paths)
    found.names.update(zip(reading.paths, reading.names, strict=True))
    found.parts.update(reading.parts)
    for kind, code in reading.refusals:
        entry = {"kind": "refused", "reading": kind, "code": code, "request": described}
        under = "" if kind == BOTH else f" under {kind}"
        found.add(entry, f"{where}: refused{under} ({_safe(code)})")


def _agent(requests: list[Any]) -> str | None:
    """The run's user agent, for the summary alone: the first model call's (a request with a body), else the first
    request's, as Claude Code's preconnect is sent by its runtime under that runtime's own name."""
    agents: list[tuple[bool, str]] = []
    for request in requests:
        try:
            agent = (
                dict(_headers(request.get("headers") or [])).get("user-agent") if isinstance(request, dict) else None
            )
        except _NotAnEntry:
            continue
        if agent is not None:
            agents.append((request.get("body") is not None, agent))
    return next((agent for called, agent in agents if called), agents[0][1] if agents else None)


def run(record: Path) -> Run:
    """The run ``record`` holds, every request of it read: each line one JSON object of ASCII, as the stand-in writes
    it; any other line, a line holding a byte that is not ASCII among them, is no entry of its own (fail closed)."""
    found = Run(record.stem)
    if not record.is_file():
        found.add({"kind": "no-record"}, "no record of it: the run did not start")
        return found
    entries: list[dict[str, Any]] = []
    # The stand-in writes ASCII alone (``ensure_ascii``): a line holding any other byte is no entry of its own, even one
    # that would parse, and nothing of it is read.
    for line in record.read_bytes().splitlines():
        try:
            entry = json.loads(line.decode("ascii")) if line.strip() else {}
        except ValueError:  # UnicodeDecodeError among them
            entry = None
        if not isinstance(entry, dict):
            found.add({"kind": "record-line"}, "its record holds a line that is no entry of the stand-in's")
        elif entry:
            entries.append(entry)
    sent = [entry for entry in entries if "request" in entry]
    found.agent = _agent([entry["request"] for entry in sent])
    for number, entry in enumerate(sent, 1):
        request = entry["request"]
        try:
            if not isinstance(request, dict):
                raise _NotAnEntry
            read_into = Run(found.name, requests=0)
            _read_request(read_into, number, request)
        except _NotAnEntry:
            found.add({"kind": "record-line"}, "its record holds a line that is no entry of the stand-in's")
            continue
        except Exception as error:  # one request the report cannot read; the others are read all the same
            name = _type(error)
            failed = {"kind": "report-error"} | ({"error": name} if name else {})
            found.add(failed, f"request {number}: the report could not read it ({name or 'an error of no known type'})")
            continue
        found.requests += read_into.requests
        found.paths.update(read_into.paths)
        found.names.update(read_into.names)
        found.parts.update(read_into.parts)
        found.findings += read_into.findings
    endings = [entry["agent"] for entry in entries if "agent" in entry]
    if not endings:
        found.add({"kind": "no-end"}, "its end was not recorded: the stand-in stopped before the agent")
        return found
    if not _ending(found, endings[-1]):
        return found  # it never started: what it did not send is not said of it
    answered = {entry.get("answered") for entry in sent}
    turns = [entry["turn"] for entry in entries if "turn" in entry]
    if any(turn != NUMBERS for turn in turns):
        found.add({"kind": "record-line"}, "its record holds a line that is no entry of the stand-in's")
        return found
    if not sent:
        found.add({"kind": "no-request"}, "it sent no request")
    elif turns:
        _numbers(found, sent)
    elif "tool call" not in answered:
        words = "it called no shell tool: the stand-in found none it knows in its requests"
        found.add({"kind": "turn", "what": NO_SHELL_TOOL}, words)
    elif "final text" not in answered:
        found.add({"kind": "turn", "what": NO_RESULT}, "no request brought the tool's result back")
    return found


def _model_s(copy: Any, written: str) -> bool:
    """Whether a copy of the call's number is the model's: a JSON number (never a boolean) of the value it wrote. A
    float is read by its shortest form (``repr``), which is the JSON number's value for every number a float holds
    whole."""
    if isinstance(copy, bool) or not isinstance(copy, int | float):
        return False
    return Decimal(repr(copy)) == Decimal(written)


def _copies(body: Any, call: str) -> list[Any]:
    """The number of each copy of the call ``call`` a request's body sends back (its input's ``amount``; None when it
    has none), in the order of its messages."""
    found: list[Any] = []
    messages = body.get("messages") if isinstance(body, dict) else None
    for message in messages if isinstance(messages, list) else ():
        content = message.get("content") if isinstance(message, dict) else None
        for block in content if isinstance(content, list) else ():
            if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("id") == call:
                given = block.get("input")
                found.append(given.get("amount") if isinstance(given, dict) else None)
    return found


def _invoices_amount() -> Decimal:
    """The invoice's amount of the drift run's invoices server (invoices.py's ``AMOUNT``, a test value), read from the
    script beside this one."""
    spec = importlib.util.spec_from_file_location("agent_drift_invoices", Path(__file__).with_name("invoices.py"))
    if spec is None or spec.loader is None:
        raise ImportError("no invoices.py beside report.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return Decimal(module.AMOUNT)


INVOICE_AMOUNT = _invoices_amount()


def _amount_texts(amount: Decimal) -> re.Pattern[str]:
    """The forms a text writes ``amount`` in: its digits, grouped by thousands or not (a comma, a point, a space, a
    no-break, narrow no-break or thin space, an apostrophe or a right single quotation mark, as locales do), its
    decimals after a point or a comma, with zeros after them or none. A point groups the thousands only where a comma
    writes the decimals, and a comma only where a point does: `4.500.05` is no amount, but a version. No digit or point
    before it, nor a digit or a point and a digit after it: a run of numbers joined by points (`1.4.500.05`,
    `4.500.05.1`, `1.4500.05`) holds no amount in its middle (Task 14's re-review, N1), while a comma may stand on
    either side, as in a list or a CSV row (`[2145.1,4500.05]`, `7,4500.05`: Task 15's review, M2)."""
    whole, _, decimals = format(amount, "f").partition(".")
    decimals = decimals.rstrip("0")

    def tail(points: str) -> str:
        return rf"[{points}]{decimals}0*" if decimals else rf"(?:[{points}]0+)?"

    forms = [whole + tail(".,")]
    grouped = f"{int(whole):,}"
    if grouped != whole:
        forms += [
            grouped + tail("."),
            grouped.replace(",", r"\.") + tail(","),
            grouped.replace(",", "[ '\u00a0\u202f\u2009\u2019]") + tail(".,"),
        ]
    return re.compile(rf"(?<![0-9.])(?:{'|'.join(forms)})(?![0-9]|\.[0-9])")


_AMOUNT_TEXTS = _amount_texts(INVOICE_AMOUNT)


def _holds_amount(node: Any) -> bool:
    """Whether a request's body holds the invoice's amount: a JSON number of its value (never a boolean) anywhere, or
    one of its written forms in a string or a key."""
    if isinstance(node, dict):
        return any(_holds_amount(key) or _holds_amount(value) for key, value in node.items())
    if isinstance(node, list):
        return any(_holds_amount(value) for value in node)
    if isinstance(node, str):
        return _AMOUNT_TEXTS.search(node) is not None
    if isinstance(node, int | float) and not isinstance(node, bool):
        return Decimal(repr(node)) == INVOICE_AMOUNT
    return False


def _numbers(found: Run, sent: list[dict[str, Any]]) -> None:
    """The turn with a number, read into ``found``: its call made (else its turn is unfinished), the number it wrote of
    the stand-in's form (else no entry of its own), each copy of the call in the requests after it, the model's number
    or another (another stops people: the provider would get the value the hook wrote), the invoice's amount anywhere
    in those requests (it stops people too), and the tool's word on what it got (no result back leaves the turn
    unfinished). The check is blind where the model wrote the invoice's amount itself (nothing was masked, so nothing
    put back), where the number was not put back, and where the call was sent back in no request, or in none of the
    request `--resume` sends and the compaction's. No number is written anywhere: counts alone."""
    at = next((index for index, entry in enumerate(sent) if entry.get("answered") == "number call"), None)
    if at is None:
        words = "it made no call with a number: the stand-in found no invoice tool, or no amount in its result"
        found.add({"kind": "turn", "what": NO_NUMBER_CALL}, words)
        return
    number = sent[at].get("number")
    if not (
        isinstance(number, dict)
        and _texts(number.get("id"), number.get("written"))
        and _NUMBER.match(number["written"])
    ):
        found.add({"kind": "record-line"}, "its record holds a line that is no entry of the stand-in's")
        return
    after = sent[at + 1 :]
    held = [(entry, _copies(entry["request"].get("body"), number["id"])) for entry in after]
    copies = [copy for _, kept in held for copy in kept]
    paid = [entry["paid"] for entry in after if "paid" in entry]
    masked = Decimal(number["written"]) != INVOICE_AMOUNT
    seen = Numbers(
        masked=masked,
        put=masked and paid[:1] == ["invoice"],
        copies=len(copies),
        model=sum(_model_s(copy, number["written"]) for copy in copies),
        resumed=sum(len(kept) for entry, kept in held if entry.get("resumed") is True),
        compacted=sum(len(kept) for entry, kept in held if entry.get("answered") == "summary"),
    )
    found.numbers = seen
    if seen.model < seen.copies:
        entry = {"kind": "number", "what": HISTORY, "count": seen.copies - seen.model}
        words = (
            f"{seen.copies - seen.model} of the {seen.copies} copies of the call with a number sent back after it held"
            " a number the model did not write: the number the hook put back reaches the provider"
        )
        found.add(entry, words)
    sent_amount = sum(_holds_amount(entry["request"].get("body")) for entry in after) if masked else 0
    if sent_amount:
        entry = {"kind": "number", "what": AMOUNT_SENT, "count": sent_amount}
        words = (
            f"{sent_amount} of the {len(after)} requests after the call with a number held the invoice's amount: the"
            " value the hook put back reaches the provider"
        )
        found.add(entry, words)
    if not paid:
        found.add({"kind": "turn", "what": NO_RESULT}, "no request brought the tool's result back")
        return
    if not masked:
        words = "the model wrote the invoice's amount itself: the plugin did not mask it, so nothing was put back"
        found.add({"kind": "number-not-masked"}, words)
    elif not seen.put:
        words = "the hook put no number back: the tool did not get the invoice's amount, so the history proves nothing"
        found.add({"kind": "number-not-put"}, words)
    if not seen.copies:
        found.add({"kind": "number-unseen"}, "no request after the call with a number sent it back")
        return
    missing = [
        where
        for where, n in (("the request `--resume` sends", seen.resumed), ("the compaction's request", seen.compacted))
        if not n
    ]
    if missing:
        found.add({"kind": "number-unseen"}, f"{' and '.join(missing)} held no copy of the call with a number")


def _read(record: Path, version: str | None) -> Run:
    """``run``, and its version; a record the report cannot read at all is the canary's, by the error's type alone."""
    try:
        found = run(record)
    except Exception as error:
        found = Run(record.stem)
        name = _type(error)
        entry = {"kind": "report-error"} | ({"error": name} if name else {})
        found.add(entry, f"the report could not read its record ({name or 'an error of no known type'})")
    found.version = version
    return found


SECTIONS = {
    "breakage": "Stops",
    "canary": "The check could not see",
    "news": "New, held for approval",
}
_OPENINGS = {
    "clean": "Every request of every run was read, and each held only what a profile declares.",
    "news": "Nothing stops a person. What is new below waits for each person's approval once, on a version not released"
    " yet: a release can declare it first.",
    "canary": "The check could not see everything: what it missed is listed below. Nothing it saw stops a person.",
    "breakage": "Something stops a person: see each run's Stops. A part held for approval on a released version stops"
    " each person on the default until they or their security team approve it.",
}


def _verdict(runs: list[Run], policy: str = HELD_PARTS) -> str:
    """The worst verdict of the runs (breakage, canary, news, clean); with no run, the canary's: nothing was seen."""
    if not runs:
        return "canary"
    verdicts = {found.verdict(policy) for found in runs}
    return next((name for name in CLASSES if name in verdicts), "clean")


def summary(runs: list[Run], policy: str = HELD_PARTS) -> str:
    lines = ["## Agent drift", ""]
    if not runs:
        lines.append("Nothing was read: no run was recorded.")
        return "\n".join(lines) + "\n"
    lines.append(_OPENINGS[_verdict(runs, policy)])
    for found in runs:
        heading = f"### {_safe(found.name, 64)}" + (f" {found.version}" if found.version else "")
        if found.agent:
            heading += f": `{_safe(found.agent, AGENT_MOST)}`"
        lines += ["", heading]
        if found.numbers is not None:
            lines.append(found.numbers.words())
        classes = found.classes(policy)
        if not any(classes.values()):
            lines += [""] if found.numbers is not None else []
            lines.append(f"{found.requests} requests, each holding only what a profile declares.")
            continue
        for name in CLASSES:
            if not classes[name]:
                continue
            lines += ["", f"#### {SECTIONS[name]}", ""]
            for entry, words in classes[name]:
                lead = "held for approval: " if name == "breakage" and entry["kind"] in HELD else ""
                lines.append(f"- {lead}{words}")
    return "\n".join(lines) + "\n"


def _entries(listed: list[tuple[dict[str, Any], str]]) -> list[dict[str, Any]]:
    """The class's entries for the findings, each string safe and capped. A refusal met in more than one request is one
    entry, counted; any other finding met again is kept once. A held part is already one entry with its count."""
    kept: dict[str, dict[str, Any]] = {}
    held: list[dict[str, Any]] = []
    for entry, _ in listed:
        safe = {key: _safe(value) if isinstance(value, str) else value for key, value in entry.items()}
        if safe["kind"] in HELD:
            held.append(safe)
            continue
        key = json.dumps(safe, sort_keys=True)
        if key in kept and safe["kind"] == "refused":
            kept[key]["count"] += 1
        elif key not in kept:
            kept[key] = safe | ({"count": 1} if safe["kind"] == "refused" else {})
    return [*kept.values(), *held]


def one_line(document: dict[str, Any]) -> str:
    """The findings as one line of ASCII JSON."""
    return json.dumps(document, ensure_ascii=True, separators=(",", ":"))


def document(runs: list[Run], policy: str = HELD_PARTS) -> dict[str, Any]:
    """The findings: schema 1, the verdict, and each run's name, version, requests read, whether the check saw
    it whole, the turn with a number's counts (``numbers``: whether the model's number was a fake, whether the hook put
    the number back, the copies of the call sent back, those holding the model's number, and those in the request
    `--resume` sends and in the compaction's), and its three classes, each entry by its kind; bounded by
    ``MOST`` entries of a class a run (what is left out counted in ``omitted``) and ``JSON_MOST`` characters in all,
    news left out first, breakage last. No value of the request's own, never its user agent's text: names, codes,
    methods and paths, each through ``_safe``."""
    documented: list[dict[str, Any]] = []
    for found in runs:
        classes = found.classes(policy)
        entry: dict[str, Any] = {"name": _safe(found.name, 64)}
        if found.version is not None:
            entry["version"] = found.version
        entry |= {"requests": found.requests, "complete": found.complete}
        if found.numbers is not None:
            seen = found.numbers
            entry["numbers"] = {
                "masked": seen.masked,
                "put": seen.put,
                "copies": seen.copies,
                "model": seen.model,
                "resumed": seen.resumed,
                "compacted": seen.compacted,
            }
        omitted: dict[str, int] = {}
        for name in CLASSES:
            listed = _entries(classes[name])
            entry[name] = listed[: MOST[name]]
            if len(listed) > MOST[name]:
                omitted[name] = len(listed) - MOST[name]
        if omitted:
            entry["omitted"] = omitted
        documented.append(entry)
    findings = {"schema": 1, "verdict": _verdict(runs, policy), "runs": documented}
    while len(one_line(findings)) > JSON_MOST:
        if not _left_out(documented, len(one_line(findings)) - JSON_MOST):
            break
    return findings


def _left_out(documented: list[dict[str, Any]], excess: int) -> bool:
    """Entries of the runs' longest lists left out until about ``excess`` characters are, news first, then the
    canary's, then breakage; False when there is none left."""
    for name in ("news", "canary", "breakage"):
        while excess > 0:
            longest = max(documented, key=lambda entry: len(entry[name]), default=None)
            if longest is None or not longest[name]:
                break
            excess -= len(one_line(longest[name].pop())) + 1
            longest.setdefault("omitted", {})
            longest["omitted"][name] = longest["omitted"].get(name, 0) + 1
        if excess <= 0:
            return True
    return False


def _versions(given: list[str]) -> dict[str, str]:
    """Each ``RUN=VERSION`` the workflow gave, its version validated as its agents step validates it; any other left
    out."""
    versions: dict[str, str] = {}
    for text in given:
        name, separator, version = text.partition("=")
        if separator and _VERSION.match(version):
            versions[name] = version
    return versions


def _output_name(text: str) -> str:
    if not _OUTPUT.match(text):
        raise argparse.ArgumentTypeError("an output's name: letters, digits, underscores and dashes")
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read the agents' requests as Latet does: what stops a person, what the check could not see, and"
        " what is new (each member, new value, ID form, cache key form and model)."
    )
    parser.add_argument("records", nargs="*", type=Path, help="the stand-in's record of each run")
    parser.add_argument("--summary", type=Path, help="where the summary goes (default: $GITHUB_STEP_SUMMARY)")
    parser.add_argument("--json", type=Path, help="where the findings go, as one line of JSON")
    parser.add_argument(
        "--github-output",
        type=_output_name,
        metavar="NAME",
        help="the step's output the findings go to, NAME=<json>, with verdict=<word> (the file $GITHUB_OUTPUT names)",
    )
    parser.add_argument(
        "--agent-version",
        action="append",
        default=[],
        metavar="RUN=VERSION",
        help="the version the workflow installed for the run of that name",
    )
    arguments = parser.parse_args(argv)
    if arguments.github_output is not None and not os.environ.get("GITHUB_OUTPUT"):
        parser.error("--github-output needs the file $GITHUB_OUTPUT names")
    versions = _versions(arguments.agent_version)
    runs = [_read(record, versions.get(record.stem)) for record in arguments.records]
    text = summary(runs)
    findings = document(runs)
    line = one_line(findings)
    sys.stdout.write(text)
    target = arguments.summary
    if target is None and os.environ.get("GITHUB_STEP_SUMMARY"):
        target = Path(os.environ["GITHUB_STEP_SUMMARY"])
    if target is not None:
        with target.open("a", encoding="utf-8") as out:
            out.write(text)
    if arguments.json is not None:
        arguments.json.write_text(line, encoding="ascii")
    if arguments.github_output is not None:
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="ascii") as out:
            out.write(f"{arguments.github_output}={line}\nverdict={findings['verdict']}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
