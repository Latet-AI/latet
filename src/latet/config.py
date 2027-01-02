"""User configuration (``config.yaml`` in the user config directory) and protection profiles."""

from __future__ import annotations

import contextlib
import errno
import functools
import ipaddress
import logging
import os
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import time
from collections.abc import Collection, Iterable, Sequence
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

import platformdirs
import re2
import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    SerializerFunctionWrapHandler,
    ValidationError,
    field_validator,
    model_serializer,
    model_validator,
)
from yaml.composer import ComposerError
from yaml.constructor import ConstructorError
from yaml.reader import ReaderError

from latet.engine.detectors.base import quiet_options
from latet.engine.detectors.terms import TERM_LONGEST, VALUE_LONGEST
from latet.engine.types import Policy
from latet.logline import described
from latet.schema import SCHEMA_URL
from latet.selector_grammar import BodySelector, SelectorRefused

log = logging.getLogger(__name__)

APP = "latet"


class Profile(StrEnum):
    BALANCED = "balanced"
    MAX = "max"
    SECRETS = "secrets"


# How much each protects, the least first: a repository file, an import and the approval of a
# change compare them.
PROFILE_STRICTNESS = {Profile.SECRETS: 0, Profile.BALANCED: 1, Profile.MAX: 2}
POLICY_STRICTNESS = {Policy.ALLOW: 0, Policy.MASK: 1, Policy.REDACT: 2}


# What the loader says of an alias it refuses: Latet's own words, never the file's, so a refusal may repeat them.
NO_ALIASES = "aliases (*name) are not allowed"
# ... and of a date, a time or a number Python cannot hold, in its words too.
OUT_OF_RANGE = "a date, a time or a number out of range"


class _NoAliases(yaml.SafeLoader):
    """``yaml.safe_load`` without aliases: a few hundred bytes of nested aliases expand to gigabytes,
    and no settings file needs them."""

    def compose_node(self, parent: Any, index: Any) -> Any:  # pyright: ignore[reportIncompatibleMethodOverride]
        if self.check_event(yaml.AliasEvent):
            event = self.peek_event()
            raise ComposerError(None, None, NO_ALIASES, event.start_mark)
        return super().compose_node(parent, index)

    def construct_object(self, node: Any, deep: bool = False) -> Any:
        """PyYAML builds a date, a time or a number with Python's own types, outside its errors: one they cannot hold
        (2024-13-45, an offset of a whole day, 5,000 digits) is a YAML error at its place, in words of its own."""
        try:
            return super().construct_object(node, deep)
        except (ValueError, OverflowError):
            raise ConstructorError(None, None, OUT_OF_RANGE, node.start_mark) from None


def load_yaml(text: str) -> Any:
    """A settings file or value, as data: safe types only, and no aliases."""
    return yaml.load(text, Loader=_NoAliases)  # noqa: S506 - a SafeLoader


# The words YAML 1.1 reads as true or false, which settings take as words (`ocr: off`, `history: off`): a setting
# that is true or false reads them as such all the same (pydantic), so given alone they are kept as they were typed.
_WORDS = frozenset({"on", "off", "yes", "no", "y", "n"})


def load_value(text: str) -> Any:
    """A setting's value given on the command line, in YAML (``load_yaml``), but for a bare on, off, yes or no, kept
    as the word: `latet config set ocr off` sets off, never false."""
    if text.strip().lower() in _WORDS:
        return text.strip()
    return load_yaml(text)


def yaml_error_at(exc: yaml.YAMLError, text: str) -> str:
    """`` (line 3, column 7)``: where PyYAML found the mistake in ``text``, and never the line it quotes; nothing when
    it does not say."""
    if isinstance(exc, yaml.MarkedYAMLError):
        mark = exc.problem_mark or exc.context_mark
        return f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
    if isinstance(exc, ReaderError):  # a character it refuses: it says how far in, not on which line
        before = text[: exc.position]
        line, start = before.count("\n") + 1, before.rfind("\n")
        return f" (line {line}, column {len(before) - start})"
    return ""


# What reading a text as YAML may raise: a mistake in it, one nested past what Python reads, a file that is not UTF-8.
NOT_YAML = (yaml.YAMLError, RecursionError, UnicodeDecodeError)


def yaml_mistake(exc: yaml.YAMLError | RecursionError | UnicodeDecodeError, text: str = "") -> str:
    """What follows "not valid YAML" for a mistake in ``text`` (``NOT_YAML``): its place (``yaml_error_at``), after the
    loader's reason when that is Latet's own (``NO_ALIASES``, ``OUT_OF_RANGE``). Never PyYAML's words, which can quote
    the file: a tag or an anchor whole (a term written without quotes that starts with ``!`` is a tag), a character."""
    if isinstance(exc, RecursionError):
        return ": nested too deep"
    if isinstance(exc, UnicodeDecodeError):
        line = exc.object[: exc.start].count(b"\n") + 1
        return f": not UTF-8 text (line {line})"
    problem = getattr(exc, "problem", None)
    why = f": {problem}" if problem in (NO_ALIASES, OUT_OF_RANGE) else ""
    return f"{why}{yaml_error_at(exc, text)}"


def write_atomic(path: Path, text: str | bytes, private: bool = False) -> None:
    """Write ``path`` whole or not at all: a reader, a crash or a full disk never leaves half of it. ``text`` in UTF-8,
    or bytes as they are.
    ``private``: readable by you alone, from the moment the file exists; the write fails where the system refuses that
    (``chmod`` on a mount that shows files as another owner's). On Windows a file's access follows its folder's, and
    ``private`` only makes the file new (CREATE_NEW: no file someone else made at its name, with their access, is
    written into)."""
    _write_atomic(path, text, private, tolerate_chmod=False)


def write_private_where_allowed(path: Path, text: str) -> None:
    """``write_atomic(path, text, private=True)`` for a file that is worth more kept than kept private: where the
    system refuses ``chmod`` it is written all the same, with the permissions the system gives it, and the log says so,
    once for each file and naming it."""
    _write_atomic(path, text, True, tolerate_chmod=True)


def write_private_once(path: Path, text: str, tolerate_chmod: bool = True) -> str:
    """``text``, a secret, in ``path`` for its owner alone, unless the file holds one already; and the one it holds
    then. Processes that make it at the same moment all go on with the same one, and so do those that find the file
    empty, with no lock and no hard link, which some network disks do not take.

    Each writes its own whole, in a file of a name of its own, in a folder; and only the first folder gets the name
    ``path.made``: a system refuses to give a folder the name of one with something in it. Whoever finds nothing in
    ``path`` after having looked in there moves that file to ``path``: it is the only one there has been, as the name
    is free again only once the file has moved, or is deleted. A start cut off leaves its own to the next.
    ``tolerate_chmod`` false: as ``write_atomic`` with ``private``."""
    made, mine = path.with_name(f"{path.name}.made"), _beside(path)
    until = time.monotonic() + _MADE_IN
    try:
        while True:
            if not mine.exists():  # or its turn has come and gone, and ``path`` was deleted since (root.key.whose)
                # On Windows that mode gives an access list of its own, which the file would keep, and not the folder's.
                mine.mkdir(mode=0o777 if os.name == "nt" else 0o700)
                _private_file(mine / mine.name, text.encode("utf-8"), path, tolerate_chmod)
            refused: OSError | None = None
            try:
                os.rename(mine, made)
            except OSError as exc:  # another's has the name; or Windows refuses for a moment, or the disk for good
                refused = exc
            first = _draft_in(made, path)
            if not (kept := kept_text(path)) and first is not None:
                try:
                    os.replace(first, path)
                    _sync_folder(path.parent)
                except FileNotFoundError:  # another process moved it
                    pass
                except OSError as exc:
                    # Windows refuses it while another program has one of the two open; macOS says EINVAL, and not that
                    # the file is gone, to one of two processes that move it at the same moment.
                    if exc.errno != errno.EINVAL and not (os.name == "nt" and isinstance(exc, PermissionError)):
                        raise
                    refused = exc
                kept = kept_text(path)
            if kept:
                _taken_away(made)
                return kept
            if first is None:  # left by a start cut off, empty or with another program's file: it would keep the name
                _taken_away(made)
            if refused is not None and time.monotonic() > until:
                raise refused
            time.sleep(0.01)
    finally:
        _taken_away(mine)


_MADE_IN = 5.0  # seconds ``write_private_once`` tries again what the system refuses
_HELD = 0.5  # seconds a file that Windows refuses, as another process has it open or moves it, is tried again


def kept_text(path: Path) -> str | None:
    """What the file of a secret holds, without the blanks around it; None where there is no file."""
    until = time.monotonic() + _HELD
    while True:
        try:
            return path.read_bytes().decode("utf-8", "replace").strip()
        except (FileNotFoundError, NotADirectoryError):
            return None
        except PermissionError:
            if os.name != "nt" or time.monotonic() > until:
                raise
        time.sleep(0.01)


def _beside(path: Path) -> Path:
    """A temporary name beside ``path`` that no other process has: two containers may both be process 1."""
    return path.with_name(f".{path.name}.{secrets.randbelow(10**15)}.tmp")


def _private_file(path: Path, text: bytes, named: Path, tolerate_chmod: bool) -> None:
    """``path``, new, with ``text`` whole and on disk, for its owner alone from the moment it exists; where the system
    refuses ``chmod``, and that is tolerated, the log names ``named``."""
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
        out.write(text)
        out.flush()
        os.fsync(out.fileno())
    try:
        path.chmod(0o600)
    except OSError as exc:
        if not tolerate_chmod:
            raise
        _say_not_made_private(named, exc)


def _draft_in(folder: Path, path: Path) -> Path | None:
    """The file of a name that ``_beside`` gives: macOS may put another beside it (``._`` and its name)."""
    with contextlib.suppress(OSError):  # no such folder; or Windows is deleting it
        for name in os.listdir(folder):
            if name.startswith(f".{path.name}."):
                return folder / name
    return None


def _taken_away(folder: Path) -> None:
    """``folder``, of ``write_private_once``, deleted with what is in it; on Windows once no other program has that
    open, as an antivirus has a new file for a moment. What cannot be deleted stays: nobody reads it."""
    until = time.monotonic() + (_HELD if os.name == "nt" else 0)
    while folder.exists():
        try:
            shutil.rmtree(folder)
        except OSError:
            if time.monotonic() > until:
                return
            time.sleep(0.01)


# The files said to be written without being made private: said once each, not at every start and change.
_NOT_MADE_PRIVATE: set[Path] = set()


def _say_not_made_private(path: Path, exc: OSError) -> None:
    if path in _NOT_MADE_PRIVATE:
        return
    _NOT_MADE_PRIVATE.add(path)
    log.warning(
        "%s is written with the permissions the file system gives it: chmod is refused there (%s)", path, described(exc)
    )


def _kept_mode(path: Path) -> int | None:
    """On POSIX, the permission bits of the file ``path`` replaces, which the new one keeps (a config.yaml made 0600,
    which holds your terms, never comes back readable by others at the umask's mode), but never write for its group or
    others (one made 0666 comes back 0644); None on Windows, where a file's access follows its folder's, and where there
    is no such file (or it cannot be looked at)."""
    if os.name == "nt":
        return None
    try:
        # Its read, write and run bits, never a set-id bit, and never group or other write.
        return stat.S_IMODE(path.stat().st_mode) & 0o777 & ~0o022
    except OSError:
        return None


def _sync_folder(folder: Path) -> None:
    """The rename in ``folder`` on disk too, on POSIX: Windows cannot open a folder to sync it. A file system that
    refuses to sync a folder leaves the file written all the same."""
    if os.name == "nt":
        return
    with contextlib.suppress(OSError):
        fd = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _write_atomic(path: Path, text: str | bytes, private: bool, tolerate_chmod: bool) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    kept = None if private else _kept_mode(path)
    try:
        if private or kept is not None:
            # Created for its owner alone (or with the bits of the file it replaces), not made so after: at the
            # umask's mode a key would be readable by others until the chmod below. Exclusive (on Windows too,
            # CREATE_NEW), so that nothing already at this name (a link, a file someone else made with their access) is
            # written through; what a run that died left there is taken away first.
            tmp.unlink(missing_ok=True)
            mode = 0o600 if kept is None else kept
            out = os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "wb")
        else:
            out = tmp.open("wb")
        with out:
            out.write(text.encode("utf-8") if isinstance(text, str) else text)
            out.flush()
            os.fsync(out.fileno())  # on disk before it takes the name: a crash never leaves the name empty
        if kept is not None:
            with contextlib.suppress(OSError):  # past the umask, as the file had them; refused: the umask's
                tmp.chmod(kept)
        if private:
            try:
                tmp.chmod(0o600)
            except OSError as exc:
                if not tolerate_chmod:
                    raise
                _say_not_made_private(path, exc)
        os.replace(tmp, path)
        _sync_folder(path.parent)
    finally:
        tmp.unlink(missing_ok=True)


# Every model of the settings: a refusal printed anywhere (a command's error, a traceback) shows no input, which may be
# a customer's name, a term or your identity. Each check of this module says what it refuses, never what it was given.
_QUIET_ERRORS = ConfigDict(hide_input_in_errors=True)


class TermConfig(BaseModel):
    model_config = _QUIET_ERRORS

    value: str = Field(
        description="The text to mask wherever it appears: a client, a project code name, a domain. It needs a "
        "letter or a digit."
    )
    type: str = Field(default="CUSTOM", description="The label shown for it, such as CLIENT or PROJECT.")
    case_sensitive: bool = Field(default=False, description="Match the exact case only.")
    whole_word: bool = Field(default=True, description="Match whole words only (not inside longer words).")


TERM_WITHOUT_LETTERS = (
    "a term needs a letter or a digit: a fake keeps the signs of a value, so signs alone, such as -- or ###, "
    "cannot be masked"
)
# A longer term is matched on its own, outside the parts of its list (``latet.engine.detectors.terms``), and one of a
# million letters with more than one case (``k``: k, K and the Kelvin sign) compiles within no budget: the rules could
# not be built at all, so the daemon did not start and a reload failed (S-03 on a computer).
TERM_TOO_LONG = (
    f"a term holds at most {TERM_LONGEST} characters: a longer one is matched on its own, and one of about a million "
    "letters cannot be matched at all"
)


def term_problem(value: str) -> str | None:
    """Why Latet cannot mask a term, or None: no letter or digit, or more characters than a term holds. The one rule
    for a usable term, in words that never quote it: who says them names the term by its place."""
    from latet.engine.detectors.terms import has_letter_or_digit

    if not has_letter_or_digit(value):
        return TERM_WITHOUT_LETTERS
    return TERM_TOO_LONG if len(value) > TERM_LONGEST else None


def term_errors(
    values: Iterable[str], where: Sequence[str | int] = ("terms",), kept: Collection[str] = ()
) -> list[dict[str, Any]]:
    """The terms Latet cannot mask, as validation errors: those with no letter or digit, and those longer than a term
    holds (``TERM_LONGEST``), each by its place and never quoted. A file written by hand may hold one: one of signs
    alone is then never looked for, one too long is left out where the file is read (``left_out``); whatever adds terms
    refuses it, and says why. Those in ``kept`` were there already: a change that takes one out, or changes something
    else, does not fail on them."""
    kept = frozenset(kept)
    return [
        {"loc": [*where, i, "value"], "msg": why, "type": "value_error"}
        for i, value in enumerate(values)
        if value not in kept and (why := term_problem(value)) is not None
    ]


class IdentityConfig(BaseModel):
    model_config = _QUIET_ERRORS

    enabled: bool = Field(
        default=True,
        description="Mask this machine's identity (detected each time Latet starts, when the fields below are empty).",
    )
    username: str | None = Field(default=None, description="Older single-name form of `usernames`.")
    usernames: list[str] = Field(default_factory=list, description="OS user names, masked inside home paths.")
    hostname: str | None = Field(default=None, description="This machine's host name.")
    hostnames: list[str] = Field(
        default_factory=list,
        description="Other host names of yours, masked as `hostname` is (on a Latet server, each of your computers').",
    )
    full_name: str | None = Field(default=None, description="Your name, as in your git author.")
    emails: list[str] = Field(default_factory=list, description="Your email addresses, as in your git author.")


# Countries with national ID and tax numbers Latet knows (engine.detectors.ids.REGIONS).
ID_REGIONS = ("BE", "CA", "CH", "DE", "ES", "FI", "FR", "GB", "IT", "LV", "NL", "PL", "PT", "SE", "US")
DEFAULT_ID_REGIONS = ("IT", "US", "GB")


# What Claude Code's auto mode reviewer is sent of this machine's identity, in the order it is shown.
REVIEW_DETAILS = ("user_name", "paths", "host_name", "git_author")
ReviewChoice = Literal["block", "allow"]


class AutoModeReview(BaseModel):
    """Which identity details may reach Claude Code's auto mode reviewer.

    `block` and `allow-identity` stand for every detail blocked or allowed, and are written back that
    way, so files written before the per-detail form keep their meaning and their look.
    """

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    user_name: Literal["block", "allow", "surrogate"] = Field(
        default="block",
        description="Your OS user name, which the reviewer is told as its *User identity*. `surrogate` gives "
        "Claude Code your user name's surrogate instead (in `USERNAME` and `USER`), so the reviewer sees the "
        "same fake name as the model.",
    )
    paths: ReviewChoice = Field(
        default="block", description="Your user folder's name in the paths of your home and working directories."
    )
    host_name: ReviewChoice = Field(default="block", description="This machine's host name.")
    git_author: ReviewChoice = Field(default="block", description="Your name and email, as in your git author.")

    @model_validator(mode="before")
    @classmethod
    def _shorthand(cls, data: Any) -> Any:
        if data == "block":
            return {}
        if data == "allow-identity":
            return dict.fromkeys(REVIEW_DETAILS, "allow")
        if isinstance(data, str):
            raise ValueError(f"`block`, `allow-identity`, or a choice for each of {', '.join(REVIEW_DETAILS)}")
        return data

    @model_serializer(mode="wrap")
    def _compact(self, handler: SerializerFunctionWrapHandler) -> Any:
        data = handler(self)
        choices = {data.get(d) for d in REVIEW_DETAILS}
        if choices == {"block"}:
            return "block"
        if choices == {"allow"}:
            return "allow-identity"
        return data

    def allowed(self) -> frozenset[str]:
        """The details let through to the reviewer (a surrogate user name is not one: the real one blocks)."""
        return frozenset(d for d in REVIEW_DETAILS if getattr(self, d) == "allow")


# What the local reviewer reports, and the categories it may mask by itself by default.
REVIEW_CATEGORIES = (
    "person", "address", "phone", "email", "id", "health", "sensitive", "financial", "secret", "org", "confidential",
)  # fmt: skip
ReviewCategory = Literal[
    "person", "address", "phone", "email", "id", "health", "sensitive", "financial", "secret", "org", "confidential"
]
ReviewKind = Literal["user_text", "attachment", "system", "tool_result", "tool_input", "tool_description", "image_text"]
# Everything that brings text the model did not write: your prompts and files, the instructions it is
# given, what its tools fetch, and the text in images.
REVIEW_EVERYTHING: tuple[ReviewKind, ...] = ("user_text", "attachment", "system", "tool_result", "image_text")
ImagesSetting = Literal["allow", "mask", "block"]
# How a request member no request profile names, or a new value, is read (``unknown_members``), in order of strictness
# (``protection.MODE_RANK``): read whole and checked; held until a person approves it; refused.
UnknownMembers = Literal["check", "ask", "refuse"]
ReviewMode = Literal["off", "background", "inline"]
REVIEW_MODES: tuple[ReviewMode, ...] = ("off", "background", "inline")  # in order of protection
MAX_GUIDANCE = 2000  # characters of your guidance for the reviewer: the global one, and a project's
# Where the reviewer runs without asking: this machine (in the container, the host it runs on too).
_LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})
# Names of a local network, where a server of yours may answer over plain http.
_LOCAL_SUFFIXES = (".local", ".lan", ".home.arpa", ".internal")


def _local_network(host: str) -> bool:
    """A private address (192.168.x, 10.x, fd00::...), or a name of a local network."""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." not in host or host.endswith(_LOCAL_SUFFIXES)
    return ip.is_private or ip.is_link_local


def clean_guidance(text: str | None) -> str | None:
    """Your guidance as the reviewer reads it: plain line ends, nothing invisible; empty is none."""
    if text is None:
        return None
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return None
    if any((ord(c) < 32 and c not in "\n\t") or ord(c) == 127 for c in text):
        raise ValueError("text only: no control characters")
    if len(text) > MAX_GUIDANCE:
        raise ValueError(f"at most {MAX_GUIDANCE} characters, this is {len(text)}")
    return text


def join_guidance(*parts: str | None) -> str | None:
    """Your guidance, then a project's, with a blank line between."""
    return "\n\n".join(p for p in parts if p) or None


class LlmReview(BaseModel):
    """The local reviewer: a language model on your own server reads what the detectors left in clear."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    enabled: bool = Field(default=False, description="Ask the local reviewer.")
    url: str = Field(
        default="http://127.0.0.1:8080/v1",
        description="Its OpenAI-compatible server (llama.cpp, Ollama, LM Studio): on this machine, or on another "
        "machine of yours with `remote: true`.",
    )
    remote: bool = Field(
        default=False,
        description="The server is yours, on another machine: Latet sends it the original texts. Outside your "
        "local network its address must be https.",
    )
    model: str | None = Field(default=None, description="The model's id on the server (not set: the first it lists).")
    api_key_env: str = Field(
        default="LATET_LLM_API_KEY",
        description="The environment variable holding the server's API key, if any. Without it, the key saved from "
        "the dashboard or with `latet llm key` is used (kept in the operating system's credential store).",
    )
    api_key_file: str | None = Field(
        default=None, description="Or a file holding the key (the key itself never goes in this file)."
    )
    inline: list[ReviewKind] = Field(
        default_factory=lambda: list(REVIEW_EVERYTHING),
        description="What is reviewed before it leaves: by default everything the model did not write (your prompts "
        "and attachments, its instructions, what its tools fetch).",
    )
    budget_ms: int | None = Field(
        default=None,
        ge=500,
        description="How long a request may wait for its review (not set: as long as it takes).",
    )
    on_failure: Literal["stop", "send"] = Field(
        default="stop",
        description="When a review cannot be done (the server is off, too slow for `budget_ms`, or its answer is not "
        "to be trusted): `stop` the request, or `send` it masked as the detectors did.",
    )
    background: bool = Field(
        default=True,
        description="Review after it is sent what is not reviewed before: what it finds is masked from the next "
        "request on.",
    )
    slots: int | None = Field(
        default=None,
        ge=1,
        le=4,
        description="Reviews the server runs side by side (not set: what llama.cpp says, or 1).",
    )
    block: bool = Field(
        default=False,
        description="Let the reviewer stop a request whose text must not leave even masked (a whole medical record).",
    )
    auto_mask: list[ReviewCategory] = Field(
        default_factory=lambda: ["person", "address", "email", "phone", "secret", "health", "financial"],
        description="Categories it masks by itself; the others are shown in the dashboard as suggestions.",
    )
    chunk_chars: int = Field(
        default=7000,
        ge=1000,
        le=VALUE_LONGEST,
        description=f"Long texts are reviewed in pieces of about this many characters, {VALUE_LONGEST:,} at most: the "
        "longest value Latet keeps, so that what the reviewer finds in a piece is always kept. A larger setting is "
        f"read as {VALUE_LONGEST:,}.",
    )
    certificate: str | None = Field(
        default=None,
        pattern=r"^sha256:[0-9a-f]{64}$",
        description="The SHA-256 fingerprint of the server's certificate you trust, for a self-signed one on "
        "another machine of yours: `latet llm trust`, or *Trust it* in the dashboard. Only that certificate "
        "is accepted.",
    )
    images: bool = Field(
        default=False,
        description="Show the reviewer the images too, with the text read in them (its model must see images: "
        "llama.cpp with `--mmproj`). It finds what text recognition missed; a value it sees but Latet cannot place "
        "in the image withholds the image.",
    )
    guidance: str | None = Field(
        default=None,
        description="Your guidance, added after Latet's own instructions to the reviewer: what else is confidential "
        f"in your work, or what to leave alone (at most {MAX_GUIDANCE} characters). It applies to the texts reviewed "
        "from then on. It is sent to the reviewer's server with every review: describe kinds of values, and keep "
        "the confidential ones themselves in `terms`.",
    )

    @field_validator("guidance")
    @classmethod
    def _guidance(cls, text: str | None) -> str | None:
        return clean_guidance(text)

    @field_validator("chunk_chars", mode="before")
    @classmethod
    def _piece(cls, chars: Any) -> Any:
        """A piece larger than a value Latet keeps, as settings saved before took (up to 60,000), read as the largest it
        keeps: they still load, and what the reviewer finds in a piece is kept."""
        return VALUE_LONGEST if type(chars) is int and chars > VALUE_LONGEST else chars

    @field_validator("url")
    @classmethod
    def _address(cls, url: str) -> str:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("an http:// address, such as http://127.0.0.1:8080/v1")
        # On a server the address is shown whole in every person's dashboard: a credential in it would reach them all.
        if parsed.username is not None or parsed.password is not None:
            raise ValueError(
                "no user or password in the address: the reviewer's key goes in api_key_file or api_key_env, or is "
                "saved with `latet llm key`"
            )
        return url.rstrip("/")

    @model_validator(mode="after")
    def _where(self) -> LlmReview:
        parsed = urlparse(self.url)
        host = (parsed.hostname or "").lower()
        if host in _LOOPBACK or (host == "host.docker.internal" and in_container()):
            return self
        if not self.remote:
            raise ValueError(
                "the reviewer is shown the original text: for a server on another machine, yours, set remote: true "
                "(the dashboard asks you to confirm it)"
            )
        if parsed.scheme != "https" and not _local_network(host):
            raise ValueError("a server outside your local network must be reached over https")
        if self.certificate and parsed.scheme != "https":
            raise ValueError("a certificate is trusted for an https:// server only")
        return self

    def in_clear(self) -> bool:
        """Whether the original texts cross your network unencrypted: http to another machine."""
        return urlparse(self.url).scheme == "http" and not self.on_this_machine()

    def on_this_machine(self) -> bool:
        """Whether the server is on this machine (or the container's host), not another one."""
        host = (urlparse(self.url).hostname or "").lower()
        return host in _LOOPBACK or host == "host.docker.internal"

    def mode(self) -> ReviewMode:
        """``inline``, ``background`` or ``off``: what this configuration reviews."""
        if not self.enabled:
            return "off"
        if self.inline:
            return "inline"
        return "background" if self.background else "off"

    def with_mode(self, mode: ReviewMode) -> LlmReview:
        """The same server, reviewing as much as ``mode`` says (a project's setting)."""
        if mode == "off":
            return self.model_copy(update={"inline": [], "background": False})
        if mode == "background":
            return self.model_copy(update={"inline": [], "background": True})
        return self.model_copy(update={"inline": self.inline or list(REVIEW_EVERYTHING), "background": True})


class LiveReview(BaseModel):
    """The Live Reviewer: you approve, in the dashboard, every new text before it leaves."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    enabled: bool = Field(
        default=False,
        description="Every new text waits for your approval in the dashboard: you confirm it, or mask more first.",
    )
    kinds: list[ReviewKind] = Field(
        default_factory=lambda: list(REVIEW_EVERYTHING),
        description="What waits for you: by default everything the model did not write (your prompts and "
        "attachments, its instructions, what its tools fetch).",
    )
    auto_approve_clean: bool = Field(
        default=False,
        description="Send without asking a text in which neither Latet nor the local reviewer found anything.",
    )
    timeout_s: int | None = Field(
        default=None,
        ge=10,
        description="How long a text waits for you; when the time is up it is not sent (not set: until you answer).",
    )


class FieldRule(BaseModel):
    """A rule for the values of one field: a column of a table, a JSON key or path, the key of `key=value`."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    name: str = Field(
        min_length=1,
        max_length=200,
        description="The field: a column name, a JSON key or path (`items[].sku`), or the key of `key=value`; "
        "`*` matches any characters, and case does not matter.",
    )
    type: str | None = Field(default=None, description="The type its values are masked as (`FIELD` when not set).")
    mask: bool = Field(
        default=True,
        description="`false` keeps its values in clear in strict data mode (only in your own settings).",
    )
    secret: bool = Field(default=False, description="Its values are secrets: one in clear blocks the request.")
    # The layer of a project's rules it came from, set where they are laid (``projects._layer``), never written or read:
    # YOURS (your global rules and your settings for the folder), or a layer that may only add protection (a repository
    # file, your settings taken as only adding). For one field, the first rule of each layer that matches is weighed,
    # and the stricter applies, yours when as strict (``FieldDetector``, Ruling 098-R2).
    _layer: int = PrivateAttr(default=0)


def _entries(places: list[int]) -> str:
    """``entry 2``, ``entries 2 and 5``: places in a list, from 1, as a refusal names them in place of what is there."""
    if len(places) == 1:
        return f"entry {places[0]}"
    return f"entries {', '.join(str(p) for p in places[:-1])} and {places[-1]}"


def _known_regions(regions: list[str]) -> list[str]:
    unknown = [n for n, r in enumerate(regions, 1) if r.strip() and r.strip().upper() not in ID_REGIONS]
    if unknown:
        raise ValueError(f"{_entries(unknown)}: not a country Latet knows (the countries are {', '.join(ID_REGIONS)})")
    return list(dict.fromkeys(r.strip().upper() for r in regions if r.strip()))


def pattern_problem(pattern: str) -> str | None:
    """Why an allow pattern cannot be used, or None: RE2 does not compile it. The one rule for a usable pattern, in
    words that name no pattern (its place in the list says which: an allow list's pattern is made of the values it lets
    through), and never written to the standard error (``quiet_options``)."""
    try:
        re2.compile(pattern, quiet_options())
    except re2.error:
        return "not a valid RE2 pattern"
    return None


def _compiles(pattern: str) -> str:
    """An allow pattern that can be used. One that cannot is refused here, where settings are read; where settings
    holding one anyway are applied, it is left out (``AllowList``, ``projects``)."""
    if (why := pattern_problem(pattern)) is not None:
        raise ValueError(why)
    return pattern


AllowPattern = Annotated[str, AfterValidator(_compiles)]

DATA_PATTERNS = 200  # the rules of `data_files` or of `data_hosts`, at most
DATA_PATTERN_LONGEST = 200  # the characters of one, at most


def _data_patterns(patterns: list[str]) -> list[str]:
    """The rules of `data_files` or `data_hosts`: at most ``DATA_PATTERNS``, each of at most ``DATA_PATTERN_LONGEST``
    characters, without the blanks around it, each once."""
    if len(patterns) > DATA_PATTERNS:
        raise ValueError(f"at most {DATA_PATTERNS} rules, these are {len(patterns)}")
    long = [n for n, p in enumerate(patterns, 1) if len(p.strip()) > DATA_PATTERN_LONGEST]
    if long:
        raise ValueError(f"{_entries(long)}: longer than {DATA_PATTERN_LONGEST} characters")
    return list(dict.fromkeys(p.strip() for p in patterns if p.strip()))


DataPatterns = Annotated[list[str], AfterValidator(_data_patterns)]


class ProjectSettings(BaseModel):
    """What one project may change: the masking keys of config.yaml, applied on top of them.

    A value replaces the global one (in the repository's `latet.yaml`, only when it is stricter); a
    list is added to the global list.
    """

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    profile: Profile | None = Field(default=None, description="The profile in this project.")
    pii: list[str] = Field(default_factory=list, description="Personal-data types to detect, besides the global ones.")
    id_regions: list[str] = Field(
        default_factory=list,
        description="Countries whose national ID and tax numbers to recognise, besides the global ones.",
    )
    phone_regions: list[str] = Field(
        default_factory=list,
        description="Countries whose phone numbers to recognise without a prefix, besides the global ones.",
    )
    include_private_ips: bool | None = Field(default=None, description="Also mask private IP addresses.")
    ner: Literal["auto", "off"] | None = Field(default=None, description="Local name and address detection.")
    terms: list[TermConfig] = Field(default_factory=list, description="Values to always mask in this project.")
    recognizers: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Recognizers for this project (a name or a type a global one uses turns the entry off; a "
        "repository file's of the name or the type of one of yours applies under a name and a type of its own, such "
        "as `badge-repo` and `BADGE_REPO`, both types at the stricter of the two policies).",
    )
    allow_values: list[str] = Field(default_factory=list, description="Values never to mask in this project.")
    allow_patterns: list[str] = Field(
        default_factory=list, description="Regular expressions (RE2) of values never to mask in this project."
    )
    policies: dict[str, Policy] = Field(default_factory=dict, description="Per type: `mask`, `redact` or `allow`.")
    disabled_secret_rules: list[str] = Field(
        default_factory=list, description="gitleaks rule ids to turn off in this project."
    )
    data: Literal["normal", "strict"] | None = Field(
        default=None, description="`strict` masks every value of tool outputs that are tables, JSON or `key=value`."
    )
    data_tools: list[str] = Field(
        default_factory=list, description="The tools strict data mode covers (`*` patterns), besides the global ones."
    )
    data_files: DataPatterns = Field(
        default_factory=list,
        description="The files strict data mode covers when a tool reads them (path patterns such as `*.json`), "
        "besides the global ones.",
    )
    data_hosts: DataPatterns = Field(
        default_factory=list,
        description="The web addresses strict data mode covers (host patterns such as `*.salesforce.com`), besides "
        "the global ones.",
    )
    fields: list[FieldRule] = Field(default_factory=list, description="Rules for the values of single fields.")
    dump_guard: int | None = Field(
        default=None, ge=0, description="Withhold a tool output with more personal values than this (0: never)."
    )
    images: ImagesSetting | None = Field(
        default=None,
        description="`mask` sends images only with their text read and masked, `block` sends no images or documents.",
    )
    ocr: Literal["auto", "off"] | None = Field(default=None, description="Reading the text in images.")
    unknown_members: Literal["ask", "refuse"] | None = Field(
        default=None,
        description="`ask` or `refuse`, as in your settings: a request here with a field no request profile names yet, "
        "or a new value, waits for your approval in the dashboard (`ask`) or is refused (`refuse`, a field of text "
        "alone on Claude Code, Bedrock and Vertex included). The stricter of this and your settings' value applies: a "
        "project cannot loosen it, and never sets `check`.",
    )
    leftovers: Literal["report", "hold"] | None = Field(
        default=None,
        description="`report` or `hold`, as in your settings: an agent's tool call where a fake may be left is "
        "reported (`report`), or also stopped before it runs (`hold`). In your own settings for a project, `report` "
        "under a global `hold` is a loosening that waits for your approval; a repository file can only set `hold`.",
    )
    llm_review: ReviewMode | None = Field(
        default=None,
        description="How much the local reviewer reads here, when it is on: `off`, `background` or `inline`.",
    )
    live_review: bool | None = Field(
        default=None, description="Whether new texts wait for your approval in the dashboard in this project."
    )
    review_images: bool | None = Field(
        default=None,
        description="Whether the local reviewer is shown the images in this project. Yours alone: a repository file "
        "cannot set it.",
    )
    review_guidance: str | None = Field(
        default=None,
        description="Your guidance to the local reviewer for this project, added after your global "
        f"`llm_review.guidance` (at most {MAX_GUIDANCE} characters). Yours alone: a repository file cannot set it.",
    )

    @field_validator("id_regions")
    @classmethod
    def _regions(cls, regions: list[str]) -> list[str]:
        return _known_regions(regions)

    @field_validator("review_guidance")
    @classmethod
    def _guidance(cls, text: str | None) -> str | None:
        return clean_guidance(text)


class ProjectEntry(ProjectSettings):
    """Your own settings for one project: they stay in your config.yaml, out of the repository."""

    # An allow pattern that does not compile is refused here, as in the global settings; a repository's file, or a file
    # of rules being imported, has one left out with a notice instead.
    allow_patterns: list[AllowPattern] = Field(
        default_factory=list, description="Regular expressions (RE2) of values never to mask in this project."
    )
    path: str = Field(description="The project's folder; its subfolders are part of it.")
    enabled: bool = Field(
        default=True,
        description="`false` turns Latet off in this project: Latet sends none of its agents' requests (they are "
        "refused, saying so), so an agent there reaches its provider directly, without Latet's address.",
    )

    @field_validator("path")
    @classmethod
    def _canonical(cls, path: str) -> str:
        return canonical_folder(path)


_DRIVE_FOLDER = re.compile(r"[A-Za-z]:(?:[\\/]|$)")


def canonical_folder(path: str) -> str:
    """A folder as settings keep it, in the form its machine compares (a launch's OPEN, ``launch_binding``): a Windows
    folder with backslashes, an upper-case drive letter, no trailing separator past its anchor (``C:\\``, or a share's
    ``\\\\server\\share\\``); a POSIX folder with no trailing slash past ``/``. Anything else is kept as written: what
    cannot be compared is left out where it would be (never refusing the other folders, I-7)."""
    text = path.strip()
    if _DRIVE_FOLDER.match(text) or text.startswith(("\\\\", "//")):
        text = text.replace("/", "\\")
        if text[1:2] == ":":
            text = text[0].upper() + text[1:]
            anchor = 3
        else:
            server = text.find("\\", 2)
            share = text.find("\\", server + 1) if server > 2 else -1
            if server > 2 and share == -1 and server + 1 < len(text):
                return text + "\\"  # a share's anchor ends with its separator
            anchor = share + 1 if share != -1 else len(text)
        while len(text) > anchor and text.endswith("\\"):
            text = text[:-1]
        return text
    if text.startswith("/") and not text.startswith("//"):
        while len(text) > 1 and text.endswith("/"):
            text = text[:-1]
    return text


# Routes Latet keeps for itself: the providers it knows, the clouds' fixed routes, its own paths.
RESERVED_DESTINATIONS = frozenset(
    {"anthropic", "openai", "chatgpt", "openrouter", "gemini", "bedrock", "vertex", "backend-api", "_latet"}
)


class Destination(BaseModel):
    """Where an agent's requests go after Latet, besides the providers it knows: your company's gateway,
    Azure OpenAI, Microsoft Foundry. Requests to `http://127.0.0.1:5283/<name>/...` go to `url`."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    name: str = Field(
        pattern=r"^[a-z0-9][a-z0-9-]{0,62}$",
        description="Its route: lowercase letters, digits and dashes (`llm-acme-com`), and none of Latet's own "
        "(`anthropic`, `openai`, `chatgpt`, `openrouter`, `gemini`, `bedrock`, `vertex`, `backend-api`).",
    )
    url: str = Field(
        description="The address requests go to, such as `https://llm.acme.com`: https outside your local network, "
        "no user, password or query in it."
    )
    agent: Literal["claude", "codex"] | None = Field(
        default=None, description="The agent whose settings Latet read it from; not set: written by you."
    )
    request_profile: Literal["standard", "azure-openai-1", "foundry-1"] = Field(
        default="standard",
        description="The requests Latet lets through to it: `standard` (the Anthropic and OpenAI APIs' own routes), "
        "`azure-openai-1` (Azure OpenAI, with its `api-version`) or `foundry-1` (Microsoft Foundry).",
    )

    @field_validator("name")
    @classmethod
    def _name(cls, name: str) -> str:
        if name in RESERVED_DESTINATIONS:
            raise ValueError(f"{name} is one of Latet's own routes: choose another name")
        return name

    @field_validator("url")
    @classmethod
    def _address(cls, url: str) -> str:
        if re.search(r"[\x00-\x20\x7f\\]", url):  # what readers of an address take apart differently
            raise ValueError("no spaces, control characters or backslashes in the address")
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("an https:// address, such as https://llm.acme.com")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("no user or password in the address: the agent sends its own key")
        if parsed.query or parsed.fragment:
            raise ValueError("no ?query or #fragment in the address")
        host = parsed.hostname.lower()
        if parsed.scheme != "https" and host not in _LOOPBACK and not _local_network(host):
            raise ValueError("a server outside your local network must be reached over https")
        return url.rstrip("/")


class RequestResource(BaseModel):
    """An exact identity-owned expected resource, never a selector, header-family grant or project setting."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    destination: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$", repr=False)
    url: str = Field(repr=False)
    role: Literal[
        "model",
        "project",
        "cache",
        "inference-profile",
        "api-version",
        "after_id",
        "before_id",
        "pageToken",
        "nextToken",
        "updateMask",
        "openai-organization",
        "openai-project",
        "x-session-id",
    ]
    value: str = Field(min_length=1, max_length=2048, repr=False)

    @field_validator("url")
    @classmethod
    def _address(cls, url: str) -> str:
        return Destination(name="resource", url=url).url

    @model_validator(mode="after")
    def _bounded(self) -> RequestResource:
        try:
            size = len(self.value.encode("utf-8"))
        except UnicodeError:
            raise ValueError("resource value must be valid UTF-8") from None
        cap = (
            32 if self.role == "api-version" else 2048 if self.role in {"pageToken", "nextToken", "updateMask"} else 256
        )
        if size > cap or any(ord(c) < 32 or ord(c) == 127 for c in self.value):
            raise ValueError("resource value exceeds its role's bound or contains a control character")
        return self


# An exception's bounds (the plan's finite budgets, D3): its lifetime in days, how many each identity and each project
# hold, how many components each names, and its owner's own words on it.
EXCEPTION_DAYS, EXCEPTION_DAYS_MOST = 30, 90
EXCEPTIONS_MOST, PROJECT_EXCEPTIONS_MOST, EXCEPTION_COMPONENTS_MOST = 128, 32, 64
EXCEPTION_DESCRIPTION_MOST = 200
EXCEPTION_APPROVER_MOST = 200  # a name as a server keeps one (``latet.server.identities.NAME_LENGTH``)
_HEADER_NAME = re.compile(r"[a-z0-9!#$%&'+.^_`|~-]{1,64}")  # a header's token, but no ``*``: never a wildcard
_QUERY_NAME = re.compile(r"[A-Za-z0-9._~-]{1,64}")
# What no exception can name: what Latet adds or takes away itself (framing, hop-by-hop, its own ``x-latet-`` headers).
_NEVER_NAMED = frozenset(
    {"host", "content-length", "transfer-encoding", "connection", "keep-alive", "upgrade", "te", "trailer"}
)


class ExceptionComponent(BaseModel):
    """One component of a request that an exception lets through, named exactly: a header, a query parameter or a
    member of the JSON body that no profile names. ``credential``: its value is the destination's own credential, sent
    as it came and never read (D4); ``checked``: its value passes Latet's final check, as a free-text header's does. A
    body member is named by an exact JSON pointer and the ``type`` of its value (``selector_grammar.py``), and is
    always checked."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    kind: Literal["header", "query", "body"] = Field(
        description="`header`, `query` (a query parameter) or `body` (a member of the request's JSON body)."
    )
    name: str = Field(
        description="Its exact name: a header's in lower case, a query parameter's as sent, a body member's JSON "
        "pointer (`/metadata_x/team`, `*` alone for any index of an array)."
    )
    role: Literal["credential", "checked"] = Field(
        default="checked",
        description="`credential` (the destination's own credential, never read) or `checked` (its value is checked "
        "for sensitive values before it leaves).",
    )
    type: Literal["string", "number", "boolean", "null"] | None = Field(
        default=None,
        description="A body member's alone: the type of the value it names, `string`, `number`, `boolean` or `null` "
        "(never an object or an array: what one holds is named member by member).",
    )

    @model_validator(mode="after")
    def _exact(self) -> ExceptionComponent:
        if self.kind == "body":
            if self.type is None or self.role != "checked":
                raise ValueError("a body member's exception names the type of its value, and its value is checked")
            try:
                BodySelector(self.name, self.type)
            except SelectorRefused as error:
                raise ValueError(str(error)) from None  # the rule it breaks, never the pointer
            return self
        if self.type is not None:
            raise ValueError("only a body member's exception names a type")
        grammar = _HEADER_NAME if self.kind == "header" else _QUERY_NAME
        if not grammar.fullmatch(self.name):
            raise ValueError(f"a {self.kind}'s exact name: at most 64 characters, no space or wildcard")
        if self.kind == "header" and (
            self.name in _NEVER_NAMED or self.name.startswith(("x-latet-", "proxy-", "sec-websocket-"))
        ):
            raise ValueError("a header Latet sets or removes itself cannot be named by an exception")
        return self


class RequestException(BaseModel):
    """An exact, visible exception to the refusal of what no profile names (D1, D4): the components it names, on one
    destination's one profile, for the identity or, through a trusted binding alone, one project. It is a loosening:
    it applies once you approve it, and lasts ``days`` (30 by default, 90 at most) from then, unless you make it
    ``permanent`` on purpose (D3). ``id``, ``granted``, ``revision`` and ``issuer`` are Latet's: it sets them as you
    approve it."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    id: str | None = Field(default=None, pattern=r"^x[0-9a-f]{10}$", description="Set by Latet as you approve it.")
    destination: str = Field(
        pattern=r"^[a-z0-9][a-z0-9-]{0,62}$", description="The route it applies to: a provider's or one of `upstreams`."
    )
    profile: str = Field(
        description="The request profile it applies to, as a refusal names it (`anthropic.messages.1`): one method, "
        "route and transport."
    )
    components: list[ExceptionComponent] = Field(
        min_length=1, max_length=EXCEPTION_COMPONENTS_MOST, description="What it lets through, each named exactly."
    )
    reason: Literal["destination-credential", "custom-header", "query-parameter", "other"] = Field(
        description="Why, by category: `destination-credential`, `custom-header`, `query-parameter` or `other`."
    )
    description: str | None = Field(
        default=None,
        max_length=EXCEPTION_DESCRIPTION_MOST,
        repr=False,
        description="Your own words on it, for you alone: never in a log or a server's audit.",
    )
    project: str | None = Field(
        default=None,
        description="A project's folder: it applies there alone, to requests whose project Latet trusts (a launch's "
        "key, the Claude Code plugin). Not set: to every request of yours.",
    )
    days: int = Field(
        default=EXCEPTION_DAYS,
        ge=1,
        le=EXCEPTION_DAYS_MOST,
        description=f"How long it lasts once approved: {EXCEPTION_DAYS} days by default, "
        f"{EXCEPTION_DAYS_MOST} at most.",
    )
    permanent: bool = Field(
        default=False,
        description="`true`: it never expires. Chosen on purpose, and approved as any loosening is; always shown as "
        "permanent.",
    )
    granted: datetime | None = Field(default=None, description="When you approved it: set by Latet.")
    revision: str | None = Field(
        default=None, description="The revision of the request profiles it was approved under: set by Latet."
    )
    body_revision: str | None = Field(
        default=None,
        description="With body components, the revision of the body declaration it was approved under: set by Latet.",
    )
    issuer: Literal["owner", "person", "administration", "security", "controllers"] | None = Field(
        default=None,
        description="Who approved it: `owner` (you, on your computer), `person` (you, on a server), "
        "`administration` (a server's administration, for an API key), `security` (your company's security team) or "
        "`controllers` (another of the people who control an API key), the last two with Latet Enterprise. Set by "
        "Latet.",
    )
    approver: str | None = Field(
        default=None,
        max_length=EXCEPTION_APPROVER_MOST,
        description="With `security` or `controllers`, the name of the person who approved it, as the company's "
        "record of approvals names them. Set by Latet.",
    )
    approver_id: str | None = Field(
        default=None,
        pattern=r"^u_[a-z2-7]{10}$",
        description="With `security` or `controllers`, the server's id of the person who approved it. Set by Latet.",
    )

    @field_validator("profile")
    @classmethod
    def _profile(cls, profile: str) -> str:
        from latet.gateway.profile_ids import admitted

        if not admitted(profile):  # one of the ids the built-in profiles produce, never a WebSocket's (F-2)
            raise ValueError("a request profile's id, as a refusal names it (anthropic.messages.1)")
        return profile

    @field_validator("project")
    @classmethod
    def _project(cls, folder: str | None) -> str | None:
        return canonical_folder(folder) if folder is not None else None

    @field_validator("description", "approver")
    @classmethod
    def _words(cls, text: str | None) -> str | None:
        if text is not None and any(ord(c) < 32 or ord(c) == 127 for c in text):
            raise ValueError("no control character in an exception's description or its approver's name")
        return text

    @model_validator(mode="after")
    def _whole(self) -> RequestException:
        if len({(c.kind, c.name) for c in self.components}) != len(self.components):
            raise ValueError("an exception names each component once")
        stamps = (self.id is None, self.granted is None, self.revision is None)
        if len(set(stamps)) != 1:
            raise ValueError("an exception's id, approval time and revision are Latet's, set as you approve it")
        named = (self.approver is not None, self.approver_id is not None)
        if any(named) and (not all(named) or self.id is None or self.issuer not in ("security", "controllers")):
            raise ValueError("who approved an exception is Latet's, set as the company's security team or an API key's "
                             "controllers approve it")  # fmt: skip
        if self.granted is not None and self.granted.tzinfo is None:
            raise ValueError("an exception's approval time is a time with its zone")
        return self

    @property
    def approved(self) -> bool:
        """Approved: stamped by Latet as you approved it (a pending or hand-written one grants nothing)."""
        return self.id is not None and self.granted is not None and self.revision is not None

    def expires(self) -> datetime | None:
        """When it stops: ``days`` after its approval; None for a permanent one, or one not approved."""
        if self.permanent or self.granted is None:
            return None
        return self.granted + timedelta(days=self.days)


class Config(BaseModel):
    model_config = _QUIET_ERRORS

    profile: Profile = Field(
        default=Profile.BALANCED, description="Protection profile: `balanced`, `max` or `secrets`."
    )
    port: int = Field(default=5283, description="Local port of the daemon (it listens on 127.0.0.1 only).")
    phone_regions: list[str] = Field(
        default_factory=lambda: ["IT", "US", "GB"],
        description="Countries whose phone numbers are recognised without an international prefix.",
    )
    id_regions: list[str] = Field(
        default_factory=lambda: list(DEFAULT_ID_REGIONS),
        description="Countries whose national ID and tax numbers are recognised (the `max` profile: all of "
        f"them): {', '.join(f'`{c}`' for c in ID_REGIONS)}. VAT numbers of 30 European countries are "
        "recognised whatever this says.",
    )
    pii: list[str] | None = Field(
        default=None,
        description="Personal-data types to detect; not set means the base types and the ID numbers of "
        "`id_regions`, and a list is used as it is.",
    )
    include_private_ips: bool | None = Field(
        default=None, description="Also mask private IP addresses (10.x, 192.168.x...); on in `max` by default."
    )
    disabled_secret_rules: list[str] = Field(
        default_factory=list, description="gitleaks rule ids to turn off, such as `generic-api-key`."
    )
    terms: list[TermConfig] = Field(default_factory=list, description="Your own values to always mask.")
    recognizers: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Your own recognizers: a pattern, check digits and keywords for each (see below). An "
        "entry with a mistake is turned off and reported, and kept as it is.",
    )
    allow_values: list[str] = Field(default_factory=list, description="Values never to mask (not sensitive).")
    allow_patterns: list[AllowPattern] = Field(
        default_factory=list, description="Regular expressions (RE2) of values never to mask."
    )
    policies: dict[str, Policy] = Field(
        default_factory=dict,
        description="Per type: `mask` (reversible surrogate), `redact` (one way, never restored) or `allow`.",
    )
    identity: IdentityConfig = Field(default_factory=IdentityConfig, description="This machine's identity.")
    capture_dir: Path | None = Field(
        default=None, description="Debugging only: write raw exchanges (credentials redacted) to this directory."
    )
    history: Literal["full", "metadata", "off"] = Field(
        default="full",
        description="What the dashboard keeps of each exchange: `full` (masked text and answers), "
        "`metadata` (counts, timings, flags; no text) or `off`.",
    )
    retention_days: int = Field(default=14, ge=1, le=365, description="Days the dashboard history is kept.")
    auto_mode_review: AutoModeReview = Field(
        default_factory=AutoModeReview,
        description="Claude Code's auto mode reviewer is sent your OS user name and the paths of your home and "
        "working directories, plus any host name or git author in your CLAUDE.md or in the action. A review "
        "that would carry a blocked detail is stopped, and auto mode cannot approve that action: Claude Code "
        "refuses it as if its reviewer were unavailable. `block` blocks every "
        "detail, `allow-identity` lets every detail through, and the keys below choose one by one. Secrets "
        "and personal data never reach the reviewer.",
    )
    ner: Literal["auto", "off"] = Field(
        default="auto",
        description="Local name and address detection: `auto` uses it once installed (`latet ner install`), "
        "`off` never does.",
    )
    ocr: Literal["auto", "off"] = Field(
        default="auto",
        description="The text in images: `auto` reads it once the models are installed (`latet ocr install`) "
        "and masks what it finds; `off` never does, and a request that carries an image is then refused, as it is "
        "while the models are not installed.",
    )
    data: Literal["normal", "strict"] | None = Field(
        default=None,
        description="`strict` masks every value of tool outputs that are tables (psql, CSV, TSV, markdown, HTML, "
        "a browser's snapshot), JSON or `key=value`, column and key names aside; fields set `mask: false` stay in "
        "clear. Outputs of tools that read files are left alone unless `data_files` names the file, and so are web "
        "search results and pages (public content, not your data) unless `data_tools` names their tool or "
        "`data_hosts` their address. Not set: the profile decides, `strict` with `max` and `normal` with the others.",
    )
    data_tools: list[str] = Field(
        default_factory=list,
        description="The tools and MCP servers strict data mode covers (`*` patterns, such as `mcp__postgres__*`); "
        "empty: every tool but those that read files.",
    )
    data_files: DataPatterns = Field(
        default_factory=list,
        description="The files strict data mode covers when a tool reads them: path patterns such as `*.json`, "
        "`**/*.csv`, `exports/**` or `.env*` (`*` for any characters, in any case; a pattern without a slash names a "
        "file by its name). Each value is found by the file's format: JSON, tables, `.env` and properties, YAML. A "
        "markdown file only when a pattern names markdown (`*.md`), and then only its tables. A file named is data "
        "whether strict data mode is on or off.",
    )
    data_hosts: DataPatterns = Field(
        default_factory=list,
        description="The web addresses strict data mode covers when a web tool fetches them: host patterns such as "
        "`api.internal.example.com` or `*.salesforce.com`. An address named is data whether strict data mode is on or "
        "off.",
    )
    fields: list[FieldRule] = Field(
        default_factory=list, description="Rules for the values of single fields of tables, JSON and `key=value`."
    )
    dump_guard: int | None = Field(
        default=None,
        ge=0,
        description="Withhold a tool output that holds more personal values (e-mails, phone numbers, names, ID "
        "numbers...) than this: the model is told why instead. Not set or 0: never.",
    )
    leftovers: Literal["report", "hold"] = Field(
        default="report",
        description="An agent's answer where a fake may be left (a value the model wrote otherwise, which Latet could "
        "not restore for sure): `report` passes it on and marks it in the dashboard; `hold` also stops, before it "
        "runs, a tool call with one or whose check could not run, and an answer, or the rest of one, that Latet could "
        "not read to check; the agent shows why. Text that Latet could read and that is no tool call always goes on.",
    )
    images: ImagesSetting = Field(
        default="allow",
        description="`allow` sends images with their text read and masked by the text recognition models "
        "(`latet ocr install`): without them, or with `ocr: off`, a request that carries an image is refused. `mask` "
        "sends only images whose text was read and masked; `block` sends no images. Documents, audio and remote "
        "media are refused under each. The max profile sends no images either, unless this says `mask`.",
    )
    unknown_members: UnknownMembers = Field(
        default="ask",
        description="A field of a request that no request profile names yet, such as one a new release of an agent "
        "adds, or a new value: `check` reads it whole and sends it as it came when nothing in it would be masked and "
        "it names no file, address, stored conversation or model, and refuses the request otherwise; `ask` stops the "
        "request until you approve what is new in the dashboard (a new model waits under `check` too); `refuse` "
        "refuses the request, as Latet did before 0.15.0, a field of text alone on Claude Code, Bedrock and Vertex "
        "included. A move towards `check` (`refuse` to `ask`, either to `check`) waits for your approval.",
    )
    llm_review: LlmReview = Field(
        default_factory=LlmReview,
        description="The local reviewer: a language model on your own server that reads what the detectors left in "
        "clear (see below).",
    )
    live_review: LiveReview = Field(
        default_factory=LiveReview,
        description="The Live Reviewer: every new text waits for your approval in the dashboard (see below).",
    )
    projects: list[ProjectEntry] = Field(
        default_factory=list,
        description="Your own settings for single projects, on top of these and of the project's `latet.yaml` "
        "(see below).",
    )
    upstreams: list[Destination] = Field(
        default_factory=list,
        description="Where agents' requests go after Latet, besides Anthropic, OpenAI and OpenRouter: your "
        "company's gateway, Azure OpenAI, Microsoft Foundry. `latet claude`, `latet codex` and `global-install` "
        "add the ones they read from your agents' settings (see below).",
    )
    request_resources: list[RequestResource] = Field(
        default_factory=list,
        max_length=128,
        repr=False,
        description="Exact values a request may name at a destination besides what Latet knows by its form: a model "
        "id outside the providers' documented ones, a Bedrock ARN, a Vertex project, an `api-version`. Each names "
        "its destination, its address, its role and its value; at most 128.",
    )

    request_exceptions: list[RequestException] = Field(
        default_factory=list,
        max_length=EXCEPTIONS_MOST,
        repr=False,
        description="Exact exceptions to the refusal of what no request profile names: a destination's own "
        "credential header, a header you set for an agent, a query parameter. Each is a loosening that applies once "
        f"approved, and lasts {EXCEPTION_DAYS} days ({EXCEPTION_DAYS_MOST} at most) unless made permanent on purpose; "
        f"at most {EXCEPTIONS_MOST}, {PROJECT_EXCEPTIONS_MOST} for one project. Never in a project's `latet.yaml`.",
    )
    # Settings that do not hold it were written by a release before 0.16.0, whose default for `unknown_members` was
    # `check`: each such record moves as it is read (``protection.move_to_ask``), and the move writes 1 here. A file
    # written outside Latet that wants `check` says so with it (design section 8; Ruling R43).
    settings_revision: int = Field(
        default=0,
        ge=0,
        le=1,
        description="Written by Latet: the revision of this file's format. A config.yaml written outside Latet that "
        "sets `unknown_members: check` also sets `settings_revision: 1` (without it, `check` is read as `ask`).",
    )

    @field_validator("request_exceptions")
    @classmethod
    def _exceptions_bounded(cls, rows: list[RequestException]) -> list[RequestException]:
        ids = [row.id for row in rows if row.id is not None]
        if len(set(ids)) != len(ids):
            raise ValueError("two exceptions have the same id")
        projects: dict[str, int] = {}
        for row in rows:
            if row.project is not None:
                key = row.project.replace("\\", "/").casefold()
                projects[key] = projects.get(key, 0) + 1
        if any(count > PROJECT_EXCEPTIONS_MOST for count in projects.values()):
            raise ValueError(f"at most {PROJECT_EXCEPTIONS_MOST} exceptions for one project")
        return rows

    @field_validator("request_resources")
    @classmethod
    def _resource_duplicates(cls, rows: list[RequestResource]) -> list[RequestResource]:
        keys = {(row.destination, row.url, row.role, row.value) for row in rows}
        if len(keys) != len(rows):
            raise ValueError("duplicate resource expectations")
        return rows

    @field_validator("id_regions")
    @classmethod
    def _regions(cls, regions: list[str]) -> list[str]:
        return _known_regions(regions)

    @field_validator("upstreams")
    @classmethod
    def _one_name_each(cls, destinations: list[Destination]) -> list[Destination]:
        names = [d.name for d in destinations]
        twice = [n for n, name in enumerate(names, 1) if names.count(name) > 1]
        if twice:
            raise ValueError(f"{_entries(twice)} have the same name: each destination needs its own")
        return destinations

    def __eq__(self, other: object) -> bool:
        """The same settings, whatever the revision of the record each was read from or is to be written to
        (``settings_revision``, which names the format they are kept in and no setting): settings built here, at
        revision 0, are those read back moved at revision 1, as ``runtime.digest`` names them."""
        if isinstance(other, Config) and other.settings_revision != self.settings_revision:
            other = other.model_copy(update={"settings_revision": self.settings_revision})
        return super().__eq__(other)

    # The terms a company locks (Latet Enterprise, locked rules), which the settings in use carry to the build: a
    # detector of their own finds them, no value or pattern of yours lets one through, and nothing you leave in clear
    # around one leaves it in clear (``Masker.mask``). Not a setting: set by the floor's raise, never in the dump, kept
    # by a copy (``model_copy``, so a project's rules have them too).
    _locked_terms: list[TermConfig] = PrivateAttr(default_factory=list)

    @property
    def locked_terms(self) -> list[TermConfig]:
        return self._locked_terms

    def lock_terms(self, terms: Iterable[TermConfig]) -> None:
        self._locked_terms = list(terms)

    # With only a company's exceptions counting (Latet Enterprise, `exceptions: company`): every span of yours left in
    # clear (a term's of a type let through, a recognizer's, your identity's, and their repeats) is cut around what the
    # masking masks without them (``Masker._carved``), so that it leaves in clear nothing masked without it, and a term
    # typed EMAIL still brings its domain along. Not a setting, as ``_locked_terms``.
    _carved: bool = PrivateAttr(default=False)

    @property
    def carves_terms(self) -> bool:
        return self._carved

    def carve_terms(self) -> None:
        self._carved = True

    # The names of your field rules that may name a field your company types EMAIL first (Latet Enterprise, locked
    # rules: ``_Raise._addressed``), in any folder: an address one of them finds brings its domain along, masked
    # wherever else it appears, as an address of a field typed EMAIL does (``Masker._repeats``), its type, its policy
    # and its fake staying yours. Not a setting, as ``_locked_terms``.
    _addressed: frozenset[str] = PrivateAttr(default_factory=frozenset)

    # Your company's field rules that mask, in order, where one of them is typed EMAIL (Latet Enterprise, locked rules:
    # ``_raised``): a field the first of them that names it types EMAIL is one whose addresses bring their domains
    # along, whichever rule of yours or of a repository file takes it (``FieldDetector``). Not a setting, as
    # ``_locked_terms``.
    _company_fields: tuple[FieldRule, ...] = PrivateAttr(default_factory=tuple)

    @property
    def addressed_fields(self) -> frozenset[str]:
        return self._addressed

    @property
    def company_fields(self) -> tuple[FieldRule, ...]:
        return self._company_fields

    def address_fields(self, names: Iterable[str]) -> None:
        self._addressed = frozenset(names)

    def know_company_fields(self, rules: Iterable[FieldRule]) -> None:
        self._company_fields = tuple(rules)

    def data_mode(self) -> Literal["normal", "strict"]:
        """Strict data mode as it applies: `data` when set, else the profile's (`strict` with `max`)."""
        if self.data is not None:
            return self.data
        return "strict" if self.profile == Profile.MAX else "normal"


def config_dir() -> Path:
    return Path(platformdirs.user_config_dir(APP, appauthor=False, roaming=True))


def data_dir() -> Path:
    return Path(os.environ.get("LATET_DATA_DIR") or platformdirs.user_data_dir(APP, appauthor=False))


def config_path() -> Path:
    return Path(os.environ.get("LATET_CONFIG") or (config_dir() / "config.yaml"))


def in_container() -> bool:
    """Running in the Latet container image (``LATET_CONTAINER=1``)."""
    return os.environ.get("LATET_CONTAINER") == "1"


class ConfigError(ValueError):
    """Settings read from a file that are not valid YAML or not valid settings. Its words say where, never what is
    written there (a term, your identity, a value you let through): a log, a reload's answer or a traceback carries
    them."""


_PROBLEMS_SHOWN = 10  # what is wrong with settings that a refusal names at most


@functools.cache
def _field_names() -> frozenset[str]:
    """The name of every field of the settings, at any depth: what a place shows. Any other name in a place is a key
    the settings were given (a mapping's, or one no field has), which may be anything: it is shown as ``*``."""
    schema = Config.model_json_schema()
    found = set(schema.get("properties", {}))
    for model in schema.get("$defs", {}).values():
        found |= set(model.get("properties", {}))
    return frozenset(found)


def place_of(loc: Sequence[int | str]) -> str:
    """Where in the settings an error is: ``retention_days``, ``upstreams.1.url``, ``policies.*``."""
    return ".".join(str(p) if isinstance(p, int) or p in _field_names() else "*" for p in loc) or "(the settings)"


def problems_of(exc: ValidationError) -> list[str]:
    """What is wrong with settings, each by its place and pydantic's words for it, which quote nothing they were given
    (``_QUIET_ERRORS``): ``_PROBLEMS_SHOWN`` at most, and how many more."""
    errors = exc.errors(include_url=False, include_context=False, include_input=False)
    said = [f"{place_of(error['loc'])}: {error['msg'].removeprefix('Value error, ')}" for error in errors]
    more = [f"and {len(said) - _PROBLEMS_SHOWN} more"] if len(said) > _PROBLEMS_SHOWN else []
    return said[:_PROBLEMS_SHOWN] + more


def _compiled_or_left_out(holder: dict[str, Any]) -> list[int]:
    """The allow patterns of ``holder`` RE2 cannot compile, taken out of it (where it stands, in place), by their places
    from 1. One that is not text is left for pydantic to refuse."""
    patterns = holder.get("allow_patterns")
    if not isinstance(patterns, list):
        return []
    kept: list[Any] = []
    broken: list[int] = []
    for place, pattern in enumerate(patterns, 1):
        try:
            if isinstance(pattern, str):
                _compiles(pattern)
        except ValueError:
            broken.append(place)
            continue
        kept.append(pattern)
    if broken:
        holder["allow_patterns"] = kept
    return broken


def _too_long_left_out(holder: dict[str, Any]) -> list[int]:
    """The terms of ``holder`` longer than a term holds (``TERM_LONGEST``), taken out of it (where it stands, in place),
    by their places from 1. One that is not a term is left for pydantic to refuse."""
    terms = holder.get("terms")
    if not isinstance(terms, list):
        return []
    kept: list[Any] = []
    long: list[int] = []
    for place, term in enumerate(terms, 1):
        value = term.get("value") if isinstance(term, dict) else term
        if isinstance(value, str) and len(value) > TERM_LONGEST:
            long.append(place)
            continue
        kept.append(term)
    if long:
        holder["terms"] = kept
    return long


def left_out(data: Any) -> list[str]:
    """What settings read from a file (config.yaml, the settings you approved) hold that cannot apply, taken out of
    ``data`` before it is read as settings, each said by its place: an allow pattern RE2 cannot compile (the safe side:
    more is masked), ``allow_patterns entry 2 is not a valid RE2 pattern and is left out``; a term longer than a term
    holds, which could leave no rule built at all (said, as less is masked: never silently), ``projects entry 1, terms
    entry 1 holds more than 8192 characters and is left out``; a project's ``unknown_members: check``, which a project
    cannot set (only ``ask`` or ``refuse``): the project follows your own value, and an ``ask`` or a ``refuse`` it was
    written over is taken away, which waits for your approval as any loosening written in config.yaml does. A file
    edited by hand still loads; whatever saves settings refuses all three (``AllowPattern``, ``term_errors``,
    ``ProjectSettings.unknown_members``)."""
    if not isinstance(data, dict):
        return []

    def said(holder: dict[str, Any], where: str) -> list[str]:
        out = [f"{where}allow_patterns entry {n} is not a valid RE2 pattern and is left out"
               for n in _compiled_or_left_out(holder)]  # fmt: skip
        out += [f"{where}terms entry {n} holds more than {TERM_LONGEST} characters and is left out"
                for n in _too_long_left_out(holder)]  # fmt: skip
        return out

    notices = said(data, "")
    projects = data.get("projects")
    for index, entry in enumerate(projects if isinstance(projects, list) else [], 1):
        if isinstance(entry, dict):
            notices += said(entry, f"projects entry {index}, ")
            if entry.get("unknown_members") == "check":  # a project may only tighten: it follows your own value
                del entry["unknown_members"]
                notices.append(f"projects entry {index}, unknown_members `check` is left out: a project may only set "
                               "`ask` or `refuse`")  # fmt: skip
    return notices


def settings_from(data: Any, what: str) -> Config:
    """``data`` as settings, read from ``what`` (a file's path). Raises ``ConfigError`` naming each place that is wrong,
    raised once pydantic's error is handled, so that no traceback shows that error with it."""
    problems: list[str] = []
    try:
        return Config.model_validate(data)
    except ValidationError as exc:
        problems = problems_of(exc)
    raise ConfigError(f"{what} is not valid settings: {'; '.join(problems)}")


def read_as_0_16(data: Any) -> Any:
    """Settings as kept (config.yaml's, the settings approved last), as 0.16.0 reads them: a record a release before it
    wrote moved to `ask` (``protection.move_to_ask``), nothing written; nothing (an empty file) as such a record.
    Anything else that is no record of settings is left for the settings to refuse."""
    from latet.protection import move_to_ask  # here: protection reads this module's settings

    data = data or {}
    return (move_to_ask(data) or data) if isinstance(data, dict) else data


def load_config(path: Path | None = None, notices: list[str] | None = None) -> Config:
    """The settings in ``path`` (None: config.yaml), read as 0.16.0 reads them (``read_as_0_16``: a file of a release
    before it, `unknown_members` moved to `ask`, which the start writes). An allow pattern RE2 cannot compile, a term
    longer than a term holds and a project's ``unknown_members: check`` are left out, each with a notice that names its
    place, in the log and in ``notices`` when it is given (``left_out``). Raises ``ConfigError`` (a ``ValueError``) for
    a file that is not valid YAML or not valid settings, in words that say where and never what is written there, and
    ``OSError`` for one that cannot be read."""
    path = path or config_path()
    data = None
    if path.exists():
        text = ""
        try:
            text = path.read_text("utf-8")
            data = load_yaml(text)
        except NOT_YAML as exc:
            # Where, never what: PyYAML's message quotes the line, which can be a term, your identity or a value you
            # let through, and a log, a reload's answer or a traceback would carry it. `from None`: not chained either.
            raise ConfigError(f"{path} is not valid YAML{yaml_mistake(exc, text)}") from None
    for notice in left_out(data):
        log.warning("%s: %s", path.name, notice)
        if notices is not None:
            notices.append(notice)
    config = settings_from(read_as_0_16(data), str(path))
    # The container is given its port from outside, so that it and the published port agree.
    if port := os.environ.get("LATET_PORT"):
        config.port = int(port)
    return config


def upstreams_document(config: Config) -> list[dict[str, Any]]:
    """Your destinations as a file keeps them: a destination's ``request_profile`` only when one was chosen, never the
    default ``standard``, which Latet 0.10, whose destinations take no field it does not know, would refuse: settings
    0.11 saved still load after a rollback to 0.10 in the common case."""
    return [
        d.model_dump(
            mode="json", exclude_none=True, exclude={"request_profile"} if d.request_profile == "standard" else None
        )
        for d in config.upstreams
    ]


def save_config(config: Config, path: Path | None = None) -> Path:
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = config.model_dump(mode="json", exclude_none=True)
    if config.upstreams:  # a destination's request profile only when one was chosen: 0.10 refuses the field (I-4)
        data["upstreams"] = upstreams_document(config)
    # Your settings for each project: only what they set, so the file reads like what you wrote.
    data["projects"] = [
        {"path": e.path, **e.model_dump(mode="json", exclude_defaults=True, exclude={"path"})} for e in config.projects
    ]
    if not data["projects"]:
        del data["projects"]
    write_settings_file(path, data)
    return path


def write_settings_file(path: Path, data: dict[str, Any]) -> None:
    """``data``, settings as a file keeps them, written to ``path`` (config.yaml) as Latet writes it."""
    # Editors that read this line (VS Code's YAML extension, for one) complete and check the file.
    header = f"# yaml-language-server: $schema={SCHEMA_URL}\n"
    write_atomic(path, header + yaml.safe_dump(data, sort_keys=False, allow_unicode=True))


def _git(key: str) -> str | None:
    try:
        out = subprocess.run(  # noqa: S603 - fixed argv, no shell
            ["git", "config", "--global", "--get", key],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    value = out.stdout.strip()
    return value or None


def os_user_name() -> str | None:
    """The login name, from the operating system.

    Never from `USERNAME` / `USER`: a process can set those, and Claude Code's sessions carry the
    user name's surrogate there with ``auto_mode_review.user_name: surrogate``.
    """
    if sys.platform == "win32":
        with contextlib.suppress(OSError):
            return os.getlogin()  # GetUserNameW
        return None
    else:
        import pwd

        with contextlib.suppress(KeyError, OSError):
            return pwd.getpwuid(os.getuid()).pw_name
        return None


def _country_of(locale_name: str) -> str | None:
    """``it_IT.UTF-8``, ``de-DE``, ``en_IT@currency=EUR`` → the country code."""
    m = re.match(r"^[A-Za-z]{2,3}[_-]([A-Za-z]{2})(?![A-Za-z])", locale_name.strip())
    return m.group(1).upper() if m else None


def system_country() -> str | None:
    """The country this machine is set to: the Windows location, the macOS region, or the locale."""
    if sys.platform == "win32":
        with contextlib.suppress(Exception):
            import ctypes

            kernel32 = ctypes.windll.kernel32
            buffer = ctypes.create_unicode_buffer(85)
            geo = kernel32.GetUserGeoID(16)  # GEOCLASS_NATION
            if geo != -1 and kernel32.GetGeoInfoW(geo, 4, buffer, len(buffer), 0):  # GEO_ISO2
                return buffer.value.upper() or None
            if kernel32.GetUserDefaultLocaleName(buffer, len(buffer)):
                return _country_of(buffer.value)
    elif sys.platform == "darwin":
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            out = subprocess.run(
                ["defaults", "read", "-g", "AppleLocale"],  # noqa: S607
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if country := _country_of(out.stdout):
                return country
    for name in ("LC_ALL", "LC_ADDRESS", "LANG"):
        if (value := os.environ.get(name)) and (country := _country_of(value)):
            return country
    return None


def _home() -> Path:
    if sys.platform != "win32":
        import pwd

        with contextlib.suppress(KeyError, OSError):
            return Path(pwd.getpwuid(os.getuid()).pw_dir)
    return Path.home()


def detect_identity() -> IdentityConfig:
    """This machine's identity: OS user, host name and git author (masked by default)."""
    # The login name and the user folder can differ (Windows: user "jdoe", folder C:\Users\john).
    candidates = [os_user_name(), _home().name]
    usernames = list(dict.fromkeys(c for c in candidates if c and len(c) >= 2))
    emails = [e for e in [_git("user.email")] if e]
    return IdentityConfig(
        usernames=usernames,
        hostname=socket.gethostname() or None,
        full_name=_git("user.name"),
        emails=emails,
    )
