"""Between the forwarder and the engine: decide pass-through / verify / rewrite for each request,
mask request bodies, and build the response transform that restores originals."""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import copy
import hashlib
import hmac
import json
import logging
import re
import sys
import threading
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import InitVar, dataclass, field, replace
from functools import partial
from itertools import chain
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ParamSpec, TypeVar
from urllib.parse import urlsplit

from latet.engine import document, pipeline, step, wellformed
from latet.engine.detectors.fields import shown_rule
from latet.engine.loose import DATA_NUMBER_DIGITS
from latet.engine.marks import DIGITS_SHORTEST, MarkKind, Marks, may_hold_digits
from latet.engine.masker import ExtraValue, Masker, MaskReport
from latet.engine.modules import origin
from latet.engine.pipeline import (
    LRU,
    Engine,
    ReadBefore,
    RequestScope,
    Scope,
    Session,
    ShowsAhead,
    SlotResult,
    StepRead,
    WeighedLRU,
    classes_shown,
    dump_notice,
    personal_values,
    placed_once,
    request_scope,
    shows_known,
    unread_notice,
)
from latet.engine.response_guard import safe_text
from latet.engine.review import ReviewPolicy, block_reason
from latet.engine.reviewer import Answer, Finding, Picture, Reviewer, View, readable, view_of
from latet.engine.reviewer.reviewer import CATEGORY_TYPES
from latet.engine.step import Choice
from latet.engine.types import EntityClass, Policy, Replacement, SlotKind, Span
from latet.engine.vault import MarkFailed, MaskingError
from latet.engine.verifier import Leak, NewMembersUnread, Verifier
from latet.gateway import body_selectors, outbound
from latet.gateway.approvals import APPROVED_CHANGED, Approvals, ApprovedChanged, Batch, Decision, batch_version
from latet.gateway.body_coverage import (
    M3,
    NEW_MEMBER_RULE,
    PROTECTED_LAUNCH,
    BodyFreeze,
    BodyInspection,
    BodyProof,
    BodyRefused,
    ContentEpoch,
    Ledger,
    UnknownMembers,
    declared_body_safe,
    declared_string_safe,
    freeze_body,
    inspect_body,
)
from latet.gateway.cloud import model_of, shape_of
from latet.gateway.coverage import EnvelopeRefused
from latet.gateway.frozen import FrozenText, freeze_text
from latet.gateway.image_coverage import NO_OCR, UnreadImage, inspect_image
from latet.gateway.launch_authority import RequestLaunch
from latet.gateway.lease import ExchangeLease
from latet.gateway.new_parts import NewPart, waiting
from latet.gateway.provenance import (
    _BATCH_BYTES,
    _NAME_BYTES,
    ECHO_ENTRY_BYTES,
    ECHO_RULE,
    EchoCheck,
    EchoScope,
    LocalEchoes,
    OpaqueCapture,
    Remembered,
    _AcceptedProvenance,
    _Records,
    remembered_size,
)
from latet.gateway.recorder import (
    EncodedImage,
    _Block,
    _Image,
    build_record_blocks,
    build_record_images,
    reconstruct,
    record_positions,
)
from latet.gateway.request_profiles import opaque_scope
from latet.gateway.routes import Upstream
from latet.gateway.written import Written
from latet.logline import described
from latet.protection import MODE_RANK, stricter
from latet.protocols import anthropic, codec, gemini, openai_chat, openai_responses, sse
from latet.protocols.base import (
    BodyScan,
    ImageRef,
    JsonRef,
    NumberRef,
    SlotRef,
    definitions,
    dumps_compact,
    is_number,
    json_number,
    map_json_values,
    number_token,
    objects,
    output_format,
    plain_number,
    rename,
)
from latet.protocols.rewrite import (
    AnthropicStream,
    ChatStream,
    Checked,
    GeminiStream,
    Guard,
    LeftoverHeld,
    NumbersBack,
    ResponsesStream,
    RestoreContext,
    _json_bound,
    _json_size,
    _utf8_size,
    marking,
    restore_anthropic_message,
    restore_chat_completion,
    restore_gemini_answer,
    restore_response_body,
)
from latet.protocols.sse import ResponseError, SSEEvent, SSEParser, StreamDecoder, serialize, too_large
from latet.state import Left, LocalGiven
from latet.state.protocols import Echoes
from latet.vision.masking import NOT_AVAILABLE, UNREAD, WITHHELD, ImageMasking, ImageWork
from latet.vision.policy import ALLOW, refusal

if TYPE_CHECKING:
    from latet.config import LiveReview, LlmReview
    from latet.engine.loose import LooseClaims
    from latet.engine.vault import Vault
    from latet.gateway.request_policy import ProfileGrants
    from latet.state import Given

log = logging.getLogger(__name__)

PASSTHROUGH, VERIFY, REWRITE = "passthrough", "verify", "rewrite"
_NO_RECORD_POSITIONS: Mapping[tuple[int, Any], tuple[int, ...]] = MappingProxyType({})
# What the local reviewer reads besides the kinds it reads inline: what the user and the tools bring.
_REVIEWED = frozenset({SlotKind.USER_TEXT, SlotKind.ATTACHMENT, SlotKind.TOOL_RESULT})
# How many texts approved in the Live Reviewer one conversation keeps (a key of 64 characters each): past that,
# another one is forgotten, and a text forgotten only waits for you again.
APPROVED_KEPT = 2_000
# What one entry of the memory of texts found fit to leave as they were kept takes, at most (a key of 32 bytes, a vault
# version, the memory's own links: measured between 170 and 200 bytes).
_CHECK_BYTES = 320
# What one reading of the last step of masking kept takes (``Mediator._stepped``), roughly: its key, the marks' count
# and the memory's links; and each place it wrote a fake in.
_STEPPED_BYTES, _STEPPED_PLACE_BYTES = 320, 120
# How many readings of the last step that wrote nothing are kept by their key without the conversation's name
# (``Mediator._read_before``), at most: as many as ``_stepped`` and ``_stepped_values`` keep together.
_READ_BEFORE = 60_000
# How many of the conversations' parts of K that come before a text's own are kept (``Mediator._kept_parts``), at most,
# and what one takes, roughly: its keyed hash (measured: 830 bytes), what it was made at, its key, the memory's links.
_KEPT_PARTS, _KEPT_PART_BYTES = 1_024, 1_536


def _framed(*parts: str) -> str:
    """``parts`` as one string from which each is read back alone (each after its length): what a keyed hash of several
    strings is made of, so that no two lists of them give one string. A list's framing is its parts' framings joined:
    ``_values_read`` frames each value's parts as it reads it, and the key it makes is this one's; ``_kept_key`` feeds
    a kept text's after the parts framed before it (``Mediator._kept_part``)."""
    return "".join(f"{len(part)}:{part}" for part in parts)


def _named(keyed: hmac.HMAC, counted: pipeline._Counted | None) -> tuple[bytes, bytes | None]:
    """The key of a reading of the last step (``Mediator._step``, ``Mediator._step_values``): ``keyed``, the keyed hash
    of all that decides it but the conversation, fed the conversation's name last (`-1` where it reads none of its
    entries: ``Engine.step_conversation``), the text hashed once for both; and, where it reads them (``counted``), the
    key without the name, by which ``Mediator._read_before`` keeps a reading that wrote nothing (None else, and where
    ``pipeline.READ_WHOLE``)."""
    unnamed = keyed.digest() if counted is not None and not pipeline.READ_WHOLE else None
    keyed.update(_framed(counted.name if counted is not None else "-1").encode())
    return keyed.digest(), unnamed


# What a conversation's parts of K before a text's own are made at (``Mediator._kept_at``): the length of its log, the
# epoch of its ids, the marks' count, the rules' version, the key of its project's rules, whether it was shown a strict
# value, and the vault's version.
_KeptAt = tuple[int, int, int, int, str, bool, int]


@dataclass(frozen=True, slots=True)
class _KeptPart:
    """The parts of a conversation's K (``Mediator._kept_key``) that come before a text's own, framed and fed to a keyed
    hash (``hashed``: copied for each text, never fed itself), with what they were made at (``at``, ``_KeptAt``) and
    the ids typed before the text, held by their object and compared by it (``typed``: held, no other object takes its
    identity, as one may take a bare ``id()`` once the first is gone)."""

    at: _KeptAt
    typed: frozenset[str]
    hashed: hmac.HMAC

    def weight(self) -> int:
        return _KEPT_PART_BYTES


# The kinds a model's call's number is let through the final check as, where it is one's fake written as its digits
# (``_fakes_digits``), and the fewest digits it is looked up with: a card's or a phone's, the shapes the detectors stop.
_FAKE_DIGITS_TYPES = frozenset({"CREDIT_CARD", "PHONE"})
_FAKE_DIGITS_FEWEST = 7


def _number_at(ref: NumberRef) -> int | float | None:
    """The number ``ref``'s place holds now, None where it holds none (a key renamed since)."""
    try:
        value = ref.get()
    except (KeyError, IndexError):
        return None
    return value if is_number(value) else None


def _digits_alone(text: str) -> str | None:
    """``text``, a number as Python writes it (``str``), as digits alone where it is a positive integral one of
    ``_FAKE_DIGITS_FEWEST`` digits or more (`4916338506012748` for `4916338506012748.0`), else None."""
    reading = plain_number(text)
    if reading is None:
        return None
    digits = reading.removesuffix(".0")
    return digits if digits.isdecimal() and len(digits) >= _FAKE_DIGITS_FEWEST else None


def _fakes_digits(vault: Vault, texts: Sequence[str]) -> set[str]:
    """Those of ``texts`` (numbers as Python writes them) that are a card's or a phone's fake of ``vault`` written as
    its digits alone (a fake's loose key, ``Vault.loose_claims``), a value of the vault claiming none of them and no
    forget having retired it: what the final check lets through of a model's call's numbers besides what the last step
    wrote (``Mediator._numbers_checked``). Asked of the vault once for all of them (``Vault.loose_judged``): a vault
    that keeps most of its values in its store reads its loose keys there; where it cannot answer whole (its keys not
    all made yet, its store not answering), none is a fake, and each is checked."""
    keys = {text: key for text in texts if (key := _digits_alone(text)) is not None}
    if not keys:
        return set()
    asked = set(keys.values())
    judged = vault.loose_judged(asked, ())
    if judged is None:
        return set()
    claims = judged[0]

    def a_fake(found: LooseClaims | None) -> bool:
        return (
            found is not None
            and not found.value_taken
            and not found.retired
            and any(entity.etype in _FAKE_DIGITS_TYPES for entity, _ in found.fakes)
        )

    return {text for text, key in keys.items() if a_fake(claims.get(key))}


# A run of digits a card's or a phone's fake may be written as alone (``fakes_in``).
_DIGIT_RUNS = re.compile(rf"(?<![0-9])[0-9]{{{_FAKE_DIGITS_FEWEST},}}(?![0-9])")


def fakes_in(vault: Vault, texts: Iterable[str]) -> frozenset[str]:
    """The runs of digits in ``texts`` that are a card's or a phone's fake of ``vault`` written as its digits alone, a
    value of the vault claiming none (``_fakes_digits``): what the Claude Code plugin's final check (the bridge's
    ``/verify``) lets through, as the gateway's lets through what its last step wrote and a call's fakes of the vault.
    The plugin's check reads the texts its hook kept, masked by earlier calls, so it knows no write of the step's: a
    fake of the vault's is a fake whoever wrote it, the last step in a tool's result (a card's digits in a JSON number
    have no blanks to be found by as a fake) or the model in its call. Where the vault cannot judge them, none is one,
    and each is checked (fail closed)."""
    runs = sorted({run for text in texts for run in _DIGIT_RUNS.findall(text)})
    return frozenset(_fakes_digits(vault, runs)) if runs else frozenset()


def _short_number(text: str, digits_only: bool) -> bool:
    """Whether a JSON number of a document, as ``map_json_values`` gives it (Python's text of its value: `9e3` is
    `9000.0`, a float's exponent only from `1e+16` and below `1e-04`), holds fewer digits than any number the last step
    reads there: an amount's or an integer's 4 (``DATA_NUMBER_DIGITS``), or, where it reads a tool's numbers for a
    phone's or a card's digits alone (``digits_only``: its gate shut), their 10 (``DIGITS_SHORTEST``). Fewer characters
    than those, which its plain value never outgrows but by an exponent (`1e+16` is 17 digits, read)."""
    if digits_only and "e" not in text:
        return len(text) < DIGITS_SHORTEST
    return len(text) < DATA_NUMBER_DIGITS


_DIGITS_ALONE: frozenset[MarkKind] = frozenset({"digits"})
# An exponent of a JSON number, which follows a digit in every number written with one (`3.3891402E9`).
_EXPONENT = re.compile(r"\d[eE]")


def _may_be_read(kinds: frozenset[MarkKind], text: str, marks: Marks | None = None, *, document: bool = False) -> bool:
    """Whether the last step of masking may find what it reads in ``text`` for ``kinds`` (``step.kinds_read``'s, the
    vault's and the conversation's as one): never where it reads no kind; read for a phone's or a card's digits alone
    (the step's gate shut: known lines are read only where it is open), only where they may be in it
    (``may_hold_digits``), and with ``marks``, only where they hold one. Exact: such a text has no hit to write nor a
    choice of an earlier reading (made by its hits, under the same key) to keep.

    ``document``: ``text`` is a JSON document read value by value (``Mediator._step_kept``), each string and key as
    its value, each number as Python writes its value (``map_json_values``), or its plain value (``plain_number``): a
    string's or a key's value holds no digit its text does not write but by an escape (a `\\u0661` holds a `\\`), nor
    a number's more digits than its token writes but by an exponent (`3.3891402E9` is 3389140200: 10 digits in 8
    written), which has it read whatever it holds.

    ``_values_read`` reads it in place, with no ``marks`` and no ``document``: a change here is made there too."""
    if not kinds:
        return False
    if kinds <= _DIGITS_ALONE:
        if marks is not None and not marks.holds(_DIGITS_ALONE):
            return False  # first: a few lookups, where the text's test reads it all
        return may_hold_digits(text) or (document and _EXPONENT.search(text) is not None)
    return True


# The kinds ``Mediator._step_kept`` reads a kept JSON document's values for, its strings' and its numbers' as one: made
# once for each set of what decides them (``step.kinds_read``, a function of its arguments alone).
_KEPT_KINDS: dict[tuple[SlotKind, bool, bool, bool, bool], frozenset[MarkKind]] = {}


def _kept_kinds(kind: SlotKind, from_model: bool, gated: bool, both: bool, unread: bool) -> frozenset[MarkKind]:
    """What ``Mediator._step_kept`` reads a kept text's values for (``step.kinds_read``'s kinds of a string and of a
    number, the vault's and the conversation's, as one), made once for each of its arguments' sets."""
    key = (kind, from_model, gated, both, unread)
    found = _KEPT_KINDS.get(key)
    if found is None:
        found = _KEPT_KINDS[key] = frozenset().union(
            *(
                kinds
                for number in (False, True)
                for kinds in step.kinds_read(
                    kind, from_model=from_model, number=number, gated=gated, digits=True, recalled=False, both=both,
                    unread=unread,
                )
            )
        )  # fmt: skip
    return found


def _digits(text: str) -> int:
    """How many digits ``text`` holds."""
    return sum(1 for c in text if c.isdigit())


def _written_whole(result: SlotResult) -> bool:
    """Whether ``result`` is one fake Latet wrote whole (a JSON number a rule masked): the last step reads nothing of
    it (``Engine.given_back`` never reads what Latet wrote). ``_values_read`` reads it in place: a change here is made
    there too."""
    if len(result.replacements) != 1:
        return False
    (only,) = result.replacements
    return only.start == 0 and len(only.replacement) == len(result.text)


def _own_places(result: SlotResult) -> str:
    """Where ``result``'s replacements stand, and how long each fake is: what the last step reads past."""
    return ",".join(f"{r.start}:{r.end}:{len(r.replacement)}" for r in result.replacements)


# A value of a JSON document as the last step reads it (``Mediator._step_values``): its text, field and whether it is a
# number's place, and the value as masked.
_Place = tuple[tuple[str, str | None, bool], SlotResult]
# The kinds the step reads a value for, by whether it is a number's place and whether a record gave its bytes back
# (``step.kinds_read``): the vault's, the conversation's, and both as one.
_ValueKinds = dict[tuple[bool, bool], tuple[frozenset[MarkKind], frozenset[MarkKind], frozenset[MarkKind]]]
# What the step reads in a value of one of those buckets (``_values_read``): nothing, a phone's or a card's digits alone
# (where the value may hold them: ``may_hold_digits``), or whatever it holds.
_READS_NOTHING, _READS_DIGITS, _READS_ALL = 0, 1, 2


def _values_read_whole(
    values: Mapping[tuple[str, str | None, bool], SlotResult], kinds: _ValueKinds, both: bool, digits_only: bool
) -> tuple[list[_Place], list[int]]:
    """0.19.0's reading of which of ``values`` the last step reads, value by value (``pipeline.READ_WHOLE``, for tests
    alone): those it reads, in their order, and of them, by their index, a tool's numbers the one test of both sides
    reads (``both``), which ``Engine.marked_in`` is asked of. ``digits_only``: a tool's numbers are read for a phone's
    or a card's digits alone."""
    places: list[_Place] = []
    numbers: list[int] = []
    for place, result in values.items():
        if not result.text or not _may_be_read(kinds[place[2], result.recalled][2], result.text):
            continue  # nothing the step reads can be in it (``_may_be_read``)
        if both and place[2]:
            if _written_whole(result):
                continue  # a rule's fake, written whole: the step never reads what Latet wrote
            if digits_only and _digits(result.text) < DIGITS_SHORTEST:
                continue  # no phone's or card's digits in it
            numbers.append(len(places))
        places.append((place, result))
    return places, numbers


def _values_read(
    values: Mapping[tuple[str, str | None, bool], SlotResult], kinds: _ValueKinds, both: bool, digits_only: bool
) -> tuple[list[_Place], list[int], list[str]]:
    """``_values_read_whole``'s values and numbers, in one pass that also frames each value's parts of the key of what
    the step read (its field and flags, its replacements' places, its text: ``_framed``'s, so that the key is 0.19.0's
    to the byte). What the step reads in a value is decided once for each bucket of ``kinds`` rather than value by
    value, ``_may_be_read`` and ``_written_whole`` are read in place, and each field's part is made once."""

    def what(every: frozenset[MarkKind]) -> int:
        return _READS_NOTHING if not every else _READS_DIGITS if every <= _DIGITS_ALONE else _READS_ALL

    # By whether a value is a number's place, then whether a record gave its bytes back.
    reads = tuple(tuple(what(kinds[number, recalled][2]) for recalled in (False, True)) for number in (False, True))
    tags: dict[tuple[str | None, bool, bool], str] = {}
    places: list[_Place] = []
    numbers: list[int] = []
    framed: list[str] = []
    for item in values.items():
        (_, field, number), result = item
        text = result.text
        if not text:
            continue
        recalled = result.recalled
        read = reads[number][recalled]
        if read != _READS_ALL and (read == _READS_NOTHING or not may_hold_digits(text)):
            continue  # nothing the step reads can be in it (``_may_be_read``)
        written = result.replacements
        if both and number:
            if len(written) == 1 and written[0].start == 0 and len(written[0].replacement) == len(text):
                continue  # a rule's fake, written whole: the step never reads what Latet wrote (``_written_whole``)
            if digits_only and _digits(text) < DIGITS_SHORTEST:
                continue  # no phone's or card's digits in it
            numbers.append(len(places))
        places.append(item)
        tag = tags.get((field, number, recalled))
        if tag is None:
            part = f"{field or ''}|{int(number)}{int(recalled)}"
            tag = tags[field, number, recalled] = f"{len(part)}:{part}"
        if len(written) == 1:
            (only,) = written
            own = f"{only.start}:{only.end}:{len(only.replacement)}"  # as ``_own_places`` writes one
        else:
            own = _own_places(result)
        framed.append(f"{tag}{len(own)}:{own}{len(text)}:{text}")
    return places, numbers, framed


def _known_tag(known: Sequence[tuple[int, int, frozenset[str]]]) -> str:
    """A text's known lines (``Engine.known_lines``: where each stands, and the ids it is read for) as the keys of
    what the last step read of it hold them: a line recorded since, or one whose entry was forgotten, reads it again."""
    return ";".join(f"{start}:{end}:{','.join(sorted(ids))}" for start, end, ids in known)


# A secret shown in clear in a text sent before never leaves again with it (``Mediator._leaves_as_it_left``).
_SECRET = frozenset({EntityClass.SECRET})
# The time the local name model has for the strings and keys of one JSON document (``Mediator._read_ahead``), checked
# before each of its windows (a second or so on a desktop CPU): with what else masking takes, within the 10 seconds
# Claude Code gives a plugin's hook. A document it could not read in that time is withheld.
DOCUMENT_READ_SECONDS = 5.0
# The time the engine's thread reads a request's texts ahead for at once (``Mediator.read_next``) before it lets
# what it was given meanwhile go first (another request's masking), and the texts waiting to be read so, at most, by
# their count and by the bytes they keep alive (``_ahead_bytes``): past either the oldest are left for their requests to
# read, as they were before 0.19.0's Task 16C. A text that takes more than ``NEXT_READ_LARGEST`` bytes as it left
# (``sys.getsizeof``) is not read ahead: read at once, as each text is, it would hold the thread past its slice, which
# it lets go between two texts only; its request reads it, as where the reading ahead never ran (0.19.1's Task 9).
NEXT_READ_SLICE = 0.005
NEXT_READ_MOST = 20_000
NEXT_READ_BYTES = 64 * 1024 * 1024
NEXT_READ_LARGEST = 1024 * 1024
# A kept text longer than this whose way of reading a JSON parse decides (``Mediator._step_kept``) is asked of what was
# read of it before it is parsed: keying it costs less than parsing it past about 2 KB (a 9.7 KB document: 30 us
# against 76; a 1 KB one, 13 against 10; the 1.1 MB result is 16 ms parsed).
KEYED_BEFORE_PARSED = 4096
# What opens a JSON document after white space (``_json_document`` looks at it before it parses): a kept text that opens
# none goes to ``_step`` with no K asked first, which would hash it for nothing.
_OPENS_DOCUMENT = re.compile(r"\s*[\[{]")
# Texts of what the model wrote recorded in one turn of the event loop, at most (``Mediator.read_written``): a few
# milliseconds, a server's sealing included.
WRITTEN_AT_ONCE = 1000


def protocol_for(upstream: Upstream, method: str, path: str) -> str | None:
    p = path.split("?", 1)[0].rstrip("/")
    called = gemini.method_of(p)
    if method == "PATCH" and called == "cachedContents" and not p.endswith("/cachedContents"):
        return "gemini"  # an explicit cache's update: read as its creation is, whatever it carries
    if method != "POST":
        return None
    if shape_of(method, path) is not None:  # Bedrock's or Vertex's call: Anthropic's body, no model in it
        return "anthropic"
    if p.endswith("/v1/messages") or p.endswith("/v1/messages/count_tokens"):
        return "anthropic"
    if p.endswith("/chat/completions") or p.endswith("/v1/completions"):
        return "chat"
    if p.endswith("/responses"):
        return "responses"
    if p.endswith("/embeddings"):
        return "embeddings"
    if called in gemini.METHODS or (called == "cachedContents" and p.endswith("/cachedContents")):
        return "gemini"
    return None


def _remove_declared(inspection: BodyInspection) -> tuple[str, ...]:
    """Take the declared removable members out of the document before it is masked, encoded and checked again: the
    final check reads the document without them, and the ledger records their occurrences as removed."""
    names = []
    for holder, key in inspection.removed:
        if holder.pop(key, None) is not None:
            names.append(key)
    return tuple(names)


def _scan(protocol: str, body: dict[str, Any]) -> BodyScan:
    if protocol == "anthropic":
        return anthropic.scan_request(body)
    if protocol == "chat":
        return openai_chat.scan_request(body)
    if protocol == "responses":
        return openai_responses.scan_request(body)
    if protocol == "gemini":
        return gemini.scan_request(body)
    scan = BodyScan()
    if protocol == "embeddings":
        value = body.get("input")
        if isinstance(value, str):
            scan.slots.append(SlotRef(body, "input", SlotKind.USER_TEXT))
        elif isinstance(value, list):
            scan.slots.extend(SlotRef(value, i, SlotKind.USER_TEXT) for i, v in enumerate(value) if isinstance(v, str))
    return scan


_CWD_TAG = re.compile(r"<cwd>\s*([^<>\r\n]{1,4096}?)\s*</cwd>")
_WORKING_DIRECTORY = re.compile(
    r"(?m)^[ \t>*-]*(?:Primary working directory|Working directory):[ \t]*(\S[^\r\n]{0,4095}?)[ \t]*$"
)
_GEMINI_CLI_DIRECTORY = re.compile(r"(?m)I'm currently working in the directory:[ \t]*(\S[^\r\n]{0,4095}?)[ \t]*$")


def cwd_from(headers: dict[str, str], scan: BodyScan) -> str | None:
    """The working directory a client reports: a header of its own (``x-latet-project``), Codex's
    ``<cwd>`` in its environment context, "Working directory:" in OpenCode's system prompt, or "I'm currently working
    in the directory:" in Gemini CLI's first message."""
    given = headers.get("x-latet-project", "").strip()
    if given:
        return given
    for slot in scan.slots[:12]:
        if slot.kind not in (SlotKind.SYSTEM, SlotKind.USER_TEXT, SlotKind.OTHER):
            continue
        text = slot.get()
        if not isinstance(text, str) or (
            "cwd>" not in text and "orking directory:" not in text and "working in the directory:" not in text
        ):
            continue
        found = _CWD_TAG.search(text) or _WORKING_DIRECTORY.search(text) or _GEMINI_CLI_DIRECTORY.search(text)
        if found:
            return found.group(1).strip()
    return None


# What a tool's definition says of its input, by its key (``protocols.base._TOOL_SCHEMAS``): on a request Latet only
# checks nothing changes it, and in Claude Code the plugin masks a tool's description alone (``tool.describe``).
_TOOL_INPUT_PARTS = {
    "input_schema": "parameter schema",
    "parameters": "parameter schema",
    "format": "parameter schema",
    "input_examples": "input examples",
}
# A tool's name in the form providers take one: the only form a refusal repeats.
_TOOL_NAME = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
# What the dashboard reads in a refusal to explain it (dashboard/src/lib/blocks.ts: TOOL_INPUT).
TOOL_INPUT_WORDS = "which Latet checks but cannot mask in this request"


def _strings(value: Any) -> Iterator[str]:
    """Every text of a JSON value as a body's coverage checks each (``body_coverage._Body.data``): its strings, its
    objects' keys, and its numbers as written."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str):
                yield key
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, int | float) and not isinstance(value, bool):
        yield str(value)


def _tool_input(slot: SlotRef) -> str | None:
    """The part of a tool's definition ``slot`` is, when it is one that says what the tool's input takes."""
    if not isinstance(slot, JsonRef) or slot.kind != SlotKind.TOOL_DESCRIPTION or not isinstance(slot.key, str):
        return None
    return _TOOL_INPUT_PARTS.get(slot.key)


def _tool_input_hint(blocking: Sequence[Leak], slots: Sequence[SlotRef], checked: Sequence[str], texts: int) -> str:
    """What a refusal of a request Latet only checks adds when every value that stops it is in what a tool's definition
    says of its input (its parameters' schema, its examples): where, by the tool's name, and what to do. Empty
    otherwise: a value anywhere else has the plain refusal's remedy, which it would not be told. ``slots`` are the
    request's, verified first; ``checked`` the texts its body's coverage checked (``checked_only``), verified last of
    ``texts``: each text of a tool's schema is one of them too, the same value found again. Each such text stands for
    one place in a tool's input: a second text equal to it is somewhere else in the body."""
    places: dict[int, tuple[str, str]] = {}  # a slot's index: its part and its tool
    leaves: dict[str, list[tuple[str, str]]] = {}  # each text of a tool's input, once per time it is there: where
    for n, slot in enumerate(slots):
        part = _tool_input(slot)
        if part is None:
            continue
        name = slot.container.get("name") if isinstance(slot.container, dict) else None
        tool = f"the tool {name}" if isinstance(name, str) and _TOOL_NAME.fullmatch(name) else "a tool"
        places[n] = (part, tool)
        for value in _strings(slot.container[slot.key]):
            leaves.setdefault(value, []).append(places[n])
    checked_from = texts - len(checked)
    taken: dict[int, tuple[str, str]] = {}  # a checked text's index: the place in a tool's input it stands for
    found: dict[tuple[str, str], None] = {}
    values: set[tuple[str, str]] = set()  # each value once, however many texts it was found in
    for leak in blocking:
        if leak.slot in places:
            place, text = places[leak.slot], slots[leak.slot].get()
        elif checked_from <= leak.slot < texts:
            text = checked[leak.slot - checked_from]
            if leak.slot not in taken:
                left = leaves.get(text)
                if not left:
                    return ""
                taken[leak.slot] = left.pop()
            place = taken[leak.slot]
        else:
            return ""
        found[place] = None
        values.add((leak.etype, text[leak.start : leak.end]))
    if not found:
        return ""
    it, verb = ("it", "is") if len(values) == 1 else ("they", "are")
    where = sorted(f"the {part} of {tool}" for part, tool in found)
    said = where[0] if len(where) == 1 else ", ".join(where[:-1]) + " and " + where[-1]
    gives = (
        "the MCP server or plugin that gives this tool"
        if len({tool for _, tool in found}) == 1
        else "the MCP servers or plugins that give these tools"
    )
    return (
        f"; {it} {verb} in {said}, {TOOL_INPUT_WORDS}: if {it} {verb} not sensitive, choose Not sensitive in the "
        f"dashboard (latet dashboard); otherwise turn off {gives}"
    )


def verify_only(protocol: str | None, shape: str | None, headers: dict[str, str], body: Any) -> bool:
    """Whether Latet only checks this request, never rewrites it: Claude Code's, a subscription's (``sk-ant-oat``), and
    Bedrock's and Vertex's calls (``shape``), whose answers come in formats Latet does not restore (Bedrock's
    event-stream). Asked once for a request: it decides both how the request is prepared and whether a live launch key
    in its texts is screened before masking (P2-6a's re-review, R-4)."""
    return protocol == "anthropic" and (
        shape is not None or anthropic.is_claude_code(headers, body) or "sk-ant-oat" in headers.get("authorization", "")
    )


def _bodyless_checked_only(family: str | None, headers: dict[str, str]) -> bool:
    """Whether a call with no body (a model list) is one Latet only checks: ``verify_only`` asked of its headers alone,
    its profile's family as its protocol, the same test as a call with a body is decided by."""
    return verify_only(family, None, headers, None)


def _open_refused(
    envelope_open: Sequence[tuple[str, EnvelopeRefused]], protocol: str | None, shape: str | None
) -> Prepared:
    """D4 (b), option B: what the open list let through at the envelope (``request_profiles.Admission.open``) passes on
    a request Latet only checks alone. Any other is refused, before anything of it is masked or learnt, as its admission
    refused it before the open list: the first of them, by name to its agent alone (``open_refusal``), by category in
    its decision, its log line and its history."""
    refusal = envelope_open[0][1]
    reason = f"request envelope refused ({refusal.code})"
    prepared = Prepared(VERIFY, protocol, b"", shape=shape, block_reason=reason, envelope_refusal=refusal.code)
    prepared.open_refusal = refusal
    return prepared


def _launched_scope() -> Scope | None:
    """The rules of the project a call with no body was launched in: the project its launch named (``_launch_scope``:
    a verified launch key or the plugin's binding), which such a call, having no conversation, has no session to give;
    None for any other (no launch, a launch that names no project, a call with a conversation). Its preparation sets
    the selection anew, so a project an earlier preparation selected is never this one's."""
    selected = request_scope.get()
    if selected is None or selected.session is not None or selected.project is None:
        return None
    return selected.scope


def _refused_by_its_project(prepared: Prepared) -> None:
    """A new model in its path that its envelope's admission read under the settings' way (a part there under ``check``
    and ``ask``), its project's ``refuse`` known only at its preparation: refused as its admission refuses one under
    ``refuse``. Never over another refusal: a finding of its body or its envelope, or anything else that stopped it, is
    said first. (A frame's part, a body's, is refused as it is read under ``refuse``; ``outcome.finalize`` refuses one
    a final check run again under a project moved to ``refuse`` left.)"""
    if prepared.block_reason or not prepared.envelope_parts or prepared.unknown_members != "refuse":
        return
    prepared.envelope_refusal = "envelope-new-model"
    prepared.block_reason = "request envelope refused (envelope-new-model)"


def _json_document(value: str) -> bool:
    stripped = value.lstrip()
    if stripped[:1] not in ("{", "["):
        return False
    try:
        json.loads(value)
    except ValueError:
        return False
    return True


# The JSON agents wrap a tool's own text in (Codex: {"output": ..., "metadata": {...}}; MCP:
# {"content": [{"type": "text", "text": ...}]}): a text there is the tool's output, read for
# structures, not the value of a field; the wrapper's own values are not data.
_WRAPPER = frozenset({"output", "stdout", "stderr", "content[].text", "content[].type", "isError"})


def _field(path: str) -> str | None:
    """The field name a JSON path gives a value: ``items[].sku``; ``[].id`` for a list is ``id``."""
    path = path.removeprefix("[].")
    return None if not path or path in _WRAPPER or path.startswith("metadata.") else path


@dataclass(slots=True)
class Masked:
    """One text masked for a request: what is sent instead, and what was replaced in it."""

    text: str
    replacements: list[Replacement]
    exact: bool = True  # the offsets fit the text (False: they are inside decoded JSON values)
    fresh: bool = False  # masked now, not found in the cache
    withheld: bool = False  # the dump guard replaced it: too many personal values in one output
    original: str = ""  # the text as the client sent it
    history_allowed: bool = False


@dataclass(frozen=True, slots=True)
class Ahead:
    """A text of a request kept as it left (``given``), with what the next request that sends it again asks the last
    step of masking of it (``Mediator._step_kept``): read so once the request has left (``Mediator.read_next``)."""

    left: Left = field(repr=False)
    original: str = field(repr=False)  # a text's value never shows in a log
    kind: SlotKind
    session: Session = field(repr=False)
    from_model: bool
    path: str | None
    tool: str | None
    typed: frozenset[str]
    numbers_back: bool
    calls: bool


def _ahead_bytes(text: Ahead) -> int:
    """What ``text``, waiting to be read ahead (``Mediator.read_ahead``), keeps alive, roughly: its text as it left and
    as its client sent it, each weighed as the engine weighs the texts it keeps (``sys.getsizeof``, as
    ``pipeline._block_weight``), one string once where both are it. Asked on the event loop: no text is read for it."""
    left = sys.getsizeof(text.left.text)
    return left if text.original is text.left.text else left + sys.getsizeof(text.original)


@dataclass(slots=True)
class Call:
    """The texts of one request that are new to their conversation, each with all it was masked into
    and with how to mask it again: one masked before a later text taught the vault a value in it.
    And those it sends as they were kept, by key: the conversation, how to mask the text anew, and
    each sight with the record it is sent as, asked again once the vault has changed."""

    version: int  # the vault's, before the first text was masked
    new: dict[bytes, tuple[Callable[[], Masked], list[Masked]]] = field(default_factory=dict)
    kept: dict[bytes, tuple[Session, Callable[[], Masked], list[tuple[Left, Masked]]]] = field(default_factory=dict)
    # Whether the tool calls of the request's answer put numbers back (``Prepared.numbers_back``; the plugin's hook
    # says so in each call, its silence no): what the last step of masking reads (0.19.0's Task 7).
    numbers_back: bool = False
    # The provider the request goes to (the gateway's route, ``provider_name``; the plugin's ``plugin:<host>``): a text
    # leaves as it left only where it left to that one (``Verifier.sent``).
    upstream: str = ""
    # Each text it kept as it leaves (``given``), by its key, the last kept (``settle`` masks one again): read once the
    # request has left, as the next request that sends it again reads it (``Mediator.read_next``).
    ahead: dict[bytes, Ahead] = field(default_factory=dict)

    def current(self) -> frozenset[str]:
        """The ids of the entities its texts new to their conversation hold, as they leave (``settle`` masks them again
        in place): the entities masked for the first time in the request (``Prepared.current``)."""
        return frozenset(
            r.entity_id for _, dones in self.new.values() for done in dones for r in done.replacements if r.entity_id
        )


@dataclass(slots=True)
class ReviewItem:
    """A text for the local reviewer: inline, before its request leaves, or in the background."""

    index: int  # which slot of the request (or item of the plugin's call)
    original: str
    kind: SlotKind
    tool: str | None
    path: str | None
    json_mode: bool
    view: View  # what the reviewer reads: the text as sent, Latet's replacements as placeholders
    inline: bool
    sent: str  # the text as sent (after the review, when it masked more)
    answer: Answer | None = None  # reviewed before (resent after a restart): what it found then
    image: ImageWork | None = None  # the image the text was read in, when the reviewer sees images
    picture: Picture | None = None  # that image as the reviewer is shown it (not reviewed before)
    # Whether the calls of its request's answer put numbers back (``Call.numbers_back``): masked again with that word
    # (``remask``), the last step hides the same numbers of it as when it was first masked.
    numbers_back: bool = False


@dataclass(slots=True)
class LiveItem:
    """A new text for the Live Reviewer: it waits for you before it leaves."""

    index: int  # which slot of the request (or item of the plugin's call)
    original: str
    kind: SlotKind
    tool: str | None
    path: str | None
    json_mode: bool
    sent: str  # as Latet and the local reviewer masked it
    answer: Answer | None = None  # what the local reviewer said of it
    extra: list[ExtraValue] = field(default_factory=list)  # what the reviewer masked: kept when masked again
    image: ImageWork | None = None  # the image this text was read in
    upstream: str = ""  # the provider its request goes to (``Call.upstream``): masked again for that one
    # Whether the calls of its request's answer put numbers back (``Call.numbers_back``): masked again with that word
    # (``apply_live``), the last step hides the same numbers of it as when it was first masked.
    numbers_back: bool = False


@dataclass(slots=True)
class _HeldLive:
    """A batch opened here and waiting: what its previews are made of, and what they were made with."""

    session: Session
    items: list[LiveItem]
    keep: bool  # the plugin's texts keep their surrogates (``apply_live``)
    views: list[dict[str, Any]]  # the previews the dashboards show now
    made_at: tuple[int, int, str]  # the rules' version, the vault's and the synced terms' tag, when they were made


# How long a refresh of the previews waits for the changes that come with the first (``Mediator.refresh_live``).
_REFRESH_AFTER = 0.25


def _a_decider_approved(batch: Batch) -> bool:
    """Whether ``batch``'s decision, as this process heard it, is a decider of the company's approval (its
    ``Decision.version``): one decided as its wait was given up, which giving it up then left as it was (the
    re-review of the final security review's fix rounds, R3)."""
    future = getattr(batch, "future", None)
    if future is None or not future.done() or future.cancelled() or future.exception() is not None:
        return False
    decision = future.result()
    return decision.approved and decision.version is not None


def _refresh_ended(task: asyncio.Task[None]) -> None:
    """A refresh of the previews that failed, said by the type of its error alone (its message could quote a text)."""
    if not task.cancelled() and (error := task.exception()) is not None:
        log.warning(
            "the Live Reviewer could not make the previews of the requests waiting again (%s)", type(error).__name__
        )


@dataclass(slots=True)
class ReviewRecord:
    """What the reviewer said of one text, for the dashboard: never a value, only where it is."""

    session: str
    project: str | None
    kind: str
    inline: bool
    sent: str  # the block as it left
    answer: Answer
    masked: list[Finding]  # the findings masked (inline: in this block; background: from now on)


def _as_word(value: str, text: str) -> bool:
    """Whether ``value`` appears in ``text`` as a whole word."""
    return re.search(rf"(?<!\w){re.escape(value)}(?!\w)", text) is not None


def _same_rules(now: tuple[int, str, object, str], then: tuple[int, str, object, str]) -> bool:
    """Whether two stamps of ``Mediator._rules_stamp`` name the same rules: the same counts, the same masker object
    (by identity: a masker is never compared by its value), and the same stamp of the terms that change in place."""
    return now[0] == then[0] and now[1] == then[1] and now[2] is then[2] and now[3] == then[3]


def still_in_clear(found: Sequence[Finding], original: str, sent: str, masker: Masker) -> bool:
    """Whether a value the local reviewer found in ``original``, masked again, is in clear in what is ``sent``: as a
    whole word outside every fake in it (masked again, it is masked in a JSON document's keys too; what is found here
    is a value masking did not place). One whose type your policy lets through is left as it is, as the detectors'
    finds are."""
    fakes: list[Span] | None = None
    for finding in found:
        if masker.policies.get(finding.extra().etype) == Policy.ALLOW or not _as_word(finding.value, original):
            continue
        fakes = masker.surrogates_in(sent) if fakes is None else fakes
        for at in re.finditer(rf"(?<!\w){re.escape(finding.value)}(?!\w)", sent):
            if not any(f.start <= at.start() and at.end() <= f.end for f in fakes):
                return True
    return False


def _shown(replacements: Sequence[Replacement], path: str, sent: str) -> list[Replacement]:
    """``replacements`` made in a value at ``path``, each rule that names the path naming it as it is sent (``sent``: a
    key on it masked), so that what an exchange shows and keeps of the value holds no key that left masked."""
    out = []
    for r in replacements:
        rule = shown_rule(r.rule, path, sent)
        out.append(r if rule == r.rule else replace(r, rule=rule))
    return out


def _log_failure(future: asyncio.Future[Any]) -> None:
    """A background review whose findings could not be learned: logged by the error's type alone (its message and its
    traceback could quote a value the reviewer found)."""
    if not future.cancelled() and (error := future.exception()) is not None:
        log.error("a background review could not be applied: %s", type(error).__name__)


def _left_failure(future: asyncio.Future[Any]) -> None:
    """What a request carried could not be recorded as left (its store did not answer): said by the error's type alone.
    Its texts are masked anew when they are sent again, the safe side."""
    if not future.cancelled() and (error := future.exception()) is not None:
        log.warning("what a request carried could not be recorded as left: %s", type(error).__name__)


def provider_name(upstream: Upstream) -> str:
    """The provider a request through ``upstream`` goes to, as the record of what its conversation sent names it
    (``Verifier.left``, ``sent``): the route's name and the host of its address, its port too (``llm@localhost:8080``),
    never a path (a destination's address holds no user, password or query). A destination whose address you change is
    another provider, which never had what the old one had. A cloud's route, whose address the request's region names,
    by its name alone (``bedrock@``)."""
    try:
        parts = urlsplit(upstream.base_url)
        host, port = parts.hostname or "", parts.port
    except ValueError:  # none Latet routes to: a name no address gives
        host, port = "?", None
    host = f"[{host}]" if ":" in host else host
    return f"{upstream.name}@{host}:{port}" if port else f"{upstream.name}@{host}"


def _provider(prepared: Prepared) -> str:
    """The provider ``prepared`` goes to (``provider_name``)."""
    return provider_name(prepared.body_upstream) if prepared.body_upstream is not None else ""


def _session_key(
    protocol: str, headers: dict[str, str], body: dict[str, Any], named: Callable[[str], str | None]
) -> str:
    if headers.get("x-claude-code-session-id"):
        return f"cc:{headers['x-claude-code-session-id']}"  # the plugin bridge's key for the same session
    for name in ("session-id", "session_id", "thread-id", "x-session-id"):
        if headers.get(name):
            return f"{name}:{headers[name]}"
    if protocol == "responses":
        previous = body.get("previous_response_id")
        if isinstance(previous, str) and (known := named(previous)):
            return known
        if isinstance(body.get("prompt_cache_key"), str):
            return f"pck:{body['prompt_cache_key']}"
    # Stateless clients resend the whole history: its opening (system prompt and first user message)
    # stays the same on every turn, so it names the conversation.
    if protocol == "gemini":  # its system instruction and contents, under whichever names they come
        system, history = gemini.opening(body)
        head = _opening(history) if isinstance(history, list) else history
        opening = dumps_compact([system, None, head or ""])[:8192]
        return f"conv:{hashlib.sha256(opening.encode()).hexdigest()[:24]}"
    history = body.get("messages") if isinstance(body.get("messages"), list) else body.get("input")
    head = _opening(history) if isinstance(history, list) else history
    opening = dumps_compact([body.get("system"), body.get("instructions"), head or ""])[:8192]
    return f"conv:{hashlib.sha256(opening.encode()).hexdigest()[:24]}"


def _asked_once(named: Callable[[str], str | None]) -> Callable[[str], str | None]:
    """``named`` (``Conversations.named``), each response id asked once in a request: on a server a round trip to
    Valkey, which the conversation's key and whether its history was read both ask."""
    answers: dict[str, str | None] = {}

    def ask(response_id: str) -> str | None:
        if response_id not in answers:
            answers[response_id] = named(response_id)
        return answers[response_id]

    return ask


def _history_unread(protocol: str, body: dict[str, Any], scan: BodyScan, named: Callable[[str], str | None]) -> bool:
    """Whether a request's conversation holds a history Latet has not read as it was written
    (``Session.history_unread``, design section 4): one that continues a response Latet cannot name (the Responses
    API's ``previous_response_id``: its history is on the provider's side, kept there before this daemon started, or
    through another), or one that carries a tool's result whose call is not in it (``BodyScan.orphan``). A result whose
    call is in the response it continues, one Latet names, is of a history it read."""
    if protocol == "responses":
        previous = body.get("previous_response_id")
        if isinstance(previous, str):
            return named(previous) is None
    return scan.orphan


def _numbers_back(protocol: str, body: dict[str, Any]) -> bool:
    """Whether the tool calls of a request's answer put numbers back (``Prepared.numbers_back``): yes through the
    gateway, but where the request asks for its calls' arguments streamed in pieces (``gemini.streams_arguments``),
    which no number is put back in."""
    return protocol != "gemini" or not gemini.streams_arguments(body)


def _opening(items: list[Any]) -> list[Any]:
    for i, item in enumerate(items):
        if isinstance(item, dict) and item.get("role") == "user":
            return items[: i + 1]
    return items[:1]


@dataclass(frozen=True, slots=True)
class DeciderApproval:
    """A decider of the company's approval of a request's texts (Latet Enterprise), to take in its conversation once the
    request leaves (``Mediator.approval_given``): its batch, its texts, and the texts as the request carries them."""

    batch: Batch
    items: tuple[LiveItem, ...]
    sent: tuple[str, ...]


@dataclass(slots=True)
class Prepared:
    mode: str
    protocol: str | None
    body: bytes
    session: Session | None = None
    leaks: list[Leak] = field(default_factory=list)
    uninspected: list[str] = field(default_factory=list)
    masked_count: int = 0
    degraded: list[str] = field(default_factory=list)
    block_reason: str | None = None
    stream: bool = False
    model: str | None = None
    # For the dashboard: the parsed body and its slots, each with the replacements made in it and
    # whether their offsets are exact (False: found again in the masked text when recording).
    document: Any = None
    pending: list[tuple[SlotRef, list[Replacement], bool]] = field(default_factory=list)
    review: bool = False  # Claude Code's auto mode reviewer
    off: bool = False  # Latet is off in its project: refused (D5), never sent
    # The project whose rules it was decided by and how it came: ``trusted`` (a binding Latet made) or ``claimed`` (what
    # the request said, whose rules only add protection; it binds no conversation). For the dashboard (D7).
    project: str | None = None
    binding: str | None = None
    # The folders of its route's project exceptions that name the project Latet trusts it to be in
    # (``request_policy.trusted_folders``), compared as it was prepared, in its worker, never on the event loop.
    excepted: frozenset[str] = frozenset()
    # The body selectors of the exceptions its project allows (``request_policy.ProfileGrants.chosen``), read again by
    # its final check (``_check``) as by its first: what an undeclared member of its body may be admitted by.
    body_grants: Any = field(default=None, repr=False)
    withheld: int = 0  # tool outputs the dump guard withheld, the first time they were sent
    history: bool = False  # Claude Code: the values in clear are in history Latet never masked
    reviews: list[ReviewItem] = field(default_factory=list)  # texts for the local reviewer
    masked: list[Masked] = field(default_factory=list)  # each slot as masked, with its original
    # Tools that ran outside this computer with stand-ins in their input (first seen in this request),
    # and those inputs, for the dashboard.
    outbound: list[str] = field(default_factory=list)
    outbound_slots: list[SlotRef] = field(default_factory=list)
    # The numbers the last step hid in the tool calls the model wrote as objects (``_step_numbers``), each with the
    # number as it leaves and what was hidden in it: a text of the request's record each, at its place (the dashboard
    # lists them, as it lists those a call's JSON text holds).
    number_blocks: list[tuple[NumberRef, str, tuple[Replacement, ...]]] = field(default_factory=list)
    encoding: str | None = None  # the body's content-encoding, to encode it again after a review
    shape: str | None = None  # a cloud's model call (Bedrock, Vertex): checked, never rewritten
    bypass: bool = False  # a Claude Code session whose requests do not go through Latet
    images: list[ImageWork] = field(default_factory=list)  # the images read: masked, clean or withheld
    # What its conversation's vault holds for its answer (``Engine.hold``, which ``_mask_slots`` asks once it has
    # masked, through the lease that owns the handle it returns): released once, by whoever ends the exchange, and only
    # for a request that held (RC-REC-11).
    lease: ExchangeLease | None = None
    # The ids of the entities masked for the first time in it: those of its texts new to its conversation (``Call.new``,
    # and the values the Live Reviewer had masked in it), never those of the history it sends again as it left (design
    # revision item 15). What its answer restores a `DATA` number by value for, in a tool call's arguments.
    current: frozenset[str] = frozenset()
    # Whether the tool calls of its answer put numbers back (0.19.0's Task 5, design section 4, "Who asks"): through
    # the gateway, yes, but for a request that asks for its calls' arguments streamed in pieces (Gemini's
    # ``streamFunctionCallArguments``); False for one Latet does not rewrite.
    numbers_back: bool = False
    # Its texts kept as they leave (``Call.ahead``): read by the last step of masking once it has left
    # (``Mediator.left``, ``read_next``), as the next request that sends them again reads them, while the model answers.
    ahead: tuple[Ahead, ...] = field(default=(), repr=False)
    # What its answer was restored with (``Mediator.restore_context``): the recorder reads its answer by the same, and
    # finds what the client got whatever the conversation learnt or judged meanwhile.
    restored_by: RestoreContext | None = field(default=None, repr=False)
    # Whether its answer is of a content type Latet does not read, passed on as it came under the rule "report": its
    # first byte flags it `not-checked` (``Forwarder``, ``RestoreContext.unread``); an empty answer is not flagged.
    unread_answer: bool = False
    # Each block of its answer as the guard read it once restored (``rewrite.Checked``, plan 2's Task 10a), in order:
    # the places where a fake of its conversation may still be, which the report on the exchange reads (Task 10b).
    checked: list[Checked] = field(default_factory=list, repr=False)
    # The local reviewer or you changed it after it was masked (a text masked again, an image withheld or covered): it
    # leaves written anew from ``document``, a WebSocket turn as a body is.
    amended: bool = False
    # Claude Code's: what its answer's model writes is read as the answer passes (``Mediator.read_written``).
    claude_code: bool = False
    # What it was when its request's decision was made (``outcome.finalize``, once, after its last change): set there
    # alone. Any change made to it afterwards (a reviewer's, a late writer's) means that decision sends nothing.
    sealed: object | None = None
    authority: Any = field(default=None, repr=False)
    route_authority: Any = field(default=None, repr=False)
    control_target: str | None = field(default=None, repr=False)
    control_current: Callable[[], bool] | None = field(default=None, repr=False)
    protected_unavailable: bool = False
    protected_current: Callable[[], Awaitable[bool]] | None = field(default=None, repr=False)
    # What its launch was decided as (``launch_authority.LAUNCH_CATEGORIES``), for the history and P2-7's display.
    launch: str | None = None
    # Immutable, checked-only envelope values. Never pending/body slots and never recorded as conversation text.
    envelope_checked: tuple[str, ...] = field(default=(), repr=False)
    body_checked: tuple[str, ...] = field(default=(), repr=False)
    # How it read a member no request profile declares (``Mediator.unknown_members``, refined by its project): by the
    # new rule, held for a person's approval, or refused. Its decision is made under that mode's rules
    # (``outcome.policy_for``). Read once, as it was prepared, never from the request.
    unknown_members: UnknownMembers = "check"
    # The texts the new rule read of those members as it leaves (``BodyInspection.new_members``, its final check's): a
    # request Latet rewrote records them as left with its slots' (``record_left``). Never checked-only texts.
    body_new_members: tuple[str, ...] = field(default=(), repr=False)
    # Their values as their fields (``BodyInspection.new_member_fields``), read by the final check with field rules and
    # recorded as left with them; and how the request was refused before the new rule (``new_member_refusal``), what
    # refuses it where the final check cannot read its new members in time.
    body_new_member_fields: tuple[str, ...] = field(default=(), repr=False)
    body_new_member_refusal: tuple[str, bool] | None = field(default=None, repr=False)
    body_semantic: tuple[str, ...] = field(default=(), repr=False)
    body_metadata: tuple[str, ...] = field(default=(), repr=False)
    body_rules: tuple[str, ...] = ()
    opaque_required: bool = field(default=False, init=False, repr=False)
    body_authority: tuple[str, ...] = ()
    body_input: bytes | str = field(default=b"", repr=False)
    body_ledger: Ledger | None = field(default=None, repr=False)
    body_upstream: Upstream | None = field(default=None, repr=False)
    # A Gemini cache's creation, whose model the GenAI SDK names as models/{id} (P2-8a, root's ruling 4).
    body_cache_create: bool = field(default=False, repr=False)
    opaque_check: EchoCheck | None = field(default=None, repr=False)
    body_scan: BodyScan | None = field(default=None, repr=False)
    body_structure: BodyFreeze | None = field(default=None, repr=False)
    # The shape its ledger last accounted (``inspect_body``'s ``accounted``): the final check accounts again only a body
    # whose shape changed since. Worker-owned, as the ledger is.
    body_shape: BodyFreeze | None = field(default=None, repr=False, compare=False)
    body_epoch: ContentEpoch | None = field(default=None, repr=False)
    body_verified_token: object | None = field(default=None, repr=False)
    body_verified: bool = False
    body_verified_payload: bytes | None = field(default=None, repr=False)
    frame_verified_payload: str | None = field(default=None, repr=False)
    body_proof: BodyProof | None = field(default=None, init=False, repr=False)
    envelope_refusal: str | None = None  # explicit safe category, independent of agent-facing wording
    # D4 (b)'s open list (``request_profiles.Admission.open``): the headers it let through at the envelope that this
    # request was prepared with, by name; and, on a request Latet rewrites, the refusal the first of them had without
    # it, which its forwarder answers (its name to the agent alone), nothing of the request masked or learnt.
    envelope_open: tuple[str, ...] = field(default=(), repr=False)
    open_refusal: EnvelopeRefused | None = field(default=None, repr=False)
    # What it carries that Latet does not know yet (``new_parts.NewPart``), each once, in reading order: its envelope's
    # (``envelope_parts``: a new model in its path, ``request_profiles.Admission.new_parts``), then its body's as it
    # leaves (its final check's reading: ``BodyInspection.new_parts``; a cancel frame's new response id). Each read with
    # every detector; its decision blocks it while one waits for a person's approval (``outcome.finalize``). Its
    # envelope's from its construction on (``__post_init__``), so that a path that never carries its body's still
    # holds them (fails closed); set whole by ``carry``. The client's text: never in its repr.
    new_parts: tuple[NewPart, ...] = field(default=(), repr=False)
    envelope_parts: tuple[NewPart, ...] = field(default=(), repr=False)
    # Of its parts that wait under its way, those approvals admitted before its reviewers were asked (by
    # ``NewParts.admission``'s reading, each by ``NewPart.key``): set on the event loop by its sender, so that a request
    # every part of which is approved is read by its reviewers as any other (``waiting``), and one any part of which
    # still waits is shown to none. Empty until then.
    parts_admitted: frozenset[tuple[str, str, str, str, str]] = field(default=frozenset(), repr=False)
    # The IDs and cache keys as its body sent them, by part (``BodyInspection.part_examples``): what a card's example
    # is cut from where it waits (``CardBook.blocked``), and dropped by its sender once its decision is made. The
    # client's text: never in its repr.
    part_examples: dict[tuple[str, str, str, str, str], str] = field(default_factory=dict, repr=False, compare=False)
    # Whether the approvals its decision used are still in force as they are held now (its sender's, vetted again as
    # it leaves: ``outcome.sendable``), None for a decision that used none.
    parts_current: Callable[[], bool] | None = field(default=None, repr=False, compare=False)
    # A request Latet only checks whose texts were not kept as sent by its check because parts of it waited: the
    # conversation's scope they are kept in once it leaves (``Mediator.left``), its new members' texts never.
    record_scope: str | None = field(default=None, repr=False, compare=False)
    # The request profile its WebSocket's handshake was admitted by (a turn's), which its words are told by when it
    # waits (``profile_ids.agent_label``). A request over HTTP has its envelope proof's.
    profile: str | None = None
    # A decider of the company's approval of its texts (Latet Enterprise, ``live_prepared``), not taken yet: taken in
    # its conversation once it leaves (``Mediator.approval_given``), never before.
    decider_approval: DeciderApproval | None = field(default=None, repr=False, compare=False)
    # Declared removable body members taken out before the send (Codex's client_metadata), by name.
    body_removed: tuple[str, ...] = ()
    # A worker construction index for selected occurrence ordinals. Discarded once immutable blocks/images own
    # their selected ordinals; the finishing event loop shares those tuples directly.
    record_positions: Mapping[tuple[int, Any], tuple[int, ...]] = field(init=False, repr=False, compare=False)
    # An edited refusal's logical JSON, only when the unsent original bytes no longer describe its arena.
    record_body: bytes | str | None = field(default=None, init=False, repr=False, compare=False)
    record_error: str | None = field(default=None, init=False, repr=False, compare=False)

    # Worker-owned representations. Only JsonRef subtrees retain container checks, private to this arena;
    # decisions and snapshots share their immutable strings alone.
    freeze_generation: object = field(default_factory=object, init=False, repr=False, compare=False)
    frozen_slots: tuple[SlotRef, ...] = field(default=(), init=False, repr=False, compare=False)
    frozen_texts: tuple[str, ...] = field(default=(), init=False, repr=False, compare=False)
    frozen_outbound: tuple[str, ...] = field(default=(), init=False, repr=False, compare=False)
    frozen_json: dict[int, FrozenText] = field(default_factory=dict, init=False, repr=False, compare=False)
    frozen_image_data: tuple[tuple[object, str, str | EncodedImage | None], ...] = field(
        default=(), init=False, repr=False, compare=False
    )
    record_blocks: tuple[_Block, ...] = field(default=(), init=False, repr=False, compare=False)
    record_images: tuple[_Image, ...] = field(default=(), init=False, repr=False, compare=False)
    # A WS frame's exact final representation, set/refreshed in the worker. None for an HTTP arena.
    frame_payload: str | None = field(default=None, init=False, repr=False, compare=False)
    # Whether a request exception may apply to its body at all: never a WebSocket frame's (F-2), which an unknown
    # member's refusal then says (``BodyRefused``, P2-7 review I-8).
    body_excepted: bool = field(default=True, init=False, repr=False, compare=False)
    frame_body: bytes | None = field(default=None, init=False, repr=False, compare=False)
    frame_count: int | None = field(default=None, init=False, repr=False, compare=False)
    frame_compact: bool = field(default=False, init=False, repr=False, compare=False)
    # Built by a worker that refreshes its recording itself once its final check is done, on every way out
    # (``_mark_outbound``, ``mask_ws_frame``, ``discard_unadmitted_content``): not refreshed as it is built too (P2-8).
    recorded_later: InitVar[bool] = False

    def passed_unread(self) -> None:
        """A byte of its answer passed on as it came (``Forwarder``): where Latet does not read its content type
        (``unread_answer``), the answer is `not-checked`, once (``RestoreContext.unread``); an empty one never is."""
        if self.unread_answer:
            self.unread_answer = False
            if self.restored_by is not None:
                self.restored_by.unread()

    def carry(
        self, parts: Sequence[NewPart], examples: Mapping[tuple[str, str, str, str, str], str] | None = None
    ) -> None:
        """``parts``, what its body carries that Latet does not know yet as it leaves, after its envelope's: its
        ``new_parts``; ``examples``, its IDs and cache keys as sent, by part. A new model among them is recorded by its
        category alone (design §1): the name the client chose is no longer the model it is recorded with."""
        self.new_parts = (*self.envelope_parts, *parts)
        self.part_examples = dict(examples or {})
        if any(part.kind == "model" for part in self.new_parts):
            self.model = None

    def waiting(self) -> tuple[NewPart, ...]:
        """Its parts that wait for a person's approval under its way (``new_parts.waiting``) and that no approval
        admitted before its reviewers were asked (``parts_admitted``): while any does, its decision blocks it, and no
        reviewer is asked about it first."""
        return tuple(
            part for part in waiting(self.unknown_members, self.new_parts) if part.key() not in self.parts_admitted
        )

    def discard_unadmitted_content(self, reason: str, code: str | None = None) -> None:
        """Keep the exchange's categorical refusal and its release owner."""
        self.block_reason = reason
        self.envelope_refusal = code
        self.body = self.body_input = b""
        self.document = None
        self.model = None
        self.pending = []
        self.masked = []
        self.reviews = []
        self.outbound = []
        self.outbound_slots = []
        self.number_blocks = []
        self.images = []
        self.body_scan = self.body_ledger = self.body_structure = self.body_shape = None
        self.body_checked = self.body_semantic = self.body_metadata = self.body_new_members = ()
        self.body_new_member_fields = ()
        self.body_new_member_refusal = None
        self.part_examples = {}
        self.body_rules = self.body_authority = ()
        self.leaks = []
        self.close_receipt()
        self.opaque_check = None
        self.body_proof = None
        self.body_verified = False
        self.body_verified_payload = None
        self.frame_payload = self.frame_verified_payload = None
        self.frame_body = None
        self.refresh_recording()

    def __post_init__(self, recorded_later: bool) -> None:
        if self.envelope_parts and not self.new_parts:  # a new model in its path waits even if nothing carries more
            self.new_parts = self.envelope_parts
        if any(part.kind == "model" for part in self.new_parts):  # recorded by its category alone, as ``carry`` does
            self.model = None
        if not recorded_later:
            self.refresh_recording(logical=bool(self.block_reason and any(w.state == WITHHELD for w in self.images)))

    def refresh_recording(self, *, logical: bool = False, serialized: bytes | None = None) -> None:
        """Refresh selected occurrence identities after a worker changes the document or its references. Production
        document constructors and all calls here run in workers; recording an exchange never walks its arena.
        Failure loses the record alone, latched by its type without retaining an exception or its traceback."""
        self.freeze_inputs()  # transport correctness is independent of recording allocation/failure
        if self.record_error is not None:
            return
        try:
            self._refresh_recording(logical=logical, serialized=serialized)
        except Exception as exc:
            self.record_positions = _NO_RECORD_POSITIONS
            self.record_body = None
            self.record_blocks = self.record_images = ()
            self.frozen_image_data = ()
            self.record_error = type(exc).__name__

    def _refresh_recording(self, *, logical: bool, serialized: bytes | None) -> None:
        needed = set()
        for slot in chain((slot for slot, _, _ in self.pending), self.outbound_slots):
            needed.add((id(slot.container), slot.key))
            given = slot.source_input if slot.kind == SlotKind.TOOL_RESULT else None
            if given is not None and isinstance(given[0], dict):
                needed.add((id(given[0]), given[1]))
        needed.update((id(work.ref.holder), work.ref.key) for work in self.images)
        needed.update((id(ref.container), ref.key) for ref, _, _ in self.number_blocks)
        self.record_positions = MappingProxyType(record_positions(self.document, needed))
        self.record_body = None
        if logical and self.document is not None:
            self.record_body = serialized if serialized is not None else dumps_compact(self.document)
        self._freeze_images()  # image recording allocation failures drop only the record
        self.record_blocks = build_record_blocks(self)
        self.record_images = build_record_images(self)
        # The immutable blocks/images now own the selected ordinal tuples; their construction map is redundant.
        self.record_positions = _NO_RECORD_POSITIONS

    def freeze_inputs(self) -> None:
        """Called only in preparation workers, after every edit, including exceptional reviewer exits."""
        if self.body_verified and (
            self.body is not self.body_verified_payload or self.frame_payload is not self.frame_verified_payload
        ):
            self.body_verified = False
            self.block_reason = (
                self.block_reason or "request bytes changed after the final check; send the request again"
            )
        previous = self.frozen_json
        frozen: dict[int, FrozenText] = {}

        def text_of(slot: SlotRef) -> str:
            if isinstance(slot, JsonRef):
                held = frozen.get(id(slot)) or freeze_text(slot, previous.get(id(slot)))
                frozen[id(slot)] = held
                return held.text
            value = slot.get()
            return value if isinstance(value, str) else ""

        self.frozen_slots = tuple(slot for slot, _, _ in self.pending)
        self.frozen_texts = tuple(text_of(slot) for slot in self.frozen_slots)
        self.frozen_outbound = tuple(text_of(slot) for slot in self.outbound_slots)
        self.frozen_json = frozen
        if self.frame_payload is not None and not self.block_reason:
            if self.amended and self.body is not self.frame_body:
                # Reviews already wrote the final body here. Decode only a newly written body, off the event loop.
                self.frame_payload = self.body.decode()
                self.frame_body, self.frame_compact = self.body, True
            elif self.frame_count != self.masked_count and not self.frame_compact:
                # The baseline relay rewrites on a count-only review too, even with no changed slot text.
                self.frame_payload = dumps_compact(self.document)
                self.frame_compact = True
            self.frame_count = self.masked_count
            self.frame_verified_payload = self.frame_payload
        self.freeze_generation = object()  # any later worker refresh invalidates an already minted seal
        self.body_proof = None
        self.opaque_required = ECHO_RULE in self.body_rules
        if self.body_structure is not None and not self.body_structure.unchanged():
            self.body_verified = False
            self.block_reason = (
                self.block_reason or "request body changed after the final check; send the request again"
            )
        if (
            self.body_epoch is not None
            and self.body_verified_token is not None
            and self.body_verified_token is not self.body_epoch.token
        ):
            self.body_verified = False
            self.block_reason = (
                self.block_reason or "request values changed after the final check; send the request again"
            )
        # The body revision its protocol is read by (``body_selectors.revision``): a protocol with none mints no proof.
        read_by = self.protocol
        known = read_by is not None and read_by in body_selectors.HISTORY
        profile = body_selectors.revision(read_by) if known and read_by is not None else None
        if self.body_verified and not self.block_reason and self.body_ledger is not None and profile is not None:
            self.body_proof = BodyProof(
                self.body_input,
                self.frame_payload if self.frame_payload is not None else self.body,
                self.freeze_generation,
                len(self.body_ledger.raw),
                len(self.body_ledger.active),
                self.body_ledger.retained,
                self.body_rules,
                self.body_checked,
                profile,
                self.body_verified_token,
                self.body_ledger.receipts,
                tuple(self.body_ledger.final[path][0] for path in self.body_ledger.active),
                self.body_authority,
            )

    def _freeze_images(self) -> None:
        """Freeze recording-only image carriers without making an extra canonical payload before review."""
        images = []
        for n, work in enumerate(self.images):
            raw = work.ref.holder.get(work.ref.key)
            old = self.frozen_image_data[n] if n < len(self.frozen_image_data) else None
            if work.state == WITHHELD:
                data = None
            elif (canonical := work.current_original) is not None:
                data = canonical
            elif work.ref.form == "base64":
                data = raw
            elif old is not None and old[0] is raw and old[1] == work.ref.form and old[2] is not None:
                data = old[2]
            else:
                if not isinstance(raw, str):
                    raise TypeError("an image carrier is not text")
                data = EncodedImage(raw, work.ref.form)
            images.append((raw, work.ref.form, data))
        self.frozen_image_data = tuple(images)

    def opaque_current(self) -> bool:
        """Constant-time receipt gate after any await, before the sealed request/frame is authorized."""
        check = self.opaque_check
        return not self.opaque_required or (
            check is not None and bool(check.found) and time.monotonic() < check.expires
        )

    def inputs_unchanged(self) -> bool:
        if self.body_structure is not None and not self.body_structure.unchanged():
            return False
        return self.slots_unchanged()

    def slots_unchanged(self) -> bool:
        """Its selected texts as frozen: the very slots, each holding the text frozen (a JSON document's nested objects
        too, never serialized again); its body's whole shape is not walked here (``freeze_inputs`` walks it, in the
        worker). What the event loop checks before a decision is sent (``outcome.sendable``), in the slots' count."""
        if len(self.pending) != len(self.frozen_slots):
            return False
        try:
            for (slot, _, _), held, text in zip(self.pending, self.frozen_slots, self.frozen_texts, strict=True):
                if slot is not held:
                    return False
                json_text = self.frozen_json.get(id(slot))
                if json_text is not None:
                    if not json_text.unchanged(slot):
                        return False
                elif slot.get() is not text:
                    return False
        except Exception:
            return False
        return True

    @property
    def held(self) -> bool:
        """Whether its conversation's vault held for its answer (a hold taken, released since or not)."""
        return self.lease is not None and self.lease.taken

    @property
    def hold(self) -> object | None:
        """The handle its lease holds (what the vault counted its hold in), None without one."""
        return self.lease.handle if self.lease is not None else None

    @property
    def released(self) -> bool:
        return self.lease is not None and self.lease.released

    def close_receipt(self) -> None:
        """Release the input evidence after its final send/refusal; capture keeps only the scope/hash interface."""
        if self.opaque_check is not None:
            self.opaque_check.close()


def _release_given_up(future: Future[Any]) -> None:
    """``Mediator.run_held``'s step ended after its request was given up: the lease of what it returned released, once
    (in the thread it ended in, or at once when it had ended already)."""
    if future.cancelled() or future.exception() is not None:
        return
    found = future.result()
    for item in found if isinstance(found, tuple) else (found,):
        if isinstance(item, Prepared):
            item.close_receipt()
            if item.lease is not None:
                item.lease.release()


def _counted(body: dict[str, Any], ledger: Ledger | None = None, *, projection: bool = False) -> dict[str, Any] | None:
    """The request a Bedrock token count carries, in base64 (``input.invokeModel.body``); None when
    it holds anything else, beside it too (a ``converse`` request Latet would not read), or gives a key
    twice in an object (it leaves as it came, the copy Latet did not read in it)."""
    try:
        wrapper = body["input"]["invokeModel"]
        if set(body) != {"input"} or set(body["input"]) != {"invokeModel"} or set(wrapper) != {"body"}:
            return None
        decoded = base64.b64decode(wrapper["body"], validate=True)
        if ledger is not None:
            if projection:
                ledger.projected_embedded(decoded)
            else:
                ledger.embedded(decoded)
        inner = wellformed.read(decoded)
    except BodyRefused:
        raise
    except (KeyError, TypeError, ValueError, binascii.Error):
        return None
    return inner.doc if isinstance(inner.doc, dict) and not inner.repeated and not inner.mended else None


# D5: a request of a project where Latet is off is refused (0.11 sends no request unread), whether its project came from
# a binding Latet made (trusted) or from what the request says (a claim, R-83), with how to go on without Latet there.
_OFF_ADVICE = (
    "Latet sends no request from there; turn it on for the project (`latet project on` in its folder, or the "
    "project's switch in the dashboard), or reach the provider directly for this folder by starting the agent "
    "without Latet's address"
)
OFF_THERE = f"Latet is off in this project: {_OFF_ADVICE}"
CLAIMED_OFF = f"request claimed a project where Latet is off: {_OFF_ADVICE}"
# Bedrock and Vertex carry many models' requests: Latet reads Claude's (its messages), and sends no other.
_NOT_MESSAGES = (
    "Latet reads Claude's messages on Bedrock and Vertex, and this request is not one, so it does not send it"
)
# A request Latet only checks leaves as it came: one whose body gives a key twice would leave with the copy Latet did
# not read (it reads the last, as Python's json does). One it rewrites leaves written anew from what it read.
_MENDED = "Latet cannot send a verify-only request containing an incomplete character; repair the text and try again"
# What a request carries that Latet does not read, as a refusal made before its content is read keeps it: these fixed
# kinds alone (the dashboard's uninspected flags), never a type name the client wrote.
_UNREAD_KINDS = frozenset({"image", "audio", "video", "file", "document"})


def _unread_kinds(unread: list[str]) -> list[str]:
    return [kind if kind in _UNREAD_KINDS else "other" for kind in unread]


_TWICE = (
    "this request's body gives a key twice in one of its objects, and Latet reads one copy of it: as it came, the "
    "request would leave with the other unread, so Latet does not send it"
)
# A coded body leaves as Latet read it, never as the container it came in (G2 review I-1): a coding can carry bytes its
# decoder skips. One Latet rewrites leaves encoded again; one it only checks would leave as it came, so it is refused,
# under the code a content-encoding outside its profile's values has. No client Latet supports compresses those.
_CODED_CODE = "envelope-header-value"
_CODED = (
    f"request envelope refused ({_CODED_CODE}): header content-encoding: Latet checks this request and sends it as it "
    "came, never rewritten, so it does not send a compressed body; send the body uncompressed, without a "
    "content-encoding header"
)
# What Latet reads and nothing else: a body it does not read is refused, saying why, on a computer as on a server (one
# code path, so its words are true on both). A request with no body has nothing to read: a GET of the models list
# passes.
_READ_BODIES = "messages, chat completions, completions, responses, embeddings or Gemini's generateContent"
_NOT_AN_OBJECT = (
    "Latet reads a model's call as a JSON object, and this request's body is not one, so it does not send it"
)


def _defined(protocol: str | None, body: dict[str, Any], tools: BodyScan) -> None:
    """Select tool descriptions and schemas without imposing masking or off policy."""
    if protocol in ("anthropic", "chat", "responses"):
        definitions(body.get("tools"), tools)
    if protocol == "anthropic":
        anthropic.added_tools(body, tools)
    if protocol == "gemini":
        gemini.definitions(body, tools)
    if protocol == "chat":
        definitions(body.get("functions"), tools)
        given = body.get("response_format")
        if isinstance(given, dict) and given.get("type") == "json_schema":
            output_format(given.get("json_schema"), tools)
    if protocol == "responses" and isinstance(body.get("text"), dict):
        output_format(body["text"].get("format"), tools)


def _projected_request_safe(
    body: dict[str, Any],
    protocol: str,
    upstream: Upstream,
    ledger: Ledger,
    shape: str | None,
    grants: Any = None,
    *,
    unknown_members: UnknownMembers = "check",
) -> bool:
    if shape == "bedrock-count":
        decoded = _counted(body, ledger, projection=True)
        if decoded is None:
            raise BodyRefused("shadow wrapper")
        body = decoded
    if shape is not None and not isinstance(body.get("messages"), list):
        raise BodyRefused("shadow shape")
    try:
        scan = _scan(protocol, body)
        _defined(protocol, body, scan)
    except (TypeError, KeyError) as error:
        raise BodyRefused("shadow shape") from error
    if scan.unreadable:
        raise BodyRefused("shadow shape")
    return ledger.declared_scan_safe(scan, projection=True) and declared_body_safe(
        body, protocol, upstream, scan, ledger, projection=True, grants=grants, unknown_members=unknown_members
    )


def _unread_fields(fields: Sequence[str]) -> str:
    """Why Latet refuses a request that holds content in a form it does not read (``BodyScan.unreadable``), in words
    that name no content, on a computer as on a server."""
    what = ", ".join(sorted(set(fields)))
    return f"Latet reads the content of a model's call, and this request holds {what}, so it does not send it"


def _unread_body(method: str) -> str:
    """Why Latet refuses a request with a body it does not read, on a computer as on a server: its method, or its
    endpoint."""
    if method != "POST":
        return (
            f"Latet reads the body of a model's call, made by POST, and this is a {method} request with a body, so it "
            "does not send it"
        )
    return (
        f"Latet reads the body of a model's call ({_READ_BODIES}), and this request is to another endpoint, one it "
        "does not read yet (Google's Interactions API, the Batch API, file uploads and image generation among them), "
        "so it does not send it"
    )


# Why Latet refuses a client's WebSocket frame: what it is (never its content, which it did not read).
_UNREAD_FRAME = (
    "Latet reads the turns of a WebSocket (response.create frames), and this is {what}, so it does not send it"
)
# Why Latet refuses a turn whose new parts would wait when it was read with no destination (``mask_ws_frame`` given no
# upstream): an approval is looked up by the destination its connection was opened to, and it names none, so nothing
# is looked up and nothing could approve it (notes/unknown-values-design.md §4). Latet's words, never the turn's.
NO_DESTINATION = (
    "this turn carries something this version of Latet does not know yet, and it was read with no destination an "
    "approval could name, so it is not sent"
)
# The frames a client may send that the protocol defines with no content, and the fields they hold: a server passes
# them as they came (cancelling a turn), and refuses one that holds anything else.
_CONTENTLESS = frozenset({"response.cancel"})
_CONTENTLESS_FIELDS = frozenset({"type", "event_id", "response_id"})


def _contentless(frame: Any, repeated: bool) -> bool:
    """Whether a client's WebSocket frame is one the protocol defines with no content (``_CONTENTLESS``), holding no
    field but its own (an id), each given once."""
    return (
        isinstance(frame, dict)
        and frame.get("type") in _CONTENTLESS
        and not repeated
        and frame.keys() <= _CONTENTLESS_FIELDS
        and all(isinstance(value, str) for value in frame.values())
    )


def _model(body: dict[str, Any]) -> str | None:
    model = body.get("model")
    return model if isinstance(model, str) else None


P = ParamSpec("P")
R = TypeVar("R")


class Mediator:
    def __init__(
        self,
        engine: Engine,
        verifier: Verifier,
        approvals: Approvals | None = None,
        given: Given | None = None,
        echoes: Echoes | None = None,
    ) -> None:
        self.engine = engine
        self.verifier = verifier
        self.echoes: Echoes = echoes if echoes is not None else LocalEchoes()
        self.images = ALLOW  # whether requests that carry images and documents are sent (the global rules)
        self.ocr = True  # the text in images is read (the global rules), when the models are installed
        self.vision: ImageMasking | None = None  # reads and paints images, once the models are installed
        # At most this many personal values in one tool output (the global setting; projects have theirs).
        self.dump_guard: int | None = None
        # What an agent's answer with a place where a fake may be left gets (``Config.leftovers``, plan 2's Task 12a):
        # `report` (it goes on, reported on the exchange) or `hold` (a tool call with one is never passed on). The
        # global setting; projects have theirs (``holds``).
        self.leftovers: str = "report"
        # The local reviewer, when it is on, and its global settings (projects may read more or less).
        self.reviewer: Reviewer | None = None
        self.llm_review: LlmReview | None = None
        self.on_review: Callable[[ReviewRecord], None] | None = None  # the dashboard's record of reviews
        self.retired: list[Reviewer] = []  # reviewers of earlier settings, closed on the event loop
        # The Live Reviewer's global settings (projects may turn it on or off) and its queue.
        self.live_review: LiveReview | None = None
        self.approvals = approvals if approvals is not None else Approvals()
        self.approvals.is_surrogate = engine.vault.is_surrogate
        self.approvals.is_allowed = lambda batch, value: self._masker(self.engine.session(batch.session)).allow.allows(
            value
        )
        # Each conversation's texts as they were masked for it: sent again there, a text leaves as it left before,
        # whatever the vault has learnt since, once it is known to have left so (``_leaves_as_it_left``). This
        # process's memory on a computer, Valkey on a Latet server (any instance serves a conversation's next request).
        self.given: Given = given if given is not None else LocalGiven()
        # Each text found fit to leave again as it was kept (by a keyed hash of its key and of that text), with the
        # vault's version then: checked again once the vault has changed.
        self._as_it_left: LRU[bytes, tuple[int, bool]] = LRU(50_000)
        # What the last step of masking read of each text (``_step``): by a keyed hash of the conversation, where the
        # text sits, the ids typed before it and the text, the marks' count it was read at and the places it wrote a
        # fake in, each with its entry. Read with the same count, it is written so again without being read; read
        # again whole once the count moved, keeping its choices (design section 4, "Kept"). And each JSON document kept
        # as it left that the step read value by value and wrote nothing in (``_step_kept``): by its text and what
        # decides the reading, not parsed again while the count stays.
        self._stepped: WeighedLRU[bytes, tuple[int, tuple[Choice, ...]]] = WeighedLRU(
            50_000, lambda kept: _STEPPED_BYTES + _STEPPED_PLACE_BYTES * len(kept[1])
        )
        # The same of a JSON document's values and keys, read at once (``_step_values``): by a keyed hash of where it
        # sits and of every value as masked, the places it wrote a fake in, each with its value's index.
        self._stepped_values: WeighedLRU[bytes, tuple[int, tuple[tuple[int, int, int, str], ...]]] = WeighedLRU(
            10_000, lambda kept: _STEPPED_BYTES + _STEPPED_PLACE_BYTES * len(kept[1])
        )
        # Each reading of the two that read the conversation's entries and wrote nothing, by the same keyed hash but
        # the conversation's name (``_read_before``): the marks' count and the conversation's count it was read at,
        # with the ids it found (``ReadBefore``, weighed at what it keeps alive); a text read again once the
        # conversation was shown more, as a request's texts are when one of them taught the vault a value
        # (``settle``), stands unread where none of what it was shown since is found in it (``Engine.found_since``;
        # 0.19.1's Task 6, the survey's R1).
        self._read_before: WeighedLRU[bytes, ReadBefore] = WeighedLRU(_READ_BEFORE, ReadBefore.weight)
        # The parts of each conversation's K (``_kept_key``) that come before a text's own, by the conversation and the
        # way its texts sit there (their kind, flags, path and tool, whether its marked entries are named), each made
        # once while none of what it was made at moves (``_kept_part``; 0.19.1's Task 4, the survey's K1).
        self._kept_parts: WeighedLRU[tuple[str, SlotKind, str, str, str, bool], _KeptPart] = WeighedLRU(
            _KEPT_PARTS, _KeptPart.weight
        )
        self._outbound_seen: LRU[bytes, bool] = LRU(50_000)  # tool calls said already (history repeats them)
        self.loop: asyncio.AbstractEventLoop | None = None  # the daemon's, for what threads publish
        # The Live Reviewer's batches opened here and waiting (``hold_live``): their texts are here alone, so their
        # previews are made again here when the rules or the vault change before you decide (``live_changed``), and the
        # dashboards shown what will leave. One refresh at a time, and one more when they change meanwhile.
        self._held_live: dict[str, _HeldLive] = {}
        self._refreshing: asyncio.Task[None] | None = None
        self._refresh_again = False
        self._refresh_asked = False  # by a thread, and not taken by the loop yet
        self._content_epoch = ContentEpoch()
        # How a member no request profile declares is read here: the settings in use say it, raised to the company's
        # floor (``Runtime.apply_config``); a project may only tighten it (``_reads_new_members``). Never a request's
        # word.
        self._unknown_members: UnknownMembers = "check"
        engine.vault.on_change = self.live_changed
        # Claude Code's auto mode reviewer is sent the OS user name and paths, which no plugin can
        # mask: the details the user lets through to it (auto_mode_review), the rest blocks the review
        # (auto mode then asks the user instead).
        self.review = ReviewPolicy()
        # Masking and verification never run on the event loop, nor the restore of a large answer
        # (RESTORED_ON_LOOP): a long block (or the local name model) must not stall the other agents'
        # streams. The Claude Code plugin has a thread of its own, so its hooks (10 s budget) never
        # wait behind a large proxied request.
        self.executor = ThreadPoolExecutor(1, thread_name_prefix="latet-engine")
        self.bridge_executor = ThreadPoolExecutor(1, thread_name_prefix="latet-bridge")
        # The marks of the values an answer gives back are written on a thread of their own before its event goes out
        # (``marked_off_loop``), their automata compiled there after it: the engine's one thread may be reading another
        # conversation's document for seconds, and an answer waits for its mark alone.
        self.marks_executor = ThreadPoolExecutor(1, thread_name_prefix="latet-marks")
        # The texts of the requests that have left, waiting to be read ahead on the engine's thread (``read_next``),
        # each with its request's selection and the bytes it keeps alive (``_ahead_bytes``), and those bytes together;
        # whether a turn of that reading is handed to the thread.
        self._next: deque[tuple[int, Callable[[], None]]] = deque()
        self._next_bytes = 0
        self._next_running = False
        self._next_lock = threading.Lock()
        self.provenance = _AcceptedProvenance(self.executor)
        # On a Latet server, the bytes a request's body may decode to (its max_request_mb, which bounds it on the wire
        # too): a few KiB that would inflate past it stop the request (DecodedTooLarge), never fill the memory every
        # identity's space shares. None on a computer: decoded as it always was.
        self.body_limit: int = 32 << 20
        # An identity's space on a Latet server (its app sets it: ``create_app``). The server masks and never trusts a
        # computer: what a computer sends as it came because Latet does not read it, the server refuses, saying why (an
        # image it could not read on a request it only checks, a WebSocket frame or a body it does not read).
        # Payload-free saturating D4 count. P2-5/P2-7 project runtime status into the dashboard.
        self.envelope_removed_headers = 0
        # Payload-free saturating count of declared removable body members that left removed (P2-5/P2-7 show it).
        self.body_removed_members = 0
        # This identity's answers restored on the event loop, one step of one answer at a time (``RESTORING_AT_ONCE``):
        # however many streams it has, the others wait their turn, and the loop serves every other identity between
        # two of its steps.
        self.restoring = asyncio.Semaphore(RESTORING_AT_ONCE)

    @staticmethod
    def _request_work(fn: Callable[[], R]) -> Callable[[], R]:
        selected = request_scope.get()
        if selected is None:
            return fn

        def scoped() -> R:
            token = request_scope.set(selected)
            try:
                return fn()
            finally:
                request_scope.reset(token)

        return scoped

    async def run(self, fn: Callable[P, R], *args: P.args, **kwargs: P.kwargs) -> R:
        loop = self.loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self.executor, self._request_work(lambda: fn(*args, **kwargs)))

    async def run_held(self, fn: Callable[P, R], *args: P.args, **kwargs: P.kwargs) -> R:
        """``fn`` in the engine's thread, as ``run``, for a step that may take a hold (``prepare``, ``mask_ws_frame``):
        given up before it ends (its request cancelled), the lease of what it returns (a ``Prepared``, alone or in a
        tuple) is released as it ends, since no one else will own it (RC-REC-11 (b)); a step never started takes
        none."""
        self.loop = asyncio.get_running_loop()
        future = self.executor.submit(self._request_work(lambda: fn(*args, **kwargs)))
        try:
            return await asyncio.wrap_future(future)
        except asyncio.CancelledError:
            future.add_done_callback(_release_given_up)
            raise

    async def run_bridge(self, fn: Callable[P, R], *args: P.args, **kwargs: P.kwargs) -> R:
        loop = self.loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self.bridge_executor, lambda: fn(*args, **kwargs))

    def submit_launch(self, fn: Callable[P, R], *args: P.args, **kwargs: P.kwargs) -> Future[R]:
        self.loop = asyncio.get_running_loop()
        return self.bridge_executor.submit(fn, *args, **kwargs)

    def close(self) -> None:
        """No more work for the worker threads: each ends once what it holds is done (not waited for)."""
        self._held_live.clear()
        with self._next_lock:  # nothing more read ahead
            self._next.clear()
            self._next_bytes = 0
        task = self._refreshing
        if task is not None and not task.done():
            with contextlib.suppress(RuntimeError):  # its loop closed already
                task.get_loop().call_soon_threadsafe(task.cancel)
        self.provenance.close()
        self.echoes.close()
        self.executor.shutdown(wait=False)
        self.bridge_executor.shutdown(wait=False)
        self.marks_executor.shutdown(wait=False)

    @property
    def opaque_provenance_bytes(self) -> int:
        return self.echoes.retained_bytes

    @property
    def checked_bytes(self) -> int:
        """What the memory of texts found fit to leave as they were kept takes, at most, and the final check's of the
        texts it found clean (a server's budget of spaces counts both, beside ``Engine.cached_bytes``): their entries
        are all of one size. With them, what the last step of masking read of each text and document (and of those it
        wrote nothing in, by their key without the conversation's name: ``_read_before``), and the parts of K kept for
        each conversation (``_kept_parts``)."""
        stepped = self._stepped.weight + self._stepped_values.weight + self._read_before.weight
        stepped += self._kept_parts.weight
        return len(self._as_it_left) * _CHECK_BYTES + stepped + self.verifier.cached_bytes

    @property
    def unknown_members(self) -> UnknownMembers:
        """How a member no request profile declares is read here, as the settings in use say (``protection.
        effective_unknown_members`` of them, raised to the company's floor): by the new rule (`check`), held for a
        person's approval (`ask`), or refused as before it (`refuse`). Set by the runtime as settings apply, never by a
        request."""
        return self._unknown_members

    @unknown_members.setter
    def unknown_members(self, mode: UnknownMembers) -> None:
        """A move up ``protection.MODE_RANK`` (`check` to `ask`, `ask` to `refuse`) is a tightening, at once (design
        §2): every body checked under the looser way is read again before it can leave (the content epoch moves, as
        when the rules or the vault change). A move down, once approved, moves nothing."""
        if mode not in MODE_RANK:
            raise ValueError("not a way to read unknown members")
        tightened = MODE_RANK[mode] > MODE_RANK[self._unknown_members]
        self._unknown_members = mode
        if tightened:
            self._content_epoch.token = object()

    def holds(self, session: Session) -> bool:
        """Whether the rule "hold" applies to the answers of ``session`` (``leftovers: hold``): its project's value,
        your settings for it and its repository's latet.yaml laid over the global one (``Scope.leftovers``), else the
        global setting."""
        scope = self.engine.scope(session)
        return (scope.leftovers if scope is not None else self.leftovers) == "hold"

    def _reads_new_members(self, settings: UnknownMembers, scope: Scope | None) -> UnknownMembers:
        """How one request reads a member no request profile declares: the stricter (``protection.stricter``) of
        ``settings`` (the settings in use, read once for the request) and its project's rules (``scope``: a repository's
        latet.yaml, your settings for the folder, which may only tighten), as ``protection.effective_unknown_members``
        weighs them."""
        return settings if scope is None else stricter(settings, scope.unknown_members)

    # --- requests --------------------------------------------------------------------------------

    def prepare_handshake(
        self,
        upstream: Upstream,
        path: str,
        headers: dict[str, str],
        checked: tuple[str, ...],
        session: Session,
        launch: RequestLaunch | None = None,
    ) -> Prepared:
        from latet.gateway.request_policy import LocalAuthority, session_facts

        if launch is None:  # isolated preparation seam; the actual relay always supplies typed input
            prepared = self.prepare_http(upstream, "GET", path, headers, b"", checked)
            prepared.session = session
            prepared.authority = replace(prepared.authority, session=session, facts=session_facts(session))
            return prepared
        selection = request_scope.get()
        if selection is not None:
            selection.project = selection.binding = selection.launch = selection.compared = None
        reason, unavailable = self._ws_launch_scope(session, headers, BodyScan(), launch)
        scope = self.engine.scope(session)
        off = reason == CLAIMED_OFF or (scope is not None and not scope.enabled)
        if reason is None and off:  # D5: a socket of a project where Latet is off is refused before it opens
            reason = OFF_THERE
        prepared = Prepared(
            PASSTHROUGH,
            None,
            b"",
            session,
            block_reason=reason,
            protected_unavailable=unavailable,
            off=off,
            # Its socket is decided under the rules its turns are (``mask_ws_frame``): it carries no body itself.
            unknown_members=self._reads_new_members(self.unknown_members, scope),
        )
        if selection is not None:
            prepared.project, prepared.binding, prepared.launch = selection.project, selection.binding, selection.launch
        prepared.envelope_checked = checked
        if reason is None:
            with self.engine.vault.holding():
                result = self.verifier.verify(
                    ((text, SlotKind.OTHER, False) for text in checked),
                    session.key,
                    scope=scope,
                    record=False,
                    upstream=provider_name(upstream),
                )
            if result.blocking:
                prepared.envelope_refusal = "envelope-sensitive"
                prepared.block_reason = "request envelope refused (envelope-sensitive)"
        prepared.protected_current = selection.protected_current if selection is not None else None
        prepared.authority = replace(
            LocalAuthority.capture(self.engine, upstream),
            session=session,
            facts=session_facts(session),
            off=prepared.off,
            empty=True,
        )
        return prepared

    def prepare_http(
        self,
        upstream: Upstream,
        method: str,
        path: str,
        headers: dict[str, str],
        raw: bytes,
        envelope_checked: tuple[str, ...],
        envelope_occurrences: int = 0,
        query: str = "",
        launch: RequestLaunch | None = None,
        body_grants: ProfileGrants | None = None,
        *,
        envelope_open: Sequence[tuple[str, EnvelopeRefused]] = (),
        envelope_family: str | None = None,
        envelope_parts: Sequence[NewPart] = (),
    ) -> Prepared:
        """One HTTP worker call and lookup allowance for body preparation and envelope verification together.
        ``body_grants``: the body selectors of the exceptions of the request's profile (``request_policy.body_grants``),
        of which it takes those its project allows. A request with neither a body nor an envelope text to check (a
        bodyless GET) has nothing a value could be found in: it holds no vault call, whose outermost hold asks an API
        key's store what other instances learnt since (P2-8); any text to check takes it, on both machines.
        ``envelope_open``: what D4 (b)'s open list let through at the envelope, its profile's ``envelope_family``,
        refused unless the request is one Latet only checks (``_prepare``). ``envelope_parts``: what its envelope
        carries that Latet does not know yet (its admission's ``new_parts``: a new model in its path), carried in
        ``Prepared.new_parts`` before its body's and read as they are, with every detector (design §1), within the time
        masking gives a document: past it, refused as such a model was before the rule (``envelope-resource``)."""
        parts = tuple(envelope_parts)
        if not raw and not envelope_checked and not parts:
            prepared = self.prepare(
                upstream, method, path, headers, raw, envelope_occurrences=envelope_occurrences, query=query,
                launch=launch, body_grants=body_grants, envelope_open=envelope_open, envelope_family=envelope_family,
            )  # fmt: skip
            prepared.envelope_checked = envelope_checked
            prepared.envelope_open = tuple(name for name, _ in envelope_open)
            if prepared.block_reason:
                prepared.close_receipt()
            return prepared
        with self.engine.vault.holding():
            prepared = self.prepare(
                upstream,
                method,
                path,
                headers,
                raw,
                envelope_occurrences=envelope_occurrences,
                query=query,
                launch=launch,
                body_grants=body_grants,
                envelope_open=envelope_open,
                envelope_family=envelope_family,
                envelope_parts=parts,
            )
            try:
                prepared.envelope_checked = envelope_checked
                prepared.envelope_open = tuple(name for name, _ in envelope_open)
                if not prepared.block_reason:
                    key = prepared.session.key if prepared.session is not None else f"route|{upstream.name}|{method}"
                    # A call with no body has no conversation: its rules are those of the project its launch named.
                    scope = self.engine.scope(prepared.session) if prepared.session is not None else _launched_scope()
                    if scope is not None and not scope.enabled:  # its project's rules read it even where Latet is off
                        scope = replace(scope, enabled=True)
                    try:
                        result = self.verifier.verify(
                            ((text, SlotKind.OTHER, False) for text in envelope_checked),
                            key,
                            scope=scope,
                            record=False,
                            # Its new model's name, read as masking reads a person's text (a model part shows it).
                            new_members=[part.shown for part in prepared.envelope_parts if part.shown],
                            deadline=time.monotonic() + DOCUMENT_READ_SECONDS,
                            upstream=provider_name(upstream),
                        )
                    except NewMembersUnread:  # fails closed, as before the rule
                        prepared.envelope_refusal = "envelope-resource"
                        prepared.block_reason = "request envelope refused (envelope-resource)"
                    else:
                        if result.blocking:
                            prepared.envelope_refusal = "envelope-sensitive"
                            prepared.block_reason = "request envelope refused (envelope-sensitive)"
                _refused_by_its_project(prepared)  # after every finding of its body and its envelope
                if prepared.block_reason:
                    prepared.close_receipt()
                return prepared
            except BaseException:
                prepared.close_receipt()
                if prepared.lease is not None:
                    prepared.lease.release()
                raise

    def prepare(
        self,
        upstream: Upstream,
        method: str,
        path: str,
        headers: dict[str, str],
        raw: bytes,
        *,
        envelope_occurrences: int = 0,
        query: str = "",
        launch: RequestLaunch | None = None,
        body_grants: ProfileGrants | None = None,
        envelope_open: Sequence[tuple[str, EnvelopeRefused]] = (),
        envelope_family: str | None = None,
        envelope_parts: Sequence[NewPart] = (),
    ) -> Prepared:
        from latet.gateway.request_policy import LocalAuthority, session_facts

        authority = LocalAuthority.capture(self.engine, upstream)
        # How the settings in use read a member no profile declares, read once for this request: its project may only
        # tighten it (``_reads_new_members``, its way told back in ``modes``), and what is decided before its project is
        # known is decided under them.
        settings = self.unknown_members
        modes: list[UnknownMembers] = []
        receipts: list[EchoCheck] = []
        prepared: Prepared | None = None
        selection = request_scope.get()
        if selection is not None:  # this preparation's own project: never one an earlier preparation selected
            selection.project = selection.binding = selection.launch = selection.compared = None
        try:
            prepared = self._prepare(
                upstream,
                method,
                path,
                headers,
                raw,
                envelope_occurrences=envelope_occurrences,
                query=query,
                receipts=receipts,
                launch=launch,
                body_grants=body_grants,
                envelope_open=envelope_open,
                envelope_family=envelope_family,
                envelope_parts=envelope_parts,
                unknown_members=settings,
                modes=modes,
            )
            # Only ever a tightening (``_check`` may have made one): a preparation that returned before its project was
            # known is decided under the settings' way at least.
            prepared.unknown_members = stricter(prepared.unknown_members, modes[-1] if modes else settings)
            if selection is not None and selection.protected_current is not None:
                prepared.protected_current = selection.protected_current
            if selection is not None:
                prepared.project, prepared.binding, prepared.launch = (
                    selection.project,
                    selection.binding,
                    selection.launch,
                )
                prepared.excepted = self._excepted(upstream, selection)
            prepared.authority = replace(
                authority,
                session=prepared.session,
                facts=session_facts(prepared.session) if prepared.session is not None else (),
                off=prepared.off,
                empty=not raw and prepared.protocol is None,
            )
            return prepared
        finally:
            for check in receipts:
                if prepared is None or prepared.block_reason or prepared.opaque_check is not check:
                    check.close()

    def _prepare(
        self,
        upstream: Upstream,
        method: str,
        path: str,
        headers: dict[str, str],
        raw: bytes,
        *,
        envelope_occurrences: int = 0,
        query: str = "",
        receipts: list[EchoCheck],
        launch: RequestLaunch | None = None,
        body_grants: ProfileGrants | None = None,
        envelope_open: Sequence[tuple[str, EnvelopeRefused]] = (),
        envelope_family: str | None = None,
        envelope_parts: Sequence[NewPart] = (),
        unknown_members: UnknownMembers = "check",
        modes: list[UnknownMembers] | None = None,
    ) -> Prepared:
        """``envelope_parts``: what its envelope carries that Latet does not know yet, carried before its body's
        (``Prepared.carry``) by a request this does not refuse. ``unknown_members``: how the settings in use read a
        member no profile declares, which the request's project may only make stricter once it is known
        (``_reads_new_members``: the request's own way, told in ``modes``, a call with no body's too). The
        launch-key screen is made before then, under the settings' way: where they read new members it reads them too,
        in the copy the walk reads and in each copy of a key given twice that no walk reads (``shadow_projections``).
        A project's `refuse` refuses them in the copy read, whose walk comes after the screen; a copy no walk reads is
        screened alone, under the settings' way, a launch key found in it refusing the request and nothing else of it
        (the screen reads what the walk reads, or more, never less)."""
        protocol = protocol_for(upstream, method, path)
        shape = shape_of(method, path)
        if len(raw) > self.body_limit:
            raise codec.DecodedTooLarge(self.body_limit)
        if not raw:
            reason = "a model request requires a JSON body" if protocol is not None else None
            if reason is None and envelope_open and not _bodyless_checked_only(envelope_family, headers):
                return _open_refused(envelope_open, protocol, shape)  # D4 (b): a call with no body Latet rewrites
            prepared = Prepared(PASSTHROUGH, protocol, raw, block_reason=reason, envelope_parts=tuple(envelope_parts))
            prepared.carry(())
            scope = None
            # A new model in its path is read by the way of the project its launch names, or, with no launch, of the
            # one its header claims (``x-latet-project``), whose rules only tighten (D7): an approval never admits a
            # new model a project's ``refuse`` refuses.
            claimed = (headers.get("x-latet-project", "").strip() or None) if envelope_parts else None
            if launch is not None and reason is None and (launch.presented is not None or claimed is not None):
                folder = None if launch.presented is not None else claimed
                prepared.block_reason, prepared.protected_unavailable = self._launch_scope(launch, None, folder)
                scope = _launched_scope() if prepared.block_reason is None else None
            if modes is not None:  # how it reads its envelope's new model, its project known
                modes.append(self._reads_new_members(unknown_members, scope))
            return prepared
        if protocol is None:  # a body Latet does not read: refused, on a computer as on a server
            refused = _unread_body(method)
            return Prepared(PASSTHROUGH, protocol, b"", shape=shape, block_reason=refused)
        encoding = headers.get("content-encoding")
        ledger = Ledger(envelope=envelope_occurrences)
        try:
            # Half of a character is read as U+FFFD, and a key given twice by its last copy: a request Latet rewrites
            # leaves written anew from what was read (``changed``), one it only checks with neither (``_TWICE``).
            decoded = codec.decode(raw, encoding, limit=self.body_limit)
            ledger.preflight(decoded)
            outer_stop = len(ledger.raw)
            read = wellformed.read(decoded)
        except BodyRefused as error:
            return Prepared(
                VERIFY,
                protocol,
                b"",
                shape=shape,
                block_reason=str(error),
                envelope_refusal=error.safe_code,
            )
        except codec.DecodedTooLarge:  # the forwarder answers it (413): never passed through as unreadable
            raise
        except (ValueError, codec.UnsupportedEncodingError) as exc:
            return Prepared(
                PASSTHROUGH, None, b"", shape=shape, block_reason=f"unreadable request body ({type(exc).__name__})"
            )
        body = read.doc
        if not isinstance(body, dict):
            if shape is not None:
                return Prepared(VERIFY, protocol, b"", shape=shape, block_reason=_NOT_MESSAGES)
            refused = _NOT_AN_OBJECT
            return Prepared(PASSTHROUGH, protocol, b"", block_reason=refused)
        model = _model(body) or model_of(path) or (gemini.model_of(path) if protocol == "gemini" else None)
        if shape == "bedrock-count":  # the whole request whose tokens Bedrock counts, sent in base64
            try:
                counted = _counted(body, ledger)
            except BodyRefused as error:
                return Prepared(
                    VERIFY,
                    protocol,
                    b"",
                    shape=shape,
                    block_reason=str(error),
                    envelope_refusal=error.safe_code,
                )
            if counted is None:
                reason = "Latet cannot read this token count (not a request it knows), so it does not send it"
                return Prepared(VERIFY, protocol, b"", shape=shape, block_reason=reason)
            body = counted
        if shape is not None and not isinstance(body.get("messages"), list):
            return Prepared(VERIFY, protocol, b"", shape=shape, block_reason=_NOT_MESSAGES)
        tools = BodyScan()
        try:
            scan = _scan(protocol, body)
            _defined(protocol, body, tools)
        except (TypeError, KeyError):
            return Prepared(VERIFY, protocol, b"", shape=shape, block_reason="request body refused (shape)")
        # What the exceptions of its profile could admit is screened too, whichever of them its project takes later.
        screened = body_grants.every if body_grants is not None else None
        # Refuse before any shortcut can send or retain the original text: a live launch key where nothing masks it.
        # A request Latet rewrites masks its texts, a key in them as a known secret (R-103), screened again as it
        # leaves; one it only checks (Claude Code's, Bedrock's and Vertex's, a subscription's) masks none of them.
        checked_only = verify_only(protocol, shape, headers, body)
        if envelope_open and not checked_only:  # D4 (b): what the open list alone let through, on a request rewritten
            return _open_refused(envelope_open, protocol, shape)
        if checked_only and codec.coded(encoding):
            return Prepared(
                VERIFY, protocol, b"", shape=shape, block_reason=_CODED, envelope_refusal=_CODED_CODE
            )  # fmt: skip
        try:
            protected = not (
                ledger.declared_scan_safe(scan, masked=not checked_only)
                and ledger.declared_scan_safe(tools)
                and declared_body_safe(
                    body, protocol, upstream, scan, ledger, grants=screened, unknown_members=unknown_members
                )
            )
            if not protected:
                for alternate in ledger.shadow_projections(decoded, outer_stop):
                    protected = not _projected_request_safe(
                        alternate, protocol, upstream, ledger, shape, screened, unknown_members=unknown_members
                    )
                    del alternate
                    if protected:
                        break
        except BodyRefused as error:
            return Prepared(
                VERIFY, protocol, b"", shape=shape, block_reason=str(error),
                envelope_refusal=error.safe_code,
            )  # fmt: skip
        if protected:
            return Prepared(VERIFY, protocol, b"", shape=shape, block_reason=PROTECTED_LAUNCH)
        named = _asked_once(self.engine.conversations.named)
        session = self.engine.session(_session_key(protocol, headers, body, named))
        echo_scope = opaque_scope(upstream, method, path, protocol, query)
        echo_check = EchoCheck(
            self.engine.vault.cache_key, self.echoes, echo_scope or EchoScope((), protocol), session.key, body
        )
        receipts.append(echo_check)
        stream = bool(body.get("stream"))
        if launch is None:  # isolated preparation seam; the admitted relay always hands a launch
            self._attach_project(session, headers, scan)
        else:
            claude = protocol == "anthropic" and anthropic.is_claude_code(headers, body)
            declared = headers.get("x-claude-code-session-id")
            eligible = claude and bool(declared) and session.key == f"cc:{declared}"
            reason, unavailable = self._launch_scope(launch, session, cwd_from(headers, scan), legacy_eligible=eligible)
            if reason is not None:
                return Prepared(
                    VERIFY, protocol, b"", shape=shape, block_reason=reason, protected_unavailable=unavailable,
                    off=reason == CLAIMED_OFF,
                )  # fmt: skip
        scope = self.engine.scope(session)
        if scope is not None and not scope.enabled:  # D5: 0.11 sends no request of a project where Latet is off
            return Prepared(VERIFY, protocol, b"", session, shape=shape, block_reason=OFF_THERE, off=True)
        # How this request reads a member no profile declares, its project known: once, for every walk of it.
        mode = self._reads_new_members(unknown_members, scope)
        if modes is not None:
            modes.append(mode)
        unread = scan.unread()
        if (refused := self._refuses(scope, unread)) is not None:
            # Its category alone, and what it did not read by fixed kinds: the dashboard flags what was not sent.
            return Prepared(VERIFY, protocol, b"", shape=shape, block_reason=refused, uninspected=_unread_kinds(unread))
        claude_code = anthropic.is_claude_code(headers, body)
        if checked_only and (read.repeated or read.mended):
            return Prepared(
                VERIFY, protocol, raw, session, uninspected=unread, model=model, document=body,
                pending=[(s, [], False) for s in scan.slots],
                block_reason=_TWICE if read.repeated else _MENDED, shape=shape,
            )  # fmt: skip
        # Its tools, and the format it asks the answer in. Claude Code's plugin masks the descriptions of its tools,
        # which a computer sends as they came; a server, which never trusts a computer, reads them with the schemas of
        # their parameters and the examples of their input, and checks them, as it checks the rest of its requests.
        scan.first(tools)
        if scan.unreadable:
            return Prepared(VERIFY, protocol, b"", shape=shape, block_reason=_unread_fields(scan.unreadable))
        selected = request_scope.get()
        grants = body_grants.chosen(self._excepted(upstream, selected)) if body_grants is not None else None
        # A Gemini cache's creation (POST .../cachedContents), whose model the GenAI SDK names as models/{id}.
        cache_create = protocol == "gemini" and method == "POST" and path.rstrip("/").endswith("/cachedContents")
        try:
            inspected = inspect_body(
                body,
                protocol,
                upstream,
                scan,
                checked_only,
                ledger,
                echo_check.rules(body) if echo_scope else {},
                grants=grants,
                cache_create=cache_create,
                unknown_members=mode,
            )
        except BodyRefused as error:
            return Prepared(
                VERIFY,
                protocol,
                b"",
                shape=shape,
                block_reason=str(error),
                envelope_refusal=error.safe_code,
            )
        if any(not safe_text(text) for text in chain(inspected.checked, inspected.call_numbers)):
            return Prepared(VERIFY, protocol, b"", shape=shape, block_reason=PROTECTED_LAUNCH)
        # What the new rule read, joined strings included, which the screen before it reads one by one where D6's
        # string case takes a list in the copy read: a live launch key split across them stops it here.
        if any(not safe_text(text) for text in chain(inspected.new_members, inspected.new_member_fields)):
            return Prepared(VERIFY, protocol, b"", shape=shape, block_reason=PROTECTED_LAUNCH)
        body_metadata: tuple[str, ...] = ()
        if scan.uninspected:
            return Prepared(
                VERIFY,
                protocol,
                raw,
                session,
                document=body,
                pending=[(s, [], False) for s in scan.slots],
                block_reason="Latet cannot read this document, audio or remote media, so it does not send it",
            )
        reads = scope.ocr if scope is not None else self.ocr
        if scan.images and (not reads or self.vision is None or not self.vision.available):
            if reads and self.vision is not None:  # the text recognition down, not images the settings leave unread
                self.vision.refused_unavailable()
            return Prepared(
                VERIFY,
                protocol,
                raw,
                session,
                document=body,
                pending=[(s, [], False) for s in scan.slots],
                block_reason=NO_OCR,
            )
        if checked_only:
            try:
                body_metadata = tuple(
                    text
                    for index, image in enumerate(scan.images)
                    for text in inspect_image(image.data(), partial(ledger.metadata, index)).texts
                )
                ledger.finish()
            except BodyRefused as error:
                return Prepared(
                    VERIFY,
                    protocol,
                    raw,
                    session,
                    document=body,
                    block_reason=str(error),
                    envelope_refusal="coverage-limit",
                )
            except UnreadImage as error:
                return Prepared(
                    VERIFY,
                    protocol,
                    raw,
                    session,
                    document=body,
                    pending=[(s, [], False) for s in scan.slots],
                    block_reason=str(error),
                )
        works = self._read_images(scan, scope, modify=not checked_only)
        if any(not safe_text(text) for text in chain(body_metadata, (work.text for work in works))):
            return Prepared(VERIFY, protocol, b"", shape=shape, block_reason=PROTECTED_LAUNCH)
        unread = scan.uninspected + ["image"] * len(self._unread(scan, works))
        refused = self._refuses_unmasked(scope, unread)
        if refused is None and checked_only:
            refused = self._not_read_here(scan, works, scope)
        if refused is not None:
            return Prepared(
                VERIFY, protocol, raw, session, uninspected=unread, model=model, document=body,
                pending=[(s, [], False) for s in scan.slots], block_reason=refused, images=works, shape=shape,
            )  # fmt: skip
        if checked_only:
            body_checked = tuple(inspected.checked) + body_metadata
            review = anthropic.is_auto_mode_review(body)
            policy = self.review if review else None
            # Its own verifier scope: the plugin's final check (same session) must not mark blocks sent.
            # Reviews have one per policy: a detail blocked again after being let through blocks again.
            sent_scope = f"gw|{session.key}"
            if policy is not None:
                sent_scope = f"review|{','.join(sorted(policy.allowed))}|{session.key}"
            slots = [(s.get(), s.kind, s.from_model) for s in scan.slots]
            # A card's or a phone's fake of the vault written as its digits alone leaves, wherever the request holds it,
            # as the plugin's final check lets it (``fakes_in``): the last step writes one in a tool's result where the
            # plugin's calls put numbers back, and the model copies it in its next call (Task 15's review, I2).
            fakes = fakes_in(self.engine.vault, chain((text for text, _, _ in slots), body_checked))
            # What the model wrote, exactly so, leaves: known only of Claude Code's conversations (``read_written``, and
            # the plugin's tool calls). Another client's assistant turns are its own texts.
            written = partial(self.verifier.written_source, session.key) if claude_code else None
            # A clean text check cannot publish sent-history authority for a refused body.
            # Keep the same check/budget path, including its blocking and source evidence.
            waits = waiting(mode, (*envelope_parts, *inspected.new_parts))
            try:
                result = self.verifier.verify(
                    slots,
                    sent_scope,
                    policy,
                    scope,
                    written=written,
                    fakes_written=fakes,
                    checked_only=body_checked,
                    # What the new rule read, as masking reads a person's text, recorded as sent with the slots' texts;
                    # the name model's reading of it within the time masking gives a document's.
                    new_members=inspected.new_members,
                    new_member_fields=inspected.new_member_fields,
                    deadline=time.monotonic() + DOCUMENT_READ_SECONDS,
                    # Recorded as sent only where it may leave: never one that waits, which is not sent here. One its
                    # parts' approvals let through has its slots' texts kept as sent once it leaves (``left``), its new
                    # members' never: what they hold is read by every detector at each request an approval admits.
                    record=inspected.problem is None and not waits,
                    upstream=provider_name(upstream),
                )
            except NewMembersUnread:  # fails closed, as before the rule
                error = inspected.refuse_new_members()
                return Prepared(
                    VERIFY, protocol, b"", shape=shape, block_reason=str(error), envelope_refusal=error.safe_code
                )
            prepared = Prepared(
                VERIFY, protocol, raw, session, result.leaks, unread, stream=stream, model=model,
                document=body, pending=[(s, [], False) for s in scan.slots], review=review,
                withheld=result.withheld, images=works, claude_code=claude_code, body_checked=body_checked,
                unknown_members=mode, body_new_members=tuple(inspected.new_members),
                body_new_member_fields=tuple(inspected.new_member_fields),
                body_new_member_refusal=inspected.new_member_refusal,
                body_semantic=tuple(inspected.semantic), body_metadata=body_metadata,
                body_rules=tuple(sorted(inspected.rules | result.rules | ({M3} if works else set()))),
                body_input=raw, body_ledger=ledger, body_upstream=upstream, body_scan=scan, body_grants=grants,
                body_cache_create=cache_create, opaque_check=echo_check,
                body_verified=not result.blocking, body_verified_payload=raw,
                body_authority=tuple(sorted(result.authority)),
                body_epoch=self._content_epoch, body_verified_token=self._content_epoch.token,
                body_structure=freeze_body(body), envelope_parts=tuple(envelope_parts),
                record_scope=sent_scope if inspected.problem is None and waits else None,
            )  # fmt: skip
            prepared.carry(inspected.new_parts, inspected.part_examples)
            if result.blocking:
                what = ", ".join(sorted({leak.preview for leak in result.blocking}))
                prepared.block_reason = f"sensitive values would leave in clear: {what}"
                if policy is not None:
                    prepared.block_reason = block_reason(policy, [(x.detail, x.preview) for x in result.blocking])
                elif claude_code:  # its MCP servers and plugins give tools whose input the plugin cannot mask
                    prepared.block_reason += _tool_input_hint(result.blocking, scan.slots, body_checked, result.texts)
                elif shape is not None:
                    prepared.block_reason += (
                        "; Bedrock and Vertex calls are checked, never rewritten: make them from Claude Code with "
                        "Latet's plugin"
                    )
            if inspected.problem is not None and prepared.block_reason is None:
                prepared.block_reason = inspected.problem
            prepared.shape = shape
            return self._mark_outbound(prepared)
        removed = _remove_declared(inspected)
        report = MaskReport()
        lease = None
        numbers_back = _numbers_back(protocol, body)
        # Said before its texts are masked, which the step reads it for; not by a body refused (a result whose call it
        # does not name, but where it continues a response), which never leaves.
        if inspected.problem is None and _history_unread(protocol, body, scan, named):
            self.engine.unread_history(session)
        number_blocks: list[tuple[NumberRef, str, tuple[Replacement, ...]]] = []
        try:
            masked, done_slots, lease, current, ahead = self._mask_slots(
                scan.slots, session, report, scan.keyed, numbers=scan.numbers, numbers_back=numbers_back,
                upstream=provider_name(upstream), number_blocks=number_blocks,
            )  # fmt: skip
            # its conversation's vault holds for its answer, whatever stops it from here
            withheld = sum(done.withheld and done.fresh for done in done_slots)
            pending = [(slot, done.replacements, done.exact) for slot, done in zip(scan.slots, done_slots, strict=True)]
            # A coded body leaves encoded again from what was read, never as the container it came in (G2 review I-1).
            changed = (
                masked > 0 or read.mended or read.repeated or bool(works) or bool(removed) or codec.coded(encoding)
            )
            out = self._serialize_body(body, encoding) if changed else raw
            prepared = Prepared(
                REWRITE, protocol, out, session, [], unread, masked, report.degraded, stream=stream,
                model=model, document=body, pending=pending, withheld=withheld, masked=done_slots,
                encoding=encoding, images=works, lease=lease, current=current,
                body_semantic=tuple(inspected.semantic), body_metadata=body_metadata,
                body_input=raw, body_ledger=ledger, body_shape=inspected.shape,
                body_upstream=upstream, body_scan=scan, body_epoch=self._content_epoch, body_grants=grants,
                body_cache_create=cache_create, opaque_check=echo_check, body_removed=removed, recorded_later=True,
                unknown_members=mode, envelope_parts=tuple(envelope_parts), numbers_back=numbers_back,
                number_blocks=number_blocks, ahead=ahead,
            )  # fmt: skip
            self._check(prepared)  # one stopped here, or one that waits, is shown to no reviewer, nor to you
            if prepared.block_reason is None and not prepared.waiting():
                prepared.reviews = self._review_items(
                    session, scan.slots, done_slots, _provider(prepared), prepared.numbers_back
                )
        except MaskingError as exc:  # a vault at its limit says so: a MaskingError's words name no value
            log.error("masking failed: %s", exc)
            return Prepared(REWRITE, protocol, raw, session, block_reason=f"masking failed: {exc}", lease=lease)
        except BaseException:  # anything else once it held: no request will own the hold, so it goes now
            if lease is not None:
                lease.release()
            raise
        try:
            return self._mark_outbound(prepared)
        except BaseException:
            if lease is not None:
                lease.release()
            raise

    def _serialize_body(self, document: Any, encoding: str | None = None, *, frame: bool = False) -> bytes:
        limit = min(self.body_limit, sse.MAX_DECODED) if frame else self.body_limit
        # Its size before the encoder makes it: an upper bound first, counted character by character only past it.
        if _json_bound(document) > limit and _json_size(document) > limit:
            raise codec.DecodedTooLarge(limit)
        raw = dumps_compact(document).encode()
        encoded = codec.encode(raw, encoding)
        if len(encoded) > limit:
            raise codec.DecodedTooLarge(limit)
        return encoded

    def _check(self, prepared: Prepared) -> None:
        """A request this gateway rewrote, checked before it leaves as one it may only check is (``Verifier.verify``):
        whatever its masking left in clear (a card number written as a JSON number, which ``balanced`` does not mask; a
        value a reviewer found, in a text it did not read). A value of a class the check stops, in clear in a text new
        to the conversation, stops the request (``block_reason``); one in a text recorded as left (``left``) is said
        (``leaks``), never stopped, so that a running conversation is not stopped by its past. Nothing is recorded as
        left here: ``left`` does it once the request has reached its provider. The name model reads only the request's
        new members' texts, in one batch within ``DOCUMENT_READ_SECONDS``, and the request is refused when it cannot.
        Called again once the local reviewer or you masked more, on what leaves then. In the engine's thread."""
        session = prepared.session
        if session is None or prepared.mode != REWRITE or prepared.off:
            return
        # Run again after a reviewer, under the rules of now: a move up the rank since it was prepared (the settings',
        # its project's latet.yaml or entry) reads its new members here as that way does, and its decision is then made
        # under that mode's rules. Only a tightening: a request prepared under `refuse` never reads them here.
        prepared.unknown_members = stricter(
            prepared.unknown_members, self._reads_new_members(self.unknown_members, self.engine.scope(session))
        )
        ledger, scan = prepared.body_ledger, prepared.body_scan
        if ledger is not None and scan is not None and prepared.body_upstream is not None:
            # What leaves: its slots, as masked, screened here; every other text the declaration reads is screened as
            # the inspection below reads it (``body_checked``), or refused by it (a fixed word, a member it does not
            # read). The declaration's own walk, which read them all once more, is made before masking alone (R-103):
            # tests/unit/test_request_coverage_speed.py holds the two to the same refusals.
            try:
                if not ledger.declared_scan_safe(scan):
                    prepared.discard_unadmitted_content(PROTECTED_LAUNCH)
                    return
            except BodyRefused as error:
                prepared.discard_unadmitted_content(str(error), error.safe_code)
                return
        if prepared.block_reason:
            return
        frozen = None  # the body's shape as accounted here, when it is accounted again
        if prepared.body_ledger is not None and prepared.body_upstream is not None and prepared.body_scan is not None:
            prepared.body_verified = False
            try:
                inspection = inspect_body(
                    prepared.document,
                    prepared.protocol or "",
                    prepared.body_upstream,
                    prepared.body_scan,
                    False,
                    prepared.body_ledger,
                    prepared.opaque_check.rules(prepared.document) if prepared.opaque_check is not None else {},
                    grants=prepared.body_grants,
                    excepted=prepared.body_excepted,
                    # Masking changed its leaf strings alone: its final paths are those of its last account. Images
                    # re-encoded or withheld are accounted again, with their metadata.
                    accounted=None if prepared.images else prepared.body_shape,
                    cache_create=prepared.body_cache_create,
                    unknown_members=prepared.unknown_members,  # as its preparation read them: once per request
                )
                frozen = inspection.shape
                # Re-encoded/repainted carriers have a new container shape. Its
                # generated parts share this exchange ledger and this same final
                # verifier call; removed source metadata receives no allowance.
                if prepared.images:
                    prepared.body_metadata = tuple(
                        text
                        for index, work in enumerate(prepared.images)
                        if work.state != WITHHELD
                        for text in inspect_image(work.ref.data(), partial(prepared.body_ledger.metadata, index)).texts
                    )
                    prepared.body_ledger.finish()
                prepared.body_checked = (
                    tuple(inspection.checked)
                    + self._numbers_checked(prepared, inspection.call_numbers)
                    + prepared.body_semantic
                    + prepared.body_metadata
                )
                if any(not safe_text(text) for text in prepared.body_checked):
                    prepared.discard_unadmitted_content(PROTECTED_LAUNCH)
                    return
                # What the new rule read as it leaves (a member's name a reviewer wrote after masking among them).
                prepared.body_new_members = tuple(inspection.new_members)
                prepared.body_new_member_fields = tuple(inspection.new_member_fields)
                prepared.body_new_member_refusal = inspection.new_member_refusal
                if any(
                    not safe_text(text) for text in chain(prepared.body_new_members, prepared.body_new_member_fields)
                ):
                    prepared.discard_unadmitted_content(PROTECTED_LAUNCH)
                    return
                prepared.body_rules = tuple(sorted(inspection.rules))
                if inspection.problem is not None:
                    prepared.discard_unadmitted_content(inspection.problem)
                    return
                # What it carries that Latet does not know yet, as it leaves.
                prepared.carry(inspection.new_parts, inspection.part_examples)
            except UnreadImage as error:
                prepared.discard_unadmitted_content(str(error))
                return
            except BodyRefused as error:
                code = error.safe_code
                prepared.discard_unadmitted_content(str(error), code)
                return
        slots = [(text if isinstance(text := slot.get(), str) else "", slot.kind, slot.from_model)
                 for slot, _, _ in prepared.pending]  # fmt: skip
        # The cards' and the phones' fakes the last step wrote as their digits in its clients' texts (the one test of
        # both sides: a tool's JSON number holds a card's fake without its blanks, which no check reads as a fake),
        # each still a fake of the vault that no value claims (``_fakes_digits``): else it is checked as any text.
        digits = {
            r.replacement
            for slot, replacements, _ in prepared.pending
            if not slot.from_model
            for r in replacements
            if r.rule == "marks" and r.etype in _FAKE_DIGITS_TYPES
        }
        written = frozenset(_fakes_digits(self.engine.vault, sorted(digits))) if digits else frozenset()
        try:
            result = self.verifier.verify(
                slots,
                session.key,
                scope=self.engine.scope(session),
                record=False,
                rewritten=True,
                fakes_written=written,
                checked_only=(*prepared.body_checked, *prepared.envelope_checked),
                # Read as masking reads a person's text, the vault's values looked up in them, which masking never did;
                # the name model's reading of them within the time masking gives a document's.
                new_members=prepared.body_new_members,
                new_member_fields=prepared.body_new_member_fields,
                deadline=time.monotonic() + DOCUMENT_READ_SECONDS,
                upstream=_provider(prepared),  # what left before is what left to its provider
            )
        except NewMembersUnread:  # fails closed, as before the rule
            if prepared.body_new_member_refusal is None:
                raise
            category, reachable = prepared.body_new_member_refusal
            error = BodyRefused(category, unknown=True, reachable=reachable)
            prepared.discard_unadmitted_content(str(error), error.safe_code)
            return
        prepared.leaks = result.leaks
        prepared.body_authority = tuple(sorted(result.authority))
        if prepared.body_ledger is not None:
            # The freeze of what leaves: the account's own when it was made here (nothing changed the body since).
            frozen = frozen if frozen is not None else freeze_body(prepared.document)
            prepared.body_structure = prepared.body_shape = frozen
        else:
            prepared.body_structure = None
        prepared.body_verified = not result.blocking
        prepared.body_verified_payload = prepared.body
        prepared.body_verified_token = self._content_epoch.token
        prepared.body_rules = tuple(
            sorted(
                set(prepared.body_rules)
                | result.rules
                | ({M3} if prepared.images else set())
                | (
                    {"sent before in this conversation"}
                    if any(done.history_allowed for done in prepared.masked)
                    else set()
                )
            )
        )
        if result.blocking:
            what = ", ".join(sorted({leak.preview for leak in result.blocking}))
            prepared.block_reason = f"sensitive values would leave in clear: {what}"

    def left(self, prepared: Prepared) -> None:
        """A request (or a WebSocket turn) this gateway rewrote has reached its provider: what each of its texts was as
        it left is recorded in its conversation (``record_left``), so that sent again there it may leave as it left
        (``_leaves_as_it_left``): nothing else stands between the gateway and the provider to record it. Handed to the
        engine's thread, after what it was given before (the conversation's next request is masked after it); called on
        the event loop. A failure is said in the log by its type, and the texts are then masked anew when sent again.
        A request Latet only checks whose check did not keep its texts as sent because parts of it waited, its parts'
        approvals having let it through since (``Prepared.record_scope``), has its slots' texts kept so here, never its
        new members'."""
        if prepared.session is not None and prepared.mode == VERIFY and prepared.record_scope and not prepared.off:
            texts = [text for slot, _, _ in prepared.pending if isinstance(text := slot.get(), str) and text]
            loop = self.loop = asyncio.get_running_loop()
            with contextlib.suppress(RuntimeError):  # the engine's thread has ended (the space closes)
                record = partial(self.verifier.left, prepared.record_scope, texts, _provider(prepared))
                loop.run_in_executor(self.executor, record).add_done_callback(_left_failure)
            return
        if prepared.session is None or prepared.mode != REWRITE or prepared.off:
            return
        if prepared.body_removed:
            self.body_removed_members = min((1 << 63) - 1, self.body_removed_members + len(prepared.body_removed))
        loop = self.loop = asyncio.get_running_loop()
        with contextlib.suppress(RuntimeError):  # the engine's thread has ended (the space closes): nothing to record
            loop.run_in_executor(self.executor, self.record_left, prepared).add_done_callback(_left_failure)
        if prepared.ahead and not self.engine.vault.reads_store:
            # A vault that keeps its values in a store (a server's) is never read ahead: the step's reading asks its
            # memory (``Vault.a_value_over_a_reading``), which holds what the request's words brought in, and a
            # reading ahead has no request's words. Its next request reads its texts itself, as in 0.18.
            self.read_ahead(prepared.ahead)

    def read_ahead(self, texts: Sequence[Ahead]) -> None:
        """The texts a request kept as they left (``Prepared.ahead``), read by the last step of masking on the engine's
        thread after what it was given before (``read_next``), each with the request's selection (``request_scope``),
        while the model answers. Past ``NEXT_READ_MOST`` waiting, or ``NEXT_READ_BYTES`` (``_ahead_bytes``), the oldest
        are left for their requests to read; a text of more than ``NEXT_READ_LARGEST`` bytes as it left is never
        queued, and its request reads it. Neither kind is read in part: nothing is kept of them. Never for a vault that
        keeps its values in a store (``Mediator.left``)."""
        waiting = [
            (_ahead_bytes(text), self._request_work(partial(self._read_next_text, text)))
            for text in texts
            if sys.getsizeof(text.left.text) <= NEXT_READ_LARGEST
        ]
        start = False
        with self._next_lock:
            self._next.extend(waiting)
            self._next_bytes += sum(weight for weight, _ in waiting)
            while len(self._next) > NEXT_READ_MOST or self._next_bytes > NEXT_READ_BYTES:
                self._next_bytes -= self._next.popleft()[0]
            if self._next and not self._next_running:
                self._next_running = start = True
        if start:
            self._hand_next()

    def _hand_next(self) -> None:
        try:
            self.executor.submit(self.read_next)
        except RuntimeError:  # the engine's thread has ended (the space closes): nothing more to read
            with self._next_lock:
                self._next.clear()
                self._next_bytes = 0
                self._next_running = False

    def read_next(self) -> None:
        """Read ahead the texts waiting (``read_ahead``), on the engine's thread, for ``NEXT_READ_SLICE`` at most: then
        what the thread was given meanwhile goes first (another request's masking), and the reading goes on after it."""
        until = time.perf_counter() + NEXT_READ_SLICE
        try:
            while True:
                with self._next_lock:
                    if not self._next:
                        self._next_running = False
                        return
                    weight, reading = self._next.popleft()
                    self._next_bytes -= weight
                reading()  # one text at least at each turn
                if time.perf_counter() >= until:
                    break
        except BaseException:
            with self._next_lock:  # the texts left wait for the next request's to be handed
                self._next_running = False
            raise
        self._hand_next()

    def _read_next_text(self, text: Ahead) -> None:
        """``text`` read by the last step of masking as the next request that sends it again reads it
        (``_step_kept``, the same arguments), so that this request finds the reading made under the same key: the
        conversation judged resumed as a request with a history would judge it now (``Engine.resuming``), what it reads
        of the vault held while it reads (``Vault.holding``). As that request does first (``_leaves_as_it_left``), the
        values the text holds are brought into memory (``Vault.weigh``), which the step's reading asks
        (``Vault.a_value_over_a_reading``) and its key does not name; and a text that names an entry forgotten since
        (``Vault.forgot_any``), which that request masks anew, is not read. Both are nothing on the vaults read ahead,
        which hold every value in memory (``Mediator.left``): kept so that a reading ahead asks what its request asks.
        A reading that would change the conversation stops before it does (``Engine.reading_ahead``): nothing of it is
        kept, and the request reads the text itself. A failure is said in the log by its type alone, and the request
        reads it too."""
        session = text.session
        if not session.kept:
            return
        engine = self.engine
        vault = engine.vault
        try:
            with vault.holding(), engine.resuming(session, True), engine.reading_ahead():
                vault.weigh([text.left.text])  # first, as its request does (``_leaves_as_it_left``)
                named = [r.entity_id for r in text.left.replacements if r.entity_id]
                if named and vault.forgot_any(named):
                    return  # masked anew by its request, never read as it left
                self._step_kept(
                    text.left, text.original, text.kind, session, text.from_model, text.path, text.tool, text.typed,
                    text.numbers_back, text.calls,
                )  # fmt: skip
        except ShowsAhead:
            return
        except Exception as error:
            log.warning("a text could not be read ahead of its request: %s", type(error).__name__)

    def record_left(self, prepared: Prepared) -> None:
        """The texts of ``prepared``, as its body carried them when it left, recorded as left to its provider in its
        conversation (the verifier's record, which the final check keeps for what it lets out). In a worker thread: on
        a server it waits on Valkey."""
        if prepared.session is not None:
            texts = [text for slot, _, _ in prepared.pending if isinstance(text := slot.get(), str) and text]
            # A new member's texts as they left too: sent again there, they pass as sent before (design §1, step 6).
            # Never those of a request whose parts waited under its way, approvals having let it through: a value
            # approved is read by every detector at each request, and one a detector stops later is refused despite
            # its approval (the plan's Review Focus 5, notes/unknown-values-plan.md).
            if not waiting(prepared.unknown_members, prepared.new_parts):
                texts.extend(text for text in chain(prepared.body_new_members, prepared.body_new_member_fields) if text)
            self.verifier.left(prepared.session.key, texts, _provider(prepared))

    def written(
        self, prepared: Prepared, content_type: str, content_encoding: str | None, *, observe: bool = True
    ) -> Written | None:
        """What the model writes in the answer to ``prepared``, to read as it passes (``read_written``): a request of
        Claude Code's that Latet only checks, its answer passed on as it came. None for any other."""
        if prepared.session is None or prepared.off:
            return None
        record_text = prepared.mode == VERIFY and prepared.claude_code
        opaque = self.opaque_capture(prepared) if observe else None
        return (
            Written(content_type, content_encoding, opaque=opaque, record_text=record_text)
            if record_text or opaque
            else None
        )

    def opaque_capture(self, prepared: Prepared) -> OpaqueCapture | None:
        check = prepared.opaque_check
        return (
            OpaqueCapture(check, self.echoes)
            if check is not None and check.scope.binding and not prepared.off
            else None
        )

    async def commit_opaque(self, capture: OpaqueCapture | None, held: int = 0) -> None:
        """The terminal owner holds publication while the existing engine worker commits observation.

        Extra terminal bytes are charged only for this await; the worker retains digest reservations separately.
        Cancellation releases queued work, while a running capture releases its reservation when it actually ends.
        """
        if capture is None or not capture.ready or capture.closed:
            return
        if not capture.pending:
            capture.close()
            return
        if not capture.backend.reserve(held):
            capture.close()
            return
        try:
            await self.run(capture.commit)
        finally:
            capture.close()
            capture.backend.release(held)

    async def read_written(self, capture: Written, session: Session, chunk: bytes | None) -> None:
        """What the model wrote that ``chunk`` of its answer ends (None: the answer's end), known in its conversation
        before the chunk is passed on (``Verifier.wrote``): the request the client makes after it finds it known. A step
        at a time (``Written.pieces``), each decoded where it came, as a restore's. A step that may parse more than a
        little at once (``Written.load``: a whole body, an event of megabytes, a tool call's input joined from its
        pieces) is read and recorded on the engine's thread, as a large restore is: the event loop carries every other
        identity's streams. A small one is read on the event loop in this identity's turn (``restoring``), one step of
        one of its answers at a time however many it has, waiting behind no masking, and what it ends recorded
        ``WRITTEN_AT_ONCE`` texts at a time, each once, the loop serving the others between two. Never waits on a
        network."""
        for piece in capture.pieces(chunk):
            await self._read_written_step(capture, session, piece)
        if chunk is None:
            await self._read_written_step(capture, session, None)
        await self.commit_opaque(
            capture.opaque, len(chunk) + 64 if chunk is not None and not capture.holds_answer else 0
        )

    async def _read_written_step(self, capture: Written, session: Session, piece: bytes | None) -> None:
        """One step of ``read_written``: ``piece``, or the answer's end (None)."""
        if capture.broken:
            return
        if capture.load(piece) > RESTORED_ON_LOOP:
            loop = self.loop = asyncio.get_running_loop()
            try:
                done = loop.run_in_executor(self.executor, self._write_down, capture, session.key, piece)
            except RuntimeError:  # the engine's thread has ended (the space closes): nothing more is taken
                capture.broken = True
                return
            await done
            return
        async with self.restoring:
            texts = capture.read(piece) if piece is not None else capture.end()
            distinct = list(dict.fromkeys(text for text in texts if safe_text(text)))
            for start in range(0, len(distinct), WRITTEN_AT_ONCE):
                self.verifier.wrote(session.key, distinct[start : start + WRITTEN_AT_ONCE])
                await asyncio.sleep(0)
            await asyncio.sleep(0)

    def _write_down(self, capture: Written, session_key: str, piece: bytes | None) -> None:
        """A step of ``read_written`` too large for the event loop, read and recorded in the engine's thread: each text
        once, found so a text at a time (Python's own pass over hundreds of thousands of them would hold its lock, and
        so the event loop, all along)."""
        texts = capture.read(piece) if piece is not None else capture.end()
        seen: set[str] = set()
        distinct = [text for text in texts if safe_text(text) and not (text in seen or seen.add(text))]
        self.verifier.wrote(session_key, distinct)

    def _mark_outbound(self, prepared: Prepared) -> Prepared:
        """Tools the provider ran with stand-ins in their input: too late to stop, so said (once)."""
        session = prepared.session
        if session is None or prepared.off or prepared.document is None:
            return prepared
        masker = self._masker(session)
        for tool, refs in outbound.server_calls(prepared.protocol, prepared.document):
            values = [ref.get() for ref in refs]
            types = outbound.stand_ins(masker, values)
            if not types:
                continue
            message = "\x00".join((session.key, tool, *values)).encode()
            key = hmac.new(self.engine.vault.cache_key, message, hashlib.sha256).digest()
            if self._outbound_seen.get(key):
                continue
            self._outbound_seen.put(key, True)
            prepared.outbound.append(tool)
            prepared.outbound_slots.extend(refs)
            log.warning(
                "provider outbound tool used stand-ins: category=%s occurrences=%d", outbound.category(tool), len(types)
            )
        if prepared.outbound_slots or prepared.body_ledger is not None:
            prepared.refresh_recording()
        return prepared

    def _excepted(self, upstream: Upstream, selection: RequestScope | None) -> frozenset[str]:
        """The folders of ``upstream``'s project exceptions that name the project Latet trusts this request's to be
        (``request_policy.trusted_folders``), compared here, in the worker that prepares it (I-6)."""
        from latet.gateway.request_policy import trusted_folders

        if selection is None:
            return frozenset()
        return trusted_folders(
            upstream.envelope_exceptions,
            binding=selection.binding,
            compared=selection.compared,
            projects=self.engine.scopes,
        )

    def _launch_scope(
        self,
        launch: RequestLaunch,
        session: Session | None,
        claimed: str | None,
        *,
        legacy_eligible: bool = False,
    ) -> tuple[str | None, bool]:
        """The one launch decision of a request, on both machines (Revision 9): the authority construction injected
        (``RequestLaunch.decide``) says whether its launch is verified, bound by the plugin, a claim, refused or
        unavailable; a verified or bound project gives its rules and its one freshness check (awaited where the request
        is sent), a claim only tightens (D7) and a claimed project that is off is refused (D5).

        Returns (reason, unavailable)."""
        from latet.projects import Projects, _a_folder

        refused = "request launch authority refused"
        request = request_scope.get()
        if request is None:
            return refused, False
        scopes = self.engine.scopes
        chosen = launch.decide(session, claimed, legacy_eligible=legacy_eligible, projects=scopes)
        if chosen.status == "unavailable":
            return "request launch authority unavailable", True
        if chosen.status == "refused":
            return refused, False
        request.launch = chosen.category  # recorded whatever follows: a claimed project that is off is refused below
        if chosen.project is not None and chosen.current is not None:
            request.scope = chosen.project.scope
            request.protected_current = chosen.current
            request.project, request.binding = chosen.project.id, "trusted"
            # Its project as projects are compared (R-105): the id a project exception's folder is compared with, the
            # same on both machines, whichever folder of the project it was bound in (I-4).
            compare = getattr(scopes, "compared_id", None)
            request.compared = compare(chosen.project.root) if compare is not None else None
        else:
            folder = claimed or (session.cwd if session is not None else None)
            project = scopes.resolve(folder) if isinstance(scopes, Projects) and _a_folder(folder) else None
            if project is not None:
                request.project, request.binding = project.id, "claimed"
            if project is not None and project.scope is not None and not project.scope.enabled:
                return CLAIMED_OFF, False
            request.scope = None if project is None else project.safe if project.lowers else project.scope
        request.session = session
        return None, False

    def _ws_launch_scope(
        self,
        session: Session,
        headers: dict[str, str],
        scan: BodyScan,
        launch: RequestLaunch | None,
    ) -> tuple[str | None, bool]:
        if launch is None:
            return None, False  # direct preparation tests; never the admitted relay
        # A WebSocket turn has no admitted Claude plugin binding (Responses only).
        return self._launch_scope(launch, session, cwd_from(headers, scan))

    def _attach_project(self, session: Session, headers: dict[str, str], scan: BodyScan) -> None:
        """Give a session its project, from what the request says of its working directory. Claude
        Code's sessions get theirs from the plugin, which knows the folder before any request."""
        scopes = self.engine.scopes
        if scopes is None or session.key.startswith("cc:"):
            return
        # Also while no folder was reported to this process: on a Latet server the project may have come from another
        # instance, and a request that says its folder reports it here (``Projects.scope_for``).
        if session.project_id is None or session.reported is None or headers.get("x-latet-project"):
            self.engine.attach(session, cwd_from(headers, scan))

    def _mask_slots(
        self,
        slots: Sequence[SlotRef],
        session: Session,
        report: MaskReport,
        keyed: Sequence[tuple[Any, SlotKind, bool]] = (),
        *,
        numbers: Sequence[NumberRef] = (),
        numbers_back: bool = False,
        upstream: str = "",
        number_blocks: list[tuple[NumberRef, str, tuple[Replacement, ...]]] | None = None,
    ) -> tuple[int, list[Masked], ExchangeLease, frozenset[str], tuple[Ahead, ...]]:
        """Mask the slots of a request in place: (values masked, what was done to each, the lease of what its
        conversation's vault holds for its answer: ``Engine.hold``'s handle, registered as it is taken, the entities
        masked for the first time in it: ``Call.current``, its texts kept as they leave: ``Call.ahead``). Once its
        values are held, the loose form of its conversation's fakes is judged (``Engine.judge_loose``: here, off the
        event loop, before its answer's restores are made). And the keys of the ``keyed`` objects (a tool call's
        input), each masked as a text and written back in its place, the slots of its object's values told its new
        name: a key the model wrote with a fake in it is restored in the answer, and so leaves masked again when the
        agent sends it back. Two keys of an object that would be one stop the request (``KeysCollide``). ``numbers``:
        those of the tool calls the model wrote as objects (``BodyScan.numbers``), read by the last step of masking
        once its texts are masked (``_step_numbers``), each it hides added to ``number_blocks``
        (``Prepared.number_blocks``). ``numbers_back``: whether the calls of its answer put numbers back
        (``Call.numbers_back``); ``upstream``: the provider it goes to (``Call.upstream``)."""
        texts = [s.get() for s in slots]
        named = [(obj, kind, from_model) for root, kind, from_model in keyed for obj in objects(root)]
        vault = self.engine.vault
        history = any(s.from_model and t for s, t in zip(slots, texts, strict=True))  # a model's turn: a history
        # The values the request's texts hold, in memory at once, in one call to the store where the vault keeps most of
        # its values there (an API key's: ``Vault.prefetch``), and held until the request is masked; its conversation
        # judged resumed after a restart or not before any of its texts is masked (``Engine.resuming``).
        # And the known lines of its texts the last step reads them in (a person's, a system prompt, a model's: its
        # keys too), asked of the conversations at once where the step reads them (``Engine.reading_lines``).
        reads = self.engine.reads_lines
        lined = [
            t for s, t in zip(slots, texts, strict=True) if s.mode != "json" and reads(s.kind, from_model=s.from_model)
        ]
        lined += [key for obj, kind, from_model in named if reads(kind, from_model=from_model) for key in obj]
        with vault.holding(), self.engine.resuming(session, history), self.engine.reading_lines(lined):
            vault.prefetch([*texts, *(key for obj, _, _ in named for key in obj)])
            call = self.call(numbers_back=numbers_back, upstream=upstream)
            # The amounts its person's texts type (the last step of masking), each told to the texts after it and to the
            # numbers of its calls (one after its last text too: ``NumberRef.at``).
            listed = [(t, s.kind, s.from_model) for s, t in zip(slots, texts, strict=True)]
            typed = self.typed_before(session, [*listed, ("", SlotKind.TOOL_INPUT, True)], numbers_back)
            done_slots = [
                self.mask_value(
                    text, s.kind, session, report, from_model=s.from_model, path=s.source, tool=s.tool,
                    json_mode=s.mode == "json",
                    call=call,
                    typed=before,
                )
                for s, text, before in zip(slots, texts, typed[: len(slots)], strict=True)
            ]  # fmt: skip
            every = session.typed  # a call's key: each typed in the request (its place among them is not told)
            keys = [  # a fake drawn for a key is none of the other keys of its object (``context``)
                (
                    obj,
                    key,
                    self.mask_value(
                        key, kind, session, report, from_model=from_model, call=call, context=ctx, typed=every
                    ),
                )
                for obj, kind, from_model in named
                for ctx in ("\n".join(obj),)
                for key in obj
            ]
            self.settle(call)  # a key too: masked again when a later text of the request taught the vault a value in it
            # Its calls' numbers, once every text of the request showed its conversation what it holds; written in place
            # before a key of their objects is renamed.
            hidden = self._step_numbers(numbers, session, typed, numbers_back, number_blocks)
        masked = hidden
        for slot, done in zip(slots, done_slots, strict=True):
            if done.text != done.original:
                slot.put(done.text, done.replacements)
                masked += max(len(done.replacements), 1)
        names: dict[int, tuple[dict[str, Any], dict[str, str]]] = {}
        for obj, key, done in keys:
            if done.text != key:
                names.setdefault(id(obj), (obj, {}))[1][key] = done.text
        # Each object renamed tells the slots of its own values alone, found once by their object: a request of tens of
        # thousands of such objects would otherwise walk every slot for each.
        held: dict[int, list[SlotRef]] = {}
        if names:
            for slot in slots:
                if id(slot.container) in names:
                    held.setdefault(id(slot.container), []).append(slot)
        for at, (obj, given) in names.items():
            rename(obj, given, held.get(at, []))
            masked += len(given)
        lease = ExchangeLease(self.engine, session)  # what its answer restores, in memory (``Engine.hold``)
        lease.acquire()
        try:
            self.engine.judge_loose(session)
            self.engine.ready_guard(session)  # the guard's tables made here, off the loop, for its answer
            self.engine.ready_restores(session)  # and its restores, with their tries: its answer finds them made
        except BaseException:
            lease.release()  # no request will own the hold: it goes now
            raise
        return masked, done_slots, lease, call.current(), tuple(call.ahead.values())

    def _step_numbers(
        self,
        numbers: Sequence[NumberRef],
        session: Session,
        typed: Sequence[frozenset[str]],
        numbers_back: bool,
        blocks: list[tuple[NumberRef, str, tuple[Replacement, ...]]] | None = None,
    ) -> int:
        """The numbers of the tool calls the model wrote as objects (``BodyScan.numbers``: Anthropic's `input`, Gemini's
        `args`, a Responses shell call's `action`), through the last step of masking as a call's JSON text's are
        (``_mask_new``): each read as its plain value (``plain_number``: `4500.0` and `4.5e3` are one, an amount by its
        token; `4500` an integer) with its field, read at once by the ids typed before it (``typed``, by
        ``NumberRef.at``); a number hidden is written in its place as the number the step wrote (as a string where that
        is none), and added to ``blocks`` with what was hidden in it, for the request's record. How many it hid."""
        if not numbers or not self.engine.step_reads(session):
            return 0
        groups: dict[frozenset[str], list[tuple[NumberRef, tuple[str, str | None, bool]]]] = {}
        for ref in numbers:
            value = ref.get()
            reading = plain_number(number_token(value)) if is_number(value) else None
            if reading is not None:
                groups.setdefault(typed[ref.at], []).append((ref, (reading, _field(ref.path), True)))
        hidden = 0
        for before, found in groups.items():
            stepped = self._step_values(
                {place: SlotResult(place[0], [], True) for _, place in found}, SlotKind.TOOL_INPUT, session,
                from_model=True, tool=None, path=None, typed=before, numbers_back=numbers_back,
            )  # fmt: skip
            for ref, place in found:
                if (done := stepped.get(place)) is not None:
                    written = json_number(done.text)
                    ref.put(done.text if written is None else written)
                    if blocks is not None:
                        blocks.append((ref, done.text, tuple(done.replacements)))
                    hidden += 1
        return hidden

    def _numbers_checked(self, prepared: Prepared, texts: Sequence[str]) -> tuple[str, ...]:
        """Of ``texts``, the numbers of the tool calls the model wrote as objects in a request the gateway rewrote
        (``BodyInspection.call_numbers``), those its final check reads as the body's other texts: all but those the last
        step of masking wrote in it (``Prepared.number_blocks``) and those that are a card's or a phone's fake of the
        vault written as its digits (``_fakes_digits``). Anything else of a card's or a phone's shape stops the request,
        as it did in 0.18.0."""
        if not texts:
            return ()
        written = {str(value) for ref, _, _ in prepared.number_blocks if (value := _number_at(ref)) is not None}
        left = [text for text in texts if text not in written]
        fakes = _fakes_digits(self.engine.vault, left) if left else set()
        return tuple(text for text in left if text not in fakes)

    def call(self, *, numbers_back: bool = False, upstream: str = "") -> Call:
        """What ``mask_value`` notes of a request's texts, for ``settle`` once they are all masked; ``numbers_back``:
        whether the calls of its answer put numbers back (``Call.numbers_back``); ``upstream``: the provider the
        request goes to (``Call.upstream``)."""
        return Call(self.engine.vault.version, numbers_back=numbers_back, upstream=upstream)

    def settle(self, call: Call) -> None:
        """Mask again the texts of a request that a later text of it made stale: the vault learnt a
        value from the later one (an address's domain, a secret found by its key) that an earlier one
        had left in clear, whole or in part (an IBAN around a secret it masked). The texts new to the conversation are
        masked again, in place. One sent as it was kept is asked again whether it may leave so
        (``_leaves_as_it_left``): known to have left so in its conversation, it leaves as it left; otherwise, holding
        in clear a value the vault knows now, it is masked anew, with every sight of it in the request. Known to have
        left so to the request's provider (``Call.upstream``): another one never had it."""
        refresh = getattr(self.engine.vault, "refresh", None)
        if refresh is not None:
            refresh()
        if self.engine.vault.version == call.version:
            return
        originals = dict.fromkeys(done.original for _, dones in call.new.values() for done in dones)
        originals.update(dict.fromkeys(done.original for _, _, sights in call.kept.values() for _, done in sights))
        # A refresh revoked the call's word answers. Restore their batching before even classifying kept texts:
        # each individual prefetch otherwise rebuilds a matcher over a progressively growing candidate set.
        self.engine.vault.prefetch(list(originals))
        groups = dict(call.new)
        for key, (session, again, sights) in call.kept.items():
            entries = []
            for left, done in sights:
                entry = self._leaves_as_it_left(session, key, left, done.original, call.upstream)
                if entry is None:
                    break
                entries.append(entry)
            else:
                for (_, done), entry in zip(sights, entries, strict=True):
                    done.history_allowed = self._history_allowed(entry)
                continue
            masking, dones = groups.get(key, (again, []))  # also masked anew in the request: one group
            groups[key] = (masking, [*(done for _, done in sights), *dones])
        for again, dones in groups.values():
            new = again()  # the engine masks again what holds a value learnt since, and only that
            for done in dones:
                if not new.fresh and done.text == new.text:
                    continue
                # Masked again now, or already by a later sight of the same text in the request (masked anew there: it
                # held a value learnt since): either way this one leaves as the text masks now.
                done.text, done.replacements, done.exact = new.text, list(new.replacements), new.exact
                done.fresh, done.withheld = True, new.withheld
                done.history_allowed = new.history_allowed

    def mask_value(
        self,
        value: str,
        kind: SlotKind,
        session: Session,
        report: MaskReport,
        *,
        from_model: bool = False,
        path: str | None = None,
        tool: str | None = None,
        json_mode: bool = False,
        keep_surrogates: bool = False,
        extra: Sequence[ExtraValue] = (),
        call: Call | None = None,
        context: str = "",
        as_text: bool = False,
        upstream: str = "",
        typed: frozenset[str] | None = None,
        numbers_back: bool = False,
    ) -> Masked:
        """Mask one text of a request (the proxy's slots, the plugin's items alike).

        A text its conversation sent before is sent again as it left, so that the provider's cache
        still holds it, even when the vault has learnt since a value it left in clear, once it is
        known to have left so to the same provider (``_leaves_as_it_left``); a text new to the conversation is masked
        with what the vault knows now. A tool output holding more personal values than the dump guard
        allows is withheld. ``call`` notes the texts new to the conversation, which ``settle`` masks
        again when a later text of the request teaches the vault a value in them. ``context``: the text
        around it, which a fake drawn for a value in it must not hold (a key's, the other keys of its object).
        ``as_text``: masked as one text, a tool output that is a JSON document too, never value by value (an
        application's, whose positions are in the text it gets back). A session not ``kept`` (an application's call,
        which is no conversation) sends nothing again: none of its texts is kept as it left, and each is masked with
        what the vault knows now. ``upstream``: the provider the text goes to, with no ``call`` (one gives its own,
        ``Call.upstream``). ``typed``: the ids of the values the person typed in clear before it (``Session.typed``
        when not said), which the last step of masking leaves (``typed_before``). ``numbers_back``: whether the calls
        of its request's answer put numbers back, with no ``call`` (one gives its own, ``Call.numbers_back``): a
        reviewer masks a text again with the word its request was first masked with (``ReviewItem.numbers_back``,
        ``LiveItem.numbers_back``), so that it never leaves a number in clear that the last step hid.

        Each text ends with the last step of masking (``_step``: the vault's marks, design section 4), also one kept as
        it left: a model's text is read so whatever it left as; a client's leaves as it left only where the step
        writes nothing in it or the final check saw it leave so to its provider (P2), else it is masked anew.
        """
        typed = session.typed if typed is None else typed
        numbers_back = call.numbers_back if call is not None else numbers_back
        # A tool call the model wrote, read value by value whatever it left as (``_step_kept``).
        calls = from_model and kind == SlotKind.TOOL_INPUT and json_mode and not as_text
        # A text masked as one text is kept apart from the same text masked value by value (the keys of the texts kept
        # before stay as they were).
        flags = f"{int(from_model)}{int(keep_surrogates)}{int(json_mode)}{'t' if as_text else ''}"
        key = self._given_key(session, kind, value, path, tool, flags)
        given = None if extra or not session.kept else self.given.masked(key)
        provider = call.upstream if call is not None else upstream
        stepped: Left | None = None
        written: Callable[[Left], bool] | None = None
        known: tuple[tuple[int, int, frozenset[str]], ...] = ()
        if given is not None and not from_model:
            # A client's text leaves as it left where the last step writes nothing in it, or where it left so (P2):
            # asked again once a line of it is known since (records by line).
            known = self.engine.known_lines(
                value, session, kind, from_model=False, numbers=self.engine.hides_numbers(session, numbers_back)
            )

            def writes_in(left: Left) -> bool:
                return (
                    self._step_kept(left, value, kind, session, from_model, path, tool, typed, numbers_back) is not None
                )

            written = writes_in
        entry = (
            self._leaves_as_it_left(session, key, given, value, provider, written, known, numbers_back=numbers_back)
            if given is not None
            else None
        )
        if entry is None:
            given = None  # a value the vault knows is in clear in it, whole or in part, and it never left so: anew
        elif from_model and given is not None:  # a model's text: read for the marks whatever it left as
            stepped = self._step_kept(given, value, kind, session, from_model, path, tool, typed, numbers_back, calls)

        def new() -> Masked:
            done = self._mask_new(
                value, kind, session, report, from_model, path, tool, json_mode, keep_surrogates, extra, context,
                as_text, typed, numbers_back,
            )  # fmt: skip
            if session.kept:
                kept = Left(done.text, tuple(done.replacements), done.exact)
                self.given.keep(key, kept)
                if call is not None:  # read once its request has left, as the next one reads it (``read_next``)
                    call.ahead[key] = Ahead(
                        kept, value, kind, session, from_model, path, tool, typed, numbers_back, calls
                    )
            return self._guarded(done, kind, session)

        if given is None or entry is None:
            done = new()
        else:
            if stepped is not None:  # kept as the step wrote it: the next request reads it written already
                given = stepped
                self.given.keep(key, given)
                if call is not None:
                    call.ahead[key] = Ahead(
                        given, value, kind, session, from_model, path, tool, typed, numbers_back, calls
                    )
            masked, replacements, exact = given.text, given.replacements, given.exact
            if keep_surrogates:
                self.engine.adopt(session, value, self._masker(session))
            self.engine.show(session, (r.entity_id for r in replacements if r.entity_id))
            done = self._guarded(
                Masked(masked, list(replacements), exact, original=value, history_allowed=self._history_allowed(entry)),
                kind,
                session,
            )
        if call is not None and (given is None or key in call.new):  # the same text twice in a request too
            call.new.setdefault(key, (new, []))[1].append(done)
        elif call is not None and given is not None:  # sent as it was kept: asked again in ``settle``
            call.kept.setdefault(key, (session, new, []))[2].append((given, done))
        return done

    def _guarded(self, done: Masked, kind: SlotKind, session: Session) -> Masked:
        """``done``, or the dump guard's notice in its place: a tool output with too many personal values."""
        if kind == SlotKind.TOOL_RESULT:
            scope = self.engine.scope(session)
            limit = scope.dump_guard if scope is not None else self.dump_guard
            count = personal_values(done.replacements)
            if limit and count > limit:  # not set or 0: no limit
                return Masked(dump_notice(count, limit), [], True, done.fresh, withheld=True, original=done.original)
        return done

    def _given_key(
        self, session: Session, kind: SlotKind, text: str, path: str | None, tool: str | None, flags: str
    ) -> bytes:
        """Where ``text``, as masked for ``session`` by the rules in use, is kept (new rules mask it again): the same
        on every instance of a Latet server, which name the rules by what they are (``rules_tag``, ``Scope.tag``), and
        the terms a company syncs by their tag (``Masker.tag``: a sync masks it again), joined only when not empty, so
        that what each conversation was given keeps its key while none is synced (the digests hold no ``|``). The tag,
        never this process's stamp (``Masker.stamp``): every instance reads these texts in Valkey, and one kept across a
        change whose tag comes back is safe to reuse (the re-review's R1) because two checks read it again before it
        leaves: ``_leaves_as_it_left``, which every text reused here passes and which masks anew one that would show in
        clear a value the vault knows (unless the final check saw it leave so), and the final check on its way out,
        whose memory holds the stamp. The model's turns rest on the first alone: on a request the gateway masked, the
        final check does not read the model's own texts (``Verifier.verify``'s ``rewritten``); a client's texts on
        both."""
        scope = self.engine.scope(session)
        rules = f"{self.engine.rules_tag}|{scope.tag if scope is not None else ''}"
        if tag := self._masker(session).tag:
            rules += f"|{tag}"
        message = "\x00".join((session.key, rules, kind.value, flags, path or "", tool or "", text)).encode()
        return hmac.new(self.engine.vault.cache_key, message, hashlib.sha256).digest()

    def _leaves_as_it_left(
        self,
        session: Session,
        key: bytes,
        left: Left,
        original: str,
        upstream: str,
        written: Callable[[Left], bool] | None = None,
        known: Sequence[tuple[int, int, frozenset[str]]] = (),
        *,
        numbers_back: bool = False,
    ) -> tuple[int, bool] | None:
        """Whether a text its conversation sent before (``original``, as its client sends it) leaves again as it was
        kept (``left``): while it shows in clear no value the vault knows, whole or in part (``shows_known``: one learnt
        since around a value masked in it too, 0.10.2), or once the final check saw that very text leave in the
        conversation to the provider it goes to now (``upstream``: a conversation that moves to another, from a model of
        this computer to a cloud's, sends it none of the values learnt since in clear, N8). A record that names no
        provider (0.18's) is none: the text is masked anew, once. A JSON document masked value by value has its
        replacements' places inside its values, none in ``original``: any value the vault knows in it has that asked.
        A text is kept as it is masked, before its request leaves (it may never leave), and another process may have
        kept it again since, or someone who writes the store written an older version back: one that never left must
        not bring a value masked since back in clear, nor leave a value learnt since around one masked in it in clear in
        part. Nor, in an API key's vault, one that names an entry the vault no longer holds (``Vault.forgot_any``): its
        value was forgotten by itself since (Task 11b), and the text is masked anew, never sent with the old fake, which
        restores nothing, nor that entry shown to the conversation again, which would name it in the conversation's
        record (Ruling 11b-R1); asked before the check of the version, which such a forget heard elsewhere does not
        move. A person's Forget leaves the texts as they left (review 11b's N2). Checked once per vault version and
        provider, for the text read now. The values the kept text holds among
        those its request's words found (an API key's vault, which keeps most of its values in its store) are brought
        into memory first, in whatever form the text was kept (``Vault.weigh``), and those it names, by their ids.
        A secret it shows in clear never leaves again, even from a text known to have left so: named in passing, then
        found by its key in a later text, it is masked anew in this one, once, rather than sent again on every request
        for the provider's cache (issue 21). A value of another class the provider holds already leaves as it left.

        ``written``: whether the last step of masking writes a marked value's fake in it (a client's text, P2): then it
        leaves as it left only where the final check saw it leave so to that provider, the first message sent again as
        it was, the provider's cache holding; else it is masked anew. Checked again once the marks moved too, or its
        known lines (``known``: ``Engine.known_lines``, a line recorded since), or for the other word of its request on
        numbers (``numbers_back``: whether its calls put numbers back, ``Call.numbers_back``), which decides what the
        step hides of the numbers a client writes (design section 4's (*) rule), or once its history is said unread
        (``Session.history_unread``: a tool's result then read for the vault's amounts).

        Returns its entry when it leaves as it left (the vault version it was checked at, whether it shows a known
        value in clear), None when it does not: what ``_history_allowed`` reads, its keyed mark made once (P2-8)."""
        vault = self.engine.vault
        vault.weigh([left.text])  # first: what it brings into memory moves the version
        named = [r.entity_id for r in left.replacements if r.entity_id]
        if named and vault.forgot_any(named):  # those out of memory brought back first: it moves the version
            return None
        version = vault.version  # first: a value learnt while it is checked has it checked again
        named_upstream = upstream.encode()  # its provider too: the record it reads names one
        # The marks' count, the step's gate, the request's word on numbers and whether the conversation's history is
        # unread it was read at, where it was asked of the last step: a mark made since, the gate opened since (a strict
        # value shown to the conversation), the other word (what the step hides of a client's numbers, the (*) rule) or
        # a history said unread since (a tool's result then read for the vault's amounts) reads it again.
        step_read = (
            f"{vault.marks_count}:{int(self.engine.step_open(session))}:{int(numbers_back)}"
            f":{int(session.history_unread)}"
        )
        marks = (step_read if written is not None else "").encode()
        marks += (_known_tag(known) if written is not None else "").encode() + b"\x00"
        message = b"L\x00" + key + len(named_upstream).to_bytes(4, "big") + named_upstream + marks + left.text.encode()
        mark = hmac.new(vault.cache_key, message, hashlib.sha256).digest()
        cached = self._as_it_left.get(mark)
        if cached is not None and cached[0] == version:
            return cached
        if written is not None and written(left) and not self.verifier.sent(session.key, left.text, upstream):
            return None  # a value given back since is in clear in it, and it never left so to this provider (P2)
        masker = self._masker(session)
        secret: bool | None = None  # whether a secret shows in clear in what it leaves as, read once
        if left.exact:
            classes = classes_shown(masker, original, left.text, left.replacements)  # one reading for both
            shown, secret = bool(classes), EntityClass.SECRET in classes
        else:  # a JSON document masked value by value: its replacements place no value in ``original``
            shown = masker.known_outside(original, ())
        if shown and not self.verifier.sent(session.key, left.text, upstream):
            return None
        # A JSON document masked value by value is asked of what leaves, its kept text: its ``original`` holds every
        # secret masked in it too, and asked so it would be masked anew on every request (the security review of
        # 125a2bcf, M2).
        if shown and (secret if secret is not None else bool(masker.known_in(left.text, classes=_SECRET))):
            return None
        entry = (version, bool(shown))
        self._as_it_left.put(mark, entry)
        return entry

    def _step(
        self,
        result: SlotResult,
        kind: SlotKind,
        session: Session,
        *,
        from_model: bool,
        tool: str | None,
        path: str | None,
        field: str | None,
        number: bool,
        typed: frozenset[str],
        numbers_back: bool,
        original: str = "",
    ) -> SlotResult:
        """``result`` through the last step of masking (``Engine.given_back``), what it read of the same text before
        kept (``_stepped``): read with the same marks' count, the text is written as it was, read no more; once the
        count moved, read again whole, each place it wrote in before keeping its entry (design section 4, "Kept").
        Kept by the conversation (and, where it reads a conversation's integers or the rest, by its entries marked:
        ``Engine.step_conversation``), where the text sits, whether the step's gate is open, whether the request's calls
        put numbers back (``numbers_back``: what the step hides of a client's numbers, design section 4's (*) rule),
        whether the conversation's history is unread (``Session.history_unread``: a tool's result then read for the
        vault's amounts), the ids typed before it, the rules, the known lines of ``original`` (the text as its client
        sent it: ``Engine.known_lines``), the places of Latet's own replacements and the text: whatever changes what
        the step reads keys it. A text it wrote nothing in, read again once its conversation was shown other marked
        entries (a request's texts masked again: ``settle``), stands unread where none of them is found in it
        (``_stands``), as reading it whole would leave it."""
        vault = self.engine.vault
        if not result.text or not session.kept or not vault.marks_on or len(vault.marks) == 0:
            return result
        gated = self.engine.step_open(session)
        scope = self.engine.scope(session)
        both = not from_model and self.engine.hides_numbers(session, numbers_back)
        unread = session.history_unread
        of_vault, of_conversation = step.kinds_read(
            kind, from_model=from_model, number=number, gated=gated, digits=True, recalled=result.recalled, both=both,
            unread=unread,
        )  # fmt: skip
        if not _may_be_read(of_vault | of_conversation, result.text):
            return result  # nothing the step reads can be in it: neither keyed nor read (``_may_be_read``)
        resumed = self.engine.step_resumed(session)
        known = (
            self.engine.known_lines(original, session, kind, from_model=from_model, numbers=both)
            if original and not number and not result.recalled
            else ()
        )
        counted = self.engine.step_counted(session) if of_conversation else None
        where = _framed(
            session.key, kind.value,
            f"{int(from_model)}{int(number)}{int(gated)}{int(result.recalled)}{int(resumed)}{int(numbers_back)}"
            f"{int(unread)}",
            field or "", path or "", tool or "", f"{self.engine.rules_version}|{scope.key if scope else ''}",
            ",".join(sorted(typed)), _known_tag(known), _own_places(result), result.text,
        )  # fmt: skip
        keyed = hmac.new(vault.cache_key, b"S\x00" + where.encode("utf-8", "surrogatepass"), hashlib.sha256)
        key, unnamed = _named(keyed, counted)
        count = vault.marks_count  # first: a mark made while it is read has it read again
        kept = self._stepped.get(key)
        if kept is not None and kept[0] == count and not kept[1]:
            return result  # read with these marks, and nothing written in it
        if kept is None and self._stands(unnamed, count, counted, session, (result.text,)):
            self._stepped.put(key, (count, ()))  # as the reading whole would keep it
            return result
        told = StepRead() if unnamed is not None else None
        done = self.engine.given_back(
            result, kind, session, from_model=from_model, tool=tool, path=path, field=field, number=number,
            typed=typed, numbers_back=numbers_back, chosen=kept[1] if kept is not None else None,
            read=kept is None or kept[0] != count, known=known, told=told,
        )  # fmt: skip
        self._stepped.put(key, (count, done.chosen))
        self._read_kept(unnamed, count, counted, told)
        return done

    def _stands(
        self,
        unnamed: bytes | None,
        count: int,
        counted: pipeline._Counted | None,
        session: Session,
        texts: Sequence[str],
    ) -> bool:
        """Whether ``texts``, read by the step under ``unnamed`` (``_named``: its key but the conversation's name) at
        the marks' count of now (``count``) while the conversation held other marked entries, and written in nowhere
        then (``_read_before``), stand unread with the entries it holds now (``counted``): none of those it was shown
        since is found in them (``Engine.found_since``), which reads whole for another conversation (its key) or epoch
        of its ids. Never where the name is the same (a reading kept by it and forgotten since is read whole, as
        0.19.0 read it), nor where ``pipeline.READ_WHOLE``."""
        if unnamed is None or counted is None:
            return False
        before = self._read_before.get(unnamed)
        if before is None or before.count != count or before.since.name == counted.name:
            return False
        return not self.engine.found_since(session, texts, before)

    def _read_kept(
        self, unnamed: bytes | None, count: int, counted: pipeline._Counted | None, told: StepRead | None
    ) -> None:
        """Keep under ``unnamed`` (``_named``) a reading of the step that read the marks and had no place to write in
        (``told``), with the marks' count it was keyed by and the conversation's count (``counted``): what
        ``ReadBefore.of`` keeps of it. Else forget what was kept there: what a later reading of the same text may stand
        by (``_stands``)."""
        if unnamed is None or counted is None or told is None:
            return
        kept = ReadBefore.of(count, counted, told)
        if kept is not None:
            self._read_before.put(unnamed, kept)
        else:
            self._read_before.discard(unnamed)

    def _kept_key(
        self,
        left: Left,
        kind: SlotKind,
        session: Session,
        from_model: bool,
        path: str | None,
        tool: str | None,
        typed: frozenset[str],
        numbers_back: bool,
        calls: bool,
        *,
        gated: bool,
        numbers: bool,
        both: bool,
    ) -> tuple[bytes, int, bool]:
        """Where ``_step_kept`` keeps (``_stepped``, K) that it read a kept text value by value with the marks of a
        count and wrote nothing in it, or, for a text asked before it was parsed, that the step reads none of its values
        (``_may_be_read``); the marks' count now; and whether it is kept so at that count: read again, it is not parsed.
        A keyed hash of the text and of what decides what the step reads of its values (the request's word on numbers
        too, and whether the conversation's history is unread), as ``_step`` keeps a text's (``_step_values`` keeps the
        places' own reading, which needs the document parsed), and of what decides that it is read value by value
        (``left.exact`` with ``calls`` and what decides ``both``: an exact text not read as a model's call is read so
        where it is a JSON document, which the text decides). Its known lines are none of it: a document read value by
        value is never read for them.
        The parts before the text's own (the conversation, where the text sits, the rules and its project's, the ids
        typed before it, the conversation's marked entries) are fed to the keyed hash once for each conversation and way
        its texts sit while none of what they were made at moves (``_kept_part``), and the text's after them: the bytes
        hashed are those of 0.19.0's framing of them all. Where ``pipeline.READ_WHOLE`` (for tests alone), every part
        is made for each text, as 0.19.0 made them."""
        vault = self.engine.vault
        scope = self.engine.scope(session)
        flags = (
            f"{int(from_model)}{int(gated)}{int(self.engine.step_resumed(session))}{int(numbers_back)}"
            f"{int(session.history_unread)}{int(numbers)}{int(calls)}{int(left.exact)}"
        )
        named = from_model or both  # the conversation's marked entries are named in it (``Engine.step_conversation``)
        if pipeline.READ_WHOLE:
            where = _framed(
                session.key, kind.value, flags, path or "", tool or "",
                f"{self.engine.rules_version}|{scope.key if scope else ''}", ",".join(sorted(typed)),
                str(self.engine.step_conversation(session) if named else -1), left.text,
            )  # fmt: skip
            key = hmac.new(vault.cache_key, b"K\x00" + where.encode("utf-8", "surrogatepass"), hashlib.sha256).digest()
        else:
            hashed = self._kept_part(session, kind, flags, path or "", tool or "", scope, typed, named)
            hashed.update(f"{len(left.text)}:".encode())  # the text's own part, framed as ``_framed`` frames it
            hashed.update(left.text.encode("utf-8", "surrogatepass"))
            key = hashed.digest()
        count = vault.marks_count  # first: a mark made while it is read has it read again
        kept = self._stepped.get(key)
        return key, count, kept is not None and kept[0] == count

    def _kept_part(
        self,
        session: Session,
        kind: SlotKind,
        flags: str,
        path: str,
        tool: str,
        scope: Scope | None,
        typed: frozenset[str],
        named: bool,
    ) -> hmac.HMAC:
        """A keyed hash fed the parts of ``session``'s K that come before a text's own (``_kept_key``), the caller's own
        to feed the text: a copy of the one kept for the conversation and the way its text sits (``_kept_parts``) where
        it was made at what holds now (``_kept_at``) and ``typed`` is the object it was made with; else made again, and
        kept where nothing it is made at moved while it was made. Fed the bytes 0.19.0 framed before the text
        (``_framed``), the rules' version and the key of its project's rules those it was made at, so that each text's
        key is 0.19.0's (0.19.1's Task 4, the survey's K1). Each value it is made of is part of where it is kept (the
        conversation, the text's kind, its flags with the step's gate, its path and tool, whether the conversation's
        marked entries are named) or follows from what it was made at: those entries are named by its log as long as it
        was in its epoch, with the marks of their count (``Engine.step_conversation``). The vault's version and whether
        a strict value was shown are checked too, fail closed. On a Latet server, the marks another instance added are
        this one's once its vault reads them, which moves their count here (``StoredVault.refresh``)."""
        where = (session.key, kind, flags, path, tool, named)
        at = self._kept_at(session, scope)
        kept = self._kept_parts.get(where)
        if kept is not None and kept.at == at and kept.typed is typed:
            return kept.hashed.copy()
        head = _framed(
            session.key, kind.value, flags, path, tool, f"{at[3]}|{at[4]}", ",".join(sorted(typed)),
            str(self.engine.step_conversation(session) if named else -1),
        )  # fmt: skip
        hashed = hmac.new(self.engine.vault.cache_key, b"K\x00" + head.encode("utf-8", "surrogatepass"), hashlib.sha256)
        if self._kept_at(session, scope) == at:  # nothing it is made at moved while it was made: kept
            self._kept_parts.put(where, _KeptPart(at, typed, hashed))
            return hashed.copy()
        return hashed

    def _kept_at(self, session: Session, scope: Scope | None) -> _KeptAt:
        """What ``session``'s parts of K before a text's own are made at (``_kept_part``), as it is now: the length of
        its log and the epoch of its ids, read at once (``Session.log_read``), the marks' count, the rules' version, the
        key of its project's rules (``scope``'s), whether it was shown a strict value, and the vault's version."""
        epoch, _, size = session.log_read()
        vault = self.engine.vault
        return (
            size, epoch, vault.marks_count, self.engine.rules_version, scope.key if scope is not None else "",
            session.strict_shown > 0, vault.version,
        )  # fmt: skip

    def _step_kept(
        self,
        left: Left,
        original: str,
        kind: SlotKind,
        session: Session,
        from_model: bool,
        path: str | None,
        tool: str | None,
        typed: frozenset[str],
        numbers_back: bool,
        calls: bool = False,
    ) -> Left | None:
        """A text kept as it left (``given``; ``original``, as its client sends it), through the last step of masking:
        as it is now, where the step writes a marked value's fake in it, None where it writes nothing. A JSON document
        masked value by value is read value by value (its replacements hold no places in it: Latet's own fakes there are
        the conversation's, which the step never reads). ``calls``: a tool call the model wrote, a JSON document read
        value by value even where it left as it came, its every number read as ``_mask_new`` reads it (its plain value)
        and written in its token's place: read as one text, a number of it would take a fake laid out as a text's
        (`8.812,40`), which no JSON holds."""
        vault = self.engine.vault
        if not session.kept or not vault.marks_on or len(vault.marks) == 0:
            return None
        # Its own fakes are the conversation's, which the step never reads: shown first (once it is known that none of
        # their entries was forgotten since, ``_leaves_as_it_left``, which asks this after it).
        self.engine.show(session, (r.entity_id for r in left.replacements if r.entity_id))
        # What the step hides of a client's numbers (the (*) rule, ``Engine.hides_numbers``), asked once. A tool's
        # result whose numbers the one test of both sides reads: a JSON document of it is read value by value, its
        # numbers too, each written in its place as a number (read as one text, a number of it would take a fake laid
        # out as a text's, `9,974.76`, which no JSON holds).
        hides = not from_model and self.engine.hides_numbers(session, numbers_back)
        both = kind == SlotKind.TOOL_RESULT and hides
        gated: bool | None = None  # the step's gate, asked once: nothing below moves it
        numbers: bool | None = None  # whether its rules read a JSON document's numbers
        keyed: tuple[bytes, int] | None = None  # its key and the marks' count, asked before it is parsed
        if (
            left.exact
            and not calls
            and both
            and len(left.text) > KEYED_BEFORE_PARSED
            and _OPENS_DOCUMENT.match(left.text) is not None
        ):
            # A long text whose way of reading its parse decides: asked first whether it was read value by value with
            # these marks, nothing written (its key names the way: ``left.exact``, ``calls``, what decides ``both``, and
            # the text, of which the parse's answer is a function), so that it is not parsed again.
            gated = self.engine.step_open(session)
            numbers = self.engine.json_numbers(session, kind, tool, path)
            key, count, read = self._kept_key(left, kind, session, from_model, path, tool, typed, numbers_back, calls,
                                              gated=gated, numbers=numbers, both=both)  # fmt: skip
            if read:
                return None  # read with these marks, and nothing written in it
            keyed = key, count
        if left.exact and not (calls or (both and _json_document(left.text))):
            done = self._step(
                SlotResult(left.text, list(left.replacements), True), kind, session, from_model=from_model, tool=tool,
                path=path, field=None, number=False, typed=typed, numbers_back=numbers_back, original=original,
            )  # fmt: skip
            return None if done.text == left.text else Left(done.text, tuple(done.replacements), True)
        if not self.engine.step_reads(session):
            return None  # the step reads nothing of it (``_step_values``): not even parsed
        if gated is None:
            gated = self.engine.step_open(session)
        read_for = _kept_kinds(kind, from_model, gated, hides, session.history_unread)
        if not _may_be_read(read_for, left.text, vault.marks, document=True):
            if keyed is not None:
                # Asked before it was parsed: kept so, as a reading that wrote nothing, so that it is not parsed again.
                # K names what this answer reads: the text, the marks' count, and what chose the kinds read.
                self._stepped.put(keyed[0], (keyed[1], ()))
            return None  # nothing the step reads can be in any of its values: not even parsed (``_may_be_read``)
        if numbers is None:
            numbers = self.engine.json_numbers(session, kind, tool, path)
        walked = numbers or calls or both
        digits_only = both and not gated  # a tool's numbers read for digits alone
        if keyed is None:
            key, count, read = self._kept_key(left, kind, session, from_model, path, tool, typed, numbers_back, calls,
                                              gated=gated, numbers=numbers, both=both)  # fmt: skip
            if read:
                return None  # read with these marks, and nothing written in it
        else:
            key, count = keyed
        values: dict[tuple[str, str | None, bool], SlotResult] = {}  # its values and keys, as ``_mask_new`` reads them

        def plainly(text: str, number: bool, key: str | None) -> bool:
            # A model's call's number, whatever field holds it, and a tool's that its rules do not read: by its plain
            # value, as ``_mask_new`` reads it (a tool's ``_short_number`` holds none the step reads).
            return number and (
                calls or (both and (key is None or not numbers) and not _short_number(text, digits_only))
            )

        def collect(text: str, key_path: str, number: bool) -> str:
            key = _field(key_path)
            if plainly(text, number, key):
                if (reading := plain_number(text)) is not None:
                    values.setdefault((reading, key, True), SlotResult(reading, [], True))
                return text
            if number and (key is None or not numbers):
                return text  # a wrapper's number, or one no rule reads (nor the step, where it is too short)
            if key is None and kind == SlotKind.TOOL_RESULT and _json_document(text):
                return map_json_values(text, collect, walked, named)
            values.setdefault((text, key, number), SlotResult(text, [], True))
            return text

        def named(key: str, _inside: str, _others: str) -> str:
            values.setdefault((key, None, False), SlotResult(key, [], True))
            return key

        map_json_values(left.text, collect, walked, named)
        stepped = self._step_values(
            values, kind, session, from_model=from_model, tool=tool, path=path, typed=typed, numbers_back=numbers_back
        )
        if not stepped:
            self._stepped.put(key, (count, ()))
            return None
        added: list[Replacement] = []

        def written(text: str, key: str | None, number: bool) -> str:
            done = stepped.get((text, key, number))
            if done is None:
                return text
            added.extend(done.replacements)
            return done.text

        def leaf(text: str, key_path: str, number: bool) -> str:
            key = _field(key_path)
            if plainly(text, number, key):
                reading = plain_number(text)
                return text if reading is None or (reading, key, True) not in stepped else written(reading, key, True)
            if number and (key is None or not numbers):
                return text
            if key is None and kind == SlotKind.TOOL_RESULT and _json_document(text):
                return map_json_values(text, leaf, walked, name, in_place=calls or both)
            return written(text, key, number)

        def name(key: str, _inside: str, _others: str) -> str:
            return written(key, None, False)

        # A tool's result whose numbers the one test of both sides reads is written in place too (``_mask_new``).
        text = map_json_values(left.text, leaf, walked, name, in_place=calls or both)
        return None if text == left.text else Left(text, (*left.replacements, *added), False)

    def _step_values(
        self,
        values: Mapping[tuple[str, str | None, bool], SlotResult],
        kind: SlotKind,
        session: Session,
        *,
        from_model: bool,
        tool: str | None,
        path: str | None,
        typed: frozenset[str],
        numbers_back: bool,
    ) -> dict[tuple[str, str | None, bool], SlotResult]:
        """The last step of masking on the values and keys of a JSON document, each as masked (``values``: by its text,
        its field and whether it is a number's place), read at once (``Engine.given_back_many``: one reading of the
        marks, which costs what the document holds, not the count of its values), what it read kept by the document
        (``_stepped_values``) as ``_step`` keeps a text's, by the request's word on numbers too (``numbers_back``), and
        whether the conversation's history is unread (``Session.history_unread``).
        Which values it reads is decided once for each bucket of them (whether a number's place, whether a record gave
        its bytes back), in the pass that frames their parts of the key (``_values_read``); where
        ``pipeline.READ_WHOLE`` (for tests alone), value by value as 0.19.0 did (``_values_read_whole``). A document
        it wrote nothing in stands unread as ``_step``'s text does once the conversation was shown more (``_stands``).
        Those it writes in, as they are now; none where it writes in none."""
        vault = self.engine.vault
        if not values or not session.kept or not vault.marks_on or len(vault.marks) == 0:
            return {}
        if not self.engine.step_reads(session):
            return {}
        gated = self.engine.step_open(session)
        both = not from_model and self.engine.hides_numbers(session, numbers_back)
        unread = session.history_unread
        kinds: _ValueKinds = {}
        for number in (False, True):
            for recalled in (False, True):
                by_vault, by_conversation = step.kinds_read(
                    kind, from_model=from_model, number=number, gated=gated, digits=True, recalled=recalled,
                    both=both, unread=unread,
                )  # fmt: skip
                kinds[number, recalled] = (by_vault, by_conversation, by_vault | by_conversation)
        digits_only = both and not gated  # a tool's numbers read for a phone's or a card's digits alone
        # Those the step reads; of them, a tool's numbers, those the one test of both sides reads (``both``); and each
        # one's parts of the key, framed (None: made from ``places`` as 0.19.0 made them).
        framed: list[str] | None = None
        if pipeline.READ_WHOLE:
            places, numbers = _values_read_whole(values, kinds, both, digits_only)
        else:
            places, numbers, framed = _values_read(values, kinds, both, digits_only)
        if numbers:
            # A tool's numbers: those that hold a marked value alone (``Engine.marked_in``), as the step would find;
            # most hold none (a price, a count), and each read by the step costs it as much as a string.
            asked = frozenset().union(*(kinds[True, r][2] for r in {places[i][1].recalled for i in numbers}))
            marked = self.engine.marked_in([places[i][1].text for i in numbers], asked)
            if len(marked) < len(numbers):
                dropped = {i for at, i in enumerate(numbers) if at not in marked}
                places = [entry for i, entry in enumerate(places) if i not in dropped]
                if framed is not None:
                    framed = [part for i, part in enumerate(framed) if i not in dropped]
        if not places:
            return {}
        scope = self.engine.scope(session)
        # A client's text is read for the conversation's values only where the one test of both sides reads it. Where no
        # bucket of values is read for them (the step's gate shut), no value is asked.
        of_conversation = (
            (from_model or both)
            and any(by_conversation for _, by_conversation, _ in kinds.values())
            and any(kinds[place[2], result.recalled][1] for place, result in places)
        )
        counted = self.engine.step_counted(session) if of_conversation else None
        head = (
            session.key, kind.value,
            f"{int(from_model)}{int(gated)}{int(self.engine.step_resumed(session))}{int(numbers_back)}{int(unread)}",
            path or "", tool or "",
            f"{self.engine.rules_version}|{scope.key if scope else ''}", ",".join(sorted(typed)),
        )  # fmt: skip
        if framed is None:  # 0.19.0's: each value's parts framed with the rest
            where = _framed(
                *head,
                *(
                    part
                    for (_, field, number), result in places
                    for part in (f"{field or ''}|{int(number)}{int(result.recalled)}", _own_places(result), result.text)
                ),
            )
        else:  # the same string: a list's framing is its parts' framings joined (``_framed``)
            where = _framed(*head) + "".join(framed)
        keyed = hmac.new(vault.cache_key, b"V\x00" + where.encode("utf-8", "surrogatepass"), hashlib.sha256)
        key, unnamed = _named(keyed, counted)
        count = vault.marks_count  # first: a mark made while it is read has it read again
        kept = self._stepped_values.get(key)
        if kept is not None and kept[0] == count and not kept[1]:
            return {}  # read with these marks, and nothing written in it
        if kept is None and self._stands(unnamed, count, counted, session, [result.text for _, result in places]):
            self._stepped_values.put(key, (count, ()))  # as the reading whole would keep it
            return {}
        chosen: dict[int, list[Choice]] = {}
        for index, start, end, entity_id in kept[1] if kept is not None else ():
            chosen.setdefault(index, []).append((start, end, entity_id))
        told = StepRead() if unnamed is not None else None
        done = self.engine.given_back_many(
            [(result, field, number) for (_, field, number), result in places], kind, session,
            from_model=from_model, tool=tool, path=path, typed=typed, numbers_back=numbers_back,
            chosen=chosen or None, read=kept is None or kept[0] != count, told=told,
        )  # fmt: skip
        choices = tuple((index, *choice) for index, result in enumerate(done) for choice in result.chosen)
        self._stepped_values.put(key, (count, choices))
        self._read_kept(unnamed, count, counted, told)
        return {place: new for (place, old), new in zip(places, done, strict=True) if new is not old}

    def typed_before(
        self, session: Session, slots: Sequence[tuple[str, SlotKind, bool]], numbers_back: bool = False
    ) -> list[frozenset[str]]:
        """The ids each of a request's texts (``slots``: text, kind, from the model) is given as typed in clear before
        it (design section 4, "And it stays from there on"): those a person's text of the request holds in clear
        (``Engine.typed_in``) for each text after it; and those the conversation kept from earlier requests
        (``Session.typed``: one that does not send its history, the Responses API's `previous_response_id`, the
        plugin's), but for those a person's text of this request types, which hold only after it: what came before
        that text does not change. The new ones are kept with the conversation (``Conversations.update``).
        ``numbers_back``: whether the calls of its answer put numbers back (``Call.numbers_back``): an amount the last
        step hides in a known line of a person's text is none they typed in clear (``Engine.typed_in``)."""
        persons = {
            at: text
            for at, (text, kind, from_model) in enumerate(slots)
            if kind == SlotKind.USER_TEXT and not from_model and text
        }
        if not persons or not session.kept or not self.engine.step_open(session):
            return [session.typed] * len(slots)
        found = {at: self.engine.typed_in(text, session, numbers_back) for at, text in persons.items()}
        here = frozenset().union(*found.values())
        # One object for the texts up to the next that types an id new to them, and the conversation's own where this
        # request takes none of its ids out: the parts of K kept for a conversation are checked by the object of the ids
        # typed before a text (``_kept_part``), and a set made anew for each text would have them made again for each
        # (0.19.1's Task 4). The same ids either way. The conversation's read once: another thread may replace it
        # meanwhile (the bridge's, a Latet server's update), and an id it adds from ``here`` would be given to the texts
        # before the one that types it.
        known = session.typed
        running = known if here.isdisjoint(known) else known - here
        out = []
        for at in range(len(slots)):
            out.append(running)
            typed = found.get(at)
            if typed is not None and not typed <= running:
                running = running | typed
        new = here - session.typed
        if new:
            session.typed = session.typed | new  # replaced whole, never changed in place
            self.engine.conversations.update(session, typed=new)
        return out

    def _history_allowed(self, entry: tuple[int, bool]) -> bool:
        """Whether a text that leaves as it left (its entry, ``_leaves_as_it_left``'s) does so holding a value in clear
        the conversation sent before (``HISTORY``): its check made at the vault's version still."""
        return entry[0] == self.engine.vault.version and entry[1]

    def _mask_new(
        self,
        value: str,
        kind: SlotKind,
        session: Session,
        report: MaskReport,
        from_model: bool,
        path: str | None,
        tool: str | None,
        json_mode: bool,
        keep_surrogates: bool,
        extra: Sequence[ExtraValue],
        context: str = "",
        as_text: bool = False,
        typed: frozenset[str] = frozenset(),
        numbers_back: bool = False,
    ) -> Masked:
        """Mask a text new to its conversation, with what the vault knows now.

        A tool output that is a JSON document is masked value by value (not ``as_text``), each with the path of its
        key, so that line-based detectors see real lines and field rules see their fields. A value
        the vault learns from one of them (an address's domain, a secret found by its key) is masked
        in the values before it too, as in every later text. Its strings and keys are read ahead by the
        local name model, at once (``_read_ahead``): one it cannot read in ``DOCUMENT_READ_SECONDS`` is
        withheld, never sent with what the model would have found there in clear.

        Each text masked here ends with the last step of masking (``_step``), a JSON document's value by value, where
        Latet's own fakes can be told (``number``: a JSON number's place); ``Engine._frozen`` keeps it without that
        step. ``typed``: the ids the person typed in clear before it; ``numbers_back``: whether the calls of its answer
        put numbers back (``Call.numbers_back``).

        A tool call the model wrote (a ``TOOL_INPUT`` document from the model) has every number read by the last step,
        at every depth, a wrapper's key, `metadata` and the top level included, as its plain value (``plain_number``:
        `4500.0` and `4.5e3` are one, an amount by its token; `4500` an integer), once its rules masked it not (strict
        data mode, a field rule); a number it hides is written in its token's place as the number the step wrote, the
        rest of the document as the client wrote it, byte for byte, where its strings and keys are
        (``map_json_values``'s ``in_place``).
        """
        replacements: list[Replacement] = []
        fresh = False
        results: dict[tuple[str, str | None, bool], SlotResult] = {}  # the texts masked here, with their keys
        around: dict[tuple[str, str | None], str] = {}  # a key's context, the other keys of its object

        whole = True  # a text read by the last step as it is masked; a JSON document's values once all are masked

        def masking(text: str, key: str | None, again: bool = False, number: bool = False) -> SlotResult:
            result = self.engine.mask_text(
                text, kind, session, from_model, path, report, keep_surrogates, tool=tool, field=key, extra=extra,
                again=again, context=around.get((text, key), context),
            )  # fmt: skip
            if not whole:
                return result
            return self._step(
                result, kind, session, from_model=from_model, tool=tool, path=path, field=key, number=number,
                typed=typed, numbers_back=numbers_back, original=text,
            )  # fmt: skip

        def mask(
            text: str, key: str | None = None, shown: str | None = None, others: str = "", number: bool = False
        ) -> str:
            nonlocal fresh
            result = results.get((text, key, number))
            if result is None:
                if others:
                    around[text, key] = others
                result = results[text, key, number] = masking(text, key, number=number)
                fresh = fresh or not result.cached
            if key is None or shown is None or shown == key:
                replacements.extend(result.replacements)
            else:  # its field holds a key masked: each rule that names the field names it as it is sent
                replacements.extend(_shown(result.replacements, key, shown))
            return result.text

        exact = True
        if not as_text and (json_mode or (kind == SlotKind.TOOL_RESULT and _json_document(value))):
            whole = False
            numbers = self.engine.json_numbers(session, kind, tool, path)
            call = from_model and kind == SlotKind.TOOL_INPUT  # a model's call: its bytes kept but where it hides
            calls = call and self.engine.step_reads(session)  # and its every number read by the last step
            # A tool's result whose numbers the one test of both sides reads (``Engine.hides_numbers``): those its rules
            # do not read, by their plain value too.
            both = (
                kind == SlotKind.TOOL_RESULT
                and not from_model
                and self.engine.hides_numbers(session, numbers_back)
                and self.engine.step_reads(session)
            )
            # Written in place too: a number the step hides there leaves as the fake the one test of both sides asked
            # of (`2145.10`), never as Python's float writes it again (`2145.1`), which a call written as a text could
            # not put back (condition 6). So does a tool's result whose numbers its rules mask (strict data mode, a
            # field rule), mark or none: its fake as drawn, whether the vault holds a mark yet or not.
            in_place = call or both or (numbers and kind == SlotKind.TOOL_RESULT)
            walked = numbers or calls or both  # the numbers its rules read, or the last step does
            digits_only = both and not self.engine.step_open(session)  # a tool's numbers read for digits alone
            # A tool's number its rules do not read, too short for the one test of both sides to read: ``leaf`` gives
            # it back as it is, so it is not asked (0.19.0's Task 16C: 2,500 numbers of the 200-call request).
            short: Callable[[str], bool] | None = (
                (lambda text: _short_number(text, digits_only)) if both and not calls and not numbers else None
            )
            readings: dict[tuple[str, str | None, bool], SlotResult] = {}  # its numbers, by their plain value
            sent: dict[str, str] = {}  # a path with a key masked in it, as it is sent
            # Each path asked, as it is sent: read once for every value under it (a path is the same string for each),
            # as a path is made once, never at a cost of its length for each value.
            asked: dict[str, str] = {}

            def sent_path(key_path: str) -> str:
                found = sent.get(key_path)
                if found is None:
                    found = asked.get(key_path)
                if found is None:
                    above = f"{sent_path(key_path[:-2])}[]" if key_path.endswith("[]") else key_path
                    found = asked[key_path] = above
                return found

            def name(key: str, inside: str, others: str) -> str:
                # A key is masked as a text of its own, of no field: a field rule or strict data mode finds a value by
                # its key, and a key that names a field (`id`, `email`) changes only where a detector finds a value in
                # it (an address, a name, a term), with the fake that value has everywhere. A fake drawn for it is none
                # of the object's other keys, so that two keys are never one (``others``).
                masked = mask(key, others=others)
                above = sent_path(inside)
                if masked != key or above != inside:
                    sent[f"{inside}.{key}" if inside else key] = f"{above}.{masked}" if above else masked
                return masked

            def leaf(text: str, key_path: str, number: bool) -> str:
                # Its field, cut from the path once for every value under it (the same string each time).
                key = document.once(("field", key_path), lambda: _field(key_path))
                if number and (key is None or not numbers):
                    # The numbers of a wrapper (exit code, duration) are not data, but in a model's call, where any is
                    # read by the last step; a model's call's number its rules do not read, too; and a tool's, where
                    # the one test of both sides reads them (``_short_number``: none it reads).
                    return call_number(text, key) if calls or (both and not _short_number(text, digits_only)) else text
                if key is None and kind == SlotKind.TOOL_RESULT and _json_document(text):
                    # JSON in the tool's own text
                    return map_json_values(text, leaf, walked, name, in_place=in_place, kept_number=short)
                at = sent_path(key_path) if key is not None and sent else key_path
                if at is key_path:
                    masked = mask(text, key, number=number)
                else:
                    masked = mask(text, key, document.once(("sent field", at), lambda: _field(at)), number=number)
                return call_number(text, key) if number and calls and masked == text else masked

            def call_number(text: str, key: str | None) -> str:
                # A number of a model's call, read by the last step as its plain value: as written until the step
                # wrote in it, then as it wrote it.
                reading = plain_number(text)
                if reading is None:
                    return text  # NaN, an infinity
                result = readings.get((reading, key, True))
                if result is None:
                    readings[reading, key, True] = SlotResult(reading, [], True)
                    return text
                if result.text == reading:
                    return text
                replacements.extend(result.replacements)
                return result.text

            # What a path costs is read once for the document: each value costs what it holds, not its key's length.
            masker = self._masker(session)
            with masker.reading_ahead(), document.reading():
                if masker.reads_ahead(kind):
                    count = self._read_ahead(
                        value, kind, session, numbers, from_model, path, tool, keep_surrogates, extra
                    )
                    if count is not None:  # the name model could not read its texts in time: nothing of it leaves
                        report.degraded.append("ner")
                        return Masked(unread_notice(count, DOCUMENT_READ_SECONDS), [], True, True, True, value)
                version = self.engine.vault.version
                masked = map_json_values(value, leaf, walked, name, in_place=in_place, kept_number=short)
                if self.engine.vault.version != version:
                    # A value masked before a later one taught the vault a value in it, or around a value masked in it,
                    # is masked again, one from the cache too, a key as a value: an output sent before leaves again as
                    # it left (``given``).
                    stale = [
                        place
                        for place, result in results.items()
                        if shows_known(masker, place[0], result.text, result.replacements)
                    ]
                    for text, key, number in stale:
                        results[text, key, number] = masking(text, key, again=True, number=number)
                    if stale:
                        fresh = True
                        replacements.clear()
                        sent.clear()
                        asked.clear()
                        masked = map_json_values(value, leaf, walked, name, in_place=in_place, kept_number=short)
                # The last step of masking on its values and keys, read at once; written again where it wrote in one.
                # A model's call's numbers are read as their plain values alone (``readings``), never as the rules'
                # texts (Python's `4500.0`, of another kind than the plain `4500`); a tool's that its rules do not read
                # too, beside those they do.
                read = (
                    {**{p: r for p, r in results.items() if not p[2]}, **readings}
                    if calls
                    else {**results, **readings}
                    if readings
                    else results
                )
                stepped = self._step_values(
                    read, kind, session, from_model=from_model, tool=tool, path=path, typed=typed,
                    numbers_back=numbers_back,
                )  # fmt: skip
                if stepped:
                    for place, new in stepped.items():
                        (readings if place in readings else results)[place] = new
                    replacements.clear()
                    sent.clear()
                    asked.clear()
                    masked = map_json_values(value, leaf, walked, name, in_place=in_place, kept_number=short)
            exact = masked == value  # offsets are inside the decoded values
        else:
            masked = mask(value)
        return Masked(masked, replacements, exact, fresh, original=value)

    def _read_ahead(
        self,
        value: str,
        kind: SlotKind,
        session: Session,
        numbers: bool,
        from_model: bool,
        path: str | None,
        tool: str | None,
        keep_surrogates: bool,
        extra: Sequence[ExtraValue],
    ) -> int | None:
        """The strings and keys of the JSON document ``value`` that its masking reads, read ahead at once by the local
        name model (``Masker.read_ahead``), in as few runs as hold them, within ``DOCUMENT_READ_SECONDS`` (the engine's
        thread, in ``Masker.reading_ahead``): run once for each, it cost a document of a thousand short values minutes,
        on a computer past Claude Code's hooks' time, on a server beside every other identity. A text masked before, as
        its masking will find it, is not read again. Every other is, a value strict data mode masks whole too: what the
        model finds there is what the vault learns. None when all were read; else how many there were to read."""
        wanted: dict[tuple[str, str | None], None] = {}  # (a text, its field), as the masking asks for each

        def leaf(text: str, key_path: str, number: bool) -> str:
            key = document.once(("field", key_path), lambda: _field(key_path))
            if number and key is None:
                return text
            if key is None and kind == SlotKind.TOOL_RESULT and _json_document(text):
                return map_json_values(text, leaf, numbers, named)
            wanted.setdefault((text, key))
            return text

        def named(key: str, _inside: str, _others: str) -> str:
            wanted.setdefault((key, None))
            return key

        map_json_values(value, leaf, numbers, named)
        cached = self.engine.cached
        texts = list(
            dict.fromkeys(
                text
                for text, field in wanted
                if extra or not cached(text, kind, session, from_model, path, keep_surrogates, tool, field)
            )
        )
        deadline = time.monotonic() + DOCUMENT_READ_SECONDS
        return None if self._masker(session).read_ahead(texts, kind, deadline) else len(texts)

    # --- the local reviewer ----------------------------------------------------------------------

    def review_config(self, session: Session) -> LlmReview | None:
        """The reviewer's settings for this session's project, or None when it reads nothing there."""
        if self.reviewer is None:
            return None
        scope = self.engine.scope(session)
        if scope is not None and not scope.enabled:
            return None
        config = scope.review if scope is not None and scope.review is not None else self.llm_review
        return config if config is not None and config.mode() != "off" else None

    def _masker(self, session: Session) -> Masker:
        scope = self.engine.scope(session)
        return scope.masker if scope is not None else self.engine.masker

    def review_view(self, text: str, masker: Masker) -> View:
        """``text`` as the reviewer reads it: every surrogate in it as a typed placeholder."""
        return view_of(text, [(s.start, s.end, s.etype) for s in masker.surrogates_in(text)])

    def review_item(
        self,
        config: LlmReview,
        masker: Masker,
        index: int,
        kind: SlotKind,
        done: Masked,
        *,
        tool: str | None = None,
        path: str | None = None,
        json_mode: bool = False,
        from_model: bool = False,
        current: bool = True,
        image: ImageWork | None = None,
        left: Callable[[str], bool] | None = None,
        numbers_back: bool = False,
    ) -> ReviewItem | None:
        """What the reviewer is to read of one masked text, never the model's own text: a text masked now, and one that
        is not (kept from an earlier request, or found in the engine's cache) when the reviewer holds no answer for it,
        since the request that brought it may have been stopped before the reviewer read it (its server off or slow,
        or a review that could not be trusted). ``current``: it belongs to this turn, so it may be reviewed inline.
        ``image``: the image the text was read in, shown to the reviewer with it when it sees images
        (``llm_review.images``).

        A text that is not masked now, whose answer the reviewer holds, is given that answer again unless it left as
        it is (``left``: ``Verifier.sent`` in its conversation): the request that first brought it may have been stopped
        for what the reviewer found there, a value masking could not place (a number of a JSON document), and sent
        again it must stop again, not leave as it was kept."""
        if from_model or done.withheld:
            return None
        if kind not in _REVIEWED and kind.value not in config.inline:
            return None
        inline = current and kind.value in config.inline
        if not inline and not config.background:
            return None
        reads_json = json_mode or kind == SlotKind.TOOL_RESULT
        for selected in (done.original, done.text):
            screen = declared_string_safe if reads_json and selected.lstrip()[:1] in ("{", "[") else safe_text
            if not screen(selected):
                return None
        text = readable(done.text) if reads_json else done.text
        if not text.strip() or not safe_text(text):
            return None
        work = image if config.images and kind == SlotKind.IMAGE_TEXT and image is not None else None
        key = work.key if work is not None else None
        known = self.reviewer.known(done.original, key) if self.reviewer is not None else None
        if not done.fresh and known is not None and (left is None or left(done.text)):
            return None  # reviewed when it was first sent, and it left so: what it found is masked already
        view = self.review_view(text, masker)
        item = ReviewItem(
            index, done.original, kind, tool, path, json_mode, view, inline, done.text, known, numbers_back=numbers_back
        )
        if work is not None:
            item.image = work
            if known is None and self.vision is not None:
                try:
                    url = self.vision.review_picture(work)
                except Exception as exc:  # the reviewer still reads the text; by its type: its words can quote it
                    log.error("could not prepare an image for the local reviewer: %s", type(exc).__name__)
                    url = None
                item.picture = Picture(work.key, url) if url else None
        return item

    def _review_items(
        self, session: Session, slots: list[SlotRef], done: list[Masked], upstream: str, numbers_back: bool
    ) -> list[ReviewItem]:
        """What the reviewer is to read of a request's texts (``review_item``), going to ``upstream``: a text left so
        to that provider (``Verifier.sent``) is not read again. ``numbers_back``: the request's word on numbers
        (``Prepared.numbers_back``), kept on each item for its masking again."""
        config = self.review_config(session)
        if config is None:
            return []
        masker = self._masker(session)
        # With no time limit, whatever was not reviewed before is reviewed before it leaves, history
        # included. With one, only this turn (what comes after the model's last words) waits for it,
        # and history not reviewed before goes to the background.
        last_model = (
            -1 if config.budget_ms is None else max((i for i, s in enumerate(slots) if s.from_model), default=-1)
        )
        items = []
        left = partial(self.verifier.sent, session.key, upstream=upstream)
        for i, (slot, masked) in enumerate(zip(slots, done, strict=True)):
            image = slot.container if isinstance(slot.container, ImageWork) else None
            item = self.review_item(
                config, masker, i, slot.kind, masked, tool=slot.tool, path=slot.source, json_mode=slot.mode == "json",
                from_model=slot.from_model, current=i > last_model, image=image, left=left, numbers_back=numbers_back,
            )  # fmt: skip
            if item is not None:
                items.append(item)
        return items

    async def review_inline(
        self, config: LlmReview, items: Sequence[ReviewItem], budget_s: float | None = None
    ) -> dict[int, Answer]:
        """Review the inline items not reviewed before, side by side, within the budget (event loop):
        ``llm_review.budget_ms`` when it is set, else ``budget_s`` (None: as long as it takes)."""
        assert self.reviewer is not None
        todo = [i for i in items if i.inline and i.answer is None]
        timeout = config.budget_ms / 1000 if config.budget_ms else budget_s
        found = await self.reviewer.review_all(
            [(i.view, i.original) for i in todo], timeout, config.guidance, [i.picture for i in todo]
        )
        return {item.index: answer for item, answer in zip(todo, found, strict=True)}

    def kept(self, config: LlmReview, masker: Masker, answer: Answer) -> list[Finding]:
        """The findings masked by themselves: of the categories set to, and not an exception or a fake."""
        vault = self.engine.vault
        return [
            f
            for f in answer.findings
            if f.category in config.auto_mask and not masker.allow.allows(f.value) and not vault.is_surrogate(f.value)
        ]

    def withhold_unseen(
        self, config: LlmReview, masker: Masker, item: ReviewItem, answer: Answer, now: bool = True
    ) -> bool:
        """An image in which the reviewer saw a value Latet could not find in its text is withheld:
        Latet cannot cover what it cannot place. It stays withheld when sent again (``now`` False:
        it left already, after a review in the background; from the next request on). True when it
        was withheld now."""
        work = item.image
        if work is None or work.state == WITHHELD or not answer.unlocated:
            return False
        lost = self.kept(config, masker, Answer(list(answer.unlocated)))
        if not lost:
            return False
        what = ", ".join(sorted({f.category for f in lost}))
        reason = f"the local reviewer saw a value in it ({what}) that Latet could not find in its text"
        if not now:
            work.service.remember(work.key, [], True, reason)
            return False
        work.decide([], True, reason)
        return True

    def remask(
        self,
        session: Session,
        item: ReviewItem,
        findings: Sequence[Finding],
        report: MaskReport,
        keep: bool,
        as_text: bool = False,
    ) -> Masked:
        """``item`` masked again with what the reviewer found in it; later turns send it the same way. ``as_text``: as
        ``mask_value`` takes it, the way the item was first masked; its request's word on numbers too
        (``ReviewItem.numbers_back``), so that the last step hides every number of it it hid then."""
        return self.mask_value(
            item.original, item.kind, session, report, path=item.path, tool=item.tool, json_mode=item.json_mode,
            keep_surrogates=keep, extra=[f.extra() for f in findings], as_text=as_text, numbers_back=item.numbers_back,
        )  # fmt: skip

    def failure(self, config: LlmReview, kinds: Sequence[str], why: str, limit: str | None = None) -> str | None:
        """Why a request is stopped when its review failed (None: it is sent as masked). ``limit``: the time the review
        was given, in words, when it was not ``llm_review.budget_ms`` (an application's call)."""
        if config.on_failure != "stop":
            return None
        what = ", ".join(sorted({k.replace("_", " ") for k in kinds}))
        if why == "suspect":
            return (
                f"the local reviewer could not trust its review of the {what}: the text gives it instructions. It was "
                "not sent; look at it in the dashboard"
            )
        hint = {
            "timeout": f"it took longer than {limit or 'llm_review.budget_ms'}",
            "unreachable": "its server did not answer: start it, or run `latet doctor`",
            "unreadable": "its answer could not be read",
            "busy": "too much was waiting for it",
        }.get(why, why)
        return f"the local reviewer could not read the {what} ({hint}), so it was not sent"

    def learn(self, session: Session, config: LlmReview, item: ReviewItem, answer: Answer) -> None:
        """A background answer: what it found is masked wherever it appears from now on (in the engine
        thread). The block it was found in was sent already: it is sent the same way again once it is
        known to have left so, and masked anew otherwise (``_leaves_as_it_left``)."""
        if any(not safe_text(finding.value) for finding in chain(answer.findings, answer.unlocated)):
            return
        masker = self._masker(session)
        found = self.kept(config, masker, answer)
        for finding in found:
            etype, eclass = finding.extra().etype, finding.extra().eclass
            self.engine.vault.intern(etype, eclass, finding.value, rule=f"llm:{finding.category}")
        self.withhold_unseen(config, masker, item, answer, now=False)
        self._record(session, item, answer, found, inline=False)

    def _record(self, session: Session, item: ReviewItem, answer: Answer, masked: list[Finding], inline: bool) -> None:
        if self.on_review is None or not (answer.findings or answer.unlocated or answer.failed or answer.block):
            return
        try:
            self.on_review(
                ReviewRecord(session.key, session.project_id, item.kind.value, inline, item.sent, answer, masked)
            )
        except Exception as exc:  # the dashboard must never break the traffic it observes
            log.error("a review could not be recorded: %s", type(exc).__name__)  # its words can quote the text

    def submit_background(self, session: Session, config: LlmReview, items: Sequence[ReviewItem]) -> None:
        """Queue the items for a background review (on the event loop)."""
        if self.reviewer is None or not config.background:
            return
        loop = asyncio.get_running_loop()
        for item in items:

            def done(answer: Answer, item: ReviewItem = item) -> None:
                future = loop.run_in_executor(self.executor, self.learn, session, config, item, answer)
                future.add_done_callback(_log_failure)

            self.reviewer.submit(item.view, item.original, done, config.guidance, item.picture)

    async def close_retired(self) -> None:
        while self.retired:
            await self.retired.pop().aclose()

    def approved_reviews(self, prepared: Prepared) -> None:
        """The texts the local reviewer reads of a request its preparation gave it none of because parts of it waited,
        every one of them approved since (``Prepared.parts_admitted``): made as its preparation makes them, so that a
        request its approvals let through is reviewed as any other. In the engine's thread, before it is reviewed."""
        session = prepared.session
        if session is None or prepared.mode != REWRITE or prepared.block_reason or prepared.reviews:
            return
        if not waiting(prepared.unknown_members, prepared.new_parts) or prepared.waiting():
            return  # reviewed as its preparation said; or still waiting, shown to no reviewer
        prepared.reviews = self._review_items(
            session, [slot for slot, _, _ in prepared.pending], prepared.masked, _provider(prepared),
            prepared.numbers_back,
        )  # fmt: skip

    async def review_prepared(self, prepared: Prepared) -> Prepared:
        """The local reviewer on a masked request: inline items before it leaves, the rest after."""
        await self.close_retired()
        session = prepared.session
        if session is None or not prepared.reviews or prepared.waiting():  # what waits is shown to no reviewer
            return prepared
        config = self.review_config(session)
        if config is None:
            return prepared
        answers = {i.index: i.answer for i in prepared.reviews if i.answer is not None}
        answers |= await self.review_inline(config, prepared.reviews)
        for item in prepared.reviews:
            item.answer = answers.get(item.index, item.answer)
        if answers:
            try:
                await self.run(self._apply_review, prepared, config, answers)
            except MaskingError as exc:  # what the reviewer found could not be masked (a vault at its limit): stopped
                log.error("masking failed: %s", exc)
                prepared.block_reason = f"masking failed: {exc}"
        if prepared.block_reason:
            return prepared
        later = [
            i
            for i in prepared.reviews
            if i.answer is None and (not i.inline or answers.get(i.index, Answer()).failed == "timeout")
        ]
        self.submit_background(session, config, later)
        return prepared

    def _apply_review(self, prepared: Prepared, config: LlmReview, answers: dict[int, Answer]) -> None:
        try:
            self._apply_review_changes(prepared, config, answers)
        except BaseException:
            prepared.refresh_recording(logical=True)
            raise
        prepared.refresh_recording(
            logical=bool(prepared.block_reason and prepared.amended),
            serialized=prepared.body if prepared.encoding is None else None,
        )

    def _apply_review_changes(self, prepared: Prepared, config: LlmReview, answers: dict[int, Answer]) -> None:
        """``_reviewed_changes``, the known lines of the texts masked again asked at once (``lines_of``)."""
        with self.engine.reading_lines(self.lines_of(prepared.reviews)):
            self._reviewed_changes(prepared, config, answers)

    def _reviewed_changes(self, prepared: Prepared, config: LlmReview, answers: dict[int, Answer]) -> None:
        session = prepared.session
        assert session is not None
        masker = self._masker(session)
        report = MaskReport()
        changed = lost = False  # lost: a value the reviewer found is still in clear once masked again
        stops: list[str] = []
        failed: dict[str, list[str]] = {}
        for item in prepared.reviews:
            answer = answers.get(item.index)
            if answer is None:
                continue
            if any(not safe_text(finding.value) for finding in chain(answer.findings, answer.unlocated)):
                prepared.discard_unadmitted_content(PROTECTED_LAUNCH)
                return
            if answer.failed:
                report.degraded.append("llm-review")
                failed.setdefault(answer.failed, []).append(item.kind.value)
            found = self.kept(config, masker, answer)
            if found:
                done = self.remask(session, item, found, report, keep=False)
                lost = lost or still_in_clear(found, item.original, done.text, masker)
                slot = prepared.pending[item.index][0]
                if not (declared_string_safe(done.text) if slot.mode == "json" else safe_text(done.text)):
                    prepared.discard_unadmitted_content(PROTECTED_LAUNCH)
                    return
                if done.text != slot.get():
                    slot.put(done.text, done.replacements)
                    changed = True
                prepared.pending[item.index] = (slot, done.replacements, done.exact)
                prepared.masked_count += len(found)
                item.sent = done.text
            if self.withhold_unseen(config, masker, item, answer):
                changed = True
            if answer.block and config.block:
                stops.append(item.kind.value.replace("_", " "))
            self._record(session, item, answer, found, inline=True)
        prepared.degraded = sorted({*prepared.degraded, *report.degraded})
        for why, kinds in failed.items():
            if self.live_config(session) is None:  # with the Live Reviewer on, you are shown it and decide
                prepared.block_reason = prepared.block_reason or self.failure(config, kinds, why)
        if stops:
            prepared.block_reason = (
                f"the local reviewer stopped this request: the {', '.join(sorted(set(stops)))} must not leave this "
                "machine even masked"
            )
        if changed:
            prepared.amended = True
            if isinstance(prepared.document, dict):
                prepared.body = self._serialize_body(
                    prepared.document, prepared.encoding, frame=prepared.frame_payload is not None
                )
        if lost and prepared.block_reason is None:  # never sent with a value it found in clear, as the Live Reviewer's
            raise MaskingError("a value the local reviewer found would have left in clear")
        self._check(prepared)  # what leaves now: a secret it found, in clear in a text it did not read, stops it

    # --- the Live Reviewer -----------------------------------------------------------------------

    def live_config(self, session: Session) -> LiveReview | None:
        """The Live Reviewer's settings in this session's project, or None when nothing waits for you."""
        scope = self.engine.scope(session)
        if scope is not None and not scope.enabled:
            return None
        config = scope.live if scope is not None and scope.live is not None else self.live_review
        return config if config is not None and config.enabled else None

    def _approved_key(self, session: Session, kind: SlotKind, text: str) -> bytes:
        message = "\x00".join((session.key, kind.value, text)).encode()
        return hmac.new(self.engine.vault.cache_key, message, hashlib.sha256).digest()

    def live_item(
        self,
        config: LiveReview,
        session: Session,
        index: int,
        kind: SlotKind,
        done: Masked,
        *,
        tool: str | None = None,
        path: str | None = None,
        json_mode: bool = False,
        from_model: bool = False,
        upstream: str = "",
        numbers_back: bool = False,
    ) -> LiveItem | None:
        """A text to wait for you: one the model did not write, of the kinds you review, not approved
        before in this conversation. ``upstream``: the provider its request goes to (``LiveItem.upstream``);
        ``numbers_back``: whether the calls of its answer put numbers back (``LiveItem.numbers_back``)."""
        if from_model or done.withheld or kind.value not in config.kinds or not done.original.strip():
            return None
        if self._approved_key(session, kind, done.original).hex() in session.approved:
            return None
        return LiveItem(
            index, done.original, kind, tool, path, json_mode, done.text, upstream=upstream, numbers_back=numbers_back
        )

    def with_answers(self, session: Session, items: Sequence[LiveItem], reviews: Sequence[ReviewItem]) -> None:
        """What the local reviewer said of each text, and what it masked in it (kept if masked again)."""
        config = self.review_config(session)
        answers = {r.index: r.answer for r in reviews if r.answer is not None}
        masker = self._masker(session)
        for item in items:
            item.answer = answers.get(item.index)
            if config is not None and item.answer is not None:
                item.extra = [f.extra() for f in self.kept(config, masker, item.answer)]

    def live_batch(
        self, session: Session, config: LiveReview, items: Sequence[LiveItem], agent: str, polled: bool
    ) -> Batch | None:
        """The batch to show you (engine thread); None when it may leave without asking you."""
        made_at = self._live_stamp()  # before its previews: what changes while they are made shows again
        views = [self._live_view(session, item) for item in items]
        if config.auto_approve_clean and not any(v["replacements"] or v["suggestions"] or v["failed"] for v in views):
            self._approve(session, items)
            return None
        batch = Batch(session.key, session.project_id, agent, views, polled=polled, timeout_s=config.timeout_s)
        batch.images = {n: item.image for n, item in enumerate(items) if item.image is not None}
        batch.made_at = made_at
        return batch

    def _live_view(self, session: Session, item: LiveItem) -> dict[str, Any]:
        """One text as the dashboard shows it: the original and the masked text, with the place of every
        value on both sides; what the reviewer found and did not mask, as suggestions."""
        masker = self._masker(session)
        vault = self.engine.vault
        text = item.sent
        found = []
        for span in masker.surrogates_in(text):
            entity = vault.by_surrogate(span.of(text))
            found.append(
                {
                    "masked_start": span.start,
                    "masked_end": span.end,
                    "type": entity.etype if entity is not None else span.etype,
                    "class": entity.eclass.name if entity is not None else "?",
                    "entity": entity.id if entity is not None else None,
                }
                | origin(entity.rule if entity is not None else None, None, span.etype)
            )
        original, replacements = reconstruct(text, found, vault)
        masked = {e.value for e in item.extra}
        suggestions: list[dict[str, Any]] = []
        for finding in item.answer.findings if item.answer is not None else []:
            if finding.value in masked or not finding.value:
                continue
            at = original.find(finding.value)
            while at >= 0:
                end = at + len(finding.value)
                if not any(r["start"] < end and at < r["end"] for r in replacements):
                    suggestions.append({"start": at, "end": end, "category": finding.category})
                at = original.find(finding.value, end)
        view = {
            "kind": item.kind.value,
            "path": item.path,
            "tool": item.tool,
            "original": original,
            "masked": text,
            "replacements": replacements,
            "suggestions": suggestions,
            "failed": item.answer.failed if item.answer is not None else None,
        }
        if item.image is not None and item.image.result is not None:
            view["image"] = item.image.view(replacements)
        return view

    def decide_images(self, items: Sequence[LiveItem], decision: Decision) -> bool:
        """What you did to the images (rectangles drawn, withheld): applied now, and kept for the same
        image sent again. True when an image changed."""
        changed = False
        for choice in decision.images:
            work = items[choice.item].image if 0 <= choice.item < len(items) else None
            if work is None:
                continue
            work.decide(list(choice.rects), choice.withhold)
            changed = True
        return changed

    def _approve(self, session: Session, items: Sequence[LiveItem], sent: Sequence[str] = ()) -> None:
        """The texts do not wait again in this conversation, whichever process serves it, for as long as they are
        among the ``APPROVED_KEPT`` it keeps; nor do they as Latet sent them (``item.sent``, or ``sent`` once masked
        again with your masks): Claude Code keeps the prompt it sent, with its stand-ins, and that copy comes back
        (the plugin's session.append), which a second approval of the first's stand-ins would only repeat."""
        texts = [(item.kind, item.original) for item in items]
        texts += [(item.kind, item.sent) for item in items if item.sent and item.sent != item.original]
        texts += [(item.kind, text) for item, text in zip(items, sent, strict=False) if text]
        keys = {self._approved_key(session, kind, text).hex() for kind, text in texts}
        if not keys <= session.approved:
            session.approved |= keys
            over = len(session.approved) - APPROVED_KEPT
            if over > 0:
                # Any of the others (a set keeps no order), and one approved now only when no other is left.
                session.approved.difference_update([*(session.approved - keys), *keys][:over])
            if session.kept:  # a session that is no conversation keeps what it approved in its own memory alone
                self.engine.conversations.update(session)

    def take_approved(self, session: Session, items: Sequence[LiveItem], sent: Sequence[str]) -> None:
        """A decider of the company's approval of ``items`` (``Decision.version``, Latet Enterprise), taken as approved
        once its texts have left as they read them (``apply_live`` takes none of it), as sent too (``sent``, masked
        again with their masks): they do not wait again in this conversation, on any instance (a server's conversations
        are Valkey's, which only ever add an approval). In the engine thread."""
        self._approve(session, items, sent)

    async def approval_given(self, prepared: Prepared) -> None:
        """``prepared``'s texts, which a decider of the company approved as they read them (``live_prepared``), have
        left: an attempt of its request reached its provider (over HTTP, the transport's send answered), or its
        WebSocket turn was sent. Their approval is taken now (``take_approved``), never before: a request refused
        before it leaves, for whatever reason, leaves nothing approved, and its texts wait for the deciders again when
        the agent sends them again (the merge of 0.12.0's security re-review, R1 and R2). Once for a request. Never
        raises: a store that does not answer is said in the log by the error's type, and the texts then wait again."""
        given = prepared.decider_approval
        session = prepared.session
        if given is None or session is None:
            return
        prepared.decider_approval = None
        try:
            await self.run(self.take_approved, session, given.items, given.sent)
        except Exception as exc:
            log.warning("a decider's approval could not be kept (%s)", type(exc).__name__)

    def not_given(self, prepared: Prepared) -> None:
        """``prepared``'s texts, which a decider of the company approved as they read them (``live_prepared``), did not
        leave: its request was refused, or failed, after their approval and before any attempt of it was sent (its
        settings changed, an exception it is sent under was judged again, the final check, any refusal). Their approval
        was never taken (``approval_given`` takes it only once they leave), so they wait again when the agent sends them
        again; the batch is recorded as withheld, as one masked otherwise than they read it is (``ApprovedChanged``):
        the dashboards told, and the company's record, which never keeps approved a batch that never left (the merge
        of 0.12.0's security review, L1, and its fix round 3). Once for a request. Never raises: said in the log by the
        error's type."""
        given = prepared.decider_approval
        if given is None:
            return
        prepared.decider_approval = None
        self._withheld(given.batch)

    def apply_live(self, session: Session, items: Sequence[LiveItem], decision: Decision, keep: bool) -> list[Masked]:
        """Your decision on approved texts (engine thread), masked again with the rules of now: a value you let through
        while they waited (Not sensitive: always allow) leaves in clear, and the values you masked are masked in them.
        The vault keeps those, so they are masked wherever they appear from now on, like the values the detectors and
        the local reviewer found.

        A decider of the company's approval (``decision.version``: the texts as they read them, Latet Enterprise) is
        theirs, not the person's: the texts leave only while masking them with the rules of now (before their own
        masks) gives the version they approved. A change of the rules or the vault since (one that lowers protection,
        landed between their approval and this) withholds them (``ApprovedChanged``), and, never taken as approved,
        they wait again when the agent sends them again (the review of Task 10, fix round 2). The rules are noted before
        that comparison and read again once the texts are masked for real: new rules that land in between (saved on
        another thread) withhold them too (fix round 4, I-a). Theirs are taken as approved by whoever gives the texts,
        once they are given or have left as they read them (``take_approved``), never here: an answer 0.12 then refuses
        because the settings changed under it, or a request refused before it leaves, leaves them waiting again (the
        merge of 0.12.0's security review, M1 and L1, and its re-review, R1 and R2). The known lines of ``items`` are
        asked of the conversations at once (``lines_of``)."""
        with self.engine.reading_lines(self.lines_of(items)):
            return self._applied_live(session, items, decision, keep)

    def lines_of(self, items: Iterable[ReviewItem | LiveItem]) -> list[str]:
        """The texts of ``items`` (masked again by the reviewers) the last step of masking reads for their known lines
        (``Engine.reads_lines``): asked of the conversations at once (``Engine.reading_lines``)."""
        reads = self.engine.reads_lines
        return [item.original for item in items if not item.json_mode and reads(item.kind, from_model=False)]

    def _applied_live(
        self, session: Session, items: Sequence[LiveItem], decision: Decision, keep: bool
    ) -> list[Masked]:
        """``apply_live``, within the reading of its items' known lines."""
        if any(not safe_text(mask.value) for mask in decision.masks):
            raise MaskingError(PROTECTED_LAUNCH)
        theirs = decision.version is not None  # a decider's approval: checked, and taken as approved only once checked
        stamp = self._rules_stamp(session)
        if theirs and batch_version(self._views_now(session, items, keep)) != decision.version:
            raise ApprovedChanged(APPROVED_CHANGED)
        if not theirs:
            self._approve(session, items)
        human: dict[str, ExtraValue] = {}
        for mask in decision.masks:
            etype, eclass = CATEGORY_TYPES[mask.category]
            # A class the final check enforces: the value never leaves in clear again.
            eclass = EntityClass.SECRET if eclass == EntityClass.SECRET else EntityClass.CUSTOM
            human.setdefault(mask.value, ExtraValue(mask.value, etype, eclass, f"human:{mask.category}"))
        report = MaskReport()
        out = []
        for item in items:
            done = self.mask_value(
                item.original, item.kind, session, report, path=item.path, tool=item.tool,
                json_mode=item.json_mode, keep_surrogates=keep, extra=[*item.extra, *human.values()],
                upstream=item.upstream, numbers_back=item.numbers_back,
            )  # fmt: skip
            for value in human:
                if _as_word(value, item.original) and _as_word(value, done.text):
                    # Never sent with a value you masked still in clear (the text is withheld instead).
                    raise MaskingError("a value masked in the Live Reviewer would have left in clear")
            out.append(done)
        if any(
            not (declared_string_safe(done.text) if item.json_mode else safe_text(done.text))
            for item, done in zip(items, out, strict=True)
        ):
            raise MaskingError(PROTECTED_LAUNCH)
        if theirs:
            if not _same_rules(self._rules_stamp(session), stamp):  # new rules since the comparison: not what they read
                raise ApprovedChanged(APPROVED_CHANGED)
            return out  # taken as approved once they are given (``take_approved``)
        self._approve(session, items, [done.text for done in out])  # as sent, with your masks
        return out

    def _rules_stamp(self, session: Session) -> tuple[int, str, object, str]:
        """The rules a text of ``session`` is masked with, as they stand now: the engine's version (which a value put
        out of the vault moves too), its project's rules (``Scope.key``, which changes whenever they do), the masker
        itself (``Engine.use`` puts a new one in place before it counts the new rules: fix round 5, m-c), and its stamp
        (``Masker.stamp``: this process's change of the terms a company syncs, which change in place under the same
        masker and count, never the same twice when the same terms come back)."""
        scope = self.engine.scope(session)
        masker = self._masker(session)
        return self.engine.rules_version, scope.key if scope is not None else "", masker, masker.stamp

    # --- the previews of what still waits ---------------------------------------------------------

    def hold_live(self, batch: Batch, session: Session, items: Sequence[LiveItem], *, keep: bool) -> None:
        """``batch`` waits, opened here (on the event loop): its previews are made again here when the rules or the
        vault change before you decide on it, until it no longer waits (``release_live``); at once if they changed since
        its previews were made."""
        made_at = batch.made_at or self._live_stamp()
        self._held_live[batch.id] = _HeldLive(session, list(items), keep, list(batch.items), made_at)
        if made_at != self._live_stamp():
            self._refresh_soon()

    def release_live(self, batch_id: str) -> None:
        self._held_live.pop(batch_id, None)

    def _live_stamp(self) -> tuple[int, int, str]:
        """The rules' version, the vault's and the synced terms' stamp (``Masker.stamp``), as the previews are made
        now."""
        return self.engine.rules_version, self.engine.vault.version, self.engine.masker.stamp

    def live_changed(self) -> None:
        """The rules or the vault changed, from any thread (the vault tells it under its lock: this returns at once):
        the previews of the batches waiting here are made again on the event loop. Once asked, not again until the loop
        took it: a large output keeps thousands of values."""
        self._content_epoch.token = object()
        loop = self.loop
        if loop is None or not self._held_live or self._refresh_asked:
            return
        self._refresh_asked = True
        with contextlib.suppress(RuntimeError):  # the loop closed meanwhile (shutdown)
            loop.call_soon_threadsafe(self._refresh_soon)

    def _refresh_soon(self) -> None:
        """On the event loop: a refresh started, or one more asked of the one running."""
        self._refresh_asked = False
        if self._refreshing is not None and not self._refreshing.done():
            self._refresh_again = True
            return
        self._refreshing = asyncio.get_running_loop().create_task(self.refresh_live(), name="latet-live-refresh")
        self._refreshing.add_done_callback(_refresh_ended)

    async def refresh_live(self) -> None:
        """The previews of the batches waiting here, made again where the rules or the vault changed since (in the
        engine's thread, one batch at a time: a request's masking goes between them), each stored and shown to every
        dashboard where it changed ("updated"); again while they keep changing. A batch decided meanwhile is left as it
        is (``Approvals.update``), and a preview the queue did not keep is made again at the next change."""
        while True:
            await asyncio.sleep(_REFRESH_AFTER)  # changes come together (a request keeps its values one by one)
            self._refresh_again = False
            for batch_id in list(self._held_live):
                renewed = await self.run(self._renewed_view, batch_id)
                held = self._held_live.get(batch_id)
                if renewed is None or held is None:
                    continue
                views, pictures, made_at = renewed
                if views is not None:
                    try:
                        if not await self.approvals.update(batch_id, views, pictures):
                            continue  # decided meanwhile, or not kept: as it was
                    except Exception as exc:  # said by its type alone: its message could quote a text
                        log.warning("the Live Reviewer could not show a request masked again (%s)", type(exc).__name__)
                        continue
                    held.views = views
                held.made_at = made_at
            if not self._refresh_again:
                return

    def _renewed_view(
        self, batch_id: str
    ) -> tuple[list[dict[str, Any]] | None, dict[int, tuple[str, str]], tuple[int, int, str]] | None:
        """The previews of ``batch_id`` made again (engine thread): each text masked as approving it now masks it
        (``apply_live``), with what the local reviewer found; None for them when they did not change. With them, the
        image of each text whose preview changed, painted again as it would leave now (``ImageWork.preview``, by item:
        the final security review's approvals L4), never the picture painted when it first waited. None: no longer
        held here, or made as of now already. A change of the vault alone makes them again only where it reaches them
        (``_reached``); a sync of the terms a company syncs (a new tag), with the vault's change it comes before, always
        (a sync alone asks for no preview: the next change of the vault does)."""
        held = self._held_live.get(batch_id)
        made_at = self._live_stamp()  # before masking: what changes meanwhile shows at the next pass
        if held is None or held.made_at == made_at:
            return None
        pictures: dict[int, tuple[str, str]] = {}
        try:
            if held.made_at[0::2] == made_at[0::2] and not self._reached(held):  # the rules' version and the tag
                return None, pictures, made_at
            done = self._masked_now(held.session, held.items, held.keep)
            views = [
                self._live_view(held.session, replace(item, sent=masked.text))
                for item, masked in zip(held.items, done, strict=True)
            ]
            if views == held.views:
                return None, pictures, made_at
            for n, (item, masked) in enumerate(zip(held.items, done, strict=True)):
                changed = n >= len(held.views) or views[n] != held.views[n]
                if item.image is not None and changed:
                    picture = item.image.preview(masked.text, masked.replacements)
                    if picture is not None:
                        pictures[n] = picture
        except Exception as exc:
            # This batch keeps its previews, never said made as of now (its stamp stays: the next change tries again).
            # Its decision masks it again all the same, and a decider's approval of this old preview is withheld where
            # it is sent (``apply_live``): it would leave masked otherwise than they read it.
            log.warning("the Live Reviewer could not mask a waiting request again (%s)", type(exc).__name__)
            return None
        return views, pictures, made_at

    def _views_now(self, session: Session, items: Sequence[LiveItem], keep: bool) -> list[dict[str, Any]]:
        """The texts' previews as masking them now gives them (engine thread): each masked with the rules and the vault
        of now and what the local reviewer found, as approving them now masks them before your own masks
        (``apply_live``)."""
        done = self._masked_now(session, items, keep)
        return [
            self._live_view(session, replace(item, sent=masked.text)) for item, masked in zip(items, done, strict=True)
        ]

    def _masked_now(self, session: Session, items: Sequence[LiveItem], keep: bool) -> list[Masked]:
        """Each text masked as approving it now masks it before your own masks (engine thread), with the rules and the
        vault of now and what the local reviewer found: what its preview shows (``_views_now``), and what its image is
        painted with again while it waits (``_renewed_view``)."""
        with self.engine.reading_lines(self.lines_of(items)):
            return [
                self.mask_value(
                    item.original, item.kind, session, MaskReport(), path=item.path, tool=item.tool,
                    json_mode=item.json_mode, keep_surrogates=keep, extra=list(item.extra), upstream=item.upstream,
                    numbers_back=item.numbers_back,
                )
                for item in items
            ]  # fmt: skip

    def _reached(self, held: _HeldLive) -> bool:
        """Whether the vault as it is now reaches the previews of ``held``: a value it keeps is in clear in one, or a
        fake in one is no longer the vault's for its value (forgotten, drawn anew)."""
        masker, vault = self._masker(held.session), self.engine.vault
        for view in held.views:
            masked = view["masked"]
            if masker.known_in(masked):
                return True
            for r in view["replacements"]:
                if r.get("entity") is not None:
                    entity = vault.get(r["entity"])
                    if entity is None or entity.surrogate != masked[r["masked_start"] : r["masked_end"]]:
                        return True
        return False

    def _live_items(self, prepared: Prepared, config: LiveReview) -> list[LiveItem]:
        """The texts of a request that wait for you: those after the model's last words (what came
        before was sent with an earlier request), not approved before."""
        session = prepared.session
        assert session is not None
        slots = [slot for slot, _, _ in prepared.pending]
        last_model = max((i for i, slot in enumerate(slots) if slot.from_model), default=-1)
        items = []
        for i, (slot, done) in enumerate(zip(slots, prepared.masked, strict=True)):
            if i <= last_model:
                continue
            item = self.live_item(
                config, session, i, slot.kind, done, tool=slot.tool, path=slot.source, json_mode=slot.mode == "json",
                from_model=slot.from_model, upstream=_provider(prepared), numbers_back=prepared.numbers_back,
            )  # fmt: skip
            if item is not None:
                item.sent = slot.get()
                item.image = slot.container if isinstance(slot.container, ImageWork) else None
                items.append(item)
        self.with_answers(session, items, prepared.reviews)
        return items

    async def live_prepared(
        self, prepared: Prepared, agent: str, gone: Callable[[], Awaitable[bool]] | None = None
    ) -> Prepared:
        """The Live Reviewer on a masked request: its new texts wait for you, then it leaves as you said."""
        session = prepared.session
        if session is None or prepared.mode != REWRITE or prepared.off or prepared.block_reason or prepared.waiting():
            return prepared
        config = self.live_config(session)
        if config is None or not prepared.masked:
            return prepared
        items = await self.run(self._live_items, prepared, config)
        if not items:
            return prepared
        batch = await self.run(self.live_batch, session, config, items, agent, False)
        if batch is None:
            return prepared
        try:
            decision = await self.await_decision(batch, gone, held=(session, items))
        except MaskingError as exc:  # a batch the queue does not keep (too heavy, too many): why, and what to do
            log.error("the Live Reviewer could not keep a request: %s", exc)
            prepared.block_reason = f"Latet did not send this request: {exc}"
            return prepared
        if not decision.approved:
            prepared.block_reason = f"Latet did not send this request: {decision.reason}"
            return prepared
        theirs = decision.version is not None  # a decider's approval (Latet Enterprise)
        # A decider's approval that cannot be applied here, whatever stops it (masked otherwise than they read it, a
        # value they masked that would leave in clear, a vault at its limit, any error, the client gone): nothing
        # leaves, and the company's record never keeps it approved (the final security review, L1).
        try:
            taken = await self.run(self._apply_live_prepared, prepared, items, decision)
        except MaskingError as exc:
            if theirs:
                self._withheld(batch)
            log.error("the Live Reviewer's masks could not be applied: %s", exc)
            prepared.block_reason = f"Latet did not send this request: {exc}"
            return prepared
        except BaseException:
            if theirs:
                self._withheld(batch)
            raise
        if taken is not None:  # a decider's: taken once its texts leave (``approval_given``), never before
            prepared.decider_approval = DeciderApproval(batch, *taken)
        elif theirs and prepared.block_reason:  # discarded as it was applied (a mask Latet never sends): never left
            self._withheld(batch)
        return prepared

    def _withheld(self, batch: Batch) -> None:
        """``batch``, a decider of the company's approval, never left: recorded withheld (``Approvals.withheld``),
        never in the way of why it did not leave. Said in the log by the error's type."""
        try:
            self.approvals.withheld(batch)
        except Exception as exc:
            log.warning("a decider's approval of texts that never left was not recorded (%s)", type(exc).__name__)

    async def await_decision(
        self,
        batch: Batch,
        gone: Callable[[], Awaitable[bool]] | None,
        held: tuple[Session, Sequence[LiveItem]] | None = None,
    ) -> Decision:
        """Wait for your decision on ``batch``; the client going away gives it up. With ``held`` (its session and
        texts), its previews are made again here while it waits (``hold_live``). A wait that ends before a decision
        came, however it ends (the WebSocket relay ending while its turn waits cancels it, as a daemon stopping does),
        gives it up too: never left waiting with nobody to send it, where a decision taken later would be recorded and
        told for texts that could not leave (the final security review, L2)."""
        await self.approvals.open(batch)
        if held is not None:
            self.hold_live(batch, held[0], held[1], keep=False)
        try:
            while True:
                decision = await self.approvals.wait(batch, 1.0 if gone is not None else None)
                if decision is not None:
                    return decision
                if gone is not None and await gone():
                    self.approvals.abandon(batch)
        except BaseException:
            with contextlib.suppress(Exception):  # decided meanwhile, or its store does not answer: as it is
                self.approvals.abandon(batch)
            if _a_decider_approved(batch):  # decided as the wait was given up (R3): it never left either
                self._withheld(batch)
            raise
        finally:
            self.release_live(batch.id)

    def _apply_live_prepared(
        self, prepared: Prepared, items: Sequence[LiveItem], decision: Decision
    ) -> tuple[tuple[LiveItem, ...], tuple[str, ...]] | None:
        """Your decision applied to the request (``_apply_live_changes``); what a decider's approval is to take as
        approved once the request leaves (None for yours, which is taken as approved here)."""
        try:
            taken = self._apply_live_changes(prepared, items, decision)
        except BaseException:
            prepared.refresh_recording(logical=True)
            raise
        prepared.refresh_recording(
            logical=bool(prepared.block_reason and prepared.amended),
            serialized=prepared.body if prepared.encoding is None else None,
        )
        return taken

    def _apply_live_changes(
        self, prepared: Prepared, items: Sequence[LiveItem], decision: Decision
    ) -> tuple[tuple[LiveItem, ...], tuple[str, ...]] | None:
        session = prepared.session
        assert session is not None
        if any(not safe_text(mask.value) for mask in decision.masks):
            prepared.discard_unadmitted_content(PROTECTED_LAUNCH)
            return None
        done = self.apply_live(session, items, decision, keep=False)
        # A decider's approval (Latet Enterprise): what it is to take as approved once the request has left
        # (``approval_given``, which the forwarder and the WebSocket relay call then), its texts as sent.
        theirs = decision.version is not None
        taken = (tuple(items), tuple(masked.text for masked in done)) if theirs else None
        changed = self.decide_images(items, decision)
        for item, masked in zip(items, done, strict=True):
            slot, before, _ = prepared.pending[item.index]
            if masked.text != slot.get():
                slot.put(masked.text, masked.replacements)
                prepared.masked_count += max(len(masked.replacements) - len(before), 1)
                changed = True
                # What you had masked in it is masked for the first time in this request too.
                prepared.current |= {r.entity_id for r in masked.replacements if r.entity_id}
            prepared.pending[item.index] = (slot, masked.replacements, masked.exact)
        if changed:
            prepared.amended = True
            if isinstance(prepared.document, dict):
                prepared.body = self._serialize_body(
                    prepared.document, prepared.encoding, frame=prepared.frame_payload is not None
                )
        self._check(prepared)  # what leaves now: a value you masked, in clear in a text that did not wait, stops it
        # Its answer restores what the conversation was shown: held again after the wait (its hold may have lapsed),
        # the handle ``Engine.reacquire`` returns owned by its lease from then on (released at once when the exchange
        # was given up meanwhile: RC-REC-11 (b)).
        if prepared.lease is not None:
            prepared.lease.reacquire()
            self.engine.judge_loose(session)  # what you had masked judged too, before its answer's restores are made
            self.engine.ready_guard(session)
            self.engine.ready_restores(session)
        return taken

    def read_image(self, ref: ImageRef, session: Session, modify: bool) -> ImageWork | None:
        """One image the Claude Code plugin sends: read, when Latet reads images in its project. On a Latet server whose
        text recognition is not available it is one whose text could not be read (withheld with ``modify``)."""
        scope = self.engine.scope(session)
        reads = scope.ocr if scope is not None else self.ocr
        if (scope is not None and not scope.enabled) or not reads or self.vision is None:
            return None
        if not self.vision.available:
            return self.vision.unread(ref, NOT_AVAILABLE, modify)
        return self.vision.work(ref, modify)

    def _read_images(self, scan: BodyScan, scope: Scope | None, modify: bool) -> list[ImageWork]:
        """Read the request's images, when Latet reads them here, and put each one's text among the
        slots, where the image is. ``modify``: an image that cannot be read is withheld. On a Latet server whose text
        recognition is not available (its models could not load), each image is one whose text could not be read: a
        request it rewrites leaves without it, one it only checks is stopped (``_not_read_here``). A computer sends
        them as ``images`` says, as it always did."""
        reads = scope.ocr if scope is not None else self.ocr
        if not reads or self.vision is None or not scan.images:
            return []
        if not self.vision.available:
            return [self.vision.unread(ref, NOT_AVAILABLE, modify) for ref in scan.images]
        works = self.vision.works(scan.images, modify, strip_metadata=modify)
        if modify:
            for work in works:
                work.strip_metadata = True
                if work.decoded is not None and work.state != WITHHELD:
                    work.masked("text", work.text, work.replacements)
        for at, _, work in sorted(((w.ref.at, i, w) for i, w in enumerate(works)), reverse=True):
            if work.slot is not None:
                scan.slots.insert(at, work.slot)
                for number in scan.numbers:  # a call's number after it stands after its text too
                    if number.at >= at:
                        number.at += 1
        return works

    @staticmethod
    def _unread(scan: BodyScan, works: list[ImageWork]) -> list[ImageRef]:
        """The request's images Latet did not read: none read at all, or each that failed (and could
        not be withheld, as in a request that is only checked)."""
        if not works:
            return list(scan.images)
        return [w.ref for w in works if w.state == UNREAD]

    def _not_read_here(self, scan: BodyScan, works: list[ImageWork], scope: Scope | None) -> str | None:
        """Why a request Latet only checks is stopped, whatever ``images`` says, on a computer as on a server: it
        carries an image whose text Latet reads there and could not read. A request it rewrites has such an image
        withheld; one it only checks would leave with it, unread (on a server: another identity's images holding the
        text recognition every space shares, a read's time budget, a server's pixels), and the final check its text.
        None where Latet reads no image (``ocr: off``, the models not installed): ``images`` says then, as it always
        did. Why an image could not be read is its own reason (a load that failed is said by its type), else that the
        text recognition is not available."""
        reads = scope.ocr if scope is not None else self.ocr
        if not reads or self.vision is None or not scan.images:
            return None
        why = next((work.reason or "it could not be read" for work in works if work.state == UNREAD), "")
        if not why and not self.vision.available:
            why = NOT_AVAILABLE
        if not why:
            return None
        return f"Latet sends no image it could not read, and this request carries one: {why}"

    def _refuses_unmasked(self, scope: Scope | None, unread: list[str]) -> str | None:
        """``images: mask``: a request that carries what Latet did not read and mask is not sent."""
        policy = scope.images if scope is not None else self.images
        if not unread or policy.send != "mask":
            return None
        return refusal(policy, unread)

    def _refuses(self, scope: Scope | None, unread: list[str]) -> str | None:
        """Why a request that carries what Latet does not read is not sent; None when it is."""
        policy = scope.images if scope is not None else self.images
        if not unread or not policy.blocks:
            return None
        return refusal(policy, unread)

    def unread_frame(self, what: str, session: Session) -> Prepared | None:
        """A client's WebSocket frame Latet does not read (``what`` it is): refused, with an error frame that says why,
        as a request body it cannot read is, on a computer as on a server."""
        return Prepared(PASSTHROUGH, None, b"", session, block_reason=_UNREAD_FRAME.format(what=what))

    def mask_ws_frame(
        self,
        text: str,
        session: Session,
        upstream: Upstream | None = None,
        path: str = "",
        query: str = "",
        launch: RequestLaunch | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[str, Prepared | None]:
        from latet.gateway.request_policy import LocalAuthority, session_facts

        authority = LocalAuthority.capture(self.engine, upstream)
        settings = self.unknown_members  # read once for this turn, as for a request over HTTP (``prepare``)
        receipts: list[EchoCheck] = []
        prepared: Prepared | None = None
        complete = False
        selection = request_scope.get()
        if selection is not None:
            selection.project = selection.binding = selection.launch = selection.compared = None
        try:
            sent, prepared = self._mask_ws_frame(
                text,
                session,
                upstream,
                path,
                query,
                receipts=receipts,
                launch=launch,
                headers=headers or {},
                unknown_members=settings,
            )
            if prepared is not None:
                prepared.unknown_members = stricter(prepared.unknown_members, settings)  # only ever a tightening
                prepared.protected_current = selection.protected_current if selection is not None else None
                if selection is not None:
                    prepared.project, prepared.binding, prepared.launch = (
                        selection.project,
                        selection.binding,
                        selection.launch,
                    )
                prepared.authority = replace(
                    authority,
                    session=session,
                    facts=session_facts(session),
                    off=prepared.off,
                )
                prepared.frame_payload = sent
                prepared.frame_verified_payload = sent
                prepared.frame_count = prepared.masked_count
                prepared.frame_compact = sent is not text
                edited = prepared.masked_count or any(work.state == WITHHELD for work in prepared.images)
                failed = prepared.block_reason and prepared.block_reason.startswith("masking failed:")
                prepared.refresh_recording(logical=bool(prepared.block_reason and (edited or failed)))
            complete = True
            return sent, prepared
        except BaseException:
            if prepared is not None and prepared.lease is not None:
                prepared.lease.release()
            raise
        finally:
            for check in receipts:
                if not complete or prepared is None or prepared.block_reason or prepared.opaque_check is not check:
                    check.close()

    def _mask_ws_frame(
        self,
        text: str,
        session: Session,
        upstream: Upstream | None = None,
        path: str = "",
        query: str = "",
        *,
        receipts: list[EchoCheck],
        launch: RequestLaunch | None = None,
        headers: dict[str, str],
        unknown_members: UnknownMembers = "check",
    ) -> tuple[str, Prepared | None]:
        """A client WebSocket frame: a ``response.create`` is masked like a Responses request body (one that gives a key
        twice leaves written anew from what was read, as it does). Another frame is refused, on a computer as on a
        server (``unread_frame``), but a frame the protocol defines with no content (``_contentless``).
        ``unknown_members``: how the settings in use read a member no profile declares, as ``_prepare`` takes it.
        With no ``upstream`` (read as OpenAI's), a turn whose new parts would wait is refused (``NO_DESTINATION``): its
        approvals are looked up by the destination its connection was opened to, which it names none of."""
        ledger = Ledger()
        try:
            limit = min(self.body_limit, sse.MAX_DECODED)
            if len(text) > limit or _utf8_size(text) > limit:
                raise codec.DecodedTooLarge(limit)
            ledger.preflight(text.encode())
            read = wellformed.read(text)
        except BodyRefused as error:
            return text, Prepared(
                PASSTHROUGH,
                None,
                b"",
                session,
                block_reason=str(error),
                envelope_refusal=error.safe_code,
            )
        except ValueError:
            return text, self.unread_frame("a text frame that is not JSON", session)
        frame = read.doc
        source = upstream or Upstream("openai", "/openai", "https://api.openai.com")  # read as OpenAI's with none
        # One code path with HTTP: a turn that gives a key twice is read with its last copy and leaves written anew
        # from what was read (``changed`` below), so the provider never gets the copy Latet did not read. Any other
        # frame that does is refused (``_contentless`` takes no repeated frame).
        if not isinstance(frame, dict) or frame.get("type") != "response.create":
            if _contentless(frame, read.repeated) and not read.mended:
                from latet.gateway.body_coverage import cancel_fields

                prepared = Prepared(PASSTHROUGH, "ws-cancel", b"", session, document=frame)
                parts: list[NewPart] = []
                new: list[str] = []  # a new ID form's text, read by the new rule (``cancel_fields``)
                try:
                    checked = cancel_fields(frame, ledger, mode=unknown_members, parts=parts, new_members=new)
                    if any(not safe_text(value) for value in checked):
                        return "", Prepared(VERIFY, "ws-cancel", b"", session, block_reason=PROTECTED_LAUNCH)
                    reason, unavailable = self._ws_launch_scope(session, headers, BodyScan(), launch)
                    if reason is not None:
                        return "", Prepared(
                            VERIFY, "ws-cancel", b"", session, block_reason=reason, protected_unavailable=unavailable
                        )
                    scope = self.engine.scope(session)
                    # How it reads a new ID form, its project known (once for the frame, as a create's): read again
                    # only where its project makes that stricter than the settings' way it was read by above.
                    mode = prepared.unknown_members = self._reads_new_members(unknown_members, scope)
                    if mode != unknown_members:
                        parts, new = [], []
                        checked = cancel_fields(frame, ledger, mode=mode, parts=parts, new_members=new)
                    if scope is not None and not scope.enabled:
                        scope = replace(scope, enabled=True)  # controls retain the project's rules even when off
                    with self.engine.vault.holding():
                        try:
                            result = self.verifier.verify(
                                (),
                                session.key,
                                scope=scope,
                                record=False,
                                checked_only=checked,
                                # A new ID form's text, read as masking reads a person's text (design §1).
                                new_members=new,
                                deadline=time.monotonic() + DOCUMENT_READ_SECONDS,
                                upstream=provider_name(source),
                            )
                        except NewMembersUnread:  # fails closed, as before the rule
                            raise BodyRefused("control id") from None
                    prepared.leaks = result.leaks
                    # Its pass named where the new rule read a new ID form that is no part (``check``).
                    named = {NEW_MEMBER_RULE} if new and not parts else set()
                    prepared.body_rules = tuple(sorted(result.rules | named))
                    prepared.body_authority = tuple(sorted(result.authority))
                    if result.blocking:
                        raise BodyRefused("control sensitive")
                    prepared.control_target = frame.get("response_id")
                    prepared.body_input = text
                    prepared.body_ledger = ledger
                    prepared.body_checked = checked
                    prepared.body_epoch = self._content_epoch
                    prepared.body_verified_token = self._content_epoch.token
                    prepared.body_structure = freeze_body(frame)
                    prepared.body_verified = True
                    prepared.body_verified_payload = prepared.body
                    prepared.carry(parts)
                except BodyRefused as error:
                    prepared.block_reason = str(error)
                    if error.safe_code is not None:
                        prepared.envelope_refusal = error.safe_code
                return text, prepared
            return text, self.unread_frame("a frame of another type", session)
        scan = openai_responses.scan_turn(frame)
        tools = BodyScan()
        for level in (frame, frame.get("response")):
            if isinstance(level, dict):
                _defined("responses", level, tools)
        try:
            # A turn Latet rewrites: a live launch key in its texts is masked (R-103), screened again as it leaves.
            protected = not (
                ledger.declared_scan_safe(scan, masked=True)
                and ledger.declared_scan_safe(tools)
                and declared_body_safe(frame, "responses", source, scan, ledger, unknown_members=unknown_members)
            )
        except BodyRefused as error:
            return "", Prepared(
                VERIFY, "responses", b"", session, block_reason=str(error),
                envelope_refusal=error.safe_code,
            )  # fmt: skip
        if protected:
            return "", Prepared(VERIFY, "responses", b"", session, block_reason=PROTECTED_LAUNCH)
        if launch is None:
            self._attach_project(session, {}, scan)
        else:
            reason, unavailable = self._ws_launch_scope(session, headers, scan, launch)
            if reason is not None:
                return "", Prepared(
                    VERIFY, "responses", b"", session, block_reason=reason, protected_unavailable=unavailable,
                    off=reason == CLAIMED_OFF,
                )  # fmt: skip
        scope = self.engine.scope(session)
        unread = scan.unread()
        prepared = Prepared(
            REWRITE, "responses", b"", session, uninspected=unread, model=_model(frame), document=frame,
            recorded_later=True,  # mask_ws_frame refreshes what it returns
            unknown_members=self._reads_new_members(unknown_members, scope),  # its project known: once for the turn
            numbers_back=True,
        )  # fmt: skip
        if scope is not None and not scope.enabled:  # D5: refused, as over HTTP
            prepared.off = True
            prepared.block_reason = OFF_THERE
            prepared.pending = [(s, [], False) for s in scan.slots]
            return text, prepared
        scan.first(tools)
        if scan.unreadable:
            prepared.discard_unadmitted_content(_unread_fields(scan.unreadable))
            return "", prepared
        if (refused := self._refuses(scope, unread)) is not None:
            prepared.block_reason = refused
            prepared.pending = [(s, [], False) for s in scan.slots]
            return text, prepared
        try:
            prepared.body_ledger = ledger
            prepared.body_input = text
            prepared.body_upstream = source
            prepared.body_scan = scan
            prepared.body_excepted = False  # a frame takes no request exception (F-2)
            prepared.body_epoch = self._content_epoch
            route = path or prepared.body_upstream.prefix + (
                "/responses" if prepared.body_upstream.name == "chatgpt" else "/v1/responses"
            )
            echo_scope = opaque_scope(prepared.body_upstream, "POST", route, "responses", query)
            if echo_scope is not None:
                echo_scope = EchoScope((*echo_scope.binding, "ws"), echo_scope.protocol, echo_scope.fallback)
                prepared.opaque_check = EchoCheck(
                    self.engine.vault.cache_key, self.echoes, echo_scope, session.key, frame
                )
                receipts.append(prepared.opaque_check)
            inspection = inspect_body(
                frame,
                "responses",
                prepared.body_upstream,
                scan,
                False,
                ledger,
                prepared.opaque_check.rules(frame) if prepared.opaque_check else {},
                excepted=False,
                unknown_members=prepared.unknown_members,
            )
            if any(
                not safe_text(value)
                for value in chain(
                    inspection.checked, inspection.call_numbers, inspection.new_members, inspection.new_member_fields
                )
            ):
                return "", Prepared(VERIFY, "responses", b"", session, block_reason=PROTECTED_LAUNCH)
            prepared.body_shape = inspection.shape
            prepared.body_semantic = tuple(inspection.semantic)
            prepared.body_removed = _remove_declared(inspection)
        except BodyRefused as error:
            prepared.block_reason = str(error)
            if error.safe_code is not None:
                prepared.envelope_refusal = error.safe_code
            return text, prepared
        if scan.uninspected:
            prepared.block_reason = "Latet cannot read this document, audio or remote media, so it does not send it"
            return text, prepared
        reads = scope.ocr if scope is not None else self.ocr
        if scan.images and (not reads or self.vision is None or not self.vision.available):
            if reads and self.vision is not None:  # the text recognition down, counted once for the turn
                self.vision.refused_unavailable()
            prepared.block_reason = NO_OCR
            return text, prepared
        prepared.images = self._read_images(scan, scope, modify=True)
        if any(not safe_text(work.text) for work in prepared.images):
            prepared.discard_unadmitted_content(PROTECTED_LAUNCH)
            return "", prepared
        prepared.uninspected = scan.uninspected + ["image"] * len(self._unread(scan, prepared.images))
        if (refused := self._refuses_unmasked(scope, prepared.uninspected)) is not None:
            prepared.block_reason = refused
            prepared.pending = [(s, [], False) for s in scan.slots]
            return text, prepared
        report = MaskReport()
        if _history_unread("responses", frame, scan, self.engine.conversations.named):  # before the step reads it
            self.engine.unread_history(session)
        try:
            prepared.number_blocks = []
            masked_count, done_slots, prepared.lease, prepared.current, prepared.ahead = self._mask_slots(
                scan.slots, session, report, scan.keyed, numbers=scan.numbers, numbers_back=True,
                upstream=provider_name(source), number_blocks=prepared.number_blocks,
            )  # fmt: skip
            prepared.masked_count = masked_count
            prepared.withheld = sum(done.withheld and done.fresh for done in done_slots)
            prepared.pending = [
                (s, done.replacements, done.exact) for s, done in zip(scan.slots, done_slots, strict=True)
            ]
            prepared.masked = done_slots
            prepared.degraded = report.degraded
            self._check(prepared)  # as a request over HTTP is, before anyone is asked about it
            if upstream is None and prepared.block_reason is None and prepared.waiting():
                # Read with no destination (OpenAI's by default): its parts would wait for an approval none could
                # name, so it is refused, and nothing of it is looked up (design §4).
                prepared.block_reason = NO_DESTINATION
            if prepared.block_reason is None and not prepared.waiting():
                prepared.reviews = self._review_items(
                    session, scan.slots, done_slots, _provider(prepared), prepared.numbers_back
                )
        except MaskingError as exc:  # as a request over HTTP: never sent unmasked, and the agent is told why
            log.error("masking failed: %s", exc)
            prepared.block_reason = f"masking failed: {exc}"
            prepared.pending = [(s, [], False) for s in scan.slots]
            return text, prepared
        except BaseException:  # anything else once it held: no turn will own the hold, so it goes now
            if prepared.lease is not None:
                prepared.lease.release()
            raise
        if prepared.block_reason is not None:
            return text, prepared
        changed = (
            prepared.masked_count
            or read.mended
            or read.repeated
            or bool(prepared.images)
            or bool(prepared.body_removed)
        )
        try:
            return (self._serialize_body(frame, frame=True).decode() if changed else text), prepared
        except BaseException:
            if prepared.lease is not None:
                prepared.lease.release()
            raise

    # --- responses -------------------------------------------------------------------------------

    def restore_context(
        self, session: Session, current: frozenset[str] = frozenset(), prepared: Prepared | None = None
    ) -> RestoreContext:
        """What an answer of ``session`` is restored with: its conversation's restores, loose patterns of the fakes
        judged safe among them (``Engine.restores``: made of what its request's judgment decided, on the event loop
        reading nothing; made where its request was prepared, with their tries, ``Engine.ready_restores``, unless
        something moved since: made again here then, their tries with the answer's first restore), and the `DATA`
        numbers of ``current`` (``Prepared.current``) a tool call's arguments put back by value
        (``Engine.number_scope``). Kept on ``prepared``, its request, for the recorder (``restored_by``). And what
        checks each block of the answer once restored (``rewrite.Guard``), on the conversation's entities, its blocks
        put on ``prepared`` (``Prepared.checked``). And what a JSON number of a tool call is put back by
        (``rewrite.NumbersBack``; design section 6): the conversation's entities, and whether its request's calls put
        numbers back (``Prepared.numbers_back``; none where no request is known); none where the vault marks nothing
        (``marking``), a value put back being marked as given back before it goes out."""
        text = self.engine.restores(session, json_mode=False)
        json_ = self.engine.restores(session, json_mode=True)
        scope = self.engine.guard_scope(session)
        marks = marking(self.engine.vault)
        numbers_back = prepared.numbers_back if prepared is not None else False
        ctx = RestoreContext(
            text_restores=text,
            json_restores=json_,
            text_tries=self.engine.tries(session, False, text),
            json_tries=self.engine.tries(session, True, json_),
            remember=self.engine.remember_model_output,
            current=current,
            number_scope=self.engine.number_scope(session, current),
            marking=marks,
            numbers=NumbersBack(session, scope, numbers_back, marks) if marks is not None else None,
            guard=Guard(
                scope,
                self.engine.vault,
                undecided=session.leftovers_unchecked,
                blocks=prepared.checked if prepared is not None else [],
                hold=self.holds(session),
            ),
        )
        if prepared is not None:
            prepared.restored_by = ctx
        return ctx

    def response_transform(
        self, prepared: Prepared, content_type: str, content_encoding: str | None
    ) -> ResponseTransform | None:
        if prepared.mode != REWRITE or prepared.session is None or prepared.protocol in (None, "embeddings"):
            return None
        if not prepared.session.entity_ids:
            return None  # nothing was masked in this conversation: nothing to restore
        ctx = self.restore_context(prepared.session, prepared.current, prepared)
        protocol = prepared.protocol or ""
        if "text/event-stream" in content_type:
            named = self._on_response_id(prepared.session)
            return SSETransform(
                protocol, ctx, content_encoding, named, mediator=self, opaque=self.opaque_capture(prepared)
            )
        if "json" in content_type:
            return JSONTransform(protocol, ctx, content_encoding, mediator=self, opaque=self.opaque_capture(prepared))
        # A content type Latet does not read: the answer goes on as it came, never reported clean, flagged as its first
        # byte goes (``unread_answer``); an empty one holds nothing to check (final review, agent M4). Under the rule
        # "hold" it is refused at its first byte instead, before any of it goes on (Ruling P2-29).
        if ctx.holds:
            return _RefusedUnread(ctx)
        prepared.unread_answer = True
        return None

    async def checked_off_loop(self, ctx: RestoreContext) -> None:
        """The blocks of ``ctx``'s answer too long for the event loop to check (``Guard.pending``), checked on the
        engine's thread before what follows them goes out."""
        guard = ctx.guard
        if guard is not None and guard.pending:
            await self.run(guard.run_pending)

    async def marked_off_loop(self, ctx: RestoreContext) -> None:
        """The values ``ctx``'s answer put back since it was last asked (``RestoreContext.to_mark``), marked as given
        back before the event that holds them goes out (0.19.0's design, section 3, "When"): those not marked yet, in
        one write (``Vault.mark``), on the marks' own thread (``marks_executor``). An answer whose values are all marked
        waits for nothing; a value forgotten meanwhile is not marked, and its answer goes on. A write that fails stops
        the answer there (``MarkStopped``, answered as any stop): nothing that holds the value goes out. Their phrases'
        automata are compiled on the same thread once the event went on (``compile_marks``)."""
        if not ctx.to_mark:
            return
        taken, ctx.to_mark = ctx.to_mark, set()
        vault = self.engine.vault
        new = sorted(entity_id for entity_id in taken if not vault.is_marked(entity_id))
        if not new:
            return
        loop = self.loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(self.marks_executor, self._request_work(partial(vault.mark, new)))
        except Exception as error:  # the store did not answer, or the thread is gone with its space: fail closed
            # The store's error by its type (``MarkFailed`` keeps it as its context alone), never its words.
            cause = error.__context__ if isinstance(error, MarkFailed) and error.__context__ is not None else error
            log.warning("stopped an answer: %d values not marked as given back (%s)", len(new), described(cause))
            raise MarkStopped from None
        loop.call_soon(self.compile_marks)  # once this step returned: its event goes on first

    def compile_marks(self) -> None:
        """The marks' automata compiled on the marks' own thread (``Vault.compile_marks``), not waited for: a phrase
        marked is found by ``str.find`` until then. Nothing once the thread is shut, and one that fails is said by its
        type: a later mark compiles them in its turn."""
        try:
            future = self.marks_executor.submit(self.engine.vault.compile_marks)
        except RuntimeError:  # shut with its space
            return
        future.add_done_callback(_compiled)

    def _on_response_id(self, session: Session) -> Callable[[str], None]:
        name, key = self.engine.conversations.name, session.key

        def seen(response_id: str) -> None:
            name(response_id, key)

        return seen


# The most the event loop restores at once, decoded: an answer, an event of a stream or a WebSocket message larger than
# this is restored on the engine's thread, in turn with masking (``Mediator.run``). Restoring one as large as Latet
# reads takes seconds, and the event loop carries every other agent's streams (on a Latet server, every identity's); a
# little is restored where it is read, waiting behind no masking.
RESTORED_ON_LOOP = 64 * 1024
# Events of a stream restored on the event loop in one step at most: a piece of 64 KiB can end a thousand tiny ones,
# each read, restored and written again; past that many, the rest are restored in further steps, others served between.
RESTORED_EVENTS_AT_ONCE = 256
# One identity's answers restored on the event loop at once, at most (``Mediator.restoring``): its other answers wait
# their turn, so that its share of the loop is a step at a time whatever it sends (16 streams of tiny events held every
# other identity's requests seconds).
RESTORING_AT_ONCE = 1


class ResponseTransform:
    drops_encoding = True
    streams = True  # what it restores goes out as it comes (False: once the answer is whole)
    stopped: str | None = None  # a stream Latet stopped: why (an error's type); nothing goes out after

    def feed(self, chunk: bytes) -> bytes:  # pragma: no cover - interface
        raise NotImplementedError

    def pieces(self, chunk: bytes) -> Iterator[bytes]:
        """What goes out for ``chunk``, in pieces when it decodes to many."""
        yield self.feed(chunk)

    def end(self) -> bytes:  # pragma: no cover - interface
        raise NotImplementedError

    async def restored(self, chunk: bytes) -> AsyncIterator[bytes]:
        """``pieces``, for the event loop: what is too large to restore there is restored on the engine's thread."""
        for out in self.pieces(chunk):
            yield out

    async def restored_end(self) -> bytes:
        """``end``, for the event loop, as ``restored``."""
        return self.end()

    def close(self) -> None:
        """Release terminal transport state. Whole-body transforms need no stream lifecycle action."""


# What ends a stream Latet stopped: the events it read before are passed on, then this, in the shape of an error of the
# client's SDK. And what answers an answer stopped whole.
_STOPPED_STREAM = "{}: the rest of it was not passed on"
STOPPED_ANSWER = "{}: it was not passed on"


class MarkStopped(ResponseError):
    """An answer stopped before the event that would give a value back: the value's mark as given back could not be
    written (``Mediator.marked_off_loop``). Its words name no value, no fake and no count."""

    def __init__(self) -> None:
        super().__init__("the real values of this answer could not be recorded as given back")


def _compiled(future: Future[None]) -> None:
    """A compile of the marks' automata (``Mediator.compile_marks``) that failed, said by its type alone."""
    error = None if future.cancelled() else future.exception()
    if error is not None:
        log.warning("the marked values' automata were not compiled (%s)", type(error).__name__)


def held_failed(text: str, response_id: str | None) -> dict[str, Any]:
    """What ends a Responses answer (a stream, or a WebSocket's turn) the rule "hold" stopped at a tool call: the
    response failed, its error's code `invalid_prompt`, which Codex shows in ``text`` and does not try again (plan 2's
    Task 12a, the real agents' run). An `error` event it reads as a stream cut short, tried again with the calls it
    already ran (over a WebSocket it waits on it), and a failure of another code as one to try again."""
    response: dict[str, Any] = {"status": "failed", "error": {"code": "invalid_prompt", "message": text}}
    return {"type": "response.failed", "response": {"id": response_id, **response} if response_id else response}


@dataclass(slots=True)
class _RewrittenEvents:
    data: bytes
    remembered: list[Remembered]
    named: list[str] = field(default_factory=list)
    charge: int = -1  # detached from worker staging only when its owner accepts the validated batch
    json_charge: int = 0
    # Under the rule "hold" (plan 2's Task 12a): the tool call the answer stops at, before which ``data`` ends; or, a
    # tool call's block kept for the engine's thread, what its event restored (``then``) and the events after it
    # (``rest``), which wait for its check.
    stop: LeftoverHeld | None = None
    then: bytes = b""
    rest: list[SSEEvent] | None = None
    # The values to mark as they were before the event of ``then`` was restored: put back where its check holds it
    # (``SSETransform._unmarked``), as nothing of it goes out then.
    unmarked: set[str] | None = None


def _unparsed(data: str | None) -> bool:
    """Whether an event's data is a text that does not parse (Ruling P2-31): not an event with no data, nor a
    stream's `[DONE]`, nor JSON that parses (to null)."""
    if data is None or data.strip() in ("", "[DONE]"):
        return False
    try:
        wellformed.loads(data)
    except ValueError:
        return True
    return False


def _json_work(value: Any) -> bool:
    """Whether an event carries structured tool work, including a mixed text/tool completion."""
    if isinstance(value, list):
        return any(_json_work(part) for part in value)
    if not isinstance(value, dict):
        return False
    if value.get("type") in (
        "tool_use",
        "input_json_delta",
        "function_call",
        "mcp_call",
        "shell_call",
        "local_shell_call",
    ):
        return True
    if str(value.get("type", "")).startswith("response.function_call_arguments."):
        return True
    return "arguments" in value or any(_json_work(part) for part in value.values())


def _detached(stream: Any) -> Any:
    """An empty terminal view. The engine's unfinished work retains exclusive ownership of the old dictionaries."""
    terminal = copy.copy(stream)
    terminal.ctx = copy.copy(stream.ctx)
    terminal.budget = copy.copy(stream.budget)
    terminal.budget.held = 0
    terminal.budget.reconstructed = 0
    terminal.ctx.budget = terminal.budget
    terminal.ctx.restored_ids = []
    terminal.ctx.to_mark = set()
    terminal.ctx.restored_in = {}
    terminal.ctx.remember = lambda masked, restored, ids, places: None
    terminal.channels = {}
    if isinstance(stream, ResponsesStream):
        terminal.held = None
        terminal.held_charge = 0
    if isinstance(stream, ChatStream):
        terminal.last = None
        terminal.last_charge = 0
    return terminal


class _StreamWork:
    """Bounded results owned by one existing engine task until its awaiting owner accepts them."""

    def __init__(self, stream: Any) -> None:
        self.stream = stream
        self.remember = stream.ctx.remember
        self.pending: list[Remembered] = []
        self.named: list[str] = []
        self.charge = 0
        self.json_charge = 0
        self.json_batch = False
        stream.ctx.remember = self.stage

    def stage(self, masked: str, restored: str, ids: Sequence[str], places: Sequence[tuple[int, int]]) -> None:
        # Held as the records read them (``placed_once``), and counted so: a value put back again and again on a line
        # waits there once, each line that names it still counted.
        held, where = placed_once(restored, ids, places)
        size = remembered_size(masked, restored, held, where)
        if self.charge + size > self.stream.budget.limit:
            raise too_large(self.stream.budget.limit)
        if self.stream.ctx._json_scope:
            self.stream.budget.keep(size)
            self.json_charge += size
        self.charge += size
        self.pending.append((masked, restored, held, where))

    def name(self, response_id: str) -> None:
        size = _utf8_size(response_id) + _NAME_BYTES
        if self.charge + size > self.stream.budget.limit:
            raise too_large(self.stream.budget.limit)
        self.stream.budget.keep(size)
        self.charge += size
        self.json_charge += size
        self.named.append(response_id)

    def clear(self) -> None:
        self.pending.clear()
        self.named.clear()
        self.stream.budget.release(self.json_charge)
        self.charge = 0
        self.json_charge = 0
        self.json_batch = False

    def close(self) -> None:
        self.clear()
        self.stream.close()
        self.stream.budget.held = 0
        self.stream.budget.reconstructed = 0
        self.stream.ctx.restored_ids.clear()


class SSETransform(ResponseTransform):
    """A stream restored event by event. One that does not decode, is larger once decoded than Latet reads, or holds an
    event that never ends, is stopped (``stopped``): the events read before are passed on, then an error in the shape
    the client's SDK reads, and nothing after."""

    def __init__(
        self,
        protocol: str,
        ctx: RestoreContext,
        content_encoding: str | None,
        on_response_id: Callable[[str], None],
        *,
        mediator: Mediator | None = None,
        opaque: OpaqueCapture | None = None,
    ) -> None:
        self.protocol = protocol
        self.opaque = opaque
        self.decoder = StreamDecoder(content_encoding)
        self.parser = SSEParser()
        self.on_response_id = on_response_id
        self.mediator = mediator  # its engine's thread restores events too large for the event loop
        self.stopped: str | None = None  # why it was stopped: an error's type
        self.response_id: str | None = None  # a Responses answer's id, as its `response.created` gives it
        if protocol == "anthropic":
            self.rewriter: Any = AnthropicStream(ctx)
        elif protocol == "chat":
            self.rewriter = ChatStream(ctx)
        elif protocol == "gemini":
            self.rewriter = GeminiStream(ctx)
        else:
            self.rewriter = ResponsesStream(ctx)
        self.ctx = ctx
        self._work = _StreamWork(self.rewriter)
        self._busy = False

    def _events(self, events: list) -> _RewrittenEvents:
        work = self._work
        self._busy = True
        try:
            batch = _RewrittenEvents(b"", work.pending, work.named)
            batch.data = self._rewrite_events(events, work, batch)
            return batch
        finally:
            work.stream.budget.release_reconstructed()
            if self.stopped is not None:
                work.close()
            self._busy = False

    def _commit(self, batch: _RewrittenEvents, work: _StreamWork | None = None) -> bytes:
        work = work or self._work
        if batch.charge < 0:
            self._accept(batch, work)
        try:
            for record in batch.remembered:
                work.remember(*record)
            for response_id in batch.named:
                self.on_response_id(response_id)
            return batch.data
        finally:
            batch.remembered.clear()
            batch.named.clear()
            if self.stopped is None:
                work.stream.budget.release(batch.json_charge)
                work.stream.ctx.restored_ids.clear()
                work.json_batch = False

    def _accept(self, batch: _RewrittenEvents, work: _StreamWork) -> None:
        batch.charge = work.charge
        batch.json_charge = work.json_charge
        work.pending = []
        work.named = []
        work.charge = 0
        work.json_charge = 0

    def _encoded(
        self, work: _StreamWork, item: dict[str, Any], name: str | None, newline: bytes, already: int
    ) -> bytes:
        if work.json_batch:
            work.stream.budget.check(2 * already + 2 * _json_size(item) + 256)
        return serialize(name, dumps_compact(item), newline)

    def _rewrite_events(self, events: list, work: _StreamWork, batch: _RewrittenEvents) -> bytes:
        out = bytearray()
        rewriter = work.stream
        ctx = rewriter.ctx
        guard = ctx.guard
        holds = guard is not None and guard.hold
        work.json_batch = any(channel.json_mode for channel in rewriter.channels.values())
        for at, ev in enumerate(events):
            if self.stopped is not None:
                return b""
            mark = len(out)
            unmarked = ctx.to_mark.copy() if holds else None
            self._rewrite_event(ev, work, out)
            if not holds:
                continue
            assert guard is not None
            assert unmarked is not None
            # Under the rule "hold": nothing of the event that ends a tool call held goes out, nor is any value it put
            # back marked as given back; what follows a tool call checked on the engine's thread waits for its check
            # (``SSETransform._held``), and so does the mark of the values the event that ended it put back.
            batch.stop = guard.stop()
            if batch.stop is not None:
                del out[mark:]
                ctx.to_mark = unmarked
                break
            if guard.waiting():
                batch.then, batch.rest, batch.unmarked = bytes(out[mark:]), events[at + 1 :], unmarked
                del out[mark:]
                break
        if work.json_batch:
            rewriter.budget.check(2 * len(out))
        return bytes(out)

    def _rewrite_event(self, ev: SSEEvent, work: _StreamWork, out: bytearray) -> None:
        """``ev`` restored, at the end of ``out``."""
        rewriter = work.stream
        if ev.data == "[DONE]" and isinstance(rewriter, ChatStream):
            if work.json_batch:
                rewriter.budget.check(2 * (len(out) + len(ev.raw)))
            extra = rewriter.on_done()
            if extra is not None:
                out += self._encoded(work, extra, None, ev.newline, len(out))
            out += ev.raw
            return
        obj = ev.json()
        if self.opaque is not None:
            self.opaque.event(obj)
        work.json_batch |= _json_work(obj)
        if work.json_batch:
            rewriter.budget.check(2 * (len(out) + len(ev.raw)))
        if not isinstance(obj, dict):
            if obj is None and _unparsed(ev.data):  # passed on unread: `not-checked`, under hold the stop (P2-31)
                rewriter.ctx.unread()
            out += ev.raw
            return
        if self.protocol == "responses" and obj.get("type") == "response.created":
            rid = (obj.get("response") or {}).get("id")
            if isinstance(rid, str):
                work.name(rid)
                self.response_id = rid
        if isinstance(rewriter, ChatStream):
            new = rewriter.on_chunk(obj)
            result = None if new is None else [new]
        else:
            result = rewriter.on_event(obj)
        if result is None:
            out += ev.raw
            return
        for item in result:
            name = item.get("type") if ev.event is not None else None
            out += self._encoded(work, item, name, ev.newline, len(out))

    def _out(self, batch: _RewrittenEvents) -> bytes:
        """``batch`` as it goes out, where nothing is awaited (``pieces``, ``end``): under the rule "hold", up to the
        tool call it stops at, then the stop; a tool call's block kept for the engine's thread checked here first."""
        out = self._commit(batch)
        while batch.stop is None and batch.rest is not None:
            guard = self.ctx.guard
            if guard is not None:
                guard.run_pending()
            batch.stop = guard.stop() if guard is not None else None
            if batch.stop is None:
                then, batch = batch.then, self._events(batch.rest)
                out += then + self._commit(batch)
        return out + self._stop(batch.stop) if batch.stop is not None else out

    def _unmarked(self, batch: _RewrittenEvents, ctx: RestoreContext) -> None:
        """Under the rule "hold", once the blocks kept for the engine's thread were checked there: where the tool call
        that ``batch`` waited for is held, the values the event that ended it put back are not marked as given back,
        since nothing of that event goes out (``_held``)."""
        if batch.stop is None and batch.unmarked is not None:
            guard = ctx.guard
            if guard is not None and guard.stop() is not None:
                ctx.to_mark = batch.unmarked

    async def _held(self, batch: _RewrittenEvents) -> bytes:
        """``batch`` as it goes out once its blocks kept for the engine's thread were checked there: under the rule
        "hold", up to the tool call it stops at, then the stop; or the event that ended a tool call found clean, then
        the events after it."""
        if batch.stop is None and batch.rest is not None:
            guard = self.ctx.guard
            batch.stop = guard.stop() if guard is not None else None
            if batch.stop is None:
                return batch.data + batch.then + await self._restore(batch.rest)
        return batch.data + self._stop(batch.stop) if batch.stop is not None else batch.data

    def _read(self, chunk: bytes) -> Iterator[list[SSEEvent] | bytes]:
        """For each piece ``chunk`` decodes to, the events it ends, to restore; the error that ends the stream when it
        is stopped (bytes, passed on as they are), and nothing once it was."""
        if self.stopped is not None:
            return
        try:
            for piece in self.decoder.pieces(chunk):
                yield self.parser.feed(piece)
                if self.stopped is not None:
                    return
        except ResponseError as exc:
            yield self._stop(exc)

    def _last(self) -> list[SSEEvent] | bytes:
        """The events the decoder's last bytes end, to restore; or, as bytes, the error that ends the stream when it is
        stopped (nothing once it was)."""
        if self.stopped is not None:
            return b""
        try:
            return self.parser.feed(self.decoder.flush())
        except ResponseError as exc:
            return self._stop(exc)

    async def _restore(self, events: list[SSEEvent]) -> bytes:
        """``events`` restored: on the engine's thread when they are too large to restore on the event loop (an event
        that a piece ends may have begun megabytes before); else on the loop, in this identity's turn
        (``Mediator.restoring``), the loop serving others before its next step."""
        if self.stopped is not None:
            return b""
        work = self._work
        try:
            if self.mediator is None:
                return self._out(self._events(events))
            if sum(len(event.raw) for event in events) + self.rewriter.budget.held > RESTORED_ON_LOOP:
                self._busy = True  # ownership transfers before queuing, not after the worker starts
                batch = await self.mediator.run(self._events, events)
            else:
                async with self.mediator.restoring:
                    batch = self._events(events)
                    await asyncio.sleep(0)
            # Acceptance follows normal completion of validation/serialization. Provenance is model output,
            # not proof of transport delivery; its existing store calls stay on the engine's thread.
            if self.stopped is not None:
                work.close()
                return b""
            self._accept(batch, work)
            records = _Records(
                batch.remembered, batch.named, work.remember, self.on_response_id, batch.charge + _BATCH_BYTES
            )
            try:
                # No await between reservation/submission and output. Only detached records reach the executor.
                self.mediator.provenance.submit(records)
            finally:
                work.stream.budget.release(batch.json_charge)
                work.stream.ctx.restored_ids.clear()
                work.json_batch = False
            await self.mediator.commit_opaque(self.opaque, len(batch.data) + 64)
            await self.mediator.checked_off_loop(work.stream.ctx)
            self._unmarked(batch, work.stream.ctx)
            await self.mediator.marked_off_loop(work.stream.ctx)  # the values its events put back, before they go
            return await self._held(batch)
        except ResponseError as exc:
            return self._stop(exc)

    def pieces(self, chunk: bytes) -> Iterator[bytes]:
        """What goes out for ``chunk``, a piece for each piece it decodes to; the error that ends the stream when it is
        stopped (and nothing once it was)."""
        for read in self._read(chunk):
            try:
                yield read if isinstance(read, bytes) else self._out(self._events(read))
            except ResponseError as exc:
                yield self._stop(exc)

    async def restored(self, chunk: bytes) -> AsyncIterator[bytes]:
        """``pieces``, for the event loop: the events a piece ends restored ``RESTORED_EVENTS_AT_ONCE`` at a time, each
        step in this identity's turn."""
        for read in self._read(chunk):
            if isinstance(read, bytes):
                yield read
                continue
            if not read:
                yield b""  # a piece that ends no event (one of megabytes, being read): the loop's turn all the same
                continue
            for start in range(0, len(read), RESTORED_EVENTS_AT_ONCE):
                yield await self._restore(read[start : start + RESTORED_EVENTS_AT_ONCE])

    def feed(self, chunk: bytes) -> bytes:
        return b"".join(self.pieces(chunk))

    def end(self) -> bytes:
        read = self._last()
        try:
            if isinstance(read, bytes):
                return read
            out = self._out(self._events(read))
            if self.stopped is not None:
                return out
            ended = self._ended()
        except ResponseError as exc:
            return self._stop(exc)
        guard = self.ctx.guard
        if guard is not None and guard.waiting():
            guard.run_pending()
        return self._after_end(out, ended)

    async def restored_end(self) -> bytes:
        read = self._last()
        if isinstance(read, bytes):
            return read
        steps = range(0, len(read), RESTORED_EVENTS_AT_ONCE)
        try:
            out = b"".join([await self._restore(read[start : start + RESTORED_EVENTS_AT_ONCE]) for start in steps])
            if self.stopped is not None:
                return out
            ctx, guard = self.ctx, self.ctx.guard
            unmarked = ctx.to_mark.copy() if guard is not None and guard.hold else None
            ended = self._ended()
            if self.mediator is not None:  # the blocks its end ended, and the values they put back
                await self.mediator.checked_off_loop(ctx)
                if guard is not None and unmarked is not None:  # held: what the rewriter held never goes out
                    stop = guard.stop()  # (``_after_end``), unless the stop is for a part that could not be read
                    if stop is not None and not stop.unread:
                        ctx.to_mark = unmarked
                await self.mediator.marked_off_loop(ctx)
        except ResponseError as exc:
            return self._stop(exc)
        return self._after_end(out, ended)

    def _ended(self) -> tuple[bytes, bytes]:
        """The stream's end: what the rewriter still holds, and what never ended, as it came."""
        out = b"".join(serialize(e.get("type"), dumps_compact(e)) for e in self.rewriter.on_end())
        rest = self.parser.rest()
        if rest.strip():  # an event the stream never ended goes on unread: reported `not-checked`, never clean
            self.ctx.unread()
        return out, rest

    def _after_end(self, out: bytes, ended: tuple[bytes, bytes]) -> bytes:
        """``out``, then the stream's end (``ended``: what the rewriter held, what never ended); under the rule "hold",
        the stop in its place where a tool's input it ended (a text one: a Responses custom tool's, a Gemini argument
        streamed) is held, or, after what the rewriter held, in place of what never ended (Ruling P2-29)."""
        held, rest = ended
        guard = self.ctx.guard
        stop = guard.stop() if guard is not None and self.stopped is None else None
        if stop is None:
            return out + held + rest
        return out + (held if stop.unread else b"") + self._stop(stop)

    def close(self) -> None:
        self.stopped = self.stopped or "CancelledError"
        if self.opaque is not None:
            self.opaque.close()
        if self._busy:
            self.rewriter = _detached(self._work.stream)
            self.ctx = self.rewriter.ctx
            self._work = _StreamWork(self.rewriter)
        else:
            self._work.close()
        self.parser.rest()

    def _stop(self, error: ResponseError) -> bytes:
        """The event that ends a stream Latet stopped, in the shape the client's SDK reads as an error. A tool call the
        rule "hold" stopped is told in its own words (``rewrite.held_words``), as a refusal its agent shows and does not
        try again (plan 2's Task 12a, the real agents' run): Anthropic's `invalid_request_error`, which Claude Code
        shows with its words (an `api_error` it shows as "Server error mid-response", the cause hidden, and before
        anything else of the answer it sends the request again), and Google's 400, which its clients do not retry as
        they do a 500."""
        if self.stopped is not None:
            return b""
        self.stopped = type(error).__name__
        self.close()
        held = isinstance(error, LeftoverHeld)  # a Responses stream's ends as Codex shows it: ``held_failed``
        text = str(error) if held else f"Latet: {_STOPPED_STREAM.format(error)}"
        if self.protocol == "anthropic":
            said = {
                "type": "error",
                "error": {"type": "invalid_request_error" if held else "api_error", "message": text},
            }
            return serialize("error", dumps_compact(said))
        if self.protocol == "chat":
            said = {"error": {"message": text, "type": "latet_error", "code": "latet_blocked"}}
            return serialize(None, dumps_compact(said))
        if self.protocol == "gemini":  # Google's shape, ``error`` its first key: its Python SDK knows an error by it
            said = (
                {"error": {"code": 400, "message": text, "status": "INVALID_ARGUMENT"}}
                if held
                else {"error": {"code": 500, "message": text, "status": "INTERNAL"}}
            )
            return serialize(None, dumps_compact(said))
        if held:
            return serialize("response.failed", dumps_compact(held_failed(text, self.response_id)))
        return serialize("error", dumps_compact({"type": "error", "code": "latet_blocked", "message": text}))


class _RefusedUnread(ResponseTransform):
    """An answer of a content type Latet does not read, under the rule "hold" (Ruling P2-29): taken as a whole answer,
    so that nothing of it goes on, and refused as its first bytes come (``LeftoverHeld``, `not-checked`), the client
    answered 400 with the words (``Forwarder._restored_whole``). An empty one holds nothing to check: passed on, not
    flagged (final review, agent M4)."""

    streams = False

    def __init__(self, ctx: RestoreContext) -> None:
        self.ctx = ctx

    def feed(self, chunk: bytes) -> bytes:
        if not chunk:
            return b""
        self.ctx.unread()
        raise LeftoverHeld("", ["not-checked"], unread=True)

    def end(self) -> bytes:
        return b""


class JSONTransform(ResponseTransform):
    """An answer restored once it is whole: held decoded meanwhile, never more than Latet reads (``MAX_DECODED``),
    whatever its encoding. Past that, or when it does not decode, ``ResponseError``: nothing of it is passed on."""

    streams = False

    def __init__(
        self,
        protocol: str,
        ctx: RestoreContext,
        content_encoding: str | None,
        *,
        mediator: Mediator | None = None,
        opaque: OpaqueCapture | None = None,
    ) -> None:
        self.protocol = protocol
        self.opaque = opaque
        self.ctx = ctx
        self.decoder = StreamDecoder(content_encoding)
        self.mediator = mediator  # its engine's thread restores an answer too large for the event loop
        self.buf = bytearray()

    def _held(self, data: bytes) -> None:
        if len(self.buf) + len(data) > self.decoder.limit:
            raise too_large(self.decoder.limit)
        self.buf += data

    def pieces(self, chunk: bytes) -> Iterator[bytes]:
        """Nothing goes out before the answer is whole: what ``chunk`` decodes to is held, a piece at a time."""
        for piece in self.decoder.pieces(chunk):
            self._held(piece)
            yield b""

    def feed(self, chunk: bytes) -> bytes:
        for _ in self.pieces(chunk):
            pass
        return b""

    async def restored_end(self) -> bytes:
        if self.mediator is None or len(self.buf) <= RESTORED_ON_LOOP:
            result = self.end()
        else:
            result = await self.mediator.run(self.end)
        if self.mediator is not None:
            await self.mediator.commit_opaque(self.opaque, len(result) + 64)
            await self.mediator.checked_off_loop(self.ctx)
        self._hold()
        if self.mediator is not None:  # the values it puts back, before any of it goes out
            await self.mediator.marked_off_loop(self.ctx)
        return result

    def _hold(self) -> None:
        """Under the rule "hold": ``LeftoverHeld`` where a tool call of the answer has a place (its blocks checked)."""
        guard = self.ctx.guard
        stop = guard.stop() if guard is not None else None
        if stop is not None:
            raise stop

    def close(self) -> None:
        if self.opaque is not None:
            self.opaque.close()

    def _unread(self) -> bytes:
        """The answer as it came, never read (it does not parse, or is no answer Latet reads): reported `not-checked`,
        never clean, where it holds anything (Ruling P2-26)."""
        if self.buf.strip():
            self.ctx.unread()
        return bytes(self.buf)

    def end(self) -> bytes:
        self._held(self.decoder.flush())
        try:
            body = wellformed.loads(self.buf)
        except ValueError:
            return self._checked(self._unread())  # under the rule "hold", refused (Ruling P2-29)
        if self.opaque is not None:
            self.opaque.body(body)
        if self.protocol == "gemini" and isinstance(body, dict | list):  # an array: a stream not sent as events
            return self._checked(dumps_compact(restore_gemini_answer(self.ctx, body)).encode())
        if not isinstance(body, dict):
            return self._checked(self._unread())
        if self.protocol == "anthropic":
            body = restore_anthropic_message(self.ctx, body)
        elif self.protocol == "chat":
            body = restore_chat_completion(self.ctx, body)
        elif self.protocol == "responses":
            body = restore_response_body(self.ctx, body)
        return self._checked(dumps_compact(body).encode())

    def _checked(self, result: bytes) -> bytes:
        """``result``, its tool calls checked under the rule "hold" (``_hold``): where nothing awaits their check on the
        engine's thread (``restored_end``), they are checked here."""
        guard = self.ctx.guard
        if guard is not None and guard.waiting() and self.mediator is None:
            guard.run_pending()
        self._hold()
        return result


@dataclass(slots=True, repr=False)
class _ResponseState:
    """One precharged socket state; no ID history and no authority after ambiguous overlap."""

    lock: Any = field(default_factory=threading.RLock)
    generation: int = 0
    phase: str = "idle"
    digest: bytes | None = None
    token: object | None = None
    closed: bool = False


class WSResponseRewriter:
    """Server → client frames of a Codex WebSocket session."""

    def __init__(self, mediator: Mediator, session: Session) -> None:
        self.mediator = mediator
        self.session = session
        self.stream: ResponsesStream | None = None
        self.version: tuple[int, int, int, frozenset[str]] = (-1, -1, -1, frozenset())
        self.prepared: Prepared | None = None  # the turn whose answer comes now (``observe``)
        self.stopped = False
        self._busy = False
        self._deferred = False
        self._work: _StreamWork | None = None
        self._name = mediator._on_response_id(session)
        self.response_id: str | None = None  # the turn's answer's id, as its `response.created` gives it
        self.opaque: OpaqueCapture | None = None
        # None: never sent; False: stateless quarantine after reservation failure or closure.
        self._target: _ResponseState | bool | None = None

    def _clear_target(self) -> None:
        state = self._target
        self._target = False
        if isinstance(state, _ResponseState):
            with state.lock:
                if not state.closed:
                    state.closed = True
                    state.digest = state.token = None
                    self.mediator.echoes.release(ECHO_ENTRY_BYTES)

    def begin(self) -> None:
        """Called synchronously by S4 immediately before invoking a create send."""
        if self.stopped:
            raise ValueError("WebSocket response state closed")
        state = self._target
        if state is False:
            return
        if state is None:
            if not self.mediator.echoes.reserve(ECHO_ENTRY_BYTES):
                self._target = False  # prior untracked generations can never become explicit-ID authority
                return
            try:
                state = _ResponseState()
            except BaseException:
                self.mediator.echoes.release(ECHO_ENTRY_BYTES)
                raise
            self._target = state
            if self.stopped:
                self._clear_target()
                raise ValueError("WebSocket response state closed")
        assert isinstance(state, _ResponseState)
        with state.lock:
            if state.closed:
                raise ValueError("WebSocket response state closed")
            if state.generation == 2**63 - 1:
                raise ValueError("WebSocket generation limit")
            state.generation += 1
            state.digest = state.token = None
            state.phase = "awaiting" if state.phase in {"idle", "terminal"} else "disabled"

    def target_check(self, value: str) -> Callable[[], bool]:
        digest = hashlib.sha256(value.encode("utf-8")).digest()
        token = None
        state = self._target
        if isinstance(state, _ResponseState):
            with state.lock:
                if not state.closed and state.phase == "active" and state.digest == digest:
                    token = state.token

        def current_target() -> bool:
            found = self._target
            if not isinstance(found, _ResponseState):
                return False
            with found.lock:
                return (
                    not self.stopped
                    and not found.closed
                    and found.phase == "active"
                    and token is not None
                    and found.token is token
                )

        return current_target

    def _observe_target(self, event: dict[str, Any], generation: int) -> None:
        from latet.gateway.body_coverage import _ID

        state = self._target
        if not isinstance(state, _ResponseState):
            return
        with state.lock:
            if self.stopped or state.closed or generation != state.generation or state.phase == "disabled":
                return
            kind = event.get("type")
            if kind in {"response.completed", "response.done", "response.incomplete", "response.failed", "error"}:
                state.digest = state.token = None
                state.phase = "terminal"
            elif kind == "response.created":
                state.digest = state.token = None
                awaiting = state.phase == "awaiting"
                state.phase = "disabled"
                response = event.get("response")
                value = response.get("id") if isinstance(response, dict) else None
                if (
                    not awaiting
                    or generation == 0
                    or not isinstance(value, str)
                    or len(value) > 512
                    or not _ID.fullmatch(value)
                ):
                    return
                state.digest = hashlib.sha256(value.encode("utf-8")).digest()
                state.token = object()
                state.phase = "active"

    def _target_generation(self) -> int:
        state = self._target
        if not isinstance(state, _ResponseState):
            return 0
        with state.lock:
            return state.generation

    def observe(self, prepared: Prepared) -> None:
        if self.opaque is not None:
            self.opaque.close()
        self.opaque = self.mediator.opaque_capture(prepared)
        self.prepared = prepared
        guard = self.stream.ctx.guard if self.stream is not None else None
        if guard is not None:  # a turn's blocks go on its own request, whatever restores it shares with the last one
            guard.blocks = prepared.checked
            guard.hold, guard.held = self.mediator.holds(self.session), None  # the rule as it is at this turn

    def _ctx(self) -> ResponsesStream:
        # Restores are rebuilt when the session learnt new entities (a new response.create), its fakes' loose forms were
        # judged otherwise (``Session.loose_epoch``), or the turn masked other entities for the first time.
        prepared = self.prepared
        current = prepared.current if prepared is not None else frozenset()
        session = self.session
        version = (len(session.entity_ids), self.mediator.engine.vault.version, session.loose_epoch, current)
        if self.stream is None or version != self.version:
            self.stream = ResponsesStream(self.mediator.restore_context(session, current, prepared))
            self._work = _StreamWork(self.stream)
            self.version = version
        elif prepared is not None and prepared.restored_by is None:  # the same restores: its turn's record reads them
            prepared.restored_by = self.stream.ctx
        return self.stream

    async def restored(self, text: str) -> list[str]:
        """``on_frame``, for the event loop: a message too large to restore there is restored on the engine's thread."""
        if self.stopped:
            return []
        self._deferred = True
        try:
            held = self.stream.budget.held if self.stream is not None else 0
            # Character length is a lower bound: only bounded small strings need a byte-size allocation here.
            large = len(text) + held > RESTORED_ON_LOOP or len(text.encode("utf-8")) + held > RESTORED_ON_LOOP
            if large:
                self._busy = True
                out, held = await self.mediator.run(self._observed_frame, text)
                self._busy = False
            else:
                out, held = self._observed_frame(text)
            await self.mediator.commit_opaque(self.opaque, held)
            if self.stream is not None and not self.stopped:
                await self.mediator.checked_off_loop(self.stream.ctx)
                self._hold(self.stream)  # a tool call checked on the engine's thread, held: its frame never goes
                await self.mediator.marked_off_loop(self.stream.ctx)  # the values its frames put back, before they go
            if self.stopped:
                return []
            work = self._work
            if work is None:
                return out
            batch = self._accept(work)
            records = _Records(batch.remembered, batch.named, work.remember, self._name, batch.charge + _BATCH_BYTES)
            try:
                self.mediator.provenance.submit(records)
            finally:
                work.stream.budget.release(batch.json_charge)
                work.stream.ctx.restored_ids.clear()
                work.json_batch = False
            return out
        except ResponseError:
            self.close()
            raise
        finally:
            self._deferred = False

    @staticmethod
    def _hold(stream: ResponsesStream) -> None:
        """Under the rule "hold": ``LeftoverHeld`` where a tool call of the turn's answer has a place."""
        guard = stream.ctx.guard
        stop = guard.stop() if guard is not None else None
        if stop is not None:
            raise stop

    def _observed_frame(self, text: str) -> tuple[list[str], int]:
        out = self.on_frame(text)
        terminal = self.opaque is not None and self.opaque.ready and not self.opaque.closed
        held = sum(_utf8_size(part) + 64 for part in out) if terminal else 0
        return out, held

    def _accept(self, work: _StreamWork) -> _RewrittenEvents:
        batch = _RewrittenEvents(b"", work.pending, work.named, work.charge, work.json_charge)
        work.pending, work.named, work.charge, work.json_charge = [], [], 0, 0
        return batch

    def _commit(self, work: _StreamWork, batch: _RewrittenEvents) -> None:
        try:
            for record in batch.remembered:
                work.remember(*record)
            for response_id in batch.named:
                self._name(response_id)
        finally:
            batch.remembered.clear()
            batch.named.clear()
            if not self.stopped:
                work.stream.budget.release(batch.json_charge)
                work.stream.ctx.restored_ids.clear()
                work.json_batch = False

    def close(self) -> None:
        self.stopped = True
        self._clear_target()
        if self.opaque is not None:
            self.opaque.close()
        if self._work is not None:
            if self._busy:
                self.stream = _detached(self._work.stream)
                self._work = _StreamWork(self.stream)
            else:
                self._work.close()

    def on_binary(self) -> None:
        """A binary frame from the upstream, passed on as it came: read no more than a text frame that does not parse
        (Ruling P2-31; final review, agent M1): `not-checked` where the conversation holds a fake, and under the rule
        "hold" the stop (``LeftoverHeld``), before the frame goes."""
        if self.stopped or not self.session.entity_ids:
            return
        stream = self.stream if self.stream is not None else self._ctx()
        stream.ctx.unread()
        self._hold(stream)

    def on_frame(self, text: str) -> list[str]:
        if self.stopped:
            return []
        generation = self._target_generation()
        try:
            event = wellformed.loads(text)
        except ValueError:
            if self.session.entity_ids:  # passed on unread: `not-checked`, under hold the stop (Ruling P2-31)
                stream = self.stream if self.stream is not None else self._ctx()
                stream.ctx.unread()
                self._hold(stream)
            return [text]
        if not isinstance(event, dict):
            return [text]
        self._observe_target(event, generation)
        if self.opaque is not None:
            self.opaque.event(event)
        if not self.session.entity_ids:
            return [text]
        etype = event.get("type", "")
        stream = self.stream if self.stream is not None and etype != "response.created" else self._ctx()
        work = self._work
        assert work is not None
        deferred = self._deferred
        self._busy = True
        try:
            work.json_batch = _json_work(event) or any(channel.json_mode for channel in stream.channels.values())
            if work.json_batch:
                stream.budget.check(2 * _utf8_size(text))
            if etype == "response.created":
                rid = (event.get("response") or {}).get("id")
                if isinstance(rid, str):
                    work.name(rid)
                    self.response_id = rid
            result = stream.on_event(event)
            if etype in ("response.completed", "response.done", "response.incomplete", "error"):
                tail = stream.on_end()
                result = (result or [event]) + tail if tail else result
            elif etype == "response.failed":
                # A turn's end too (review Minor 4 of 0.18.1's Tasks 1 to 3): nothing it saw is carried into the next
                # turn on the same restores. Its texts ended with this event (``on_event``). A call's arguments still
                # open never end: none of them went out, held whole until their end under either rule, and they cannot
                # be checked, cut short: `not-checked` under "report", never clean.
                if not stream.ctx.holds and any(channel.json_mode for channel in stream.channels.values()):
                    stream.ctx.unread()
                stream.close()
            self._hold(stream)  # a tool call this frame ended, held: nothing of the frame goes
            out = []
            if result is None:
                out = [text]
            else:
                size = 0
                for item in result:
                    size += _json_size(item)
                    if work.json_batch:
                        stream.budget.check(2 * size)
                    out.append(dumps_compact(item))
            if self.stopped:
                return []
            if not deferred:
                self._commit(work, self._accept(work))
            return out
        finally:
            stream.budget.release_reconstructed()
            if self.stopped:
                work.close()
            self._busy = False
