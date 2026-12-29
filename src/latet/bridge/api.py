"""The local engine bridge for the Claude Code plugin (client mode).

Every route needs the bridge token (``x-latet-token``) and refuses browser requests; in an identity's space on a Latet
server, the server checks the identity's own token and says whose request it is. Masking and restoring are scoped to
the Claude Code session the plugin names: a surrogate is only restored in the session that was shown it.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging
import re
import secrets
import time
from collections.abc import Awaitable, Callable, Coroutine, Iterator
from dataclasses import dataclass, field
from functools import partial
from itertools import chain
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.types import Message, Receive, Scope, Send

from latet import __version__
from latet.bridge.launch_controls import LocalLaunchControls
from latet.bridge.review import inline_review
from latet.engine import json_numbers, wellformed
from latet.engine.guard import Place
from latet.engine.json_numbers import plain
from latet.engine.masker import MaskReport
from latet.engine.pipeline import LRU, Session
from latet.engine.rehydrate import Restored, restore_checked
from latet.engine.response_guard import safe_text
from latet.engine.types import SlotKind
from latet.engine.vault import MarkFailed, MaskingError
from latet.engine.verifier import VerifyResult
from latet.gateway import local_launch, outbound, request_policy
from latet.gateway.approvals import HOLD, Batch, Decision
from latet.gateway.aws import AwsCredentialStore
from latet.gateway.body_coverage import PROTECTED_LAUNCH, declared_string_safe
from latet.gateway.launch_ingress import flat_launch_json, valid_launch_scope
from latet.gateway.launch_keys import HeldLaunch, LaunchControls, LaunchPrepare, LaunchRefused, LocalLaunchKeys
from latet.gateway.mediate import LiveItem, Masked, Mediator, ReviewItem, fakes_in
from latet.gateway.outcome import TOOL_INPUT_PATH, Observation, ObservedText, observed
from latet.gateway.recorder import Outcome, Recorder
from latet.gateway.request_audit import RequestAudit, emit_advisory
from latet.gateway.sigv4 import AwsCredentials
from latet.gateway.stopping import app_stopping
from latet.integrations.routes import check_claude_route
from latet.logline import Paced, described
from latet.protocols.base import ImageRef, bounded_source
from latet.protocols.rewrite import (
    Checked,
    Guard,
    NumbersBack,
    given_back,
    held_reasons,
    leftover_counts,
    marking,
    tool_restored,
)
from latet.vision.masking import WITHHELD, ImageWork

if TYPE_CHECKING:
    from latet.gateway.app import OnServer
    from latet.server.plugin_bindings import PluginBindings

log = logging.getLogger(__name__)

_KINDS = {k.value: k for k in SlotKind}
_MAX_BODY = 32 * 1024 * 1024
SESSION_BEAT = 15.0  # seconds between the newlines a held session's connection gets while its credentials last
# How a call's answer is given to the queue that hands it to the plugin: tried this many times, this many seconds apart
# (a store that did not answer once), so that the plugin's poll gets its answer.
GIVE_TRIES = 3
GIVE_PAUSE = 0.5


# What a plugin call is answered when a store does not answer: the plugin tries again.
STORE_UNAVAILABLE = "Latet's store did not answer: try again in a moment"
# A plugin call refused because Latet's settings were being applied as it came or as it was answered (``mask``,
# ``outbound``, ``approvals/wait``), or could not be put back: nothing of it is read under settings half applied, nor
# given (minors after 0.11, item 23's second fix round, R3).
SETTINGS_CHANGED = "Latet's settings changed while this call was answered: send it again"


class _ProtectedRequest(ValueError):
    pass


def _protected_request() -> JSONResponse:
    return JSONResponse({"error": PROTECTED_LAUNCH}, status_code=400)


def _screen_text(value: Any, *, json_mode: bool = False) -> None:
    if isinstance(value, str) and not (declared_string_safe(value) if json_mode else safe_text(value)):
        raise _ProtectedRequest(PROTECTED_LAUNCH)


# A tool input's number as the plugin's hook writes it (``String(value)`` in JavaScript, ``numberLeaves`` in
# hooks/walk.ts): its sign, its digits, its decimals and its exponent.
_JSON_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")
# The most numbers of one tool input checked (``Bridge._number_leaves``): past them one block `not-checked` stands for
# the rest (reported under "report", held under "hold"), so that the check of a large numeric input (a vector, a data
# array) has a ceiling below the hook's timeout (final review, agent I2).
NUMBERS_CHECKED = 10_000


def _screen_session(data: dict[str, Any]) -> None:
    for name in ("session", "cwd"):
        _screen_text(data.get(name))


def _screen_echo(value: Any) -> None:
    # Rehydrate passes through non-text item values in its response. Screen
    # that exact echo under the bridge's existing parsed-body ownership.
    stack: list[Iterator[Any]] = [iter((value,))]
    while stack:
        try:
            item = next(stack[-1])
        except StopIteration:
            stack.pop()
            continue
        if isinstance(item, dict):
            stack.append(chain.from_iterable(item.items()))
        elif isinstance(item, list):
            stack.append(iter(item))
        else:
            _screen_text(item)


def _kind(value: Any) -> SlotKind:
    return _KINDS.get(str(value), SlotKind.OTHER)


def numbers_back(data: dict[str, Any]) -> bool:
    """Whether the hook says that the tool calls of the session's answers put numbers back (``numbers_back``, in each
    ``mask`` and ``rehydrate`` call; design section 4, "Who asks"): ``true`` alone says yes. Its silence says no: an
    older hook, which an open Claude Code session keeps after an update, puts no number back."""
    return data.get("numbers_back") is True


# The output of a command you run with ! in Claude Code (bash mode), as it puts it in the conversation.
_COMMAND_OUTPUT = re.compile(r"\s*<bash-(?:stdout|stderr)>")


def _object(raw: bytes, session_fields: bool = False) -> dict[str, Any] | None:
    """A plugin call's body as an object, or None when it is not one (in the bridge's thread)."""
    try:
        data = wellformed.loads(raw or b"{}")
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    if session_fields:
        _screen_session(data)
    return data


def a_store_not_answering(error: BaseException) -> bool:
    """Whether ``error`` is a store that did not answer, in time or at all: a server's Valkey (redis-py's connection
    and timeout errors, a full pool among them) or PostgreSQL (psycopg's operational errors, its pool's timeout), or a
    connection that timed out or broke; what the plugin's bridge and the applications API answer 503. Their drivers are
    a server's alone: looked for only when they are there. And the marks of values given back that a store could not
    write (``MarkFailed``): the plugin denies the call, nothing of its values restored."""
    kinds: list[type[BaseException]] = [TimeoutError, ConnectionError, MarkFailed]
    with contextlib.suppress(ImportError):
        from redis.exceptions import ConnectionError as ValkeyGone
        from redis.exceptions import TimeoutError as ValkeyTimeout

        kinds += [ValkeyGone, ValkeyTimeout]
    with contextlib.suppress(ImportError):
        from psycopg import OperationalError

        kinds.append(OperationalError)
    return isinstance(error, tuple(kinds))


def _session_key(session: Any) -> str:
    return f"cc:{session}" if isinstance(session, str) and session else "cc:unknown"


# The base URL Claude Code sends to while each cloud's switch is on (``routes._route_problem``'s order), and the name of
# the cloud's own address, where none is set.
_CLOUD_BASES = (
    ("CLAUDE_CODE_USE_BEDROCK", "ANTHROPIC_BEDROCK_BASE_URL", "bedrock"),
    ("CLAUDE_CODE_USE_VERTEX", "ANTHROPIC_VERTEX_BASE_URL", "vertex"),
    ("CLAUDE_CODE_USE_FOUNDRY", "ANTHROPIC_FOUNDRY_BASE_URL", "foundry"),
)
# The provider of a computer's plugin session this daemon read no route check of (it started since): a name no base URL
# gives. The session's records under it are this daemon's, each made for the provider of its last route check, since
# Claude Code changes its base URL only at a start or a resume, which this daemon checks and names. Nothing leaves in
# clear for it in any case: a route check lets a session go on only with a model on this computer or Latet's own
# address, whose gateway checks Claude Code's requests itself by each route's provider (``Mediator``'s VERIFY mode, its
# ``gw|`` records, ``provider_name``). A Latet server names every session by its own host (``server_upstream``).
UNKNOWN_PROVIDER = "plugin:"


def plugin_upstream(facts: dict[str, Any]) -> str:
    """The provider a plugin's session sends to, as its route check's facts say (Claude Code's variables): the host of
    the base URL Claude Code uses, ``plugin:<host>`` (its port too; never its path, its query or a user), the cloud's
    own address by its name where its switch is on and no base URL is set (``plugin:bedrock``), Anthropic's where none
    is (``plugin:anthropic``). What the record of what the conversation sent names (``Verifier.sent``): a session
    resumed with another base URL is another provider. An address that cannot be read is no provider's
    (``UNKNOWN_PROVIDER``)."""
    given = facts.get("env")
    given = given if isinstance(given, dict) else {}
    env = {k: v for k, v in given.items() if isinstance(k, str) and isinstance(v, str)}
    url, default = env.get("ANTHROPIC_BASE_URL"), "anthropic"
    for switch, variable, cloud in _CLOUD_BASES:
        if env.get(switch, "").strip().lower() in ("1", "true", "yes", "on"):
            url, default = env.get(variable), cloud
            break
    if not url:
        return f"plugin:{default}"
    host = _named_host(url)
    return f"plugin:{host}" if host else UNKNOWN_PROVIDER


def server_upstream(url: str) -> str:
    """The provider of every plugin session of a space on a Latet server whose address is ``url``: its host,
    ``plugin:<host>``, the only one the server's route check lets a session send to (``check_claude_route``'s
    ``server_origin``). Worked out from the server's address alone, it is the same whatever instance of the server read
    the session's route check, or answers its calls, and the record they share names one provider."""
    host = _named_host(url)
    return f"plugin:{host}" if host else UNKNOWN_PROVIDER


def _named_host(url: str) -> str | None:
    """The host of an address, its port too (an IPv6 host in brackets), never its path, its query or a user; None for
    one that cannot be read."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        return None
    if not host:
        return None
    host = f"[{host}]" if ":" in host else host
    return f"{host}:{port}" if port else host


def _launch_marked(data: dict[str, Any]) -> bool:
    """Whether a plugin's call names a launch by its id (32 hex digits)."""
    launch_id = data.get("launch_id")
    return type(launch_id) is str and re.fullmatch(r"[0-9a-f]{32}", launch_id) is not None


def _observation(session_id: Any, path: str, seen: Observation) -> Outcome:
    """What the plugin's bridge read of a request it stopped (``seen``), as the dashboard records it: an exchange of
    Claude Code's plugin, never sent, which holds an observation and no arena (``Outcome.observed``), so that nothing of
    it can be decided or sent."""
    session = session_id if isinstance(session_id, str) else ""
    headers = {"user-agent": "claude-cli/plugin", "x-claude-code-session-id": session}
    return Outcome(headers, "anthropic", path, "plugin", time.time(), observed=seen)


def held_input_words(reasons: list[str]) -> str:
    """The words a tool input the plugin's hook denied under the rule "hold" is recorded with, as the hook tells them
    (``heldWords`` in ``register.ts``, which names the tool the daemon is not told): a call not run (Ruling P2-32)."""
    return (
        f"Latet held this tool call: a fake may be left in its input ({', '.join(reasons)}). It was not run (the rule "
        "leftovers: hold); the call is in Latet's dashboard."
    )


# Why a request is stopped when its values in clear come from the conversation as Claude Code had it.
HISTORY_REASON = (
    "stopped by the Claude Code plugin: this conversation already held values in clear before Latet "
    "checked it (it began before Latet was on, or was resumed from then or with another base URL), and "
    "every request sends that history again. Start a new conversation (/clear): from there everything is "
    "masked as it comes in"
)


class _AwsHold(Response):
    """An AWS session held for as long as its request stays open (``Bridge.hold_aws_session``): a newline now, and one
    every ``SESSION_BEAT`` seconds while its credentials last. It watches its connection itself, as ``_LaunchHold``
    does: ``receive`` says ``http.disconnect`` once the client is gone, whatever version of ASGI the server says it
    speaks (Starlette's ``StreamingResponse`` listens for it only below 2.4, and a server may take a send to a client
    gone without a word). Its answer ends when the credentials do, when the client leaves, or when the app is stopping
    (``latet.gateway.stopping``); the session is dropped then, and retained when only its server space ends it
    (``Space.end_long`` cancels it, and closes what it was sending), or when the app that stops is a server's instance
    (``shared``: its sessions live in Valkey, and the instance the agent's requests reach next signs with it)."""

    def __init__(self, aws: AwsCredentialStore, session: str, *, shared: bool = False) -> None:
        super().__init__(media_type="text/plain")
        self.raw_headers = [(b"content-type", b"text/plain; charset=utf-8")]  # no length: it is sent as it goes
        self.aws, self.session, self.shared = aws, session, shared

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        tasks: list[asyncio.Task[Any]] = []
        left = False  # ended by the app's stop alone, its client staying

        async def sent(message: Message) -> bool:
            """Whether ``message`` went: a send to a client gone fails (an OSError, under ASGI 2.4), and it left."""
            try:
                await send(message)
            except OSError:
                return False
            return True

        try:
            if not await sent({"type": "http.response.start", "status": 200, "headers": self.raw_headers}):
                return

            async def beats() -> None:
                while self.aws.has_session(self.session):  # a failure of its store is no client leaving: it goes out
                    if not await sent({"type": "http.response.body", "body": b"\n", "more_body": True}):
                        return
                    await asyncio.sleep(SESSION_BEAT)

            async def gone() -> None:
                while (await receive())["type"] != "http.disconnect":
                    pass

            tasks = [asyncio.create_task(beats()), asyncio.create_task(gone())]
            if (stopping := app_stopping(scope)) is not None:
                tasks.append(asyncio.create_task(_until_stopping(stopping)))
            await _first_done(tasks)
            left = len(tasks) > 2 and tasks[2].done() and not tasks[0].done() and not tasks[1].done()
            await _settled(tasks)
            if not tasks[0].cancelled() and (error := tasks[0].exception()) is not None:
                raise error
            await sent({"type": "http.response.body", "body": b"", "more_body": False})
        finally:
            await _settled(tasks)  # cancelled: the space ended, or the server gave up waiting
            if not scope.get("latet.space_ended", False) and not (left and self.shared):
                self.aws.drop_session(self.session)


async def _settled(tasks: list[asyncio.Task[Any]]) -> None:
    """``tasks`` cancelled, and each one ended, whatever it ended with."""
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def _unless_stopping[T](work: Coroutine[Any, Any, T], stopping: asyncio.Event | None) -> T | None:
    """What ``work`` gives, or None once the app is stopping first (``latet.gateway.stopping``): ``work`` is cancelled
    then. What it raises is raised here."""
    if stopping is None:
        return await work
    tasks = [asyncio.create_task(work), asyncio.create_task(_until_stopping(stopping))]
    try:
        await _first_done(tasks)
    finally:
        await _settled(tasks)  # the one still going cancelled
    return None if tasks[0].cancelled() else tasks[0].result()


async def _until_stopping(stopping: asyncio.Event) -> None:
    """Until the app is stopping (``latet.gateway.stopping``): a hold ends then, and the stop does not wait for it.
    Cancelled, it ends without retaining a cancellation traceback, as ``_launch_hold_wait``."""
    try:
        await stopping.wait()
    except asyncio.CancelledError:
        return


class _LaunchHold(Response):
    """A key-free physical hold. Its response owns the lease through actual ASGI detach. It ends, as when its launch
    does, when the app is stopping (``latet.gateway.stopping``): the stop does not wait for it, and the lease is left
    (``HeldLaunch.leave``), its client staying: a server's instance leaves the launch live for the next one."""

    def __init__(self, lease: HeldLaunch) -> None:
        super().__init__(media_type="application/x-ndjson")
        self.raw_headers = [(b"content-type", b"application/x-ndjson"), (b"cache-control", b"no-store")]
        self.lease = lease
        self.drain_task: asyncio.Task[None] | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        tasks: list[asyncio.Task[Any]] = []
        try:
            await send({"type": "http.response.start", "status": 200, "headers": self.raw_headers})
            self.lease.acknowledge()
            acknowledgment = bytes(JSONResponse({"held": True, "generation": self.lease.generation}).body) + b"\n"
            await send({"type": "http.response.body", "body": acknowledgment, "more_body": True})

            async def disconnected() -> None:
                while (await receive())["type"] != "http.disconnect":
                    pass
                self.lease.stop()

            tasks = [asyncio.create_task(disconnected()), asyncio.create_task(_launch_hold_wait(self.lease))]
            if (stopping := app_stopping(scope)) is not None:
                tasks.append(asyncio.create_task(_until_stopping(stopping)))
            await _first_done(tasks)
            if len(tasks) > 2 and tasks[2].done() and not tasks[0].done() and not tasks[1].done():
                self.lease.leave()  # before the answer ends: its client leaves then, and must not end the launch
            await send({"type": "http.response.body", "body": b"", "more_body": False})
        except LaunchRefused:
            await send({"type": "http.response.body", "body": b"", "more_body": False})
        finally:
            self.lease.stop()  # authority ends now; physical accounting waits for the actual drain below
            for task in tasks:
                task.cancel()
            if tasks:
                self.drain_task = asyncio.create_task(
                    _launch_hold_drained(self.lease, tasks), name="latet-launch-drain"
                )
                await asyncio.shield(self.drain_task)
            else:
                await self.lease.drain()
                self.lease.close()


async def _first_done(tasks: list[asyncio.Task[Any]]) -> None:
    """Until one of ``tasks`` is done: ``asyncio.wait(tasks, return_when=FIRST_COMPLETED)`` without its hold on the task
    that waits. Python 3.14's keeps that task in a callback's closure, which the traceback of a cancelled wait keeps in
    turn, and the task keeps that traceback: a hold cancelled while it waited outlived its drain, its request with it,
    until the collector found the cycle."""
    first = asyncio.get_running_loop().create_future()

    def end(_: asyncio.Task[Any]) -> None:
        if not first.done():
            first.set_result(None)

    for task in tasks:
        task.add_done_callback(end)
    try:
        await first
    finally:
        for task in tasks:
            task.remove_done_callback(end)


async def _launch_hold_wait(lease: HeldLaunch) -> None:
    """Finish the private lease waiter without retaining a cancellation traceback."""
    try:
        await lease.wait()
    except asyncio.CancelledError:
        return


async def _launch_hold_drained(lease: HeldLaunch, tasks: list[asyncio.Task[Any]]) -> None:
    """One prepaid physical owner until even a cancellation-delaying receive has detached."""
    settled = asyncio.gather(*tasks, return_exceptions=True)
    while not settled.done():
        try:
            await asyncio.shield(settled)
        except asyncio.CancelledError:
            continue  # loop/caller cancellation cannot refund a still-live physical owner
    tasks.clear()
    del settled
    await lease.drain()
    lease.close()


@dataclass(slots=True)
class _Waiting:
    """A plugin call whose new texts wait for you in the Live Reviewer, in the process where it waits (its images are
    there)."""

    batch: Batch
    session: Session
    items: list[LiveItem]
    out: list[dict[str, Any]]
    degraded: list[str] = field(default_factory=list)


def _rendered(answer: dict[str, Any]) -> JSONResponse:
    """In the bridge's thread: an answer of texts as the plugin gets it, rendered there (tens of MiB of texts take a
    tenth of a second, which the event loop that every request shares would wait for)."""
    return JSONResponse(answer)


def _items_rendered(out: list[dict[str, Any]], degraded: list[str]) -> JSONResponse:
    """In the bridge's thread: the items of ``mask``'s answer, their images as they may be sent, rendered there."""
    return _rendered({"items": _answered(out), "degraded": degraded})


def _answered(out: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The items as the plugin gets them: an image item carries the image as it may be sent, or none
    when it was withheld (with why), and not its text."""
    answered = []
    for entry in out:
        work = entry.get("_work")
        if not isinstance(work, ImageWork):
            answered.append(entry)
            continue
        if entry.get("blocked") and work.state != WITHHELD:
            work.withhold(str(entry["blocked"]))
        clean = {k: v for k, v in entry.items() if k not in ("_work", "text")}
        if work.state == WITHHELD:
            clean |= {"image": None, "withheld": work.reason or "it could not be masked"}
        else:
            clean["image"] = {"data": work.ref.data(), "media_type": work.ref.media_type}
        answered.append(clean)
    return answered


def _no_model_report(session: str, items: list[str]) -> None:
    """This authenticated input source grants no model-authorship reporting authority."""
    return None


class _PluginBindingUnavailable(RuntimeError):
    pass


class Bridge:
    def __init__(
        self,
        mediator: Mediator,
        token: str,
        recorder: Recorder | None = None,
        aws: AwsCredentialStore | None = None,
        on_server: OnServer | None = None,
        *,
        request_audit: RequestAudit | None = None,
        launch_keys: LocalLaunchKeys | None = None,
        launch_prepare: LaunchPrepare | None = None,
        launch_controls: LaunchControls | None = None,
        plugin_bindings: PluginBindings | None = None,
    ) -> None:
        self.request_audit = request_audit
        self.aws = aws  # the sessions' AWS credentials live there, in memory
        self.mediator = mediator
        self.engine = mediator.engine
        self.token = token
        self.recorder = recorder if recorder is not None and recorder.enabled else None
        # The calls whose answer is worked out here once you decide: any process hands it to the plugin.
        self._answering: set[asyncio.Task[None]] = set()
        self.on_server = on_server  # an identity's space on a Latet server: whose requests the server hands on
        # A server never borrows volatile computer authority, even if a caller supplied one by mistake.
        self.launch_keys = launch_keys if on_server is None else None
        self._launch_prepare = launch_prepare if launch_prepare is not None else self.launch_keys
        # Construction chooses the launch controls (R-114): a server's, injected with its space, else the computer's
        # over its own launch keys. Every launch route asks this one.
        self._launch_controls: LaunchControls = (
            launch_controls if launch_controls is not None else LocalLaunchControls(self.launch_keys, mediator)
        )
        self._plugin_bindings = plugin_bindings
        # Construction chooses how a plugin's session is registered (R-114): a server's plugin bindings, a computer's
        # local project. No request's handler asks which machine it runs on.
        self._session_of: Callable[..., Session] = self._computer_session if on_server is None else self._server_session
        # Construction selects the authenticated input authority; request content has one path.
        self._model_reporter: Callable[[str, list[str]], None] = (
            partial(mediator.verifier.wrote, reported=True) if on_server is None else _no_model_report
        )
        self._unanswered = Paced()  # the calls answered 503 because a store did not answer, said once a minute
        self._unsettled = Paced()  # the calls answered 503 because Latet's settings were being applied, likewise
        # Each conversation's entities masked for the first time since the model last answered (its request's: design
        # revision item 15), and whether a tool call of that answer was restored since (``_current``), by its key.
        self._currents: LRU[str, tuple[frozenset[str], bool]] = LRU(1024)
        # A computer's: each conversation's provider, by its key, as its last route check here named it
        # (``plugin_upstream``): what the record of what it sent names (``Verifier.sent``); ``UNKNOWN_PROVIDER`` where
        # it read none. A server's instances name it by the server's address alone (``server_upstream``).
        self._providers: LRU[str, str] = LRU(1024)
        # The provider every conversation's record names, chosen as the bridge is built (``_provider``): a Latet
        # server's own address, the same for all of its instances (``server_upstream``); on a computer none, and each
        # conversation's is its last route check's.
        self._upstream: str = server_upstream(on_server.url) if on_server is not None else ""
        # What the ping says of this process's start, a new one at each (0.19.0's Task 5, fix round 1): a computer's
        # conversations live in its memory, so a daemon that started since the plugin's session did knows nothing of
        # it, and the plugin asks the scope of its history again. A server's live in Valkey and outlive any instance:
        # it says none, since one instance's start would read as a change at each ping that lands on another.
        self._started: dict[str, str] = {"started": secrets.token_hex(16)} if on_server is None else {}

    def _current(self, key: str, new: frozenset[str] | None = None) -> frozenset[str]:
        """The entities masked for the first time in a conversation's request, as the plugin masks it a hook at a time:
        given ``new`` (a masking call's ``Call.current``), joined to those masked since the model's last answer, or
        the first of the next request once a tool call of that answer was restored; else (a tool call restored) those,
        each tool call of one answer reading the same."""
        given, answered = self._currents.get(key) or (frozenset(), False)
        if new is not None:
            given = new if answered else given | new
            self._currents.put(key, (given, False))
        else:
            self._currents.put(key, (given, True))
        return given

    def _provider(self, key: str) -> str:
        """The provider of the conversation ``key``: on a Latet server, the server's own (``server_upstream``); on a
        computer, as its last route check here named it (``_providers``)."""
        return self._upstream or self._providers.get(key) or UNKNOWN_PROVIDER

    def _authorized(self, request: Request) -> bool:
        if "origin" in request.headers or request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
            return False
        if self.on_server is not None:  # the server checked the identity's token, and says whose request it is
            return request.scope.get("latet.identity") == self.on_server.identity
        given = request.headers.get("x-latet-token", "")
        return bool(self.token) and hmac.compare_digest(given, self.token)

    async def _json(self, request: Request, *, session_fields: bool = False) -> dict[str, Any] | None:
        raw = await request.body()
        if len(raw) > _MAX_BODY:
            return None
        # Tens of MiB hold the GIL in the parser a while.
        return await self.mediator.run_bridge(_object, raw, session_fields)

    def _or_503(self, handler: Callable[[Request], Awaitable[Response]]) -> Callable[[Request], Awaitable[Response]]:
        """``handler``, whose call answers 503 when a store does not answer (a server's Valkey or PostgreSQL), as the
        dashboard's do: its client tries again. Said in the log once a minute with how many, by the error's type: a
        driver's words name the address it could not reach. Any other failure is raised, as it was."""

        async def endpoint(request: Request) -> Response:
            try:
                return await handler(request)
            except _PluginBindingUnavailable:
                return JSONResponse({"error": STORE_UNAVAILABLE}, status_code=503)
            except Exception as exc:
                if not a_store_not_answering(exc):
                    raise
                if count := self._unanswered.due():
                    many = f" ({count} since the line before)" if count > 1 else ""
                    log.warning("a plugin call was answered 503: a store did not answer (%s)%s", described(exc), many)
                return JSONResponse({"error": STORE_UNAVAILABLE}, status_code=503)

        return endpoint

    async def _begun(self) -> int | None:
        """Settings being applied waited for first, as a request over HTTP waits (``request_policy.settled``, its
        bound); then the applies begun, counted before the mark is looked at. None while the mark is still up (past the
        wait, or held for settings that could not be put back): the call is refused, nothing of it read."""
        engine = self.engine
        await request_policy.settled(engine)
        begun = engine.applies
        return None if engine.applying else begun

    def _overtaken(self, begun: int) -> bool:
        """Whether an apply began since ``begun`` (``_begun``), or is under way: what was worked out meanwhile is not
        given."""
        engine = self.engine
        return bool(engine.applying) or engine.applies != begun

    def _settings_changed(self) -> Response:
        """A call refused because Latet's settings were being applied (or could not be put back): 503, in fixed
        words (the plugin withholds what it asked for), said in the log once a minute."""
        if count := self._unsettled.due():
            many = f" ({count} since the line before)" if count > 1 else ""
            log.warning("a plugin call was answered 503: Latet's settings were being applied%s", many)
        return JSONResponse({"error": SETTINGS_CHANGED}, status_code=503)

    def routes(self) -> list[Route]:
        base, or_503 = "/_latet/engine/v1", self._or_503
        return [
            Route(f"{base}/ping", self.ping, methods=["GET"]),
            Route(f"{base}/launches", self.open_launch, methods=["POST"]),
            Route(f"{base}/launches/prepare", self.prepare_launch, methods=["GET"]),
            Route(f"{base}/launches/recover", self.recover_launch, methods=["POST"]),
            Route(f"{base}/launches/{{id}}/hold", self.hold_launch, methods=["GET"]),
            Route(f"{base}/launches/{{id}}/end", self.end_launch, methods=["POST"]),
            Route(f"{base}/launches/{{id}}/exit", self.exit_launch, methods=["POST"]),
            Route(f"{base}/mask", or_503(self.mask), methods=["POST"]),
            Route(f"{base}/rehydrate", or_503(self.rehydrate), methods=["POST"]),
            Route(f"{base}/scope", or_503(self.scope), methods=["POST"]),
            Route(f"{base}/verify", or_503(self.verify), methods=["POST"]),
            Route(f"{base}/instructions", or_503(self.instructions), methods=["POST"]),
            Route(f"{base}/approvals/wait", or_503(self.wait), methods=["POST"]),
            Route(f"{base}/outbound", or_503(self.outbound), methods=["POST"]),
            Route(f"{base}/route-check", or_503(self.route_check), methods=["POST"]),
            Route(f"{base}/aws-sessions", or_503(self.add_aws_session), methods=["POST"]),
            Route(f"{base}/aws-sessions/{{id}}", or_503(self.drop_aws_session), methods=["DELETE"]),
            Route(f"{base}/aws-sessions/{{id}}/hold", or_503(self.hold_aws_session), methods=["GET"]),
        ]

    async def _guard(
        self, request: Request, *, session_fields: bool = False
    ) -> tuple[dict[str, Any] | None, Response | None]:
        if not self._authorized(request):
            return None, JSONResponse({"error": "unauthorized"}, status_code=401)
        try:
            data = await self._json(request, session_fields=session_fields)
        except _ProtectedRequest:
            return None, _protected_request()
        if data is None:
            return None, JSONResponse({"error": "invalid body"}, status_code=400)
        return data, None

    async def route_check(self, request: Request) -> Response:
        """The plugin, at the start of a session: ``{bridge, session, env, sources, entrypoint, surface}``
        → whether its requests go through Latet (``{ok, reason, toast}``). One that does not is
        recorded, for the dashboard."""
        data, error = await self._guard(request, session_fields=True)
        if error is not None:
            return error
        assert data is not None
        verdict = (
            check_claude_route(data)
            if self.on_server is None
            else check_claude_route(data, request.scope.get("latet.space"), server_origin=self.on_server.url)
        )
        try:
            _screen_text(verdict.reason)
            _screen_text(verdict.toast)
        except _ProtectedRequest:
            return _protected_request()
        if verdict.ok:
            # Its provider from now on, at its start and at each resume: another base URL is another provider (a Latet
            # server's records name its own address, ``_upstream``, whatever this one says).
            self._providers.put(_session_key(data.get("session")), plugin_upstream(data))
            await self.mediator.run_bridge(self._session, data)
        if not verdict.ok:
            emit_advisory(self.request_audit, 4, reason_present=verdict.reason is not None)
        if not verdict.ok and self.recorder is not None:
            # In the bridge's thread, as a call's texts are: the folder's project worked out reads its latet.yaml, and a
            # repository seen is remembered (its list read and written), never on the event loop.
            session = await self.mediator.run_bridge(self._session, data, register=False)
            seen = observed("route-check", session, verdict.reason, bypass=True)
            self.recorder.finish(_observation(data.get("session"), "/plugin/route-check", seen))
        return JSONResponse({"ok": verdict.ok, "reason": verdict.reason, "toast": verdict.toast})

    async def add_aws_session(self, request: Request) -> Response:
        """``latet claude``: AWS credentials found only in its shell (aws-vault...), kept in memory for
        its session's Bedrock route. ``{access_key, secret_key, token?, expires?}`` → ``{id}``."""
        data, error = await self._guard(request)
        if error is not None:
            return error
        assert data is not None
        if self.aws is None:
            return JSONResponse({"error": "this Latet signs nothing for AWS"}, status_code=404)
        try:
            expires = float(data["expires"]) if data.get("expires") is not None else None
            credentials = AwsCredentials(str(data["access_key"]), str(data["secret_key"]), data.get("token"), expires)
        except (KeyError, TypeError, ValueError):
            return JSONResponse({"error": "access_key and secret_key"}, status_code=400)
        return JSONResponse({"id": self.aws.add_session(credentials)})

    async def drop_aws_session(self, request: Request) -> Response:
        if not self._authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        dropped = self.aws is not None and self.aws.drop_session(request.path_params["id"])
        return JSONResponse({"dropped": dropped})

    async def hold_aws_session(self, request: Request) -> Response:
        """``latet claude`` holds its session for as long as this request stays open: a newline now, and
        every ``SESSION_BEAT`` seconds while the credentials last. When the client goes away (the wrapper
        ended, or was killed: the operating system closes its connection) the session is dropped."""
        if not self._authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        aws, session = self.aws, request.path_params["id"]
        if aws is None or not aws.has_session(session):
            return JSONResponse({"error": "no such session"}, status_code=404)
        return _AwsHold(aws, session, shared=self.on_server is not None)

    async def ping(self, request: Request) -> Response:
        if not self._authorized(request):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return JSONResponse({"ok": True, "version": __version__, **self._started})

    def _authorize_launch(self, request: Request, *, hold: bool = False) -> None:
        if not valid_launch_scope(request.scope, hold=hold):
            raise LaunchRefused("launch-invalid")
        if not self._authorized(request):
            raise LaunchRefused("unauthorized")

    @staticmethod
    def _launch_failure(error: LaunchRefused) -> Response:
        status = 401 if error.code == "unauthorized" else 503 if error.code == "launch-unavailable" else 400
        if error.code in {"launch-stale", "launch-ended", "launch-mismatch", "launch-busy"}:
            status = 409
        return JSONResponse({"error": error.code}, status_code=status, headers={"cache-control": "no-store"})

    def _launch_reader(self, request: Request) -> Callable[[frozenset[str]], Awaitable[dict[str, Any]]]:
        """How the launch controls read a control's body when they are ready for it (a computer reserves first)."""

        async def read(fields: frozenset[str]) -> dict[str, Any]:
            return await self._launch_json(request, fields)

        return read

    async def _launch_json(self, request: Request, fields: frozenset[str]) -> dict[str, Any]:
        # Short private control only: no Request.body cache and no raw key in a parser/executor Future.
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 8192:
                raise LaunchRefused("launch-invalid")
            raw.extend(chunk)
        if not flat_launch_json(raw):
            raise LaunchRefused("launch-invalid")
        try:
            text = raw.decode("utf-8")
        except UnicodeError:
            raise LaunchRefused("launch-invalid") from None
        del raw
        try:
            read = wellformed.read(text)
        except (ValueError, RecursionError):
            raise LaunchRefused("launch-invalid") from None
        if read.mended or read.repeated or type(read.doc) is not dict or set(read.doc) != fields:
            raise LaunchRefused("launch-invalid")
        return read.doc

    async def open_launch(self, request: Request) -> Response:
        try:
            self._authorize_launch(request)
            opened = await self._launch_controls.open(request.scope, self._launch_reader(request))
            return JSONResponse(opened, headers={"cache-control": "no-store"})
        except LaunchRefused as error:
            if error.code == "launch-capacity":
                return JSONResponse({"key": None, "launch_id": None, "reason": error.code})
            return self._launch_failure(error)

    async def prepare_launch(self, request: Request) -> Response:
        try:
            self._authorize_launch(request)
            if self._launch_prepare is None:
                raise LaunchRefused("launch-unavailable")
            return JSONResponse(self._launch_prepare.prepare(), headers={"cache-control": "no-store"})
        except LaunchRefused as error:
            return self._launch_failure(error)

    async def recover_launch(self, request: Request) -> Response:
        try:
            self._authorize_launch(request)
            recovered = await self._launch_controls.recover(request.scope, self._launch_reader(request))
            return JSONResponse(recovered, headers={"cache-control": "no-store"})
        except LaunchRefused as error:
            return self._launch_failure(error)

    async def hold_launch(self, request: Request) -> Response:
        try:
            self._authorize_launch(request, hold=True)
            values = request.query_params.getlist("generation")
            if (
                len(values) != 1
                or set(request.query_params) != {"generation"}
                or not re.fullmatch(r"[0-9]{1,20}", values[0])
            ):
                raise LaunchRefused("launch-invalid")
            generation = int(values[0])
            lease = self._launch_controls.hold(request.scope, request.path_params["id"], generation)
            try:
                await lease.ready(generation)
            except BaseException:
                lease.stop()
                await _launch_hold_drained(lease, [])
                raise
            return _LaunchHold(lease)
        except LaunchRefused as error:
            return self._launch_failure(error)

    async def end_launch(self, request: Request) -> Response:
        try:
            self._authorize_launch(request)
            await self._launch_json(request, frozenset())
            ended = await self._launch_controls.end(request.scope, request.path_params["id"])
            return JSONResponse({"ended": ended}, headers={"cache-control": "no-store"})
        except LaunchRefused as error:
            return self._launch_failure(error)

    async def exit_launch(self, request: Request) -> Response:
        try:
            self._authorize_launch(request)
            data = await self._launch_json(request, frozenset(("epoch",)))
            if type(data["epoch"]) is not str or self._launch_prepare is None:
                raise LaunchRefused("launch-invalid")
            retired = await self._launch_controls.end(
                request.scope, request.path_params["id"], exit_epoch=data["epoch"]
            )
            return JSONResponse(
                {"retired": retired, **self._launch_prepare.prepare()}, headers={"cache-control": "no-store"}
            )
        except LaunchRefused as error:
            return self._launch_failure(error)

    async def mask(self, request: Request) -> Response:
        """``{session, items: [{text, kind?, path?, tool?, from_model?, json?}], numbers_back?: bool}`` → ``{items:
        [{text, count}]}``.

        ``tool`` names the tool a tool result comes from (strict data mode leaves the files it read
        alone). ``numbers_back``: whether the tool calls of the session's answers put numbers back (``numbers_back``;
        absent, no). An item the dump guard withheld also says ``withheld: true``; one the local reviewer
        stopped says why in ``blocked``, and its text is a notice instead.

        With the Live Reviewer on, new texts wait for you: the answer is ``{pending, viewers, decides, deciders}``
        at once, and the plugin asks ``approvals/wait`` for the items until you decide.

        While Latet's settings are being applied, it waits for them, and is masked under them once they are all in
        place; one whose apply outlasts the wait, that comes while settings could not be put back, or whose answer an
        apply began over, is refused (503, ``SETTINGS_CHANGED``): nothing is given, nor held for you, that was masked
        under settings half applied (item 23's second fix round, R3)."""
        data, error = await self._guard(request, session_fields=True)
        if error is not None:
            return error
        assert data is not None
        begun = await self._begun()
        if begun is None:
            return self._settings_changed()
        try:
            session, out, degraded, reviews, live = await self.mediator.run_bridge(self._mask, data)
            if reviews:
                degraded = await self._review(session, reviews, out, degraded)
            if self._overtaken(begun):  # before anything of it waits for you
                return self._settings_changed()
            if live:
                waiting = await self._live(session, live, reviews, out, degraded)
                if waiting is not None:
                    batch = waiting.batch
                    # Who decides on it: you, or your company's security team (Latet Enterprise), named. Said once:
                    # the plugin keeps it while it asks again (approvals/wait answers as before).
                    return JSONResponse(
                        {
                            "pending": batch.id,
                            "viewers": self.mediator.approvals.viewers,
                            "decides": batch.decides,
                            "deciders": batch.deciders,
                        }
                    )
        except _ProtectedRequest:
            return _protected_request()
        except MaskingError as exc:  # a vault at its limit says so: a MaskingError's words name no value
            log.error("bridge masking failed: %s", exc)
            return JSONResponse({"error": f"masking failed: {exc}"}, status_code=500)
        if self._overtaken(begun):
            return self._settings_changed()
        return await self.mediator.run_bridge(_items_rendered, out, degraded)

    async def outbound(self, request: Request) -> Response:
        """``{session, tool, values: [str]}`` → ``{found: [type], reason}``: whether a tool that runs outside
        this computer (WebSearch, WebFetch, a claude.ai connector) would get stand-ins Latet put in place
        of real values. Then the plugin stops it, the model is told ``reason``, and the dashboard shows it. Gated by
        Latet's settings being applied as ``mask`` is: the stand-ins are looked for under the settings all in place."""
        data, error = await self._guard(request, session_fields=True)
        if error is not None:
            return error
        assert data is not None
        begun = await self._begun()
        if begun is None:
            return self._settings_changed()
        try:
            found, reason = await self.mediator.run_bridge(self._outbound, data)
        except _ProtectedRequest:
            return _protected_request()
        if self._overtaken(begun):
            return self._settings_changed()
        return JSONResponse({"found": found, "reason": reason})

    def _outbound(self, data: dict[str, Any]) -> tuple[list[str], str | None]:
        tool = str(data.get("tool") or "a tool")
        _screen_text(tool)
        values = [v for v in data.get("values") or [] if isinstance(v, str)]
        for value in values:
            _screen_text(value)
        session = self._session(data)
        types = outbound.stand_ins(self.mediator._masker(session), values)
        if not types:
            return [], None
        reason = outbound.reason(tool, types)
        emit_advisory(self.request_audit, 5, reason_present=reason is not None)
        if self.recorder is not None:
            texts = [ObservedText(value, SlotKind.OUTBOUND_TOOL, True) for value in values]
            seen = observed("outbound", session, reason, blocks=texts, outbound=[tool])
            self.recorder.finish(_observation(data.get("session"), "/plugin/tool-call", seen))
        return sorted(set(types)), reason

    async def wait(self, request: Request) -> Response:
        """``{id}`` → ``{pending, viewers}`` while you have not decided (held up to 20 s, or until the daemon is
        stopping: ``latet.gateway.stopping``), then what ``mask`` answers: the items as you approved them, or each
        withheld when you stopped them. Any process that serves you answers it: the answer is worked out where the call
        waits, and handed over by the queue. Refused, as ``mask`` is, while Latet's settings are being applied past the
        wait for them or could not be put back; an answer worked out under settings half applied is refused where it is
        worked out (``_answer``)."""
        data, error = await self._guard(request)
        if error is not None:
            return error
        assert data is not None
        if await self._begun() is None:
            return self._settings_changed()
        batch_id = str(data.get("id"))
        approvals = self.mediator.approvals
        stopping, watching = app_stopping(request.scope), approvals.viewers
        try:
            answer = await _unless_stopping(approvals.answer(batch_id, HOLD), stopping)
        except KeyError:
            return JSONResponse({"error": "nothing waits with this id"}, status_code=404)
        except MaskingError as exc:  # as ``mask`` answers it
            log.error("bridge masking failed: %s", exc)
            return JSONResponse({"error": f"masking failed: {exc}"}, status_code=500)
        if answer is None:
            viewers = approvals.viewers
            if stopping is not None and stopping.is_set():
                # The dashboards' streams end on the same stop, and may have left already: those watching when the
                # poll came still count, or the plugin would tell you to open a dashboard you have open.
                viewers = max(watching, viewers)
            return JSONResponse({"pending": batch_id, "viewers": viewers})
        if "error" in answer:
            status = 503 if answer["error"] == SETTINGS_CHANGED else 500
            return JSONResponse({"error": answer["error"]}, status_code=status)
        return await self.mediator.run_bridge(_rendered, answer)

    async def _live(
        self,
        session: Session,
        items: list[LiveItem],
        reviews: list[ReviewItem],
        out: list[dict[str, Any]],
        degraded: list[str],
    ) -> _Waiting | None:
        """Open a batch for the new texts of this call; None when they may leave without asking you."""
        config = self.mediator.live_config(session)
        items = [i for i in items if not out[i.index].get("blocked")]
        if config is None or not items:
            return None
        for item in items:
            item.sent = out[item.index]["text"]
        batch = await self.mediator.run_bridge(self._batch, session, config, items, reviews)
        if batch is None:
            return None
        waiting = _Waiting(batch, session, items, out, degraded)
        await self.mediator.approvals.open(batch)
        self.mediator.hold_live(batch, session, items, keep=True)  # its previews made again here while it waits
        task = asyncio.get_running_loop().create_task(self._answer(waiting))
        self._answering.add(task)
        task.add_done_callback(lambda ended: self._answer_ended(ended, batch.id))
        return waiting

    async def _answer(self, waiting: _Waiting) -> None:
        """Once you decide on a call's texts: what the plugin gets, worked out here (its images are here), and given
        to the queue for whichever process the plugin asks; given again when the queue did not take it, a few times.
        Worked out once Latet's settings being applied are all in place, as ``mask`` is: one worked out while they
        were half applied, or while they could not be put back, is the refusal ``SETTINGS_CHANGED`` instead.

        A decider of the company's approval (``Decision.version``, Latet Enterprise) is taken as approved only once its
        answer is given, masked as they read it (``Mediator.take_approved``, after the queue took the answer: the final
        security review, L3); not given (refused ``SETTINGS_CHANGED``, masked otherwise than they read it,
        ``ApprovedChanged``, failed, or the queue never taking it), the batch is recorded as withheld and its texts wait
        for the deciders again when the agent sends them again (the merge of 0.12.0's security review, M1, and its fix
        round 3)."""
        approvals = self.mediator.approvals
        theirs = False
        sent: list[str] = []  # a decider's approval: its texts as the answer gives them, taken once it is given
        try:
            decision = await approvals.decided(waiting.batch)
            self.mediator.release_live(waiting.batch.id)  # decided: its texts are masked as they leave
            theirs = decision.approved and decision.version is not None
            begun = await self._begun()
            if begun is None:
                answer: dict[str, Any] = {"error": SETTINGS_CHANGED}
            else:
                out = await self.mediator.run_bridge(self._decided, waiting, decision)
                answer = {"items": await self.mediator.run_bridge(_answered, out), "degraded": waiting.degraded}
                if self._overtaken(begun):
                    answer = {"error": SETTINGS_CHANGED}
                elif theirs:  # as they read it: approved from now on, once given
                    sent = [str(out[item.index]["text"]) for item in waiting.items]
        except MaskingError as exc:  # logged by its own words, which name no value, as `mask` does: no traceback
            log.error("bridge masking failed: %s", exc)
            answer = {"error": f"masking failed: {exc}"}
        except Exception as exc:
            # Whatever fails, the decision not heard too, the plugin is told: its poll must never wait for an answer
            # that cannot come. Logged by its type and its batch, as `_answer_ended` does: its message and its traceback
            # could quote a text. A batch whose decision was not heard is over, unsent: the queue then takes its answer.
            log.error("bridge masking failed: %s (batch %s)", type(exc).__name__, waiting.batch.id)
            answer = {"error": "masking failed"}
            with contextlib.suppress(Exception):  # decided already, or its store does not answer: given as it is
                approvals.abandon(waiting.batch)
        if theirs and "items" not in answer:
            # A decider's approval whose answer is not given (refused because the settings changed, masked otherwise
            # than they read it, ``ApprovedChanged``, or failed): never taken as approved, and recorded as withheld, so
            # that the company's record never keeps it approved (fix rounds 1 and 3 of the merge of 0.12.0).
            with contextlib.suppress(Exception):
                approvals.withheld(waiting.batch)
        theirs_given = theirs and "items" in answer and bool(sent)  # a decider's approval, given as they read it
        for attempt in range(1, GIVE_TRIES + 1):
            try:
                kept = approvals.give(waiting.batch.id, answer)
            except Exception as exc:  # the last failure ends the task, which `_answer_ended` logs by its type
                if attempt == GIVE_TRIES:
                    if theirs_given:  # a decider's approval the plugin never got: never taken, and recorded withheld
                        with contextlib.suppress(Exception):
                            approvals.withheld(waiting.batch)
                    raise
                log.warning("the answer to a plugin call was not taken (%s): given again", type(exc).__name__)
                await asyncio.sleep(GIVE_PAUSE)
                continue
            if theirs_given and not kept:
                # Taken, not kept as given (a server's queue past the identity's bytes keeps an error instead; no call
                # waits for it any more): the plugin never gets these texts, so their approval is never taken, and the
                # batch is recorded withheld (the re-review of the final security review's fix rounds, R1).
                with contextlib.suppress(Exception):
                    approvals.withheld(waiting.batch)
            elif theirs_given:  # taken as approved now the answer is given, never before (the final review, L3)
                try:
                    await self.mediator.run_bridge(self.mediator.take_approved, waiting.session, waiting.items, sent)
                except Exception as exc:  # not kept: the texts wait for the deciders again when they are sent again
                    log.warning("a decider's approval could not be kept (%s)", type(exc).__name__)
            return

    def _answer_ended(self, task: asyncio.Task[None], batch_id: str) -> None:
        """A call's task is over, and no longer held. One that ended with an error of its own (its queue could not be
        asked or told) is logged by the error's type and the batch alone: its message and its traceback could quote a
        text. A cancelled one (the daemon stops) is no error."""
        self._answering.discard(task)
        self.mediator.release_live(batch_id)
        if not task.cancelled() and (error := task.exception()) is not None:
            log.error("the answer to a plugin call could not be given: %s (batch %s)", type(error).__name__, batch_id)

    def _batch(self, session: Session, config: Any, items: list[LiveItem], reviews: list[ReviewItem]) -> Batch | None:
        self.mediator.with_answers(session, items, reviews)
        return self.mediator.live_batch(session, config, items, "claude-code", polled=True)

    def _decided(self, waiting: _Waiting, decision: Decision) -> list[dict[str, Any]]:
        """The plugin's items as you decided: masked again with your values, or withheld."""
        out = waiting.out
        if not decision.approved:
            for item in waiting.items:
                out[item.index] |= {"blocked": decision.reason, "text": f"[withheld by Latet: {decision.reason}]"}
            return out
        done = self.mediator.apply_live(waiting.session, waiting.items, decision, keep=True)
        self.mediator.decide_images(waiting.items, decision)
        for item, masked in zip(waiting.items, done, strict=True):
            out[item.index] |= {"text": masked.text, "count": len(masked.replacements)}
            if isinstance(work := out[item.index].get("_work"), ImageWork):
                work.masked("text", masked.text, masked.replacements)
        return out

    async def _review(
        self, session: Session, reviews: list[ReviewItem], out: list[dict[str, Any]], degraded: list[str]
    ) -> list[str]:
        """The local reviewer on the plugin's items (``review.inline_review``): inline ones before they are handed
        back, within the settings' budget, the rest in the background."""
        return await inline_review(self.mediator, session, reviews, out, degraded, budget_s=None, background=True)

    def _session(self, data: dict[str, Any], *, register: bool = True) -> Session:
        """The plugin's session, registered as construction chose (``_session_of``): with ``register`` False, an
        observation's (a failed route-check), never registered and never bound to a launch."""
        return self._session_of(data, register=register)

    def _computer_session(self, data: dict[str, Any], *, register: bool = True) -> Session:
        """A computer's: the session attached to the folder Claude Code runs in (its project worked out, its repository
        remembered), and, registered, its local plugin project."""
        from latet.projects import Projects, _a_folder

        supplied = data.get("session")
        cwd = data.get("cwd")
        session = self.engine.session(_session_key(supplied))
        if not register:
            self.engine.attach(session, cwd)
            return session
        if _launch_marked(data):
            session.launch_required = True
            session.local_plugin_project = None
        self.engine.attach(session, cwd)
        projects = self.engine.scopes
        if supplied and type(supplied) is str and _a_folder(cwd):
            attached = (
                projects.get(session.project_id)
                if isinstance(projects, Projects)
                and session.project_id is not None
                and session.cwd == session.reported == cwd
                else None
            )
            session.local_plugin_project = (
                attached.id
                if attached is not None
                and (attached.personal is not None or (attached.repo_file is not None and attached.repo is not None))
                and "launch_id" not in data
                and not session.launch_required
                else None
            )
            if session.local_plugin_project is not None:  # the bridge's call refreshes its binding, nothing else does
                session.local_plugin_seen = local_launch.plugin_clock()
        return session

    def _server_session(self, data: dict[str, Any], *, register: bool = True) -> Session:
        """A server's: a registration commits before the session is attached or acknowledged."""
        from latet.projects import Projects, _a_folder

        supplied = data.get("session")
        key = _session_key(supplied)
        if not register:
            return self.engine.session(key)
        cwd = data.get("cwd")
        marked = _launch_marked(data)
        if "launch_id" in data and not marked:
            raise _PluginBindingUnavailable()
        plugins = self._plugin_bindings
        projects = self.engine.scopes
        accepted = False
        if (
            plugins is not None
            and isinstance(projects, Projects)
            and _a_folder(cwd)
            and type(supplied) is str
            and supplied
            and plugins.session_digest(key) is not None
        ):
            project = projects.resolve(cwd)
            if project.personal is not None:
                configured = projects.resolve(project.personal.path)
                accepted = plugins.refresh(key, configured.id, configured.root, required=marked)
        # A launched session whose binding could not be written (its identity's quota full, the store not taking it)
        # starts claimed: unbound, it only tightens, and is never refused for it (root's ruling I-3).
        session = self.engine.session(key)
        if accepted:
            self.engine.attach(session, cwd)
        return session

    def _mask(
        self, data: dict[str, Any]
    ) -> tuple[Session, list[dict[str, Any]], list[str], list[ReviewItem], list[LiveItem]]:
        """The plugin's items masked (``_masked``), the values and the fakes their texts hold asked for first, at once,
        where the vault keeps most of them in its store (an API key's: ``Vault.prefetch``, ``prefetch_fakes``), and
        held while they are masked: a resumed conversation's fakes are adopted whatever their age."""
        # The authenticated bridge already owns this bounded body. Each selected
        # string is read in place, without an HTTP occurrence ledger or a second tree.
        items = data.get("items") or []
        texts = []
        for item in items:
            if not isinstance(item, dict):
                continue
            text = item.get("text")
            if isinstance(text, str):
                # Masked below, a live launch key in it as a known secret (R-103); what is answered is screened again.
                texts.append(text)
            else:
                _screen_echo(text)
            for name in ("path", "tool", "kind"):
                _screen_text(item.get(name))
        vault = self.engine.vault
        with vault.holding():
            # What is asked for first, at once (a text with a live launch key in it never is: ``Vault.prefetch``).
            vault.prefetch(texts)
            vault.prefetch_fakes(texts)
            masked = self._masked(data)
        # In the bridge's thread, once masked: the loose form of the conversation's fakes judged before the model's
        # answer is restored (``Engine.judge_loose``), as the gateway judges a request's.
        self.engine.judge_loose(masked[0])
        return masked

    def _masked(
        self, data: dict[str, Any]
    ) -> tuple[Session, list[dict[str, Any]], list[str], list[ReviewItem], list[LiveItem]]:
        session = self._session(data)
        report = MaskReport()
        out: list[dict[str, Any]] = []
        config = self.mediator.review_config(session)
        masker = self.mediator._masker(session) if config is not None else None
        reviews: list[ReviewItem] = []
        live_config = self.mediator.live_config(session)
        live: list[LiveItem] = []
        provider = self._provider(session.key)  # a text leaves as it left only to the provider it left to
        call = self.mediator.call(numbers_back=numbers_back(data), upstream=provider)
        texts: list[tuple[int, int, Masked, ImageWork | None, SlotKind, str | None, str | None, bool, bool]] = []
        items = data.get("items") or []
        # The amounts a prompt types in clear stay in what follows it, and in the session, which the plugin's calls
        # carry no history of (design section 4, "And it stays from there on").
        said = [
            (item["text"], _kind(item.get("kind")), bool(item.get("from_model")))
            if isinstance(item, dict) and isinstance(item.get("text"), str)
            else ("", SlotKind.OTHER, False)
            for item in items
        ]
        typed = self.mediator.typed_before(session, said, call.numbers_back)
        # The known lines of its texts the last step reads them in (a person's, a system prompt, a model's), asked of
        # the conversations at once, as a request's are (``Engine.reading_lines``).
        engine = self.mediator.engine
        lined = [
            text
            for (text, kind, from_model), item in zip(said, items, strict=True)
            if text and not item.get("json") and engine.reads_lines(kind, from_model=from_model)
        ]
        with engine.reading_lines(lined):
            for index, item in enumerate(items):
                text = item.get("text") if isinstance(item, dict) else None
                work: ImageWork | None = None
                if isinstance(item, dict) and isinstance(item.get("image"), dict):
                    work, entry = self._image(session, item)
                    if work is None or work.slot is None:
                        out.append(entry)
                        continue
                    text = work.text
                if not isinstance(text, str):
                    out.append({"text": text, "count": 0})
                    continue
                kind = SlotKind.IMAGE_TEXT if work is not None else _kind(item.get("kind"))
                # Where an output came from, no longer than a request's can be.
                path = bounded_source(item.get("path"))
                tool = item.get("tool") if isinstance(item.get("tool"), str) else None
                if kind in (SlotKind.ATTACHMENT, SlotKind.OTHER) and tool is None and _COMMAND_OUTPUT.match(text):
                    # A command you ran with ! in Claude Code: its output, which Claude Code puts among your texts, is
                    # the Bash tool's all the same (strict data mode masks its values). A prompt stays a prompt.
                    kind, tool = SlotKind.TOOL_RESULT, "Bash"
                from_model = bool(item.get("from_model"))
                json_mode = bool(item.get("json"))
                if work is not None:
                    _screen_text(text, json_mode=json_mode)
                done = self.mediator.mask_value(
                    text,
                    kind,
                    session,
                    report,
                    from_model=from_model,
                    path=path,
                    tool=tool,
                    json_mode=json_mode,
                    keep_surrogates=True,
                    call=call,
                    typed=typed[index],
                )
                texts.append((index, len(out), done, work, kind, path, tool, from_model, json_mode))
                out.append({})
            self.mediator.settle(call)  # a text masked before a later one of the call taught the vault a value in it
        self._current(session.key, call.current())
        for index, at, done, work, kind, path, tool, from_model, json_mode in texts:
            _screen_text(done.text, json_mode=json_mode)
            out[at] = {"text": done.text, "count": len(done.replacements)} | (
                {"withheld": True} if done.withheld else {}
            )
            if work is not None:
                work.masked("text", done.text, done.replacements)
                out[at]["_work"] = work
            if config is not None and masker is not None:
                review = self.mediator.review_item(
                    config, masker, index, kind, done, tool=tool, path=path, json_mode=json_mode,
                    from_model=from_model, image=work,
                    left=partial(self.mediator.verifier.sent, session.key, upstream=provider),
                    numbers_back=call.numbers_back,
                )  # fmt: skip
                if review is not None:
                    reviews.append(review)
            if live_config is not None:
                waits = self.mediator.live_item(
                    live_config, session, index, kind, done, tool=tool, path=path, json_mode=json_mode,
                    from_model=from_model, upstream=provider, numbers_back=call.numbers_back,
                )  # fmt: skip
                if waits is not None:
                    waits.image = work
                    live.append(waits)
        return session, out, report.degraded, reviews, live

    def _image(self, session: Session, item: dict[str, Any]) -> tuple[ImageWork | None, dict[str, Any]]:
        """An image item ``{image: {data, media_type}, kind?, tool?}``: read, its text masked by the caller.
        Without text recognition here the image comes back as it was, ``unread``."""
        given = item["image"]
        data, media = given.get("data"), given.get("media_type")
        if not isinstance(data, str) or not isinstance(media, str):
            return None, {"image": None, "count": 0, "withheld": "not an image"}
        holder = {"data": data, "media_type": media}
        tool = item.get("tool") if isinstance(item.get("tool"), str) else None
        ref = ImageRef(holder, "data", "base64", media, _kind(item.get("kind")), 0, tool)
        work = self.mediator.read_image(ref, session, modify=True)
        if work is None:
            return None, {"image": {"data": data, "media_type": media}, "count": 0, "unread": True}
        return work, {"_work": work, "count": 0}

    async def rehydrate(self, request: Request) -> Response:
        """``{session, items: [str], json?: bool, model?: bool, numbers?: [str], exact?: [bool], shown?: "assistant",
        numbers_back?: bool}`` → ``{items: [str], restored: int, leftovers: {reason: count}, numbers?: [str | null],
        held?: [reason]}``. ``model``: the items are a tool call's input, as the model wrote it, restored before the
        tool runs; ``numbers``, its numbers, checked, and each answered in the answer's ``numbers``: its value's plain
        text where it is put back as a number, else null (``_number_leaves``); ``numbers_back``, whether the calls put
        numbers back (``numbers_back``; absent, no: every number is answered null, as an older hook's are). ``shown``:
        the items are an assistant's text on the screen. The values both put back are marked as given back before the
        answer (``_mark``); a tool's output on the screen marks none. ``leftovers``: the places in the items where a
        fake of the conversation may still be, by reason (plan 2's Task 10b), `not-checked` for an item that could not
        be checked. ``held``: under the rule "hold" (``leftovers: hold``, Task 12a), a tool call's input with such a
        place, its reasons: the plugin denies the call, and the items come back as they were given, nothing restored in
        them, every number answered null."""
        data, error = await self._guard(request, session_fields=True)
        if error is not None:
            return error
        assert data is not None
        try:
            return await self.mediator.run_bridge(self._rehydrated, data)
        except _ProtectedRequest:
            return _protected_request()

    def _rehydrated(self, data: dict[str, Any]) -> JSONResponse:
        """In the bridge's thread: the texts restored, and the answer rendered there."""
        out, total, checked, held, numbers = self._restored(data)
        answer: dict[str, Any] = {"items": out, "restored": total, "leftovers": leftover_counts(checked)}
        if numbers is not None:
            answer["numbers"] = [None] * len(numbers) if held else numbers
        if held:
            answer.update(items=list(data.get("items") or []), restored=0, held=held_reasons(checked))
        return _rendered(answer)

    def _holds(self, data: dict[str, Any], checked: list[Checked | None], session: Session) -> bool:
        """Whether a tool call's input (``model``) is held under the rule "hold", as the session's project has it
        (``Mediator.holds``): one of its items has a place, or could not be checked (fail closed)."""
        return (
            data.get("model") is True
            and any(block is not None and block.places for block in checked)
            and self.mediator.holds(session)
        )

    def _rehydrate(self, data: dict[str, Any]) -> tuple[list[Any], int, list[Checked | None]]:
        """``_restored`` without whether the input is held, nor its numbers' answers."""
        out, total, checked, _, _ = self._restored(data)
        return out, total, checked

    def _restored(
        self, data: dict[str, Any]
    ) -> tuple[list[Any], int, list[Checked | None], bool, list[str | None] | None]:
        """The items restored, how many values were put back in them, and each item as the guard read it once
        restored (``rewrite.Guard``, plan 2's Task 10a: the places where a fake of the conversation may still be; None
        for an item that is no text), for the report (Task 10b); whether a tool call's input is held (``_holds``); and
        each of its numbers answered (``_number_leaves``: None where it gave none as a list). A tool call's input
        (``model``) with a place is recorded (``_tool_input``)."""
        items = data.get("items") or []
        json_mode = bool(data.get("json"))
        for text in items:
            if isinstance(text, str):
                _screen_text(text, json_mode=json_mode)
            else:
                _screen_echo(text)
        session = self._session(data)
        if data.get("model") is True and isinstance(items, list):
            # A report is never an observation. The authenticated input adapter decides whether
            # this source may report at all; identities on a server have no such capability.
            self._model_reporter(session.key, [text for text in items if isinstance(text, str)])
        # In the bridge's thread, which may read the store: the loose form of the conversation's fakes judged again
        # (a value kept since may take a fake's key), before its restores are made, which carry those found safe, with
        # their tries (``Engine.ready_restores``): its next call finds both made while nothing moved.
        self.engine.judge_loose(session)
        self.engine.ready_restores(session, (json_mode,))
        restores = self.engine.restores(session, json_mode=json_mode)
        tries = self.engine.tries(session, json_mode, restores)
        # A tool call's input (``model``): the `DATA` numbers of its request put back by value, as the gateway puts them
        # back in a tool call's arguments (``rewrite.tool_restored``, design revision item 16).
        tool = data.get("model") is True
        current = self._current(session.key) if tool else (self._currents.get(session.key) or (frozenset(), False))[0]
        scope = self.engine.number_scope(session, current) if tool else ()
        # Each item checked as a block of the conversation's answer is (``guard.conversation_leftovers``), here.
        guard = Guard(self.engine.guard_scope(session), self.engine.vault, undecided=session.leftovers_unchecked)
        # What the model wrote marks the values it puts back (a tool call's input, an assistant's text on the screen);
        # a tool's output shown there never left as a fake the model used.
        marks = marking(self.engine.vault) if tool or data.get("shown") == "assistant" else None
        given: list[str] = []
        out: list[Any] = []
        checked: list[Checked | None] = []
        total = 0
        for text in items:
            if not isinstance(text, str):
                out.append(text)
                checked.append(None)
                continue
            if scope:
                done, _, _ = tool_restored(text, restores, scope, current, document=json_mode, tries=tries)
            else:
                done = restore_checked(text, restores, tries=tries)
            _screen_text(done.text, json_mode=json_mode)
            total += len(done.ids)
            given += given_back(done, marks)
            out.append(done.text)
            checked.append(guard.checked(done, tool, current, text))
        numbers: list[str | None] | None = None
        if tool:
            blocks, numbers, put = self._number_leaves(data, session, restores, scope, current, guard, tries, marks)
            checked += blocks
            given += put
            total += sum(number is not None for number in numbers or ())
        held = self._holds(data, checked, session)
        if tool:
            self._tool_input(data.get("session"), session, checked, held=held)
        if not held:  # a held input goes back as it was given: nothing of it restored
            self._mark(given)
        return out, total, checked, held, numbers

    def _mark(self, ids: list[str]) -> None:
        """The values of ``ids`` not marked yet, marked as given back before the answer goes back (``Vault.mark``),
        here on the bridge's thread, in one write: one that cannot be written raises ``MarkFailed``, answered 503
        (``_or_503``), so that the plugin denies the call, or shows the text as the model wrote it. Their automata are
        compiled after, on the marks' own thread (``Mediator.compile_marks``)."""
        vault = self.engine.vault
        new = sorted({entity_id for entity_id in ids if not vault.is_marked(entity_id)})
        if new:
            vault.mark(new)
            self.mediator.compile_marks()

    def _number_leaves(
        self,
        data: dict[str, Any],
        session: Session,
        restores: Any,
        scope: Any,
        current: frozenset[str],
        guard: Guard,
        tries: Any,
        marks: Callable[[str, str], bool] | None,
    ) -> tuple[list[Checked], list[str | None] | None, list[str]]:
        """The numbers of a tool call's input (``numbers``: each as the hook wrote its JSON number, ``String(value)`` in
        JavaScript, so that the model's `2145.10` comes as `2145.1` and its `4500.0` as `4500`; ``exact``: whether those
        are the model's digits, false for a whole number past 2^53, which the JSON reader of Claude Code may have
        rounded, for a fraction whose text still has more than 15 digits, and for one written with an exponent; the
        forms that reader changes into a plain number come as it, exact: the model's `2.1451e3`, or a fraction of more
        than 15 digits that rounds to a fake, comes as `2145.1`, and is put back as the right value), each checked as a
        block of the input and answered, one answer for each: the value's plain text (``json_numbers.plain``: `4500` for
        the fake `2145.1` of `4500.00`) where it is put back as a number, else None; and the ids of the values put back
        that mark as given back (``marking``), which ``_restored`` marks before the answer goes (``_mark``). None for
        the answers where ``numbers`` is no list.

        A number is put back (design section 6, 0.19.0's Task 13) where the hook says that the session's calls put
        numbers back (``numbers_back``: an older hook says nothing, and none is), it is the model's digits (``exact``),
        and the gateway's own test holds (``rewrite.NumbersBack``, its eight conditions), the vault marking the value
        (an API key's vault marks nothing, and puts no number back). The test reads the number as the model wrote it
        where JavaScript dropped the zeros that end its decimals (``NumbersBack.as_written``: `2145.10` for `2145.1`,
        the one fake of the conversation it is, as the step read that fake when it hid the value: Task 13's review), and
        puts back none where the fakes of two values of the conversation are its number. Its block is the value's,
        checked as the gateway checks a number put back. Any other is never put back, since it would go back to the
        provider in clear with the conversation, and is reported `ambiguous` where a fake of the conversation may be in
        it (plan 2's Task 13, defect D3): one the restores would put back (the model's digits only), one whose digits
        are a fake's key but for its leading zeros (a landline `06...` written as a number), one equal as a number to a
        fake's key of digits (digits that may have been rounded); else the guard's places in it. One not written as a
        JSON number, or numbers given otherwise, is `not-checked` (fail closed)."""
        numbers = data.get("numbers")
        if numbers is None:
            return [], None, []
        if not isinstance(numbers, list):
            return [Checked(True, [Place("", "", 0, 0, "not-checked")])], None, []
        answers: list[str | None] = [None] * len(numbers)
        given = data.get("exact")
        exact = given if isinstance(given, list) and len(given) == len(numbers) else [False] * len(numbers)
        regions = self.engine.vault.phone_regions
        try:
            tables = self.engine.guard_scope(session).tables(regions)
        except Exception as error:  # the numbers not checked, said so (fail closed): never the call failed
            log.error("a tool call's numbers could not be checked for fakes left: %s", type(error).__name__)
            for text in numbers:  # screened as when the tables are made: the screen never depends on them
                if isinstance(text, str) and _JSON_NUMBER.fullmatch(text) is not None:
                    _screen_text(text)
                else:
                    _screen_echo(text)
            return [Checked(True, [Place("", "", 0, 0, "not-checked")])], answers, []
        # What a number is put back by: the gateway's own (``NumbersBack``), where the hook says the calls put numbers
        # back and the vault marks the values given back.
        back = (
            NumbersBack(session, guard.scope, True, marks)
            if marks is not None and numbers_back(data) and json_numbers.NUMBERS_PUT_BACK
            else None
        )
        # A conversation none of whose fakes holds a digit has none a number may be: its numbers are only read for
        # their form (final review, agent I2). Else each is looked up against its keys of digits in sets made once
        # for the call, so that a number costs the same whatever the conversation holds (``_number_fake``).
        digits = any(any(c.isdigit() for c in entity.surrogate) for entity in tables.by_id.values())
        zeros: dict[str, Any] = {}  # a key of digits that begins with 0, without its leading zeros
        floats: dict[float, Any] = {}  # another, as a number
        if digits:
            for key, entities in tables.keys[True].items():
                if key[0] == "0":
                    zeros.setdefault(key.lstrip("0"), entities[0])
                else:
                    floats.setdefault(float(key), entities[0])
        blocks: list[Checked] = []
        put: list[str] = []
        read = 0
        for at, (text, certain) in enumerate(zip(numbers, exact, strict=True)):
            if not isinstance(text, str) or _JSON_NUMBER.fullmatch(text) is None:
                _screen_echo(text)
                size = len(text) if isinstance(text, str) else 0
                blocks.append(Checked(True, [Place("", "", 0, size, "not-checked")]))
                continue
            _screen_text(text)
            if not digits:
                continue
            if read == NUMBERS_CHECKED:  # past it, one block not checked stands for the rest: the check has a ceiling
                blocks.append(Checked(True, [Place("", "", 0, 0, "not-checked")]))
                break
            read += 1
            done = None
            token = back.as_written(text) if back is not None and certain is True else None
            if back is not None and token is not None:
                done, _, _ = tool_restored(token, restores, scope, current, document=True, tries=tries, numbers=back)
                answer = plain(done.text) if done.ids else None
                if answer is not None:
                    _screen_text(answer)
                    answers[at] = answer
                    put += given_back(done, marks)
                    blocks.append(guard.checked(done, True, current, text))
                    continue
            block = guard.checked(restore_checked(text, []), True, current, text)
            found = self._number_fake(text, certain is True, zeros, floats, restores, scope, current, tries, done)
            if found is not None and not any(place.reason == "ambiguous" for place in block.places):
                block.places = [Place(found.etype, found.eclass.name, 0, len(text), "ambiguous")]
            blocks.append(block)
        return blocks, answers, put

    def _number_fake(
        self,
        text: str,
        certain: bool,
        zeros: dict[str, Any],
        floats: dict[float, Any],
        restores: Any,
        scope: Any,
        current: frozenset[str],
        tries: Any,
        done: Restored | None = None,
    ) -> Any:
        """The entity whose fake a tool input's number ``text`` may be (``_number_leaves``), or None: ``zeros`` and
        ``floats``, the conversation's keys of digits, by their digits without leading zeros (those that have some)
        and as numbers (the others). ``done``: ``text`` restored already, where it was read for a number put back
        (its matches then among its refusals), restored here else."""
        vault = self.engine.vault
        if certain:
            if done is None and scope:
                done, _, _ = tool_restored(text, restores, scope, current, document=False, tries=tries)
            elif done is None:
                done = restore_checked(text, restores, tries=tries)
            for entity_id in [*done.ids, *(refusal.entity_id for refusal in done.refused)]:
                if (entity := vault.get(entity_id)) is not None:
                    return entity
        whole = text.lstrip("-")
        if whole.isdigit() and (entity := zeros.get(whole)) is not None:  # its leading zeros lost as a number
            return entity
        if not certain:  # its digits as a JSON reader may have rounded them
            return floats.get(abs(float(text)))
        return None

    def _tool_input(
        self, session_id: Any, session: Session, checked: list[Checked | None], *, held: bool = False
    ) -> None:
        """A tool call's input the plugin restored, with a place where a fake of the conversation may still be (or that
        could not be checked), recorded as the dashboard shows an exchange: the model's call, its input as the model
        wrote it, and each place in it (design item 17). Never sent; the tool runs as before, unless the rule "hold"
        has the plugin deny it (``held``): then it is recorded stopped, its code `leftover-held`."""
        marked = tuple(block for block in checked if block is not None and block.places)
        if self.recorder is None or not marked:
            return
        reason = held_input_words(held_reasons(marked)) if held else None
        seen = observed("tool-input", session, reason, checked=marked)
        outcome = _observation(session_id, TOOL_INPUT_PATH, seen)
        if held:
            outcome.block_code = "leftover-held"
        self.recorder.finish(outcome)

    async def scope(self, request: Request) -> Response:
        """``{session, items: [str], unread?: true}``: register the surrogates found in these texts with the session
        (a resumed conversation whose history is already in surrogate space). ``unread``: its history holds texts
        Latet has not read as they were written (``Session.history_unread``); absent, it was read, as before 0.19.0."""
        data, error = await self._guard(request, session_fields=True)
        if error is not None:
            return error
        assert data is not None
        try:
            return JSONResponse({"added": await self.mediator.run_bridge(self._scope, data)})
        except _ProtectedRequest:
            return _protected_request()

    def _scope(self, data: dict[str, Any]) -> int:
        items = data.get("items") or []
        for text in items:
            _screen_text(text)
        session = self._session(data)
        if data.get("unread") is True:
            self.engine.unread_history(session)
        vault = self.engine.vault
        before = len(session.entity_ids)
        found: list[str] = []
        for text in items:
            if isinstance(text, str):
                for span in self.engine.masker.surrogates_in(text):
                    entity = vault.by_surrogate(span.of(text))
                    if entity is not None:
                        found.append(entity.id)
        self.engine.show(session, found)
        return len(session.entity_ids) - before

    async def instructions(self, request: Request) -> Response:
        """``{session, cwd}`` → the values in the CLAUDE.md files Claude Code loads there that its auto
        mode reviewer would receive unmasked: file, line, type and length, never the values."""
        data, error = await self._guard(request, session_fields=True)
        if error is not None:
            return error
        assert data is not None
        found = await self.mediator.run_bridge(self._instructions, data)
        items = [{"file": str(f.path), "line": f.line, "type": f.etype, "length": f.length} for f in found]
        return JSONResponse({"findings": items})

    def _instructions(self, data: dict[str, Any]) -> list[Any]:
        from latet.instructions import findings, instruction_files

        if self.on_server is not None:
            return []  # the server has none of the computer's files: no CLAUDE.md of its own is read
        cwd = data.get("cwd")
        if not isinstance(cwd, str) or not cwd:
            return []
        scope = self.engine.scope(self._session(data))
        if scope is not None and not scope.enabled:
            return []  # Latet is off in this project: nothing is stopped there
        masker = scope.masker if scope is not None else self.engine.masker
        return findings(instruction_files(Path(cwd)), masker)

    async def verify(self, request: Request) -> Response:
        """``{session, slots: [{text, kind?, from_model?}], history?}`` → leaks, never their values.

        ``history`` is how many of the slots come from the conversation as the plugin found it, before
        the turn it checks. When every value that blocks is there, the conversation began before
        Latet masked it (or was resumed from then): ``inherited`` says so."""
        data, error = await self._guard(request, session_fields=True)
        if error is not None:
            return error
        assert data is not None
        key = _session_key(data.get("session"))
        raw = [s for s in data.get("slots") or [] if isinstance(s, dict) and isinstance(s.get("text"), str)]
        slots = [(s["text"], _kind(s.get("kind")), bool(s.get("from_model"))) for s in raw]
        history = data.get("history")
        history = history if isinstance(history, int) and not isinstance(history, bool) and history > 0 else 0
        try:
            result, slots = await self.mediator.run_bridge(self._verify, data, slots, key)
        except _ProtectedRequest:
            return _protected_request()
        blocks = [x for x in result.leaks if x.blocks]
        inherited = bool(blocks) and all(0 <= x.slot < history for x in blocks)
        if blocks:
            emit_advisory(self.request_audit, 6, reason_present=True)
        if blocks and self.recorder is not None:
            self._record_block(data.get("session"), key, slots, result, inherited)
        leaks = [({"type": x.etype, "kind": x.kind.value, "preview": x.preview, "new": x.new}, x) for x in result.leaks]
        blocking = [d for d, x in leaks if x.blocks]
        flagged = [d for d, x in leaks if not x.blocks]
        return JSONResponse({"blocking": blocking, "flagged": flagged, "inherited": inherited})

    def _verify(
        self, data: dict[str, Any], slots: list[tuple[str, SlotKind, bool]], key: str
    ) -> tuple[VerifyResult, list[tuple[str, SlotKind, bool]]]:
        """The texts, and the text read in each image (an image Latet painted itself is not read again)."""
        for text, _, _ in slots:
            _screen_text(text)
        session = self._session(data)
        slots = list(slots)
        for given in data.get("images") or []:
            if not isinstance(given, dict) or not isinstance(given.get("data"), str):
                continue
            media = str(given.get("media_type") or "image/png")
            holder = {"data": given["data"], "media_type": media}
            ref = ImageRef(holder, "data", "base64", media, _kind(given.get("kind")), 0)
            work = self.mediator.read_image(ref, session, modify=False)
            if work is not None and work.slot is not None:
                _screen_text(work.text)
                slots.append((work.text, SlotKind.IMAGE_TEXT, False))
        verifier = self.mediator.verifier
        written = partial(verifier.written, session.key)  # what the model wrote, exactly so, leaves
        scope = self.engine.scope(session)
        # A card's or a phone's fake of the vault written as its digits alone leaves, wherever the turn holds it: the
        # last step writes one in a tool's result where the hook's calls put numbers back, and the model's calls hold
        # their numbers as it wrote them (``fakes_in``, the gateway's own judgment: Task 12's review, M3).
        fakes = fakes_in(self.engine.vault, (text for text, _, _ in slots))
        # What left before in it, and what is recorded as sent now, is what left to its provider.
        result = verifier.verify(
            slots, key, scope=scope, written=written, upstream=self._provider(key), fakes_written=fakes
        )
        return result, slots

    def _record_block(
        self, session_id: Any, key: str, slots: list[tuple[str, SlotKind, bool]], result: Any, inherited: bool
    ) -> None:
        """The plugin's final check stopped a request inside Claude Code: show it in the dashboard too
        (it never reached the proxy)."""
        assert self.recorder is not None
        reason = HISTORY_REASON if inherited else "stopped by the Claude Code plugin before it was sent"
        texts = [ObservedText(text, kind, from_model) for text, kind, from_model in slots]
        session = self.engine.session(key)
        seen = observed("final-check", session, reason, blocks=texts, leaks=result.leaks, history=inherited)
        self.recorder.finish(_observation(session_id, "/plugin/final-check", seen))
