"""A new part: what a request carries that Latet does not know yet, and the grammars that say what can be one
(``notes/unknown-values-design.md`` §1, "What is a new value", and §3, "What it shows for each part").

A new part is a member no profile declares, a control value outside its member's list, an id or a cache key outside
the providers' and agents' forms with a shape Latet can name, or a model outside the vocabulary in a family Latet
reads. The walk and the envelope report each as a ``NewPart``; it is read with every detector and then, by the mode,
passed, blocked until someone approves it, or refused. This module only names them: pure functions and compiled
patterns, no I/O. What stays closed in every mode is never a new part here: an id with the prefix of a stored
resource, an account's model (``ft:``, an ARN, a project's path), a new model family or vendor."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from latet.gateway.model_ids import BEDROCK_GEOGRAPHIES
from latet.gateway.new_members import _RESOURCE_ID

PartKind = Literal["member", "value", "id", "cache-key", "model"]
# A leaf's JSON kind; an empty object or array is a leaf of its own (Ruling R15), so that a member that is or holds one
# is a part where it is, and a key added in it later is a new part.
Leaf = Literal["string", "number", "boolean", "null", "object", "array"]


@dataclass(frozen=True, slots=True, repr=False)
class NewPart:
    """One new part of a request. ``place``: its canonical pointer (``canonical_place``); ``holder``: the nearest
    holding item's ``"<item type>:<role>"``, or ``""``; ``shown``: what a card may show of it (a word-like value, an
    id's or a cache key's shape, a model's name), None when nothing can be shown; ``length``: the value's characters
    (``shown_value``); ``rule``: the closed rule it is outside of (``"responses.reasoning.effort"``, ``"member"``).

    Its place, holder and what is shown are the client's text (a member's name, a value): its repr, and so its str,
    names only its kind, leaf, length and rule, Latet's own words, so that a log line, an exception's message or a
    traceback that formats a part never carries them (R-79)."""

    kind: PartKind
    place: str
    holder: str
    leaf: Leaf
    shown: str | None
    length: int
    rule: str

    def key(self) -> tuple[str, str, str, str, str]:
        """The same part, wherever and however often it is met: its kind, place, holder, leaf and what is shown."""
        return (self.kind, self.place, self.holder, self.leaf, self.shown or "")

    def __repr__(self) -> str:
        return f"NewPart(kind={self.kind!r}, leaf={self.leaf!r}, length={self.length}, rule={self.rule!r})"


# Lowercase words and numbers joined by -, _, . or :, no number of more than 8 digits, 64 characters at most: what a
# card shows as it was sent (§3). Anything else is shown by its kind and length alone.
_WORD_LIKE = re.compile(r"[a-z0-9]+(?:[-_.:][a-z0-9]+)*")
_LONG_DIGITS = re.compile(r"[0-9]{9}")
WORD_CHARS = 64


def word_like(value: str) -> bool:
    """Whether a value is shown on a card as it is."""
    return len(value) <= WORD_CHARS and _WORD_LIKE.fullmatch(value) is not None and not _LONG_DIGITS.search(value)


# The prefixes of stored resources' ids and of their neighbours: an id with one is never a shape, so that an approved
# shape never admits a resource the provider looks up. Separate from new_members._RESOURCE_ID, which leaves common
# words out, and read whatever the separator (file- and file_ alike).
DENIED_PREFIXES = frozenset(
    {
        # The design's list (§1): OpenAI's files, conversations, responses, containers and their files, vector stores
        # and their batches, assistants, prompts, fine-tuning jobs, uploads, threads, runs and their steps, batches
        # and stored chat completions; Anthropic's message batches, files, skills and containers.
        "file", "conv", "resp", "cntr", "cfile", "vsfb", "asst", "pmpt", "msgbatch", "ftjob", "upload", "skill",
        "container", "vs", "thread", "run", "batch", "step", "chatcmpl",
        # OpenAI's API reference: an upload's parts (part_), fine-tuning's events (ftevent-) and checkpoints
        # (ftckpt_), evals, their runs and output items (eval_, evalrun_, outputitem_), videos (video_), and the
        # administration's organizations, projects, users, invites, API keys and certificates (org, proj, user,
        # invite, key, cert); ChatKit's sessions and threads (cksess_, cthr_) and Agent Builder's workflows (wf_).
        "part", "ftevent", "ftckpt", "eval", "evalrun", "outputitem", "video", "org", "proj", "user", "invite", "key",
        "cert", "cksess", "cthr", "wf",
        # The openai package's documented forms (3.35.1): Realtime's sessions and client secrets (sess_, ek_), SIP's
        # calls and sessions (rtc_, live_), custom voices and their consents (voice_, cons_), the administration's
        # groups (group_).
        "sess", "ek", "rtc", "live", "voice", "cons", "group",
        # The anthropic package's documented forms (1.15.0): sessions and their threads (sesn_, sthr_), environments
        # and their work (env_, work_, session_), vaults, which hold stored credentials (vlt_), memory stores,
        # memories and their versions (memstore_, mem_, memver_), deployment runs (drun_), dreams (drm_), outcomes
        # (outc_), tunnels and their certificates (tnl_, tcrt_), telemetry destinations (tdst_), user profiles
        # (uprof_), plugins, their versions and marketplaces (plugin_, pluginver_, marketplace_), the organization's
        # workspaces, users, API keys, service accounts, RBAC groups, external keys, spend limits, rate-limit groups
        # and federation's rules and issuers (org_, wrkspc_, user_, apikey_, svac_, rbac_, ekey_, spl_, rlg_, fdrl_,
        # fdis_). And, from Anthropic's API reference rather than the package, Managed Agents' agents (agent_).
        "sesn", "sthr", "env", "work", "session", "vlt", "memstore", "mem", "memver", "drun", "drm", "outc", "tnl",
        "tcrt", "tdst", "uprof", "plugin", "pluginver", "marketplace", "wrkspc", "apikey", "svac", "rbac", "ekey",
        "spl", "rlg", "fdrl", "fdis", "agent",
        # Google's custom voices (google-genai 2.31.0: voices/voice_..., and the key voicekey_... for one kept by the
        # client); OpenRouter's generations (gen-, looked up by GET /api/v1/generation). Google's other stored
        # resources are named as collection/id paths (files/, cachedContents/, batches/, corpora/, tunedModels/), and
        # an ARN or an ft: model holds a colon: none of them can be a shape.
        "voicekey", "gen",
    }
)  # fmt: skip

# A prefix of lowercase letters, _ or -, then a tail of one class (§1, review m-2). The tail's class is read most
# specific first: a UUID, then lowercase hex, then letters and digits.
_PREFIXED = re.compile(r"([a-z]{1,16})([_-])([0-9A-Za-z-]{8,128})")
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_HEX = re.compile(r"[0-9a-f]{8,128}")
_ALNUM = re.compile(r"[A-Za-z0-9]{8,128}")
_ID_CHARS = 16 + 1 + 128


def _tail(tail: str) -> str | None:
    if _UUID.fullmatch(tail):
        return "uuid"
    if _HEX.fullmatch(tail):
        return f"hex:{len(tail)}"
    if _ALNUM.fullmatch(tail):
        return f"alnum:{len(tail)}"
    return None


def id_shape(value: str, *, bare: bool = False) -> str | None:
    """The shape of an id or a cache key outside the known forms (``at_<uuid>``, ``ctc_<hex:32>``, ``x-<alnum:24>``):
    what an approval names, never one id. None for a value with no such shape, a prefix in ``DENIED_PREFIXES``, or a
    stored resource's id as new_members reads one. ``bare`` (a cache key): a tail alone is a shape too (``<uuid>``)."""
    if len(value) > _ID_CHARS or _RESOURCE_ID.search(value):
        return None
    found = _PREFIXED.fullmatch(value)
    if found is not None:
        prefix, separator, tail = found.groups()
        if prefix in DENIED_PREFIXES:
            return None
        kind = _tail(tail)
        if kind is not None:
            return f"{prefix}{separator}<{kind}>"
    if bare:
        kind = _tail(value)
        if kind is not None:
            return f"<{kind}>"
    return None


# A new model's name (§1, review I-8): words and numbers of [a-z0-9], at most 12 characters each and no number of more
# than 8 digits, joined by - or .; at most 6 of them holding a letter, 64 characters at most. No colon, so no ft: model,
# ARN or variant; no slash, so no path.
_MODEL_NAME = re.compile(r"[a-z0-9]{1,12}(?:[-.][a-z0-9]{1,12})*")
_MODEL_PARTS = re.compile(r"[-.]")
_LETTER = re.compile(r"[a-z]")
MODEL_CHARS = 64
MODEL_WORDS = 6
# The families the vocabulary reads (model_ids): OpenAI's gpt-, its o-series and codex; Claude's claude-; Gemini's
# gemini-. OpenRouter's vendors are model_ids' three, each with its own family. Another family or vendor (chatgpt-,
# text-embedding-, mistral, gemma) is never a new model: it needs a release, or an exact request_resources row.
_OPENAI = re.compile(r"gpt-|o[0-9]+(?![a-z0-9])|codex(?![a-z0-9])")
_CLAUDE = re.compile(r"claude-")
_GEMINI = re.compile(r"gemini-")
_VENDORS = {"openai": _OPENAI, "anthropic": _CLAUDE, "google": _GEMINI}


def _named(family: re.Pattern[str], name: str) -> bool:
    if len(name) > MODEL_CHARS or not family.match(name) or not _MODEL_NAME.fullmatch(name):
        return False
    return (
        not _LONG_DIGITS.search(name)
        and sum(1 for token in _MODEL_PARTS.split(name) if _LETTER.search(token)) <= MODEL_WORDS
    )


def new_model(protocol: str, family: str, value: str) -> bool:
    """Whether a body's model the vocabulary does not hold is a new model: a name of the family its protocol reads
    (model_ids.body_model's choice: Gemini's on the Gemini destination, Claude's on Anthropic's protocol, OpenAI's
    otherwise), on OpenRouter after one of its vendors with that vendor's own family (``google/gemini-...``)."""
    if len(value) > MODEL_CHARS or _RESOURCE_ID.search(value):
        return False
    if family == "openrouter":
        vendor, slash, name = value.partition("/")
        grammar = _VENDORS.get(vendor)
        return bool(slash) and grammar is not None and _named(grammar, name)
    if family == "gemini" or protocol == "gemini":
        return _named(_GEMINI, value)
    if protocol == "anthropic":
        return _named(_CLAUDE, value)
    return _named(_OPENAI, value)


# The wrappers a path's model is in (model_ids.path_model's kinds), each in the forms the vocabulary's own grammar
# reads: Bedrock's InvokeModel id after a geography of model_ids.BEDROCK_GEOGRAPHIES, with or without its version
# (-v1:0, -v1, or none, as the newer ids are) and a provisioned context (:28k); Vertex's with or without its snapshot.
# The name inside is read as a body's is. A Bedrock inference profile is never a new model.
_BEDROCK = re.compile(
    rf"(?:(?:{'|'.join(map(re.escape, BEDROCK_GEOGRAPHIES))})\.)?anthropic\.(claude-[a-z0-9.-]{{1,64}}?)"
    r"(?:-v[0-9]{1,2}(?::[0-9]{1,2})?)?(?::[0-9]{1,3}k)?"
)
_VERTEX = re.compile(r"(claude-[a-z0-9.-]{1,64})(?:@[0-9]{8})?")
_PATH_CHARS = 128


def _wrapped(wrapper: re.Pattern[str]) -> Callable[[str], bool]:
    def inside(value: str) -> bool:
        found = wrapper.fullmatch(value)
        return found is not None and _named(_CLAUDE, found.group(1))

    return inside


_PATH_MODELS: dict[str, Callable[[str], bool]] = {
    "google": lambda value: _named(_GEMINI, value),
    "anthropic": lambda value: _named(_CLAUDE, value),
    "openai": lambda value: _named(_OPENAI, value),
    "bedrock": _wrapped(_BEDROCK),
    "vertex": _wrapped(_VERTEX),
    "bedrock-profile": lambda _value: False,
}


def new_path_model(kind: str, value: str) -> bool:
    """Whether a path's model ``path_model`` does not hold is a new model, inside its kind's wrapper: ``google``
    (Gemini on either API), ``anthropic`` or ``openai`` (as a body's), ``bedrock`` and ``vertex`` (Claude), never
    ``bedrock-profile``."""
    grammar = _PATH_MODELS[kind]
    return len(value) <= _PATH_CHARS and not _RESOURCE_ID.search(value) and grammar(value)


def canonical_place(path: Sequence[str | int], *, frame: bool = False) -> str:
    """A part's place as a JSON pointer (RFC 6901: ``~`` as ``~0``, ``/`` as ``~1``), each array index as ``*``;
    ``frame``: a WebSocket frame's leading ``response`` folded, so that a frame's place is its body's."""
    segments = list(path)
    if frame and segments and segments[0] == "response":
        segments = segments[1:]
    return "".join(
        "/" + ("*" if isinstance(segment, int) else segment.replace("~", "~0").replace("/", "~1"))
        for segment in segments
    )


def shown_value(value: object) -> tuple[str | None, int]:
    """What a card shows of a leaf, and its length: a word-like string as itself; any other string by its characters
    alone; a number, a boolean, a null, an empty object or an empty array by its length as JSON writes it, never
    itself."""
    if isinstance(value, str):
        return (value if word_like(value) else None), len(value)
    if value is None or isinstance(value, bool | int | float) or (isinstance(value, dict | list) and not value):
        return None, len(json.dumps(value))
    raise TypeError("not a leaf")


def waiting(mode: str, parts: Sequence[NewPart]) -> tuple[NewPart, ...]:
    """The parts of a request that wait for a person's approval under ``mode``, the way it read what Latet does not
    know yet (``unknown_members``, design §2): under ``ask`` each of them; under ``check`` a new model alone, which asks
    there too (review I-8a), every other part having passed read by the new rule; under ``refuse`` none, each refused as
    it is read. Each was read with every detector before it is counted here, a finding refusing its request first."""
    if mode == "ask":
        return tuple(parts)
    if mode == "check":
        return tuple(part for part in parts if part.kind == "model")
    return ()
