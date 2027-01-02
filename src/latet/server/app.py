"""An instance of a Latet server: its parts (``Server``, made by ``open_server``), its ear on Valkey (``listen``), its
beat (``beat``) and its app (``create_server_app``), the gate (``ServerGate``) in front of every request.

``open_server`` starts an instance only on the database it belongs to: the schema this Latet's, the master key the one
the database was first started with, Valkey answering with the server's password. What it opened is closed when any
step fails. Every key it gives its parts comes from the master key: the bus's, the credentials' (tokens, keys, codes,
administration tokens), the administration log's, the sign-ins'.

The ear hands every message to ``Server.heard``. A space applies what concerns it in order, in its own time
(``Spaces``); an identity disabled, removed, its token revoked or its key rotated has its space closed at once on every
instance (Ruling 22; a rename updates the space in place; the instance that makes the change closes it first, whatever
becomes of the message: the machines' ``DELETE token``, the administration), then its dashboard sessions and codes and
its AWS sessions ended off the ear, and on ``removed`` every family of keys Valkey keeps for it, once, by the instance
that takes the purge's lock; a clean-up that fails is said by its error's type and tried again by the beat's check
(``Server.check``, which also catches up the spaces that missed a change). When the connection to Valkey drops, or the
beat finds the ear silent (no beat of its own heard for three beats: R-14), what was published meanwhile is lost: the
instance closes its spaces and forgets what it kept, then listens again.

The gate answers only the server's own name, but for health and readiness, which a load balancer asks by an instance's
address and which say their state and nothing else (Ruling 12, S15). An identity's address (``/u/<route key>/...``)
leads to its space, never asked of a web page: its proxy routes by the route key alone (Ruling 17), its computer's calls
(``computer_call``: the bridge, ``/_latet/engine/v1/``, and the CLI's two by POST, each written as it is read) with its
own token only, a person's alone for the CLI's two, one at a time and some a minute for each identity, and nothing else
of ``/_latet``, which its space's app also mounts and would trust for it, nor what a proxy added to the request (the
client's address, the server's own name: ``_unproxied``). The dashboard's API leads to the space of the person signed
in, and refuses a request a page of another site made before anything is looked up. The applications API
(``/_latet/apps/v1``) leads to the space of the API key whose token a request carries in its one ``Authorization:
Bearer`` header, with what the token may do, never a page's request nor a person's token (``_apps``). A token, an
address or a dashboard's session this instance holds in its memory (a few seconds after it found it, dropped at once on
every instance when it ends or its identity changes: ``live.SIGNINS``, ``Server.heard``) costs no store; a token, an
address or a session it does not hold is checked by the limiter the machines' calls and the administration share
(``machines.checked``: the client's address takes a slot of its window before anything is looked up, R-6, and one found
good within the hour is looked up past it), one request at a time for each (``Server.lookups``), in the gate's own
threads, and a store that does not answer refuses the request (503), as do those threads when too many calls wait for
them already (with ``Retry-After``). A client's address that the limiter found past its limit (or its IPv6 /48) is
refused on the event loop until its window ends, no thread taken (``machines.Limits``), and so is what the instance does
not hold while those threads are busy (``machines.CREDENTIALS_BUSY``, 503), but a credential found valid on any
instance, which Valkey is asked about a batch at a time (``machines.admitted``). A dashboard's sign-in link takes a slot
of its address's one budget of misses too (``machines.miss_key``): its codes that open nothing are misses, and past the
limit they are refused on the event loop, for as long as anyone behind the address keeps spending it; a browser opened
it, so each of its refusals sends it back to the dashboard's page, which says why (``?login=expired``, ``limited``,
``busy``). Every 429 of a limit says ``Retry-After``, and every refusal of the server's own is paced in the log
(``REFUSED``). An identity has ``requests_in_flight`` requests to its destinations in flight on an instance at most (the
answers being restored cost the event loop that every identity shares): past it, 429 with ``Retry-After``; and as many
of its application requests apart. Every answer says ``nosniff``, the machines' calls, the sign-in, every answer under
an identity's address and the applications API's ``no-store``, and those two a sandbox for a browser, no cookie of
Latet's nor one outside the identity's address set from them (``AnswerHeaders``); a body is bounded on the wire
(``BodyLimit``) and once decoded (the space's mediator).

Who calls: the event loop ``heard`` and ``listen`` (no lock taken, no round trip made on it but the Live Reviewer's and
the feeds', bounded by the bus's ``SOCKET_TIMEOUT``: R-7); the beat ``check`` (its query in a thread); the gate and the
routes, whose calls that answer in milliseconds (the limits, the lookups, the sessions) run in the gate's threads
(``machines.pre_auth``) and whose writes in threads of their own (``machines.in_store``), readiness's pings and the
beat's own message each in threads of their own."""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import logging
import os
import secrets
import time
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.middleware import Middleware
from starlette.requests import Request, cookie_parser
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from latet import __version__
from latet.api.rest import (
    _SECURITY_HEADERS,
    ACTING,
    API,
    COOKIE,
    DOCS,
    DOCS_DIR,
    NO_COMPUTER,
    UI,
    WEB_DIR,
    docs_file,
    docs_headers,
    ui_file,
)
from latet.config import data_dir
from latet.edition import Community, Edition, server_edition
from latet.engine.detectors.latet import starts_a_secret
from latet.floor import FloorUnavailable, unavailable
from latet.gateway import stopping as gateway_stopping
from latet.gateway.coverage import EnvelopeRefused, preflight_scope
from latet.gateway.launch_ingress import valid_launch_scope
from latet.gateway.launch_keys import RecoveryFence, canonical_launch_key
from latet.gateway.security import BodyLimit, refuse, url_hosts
from latet.logline import Paced, described, since
from latet.server import live, logs, queue
from latet.server.admin import Refusals, admin_routes
from latet.server.audit import AuditLog
from latet.server.bus import Bus
from latet.server.db import Database, check_schema
from latet.server.grants import bridge_needs
from latet.server.identities import IDENTITY_ID, AdminTokens, Identities
from latet.server.instance import process_memory
from latet.server.launch_controls import LAUNCH_HOLD_TICKET, LaunchHoldAdmission, launch_control, launch_hold
from latet.server.launch_mutations import LAUNCH_MUTATION, LaunchMutations
from latet.server.launch_records import check_launch_registry
from latet.server.launch_sweep import LaunchSweep
from latet.server.launches import LaunchAuthority
from latet.server.live import SIGNINS, ChainVerdicts, ValkeyAwsSessions, ValkeySignIns, Via
from latet.server.logs import REFUSED, RequestLog
from latet.server.machines import (
    LOOKUP_LIMIT,
    LOOKUP_WINDOW,
    RETRY_AFTER,
    Known,
    Limits,
    OneAtATime,
    StoresUnavailable,
    TooManyMisses,
    admitted,
    bearer_of,
    bucket_of,
    checked,
    client_of,
    counted,
    from_a_page,
    given_back,
    in_store,
    machine_routes,
    miss_key,
    pre_auth,
    secret_grant,
    token_of,
)
from latet.server.master import MasterKey, check_master_key
from latet.server.metrics import Metrics
from latet.server.settings import APPS_API, SERVER_API, ServerSettings, read_secret_file
from latet.server.shared import SharedSettings, StaleSettings
from latet.server.space_parts import ValkeyHour
from latet.server.spaces import IdentityUnavailable, Spaces, SpaceUnavailable
from latet.server.spaces import _long as space_long
from latet.server.start_errors import SettingRefused, ValkeyUnavailable
from latet.server.tokens import is_route_key
from latet.server.workers import INSTANCE_ID, TELEMETRY, beat_checked, legacy_beat
from latet.state.local import CODE_TTL, SESSION_TTL
from latet.waiting import shielded

if TYPE_CHECKING:
    from latet.server.grants import Grant
    from latet.server.identities import Identity
    from latet.vision.pool import ServerReading  # NumPy: the ocr extra

log = logging.getLogger(__name__)

# What an instance hears. The Enterprise Edition hears its own channels (ee:*) on a listener of its own.
CHANNELS = ["identity:*", "shared", "identities", SIGNINS, "approvals:*", "feed:*", "beat"]
RETRY_SECONDS = 1.0  # after the connection to Valkey drops, before listening again
# The events of an identity that close its space on every instance (Ruling 22): what a revoked token or a rotated key
# opened ends with it, its long connections (a WebSocket, a stream, the plugin's poll) too. A rename updates it.
_CLOSING = ("disabled", "removed", "revoked", "rotated")
# The events that end an identity's dashboard sessions and codes and its AWS sessions, on every instance that hears
# them (a token revoked ends the person's sign-ins too: the computer that held it may be gone).
_ENDING = ("disabled", "removed", "revoked", "rotated")
# Every family of keys Valkey keeps for an identity, each named ``<family>:<identity>`` or begun so: what goes when it
# is removed (R-21). Its jobs' locks, its rate limits and the purge's own mark end by themselves.
FAMILIES = (*live.FAMILIES, *queue.FAMILIES)
PURGE_SECONDS = 300.0  # the purge's lock, for the instance that takes it (one scan of Valkey's keys)
PURGED_SECONDS = 86_400.0  # the mark that an identity's keys are purged, for the instances that come late


def server_reading(settings: ServerSettings) -> ServerReading | None:
    """The bounds of the text recognitions an instance's spaces share, its settings': ``ocr_readers`` left unset is its
    default, or the processors this instance may use when they are fewer (``vision.pool.usable_cpus``). None where the
    ``ocr`` extra is not installed: its spaces read no image. Raises SettingRefused (a ValueError), in words that name
    the setting and the numbers, for ``ocr_readers`` given past those processors, which would share them past what each
    reader was given."""
    from latet.vision import models

    if not models.runtime_available():
        return None
    from latet.vision import pool

    processors = pool.usable_cpus()
    readers = settings.ocr_readers
    if "ocr_readers" in settings.model_fields_set:
        if readers > processors:
            raise SettingRefused(
                f"ocr_readers is {readers}, more than the {processors} processors this instance may use (with several "
                "workers, a worker's share of the machine's): each text recognition reads with a share of them, so set "
                "it to that many at most"
            )
    else:
        readers = min(readers, processors)
    return pool.ServerReading(readers, settings.ocr_wait_seconds, settings.ocr_read_seconds)


@dataclass(frozen=True, slots=True)
class _ProtectedLaunchPrepare:
    epoch: str

    def prepare(self) -> RecoveryFence:
        return {"epoch": self.epoch, "retirement": 0}


@dataclass(eq=False)
class Server:
    settings: ServerSettings
    db: Database
    bus: Bus
    master: MasterKey
    identities: Identities
    admin: AdminTokens
    audit: AuditLog
    shared: SharedSettings
    sign_ins: ValkeySignIns
    edition: Edition = field(default_factory=Community)  # E1 gives each server its own (open_server)
    # E0c: this instance's metrics, which later parts add to as soon as the server is open, served or not.
    metrics: Metrics = field(default_factory=Metrics, repr=False)
    clock: Callable[[], float] = time.time
    data: Path = field(default_factory=data_dir)  # the instance's models
    reviewer_key: str | None = field(default=None, repr=False)  # read once; never an identity's setting
    listening: asyncio.Event = field(default_factory=asyncio.Event)  # Valkey's messages are heard
    # Set once the uvicorn server that runs this instance has begun to stop and takes no new connection, for every
    # space's app (``watch_stopping``); None outside the app's lifespan, which makes it.
    stopping: asyncio.Event | None = field(init=False, default=None, repr=False)
    # Its number among the workers of `latet server run --workers` (Task 10), which its beat says; None: it runs alone.
    worker: int | None = None
    # Who hears its beat on this machine (a worker's supervisor: ``workers.worker_main``), handed what the beat says in
    # the beat's thread before Valkey is asked; it never waits.
    reporting: Callable[[dict[str, Any]], None] | None = field(default=None, repr=False)
    # Made by each process, never given: what this instance's spaces' announcements and its counts in Valkey name.
    instance: str = field(init=False, default_factory=lambda: secrets.token_hex(6))
    # Whether its last beat found it ready, as ``/_latet/ready`` answers: what its beat says.
    ready: bool = field(init=False, default=False)
    spaces: Spaces = field(init=False)
    launch_holds: LaunchHoldAdmission = field(init=False, default_factory=LaunchHoldAdmission, repr=False)
    launch_prepare: _ProtectedLaunchPrepare | None = field(default=None, repr=False, kw_only=True)
    launch_authority: LaunchAuthority | None = field(default=None, repr=False, kw_only=True)
    launch_mutations: LaunchMutations = field(init=False, default_factory=LaunchMutations, repr=False)
    launch_sweep: LaunchSweep = field(init=False, default_factory=LaunchSweep, repr=False)
    # When this instance last heard its own beat (time.monotonic), or last subscribed: R-14's silence is measured so.
    beat_heard: float = field(init=False, default=0.0)
    # What was found valid in the last hour, here or on another instance (``machines.Known``, kept in Valkey too):
    # tokens and API keys, route keys, dashboard sessions. One of them skips its bucket's limit, and is looked up all
    # the same.
    known_secrets: Known = field(init=False, repr=False)
    known_routes: Known = field(init=False, repr=False)
    known_sessions: Known = field(init=False, repr=False)
    known_codes: Known = field(init=False, repr=False)
    redeeming: set[bytes] = field(init=False, default_factory=set, repr=False)  # event loop only; no sessions shared
    _redeeming_tasks: set[asyncio.Task[tuple[str | None, bool]]] = field(init=False, default_factory=set, repr=False)
    # The buckets the shared limiter found past their limit, remembered so until their window ends: their credentials
    # are refused on the event loop, no thread taken, no round trip (``machines.Limits``).
    limits: Limits = field(init=False, default_factory=Limits, repr=False)
    # The lookups of tokens, route keys and dashboard sessions under way: one at a time for each credential
    # (``machines.OneAtATime``).
    lookups: OneAtATime = field(init=False, default_factory=OneAtATime, repr=False)
    # The beat's verdict on the administration log's chain: one reader for the instance, which never goes back to a
    # verdict older than one it kept or read (``live.ChainVerdicts``).
    chain: ChainVerdicts = field(init=False, repr=False)
    # The administration's refusals not recorded one by one, counted, and written once a minute by the beat.
    refusals: Refusals = field(init=False, default_factory=Refusals, repr=False)
    # The new cards each requester opened in the hour on every instance, counted in Valkey (``space_parts.ValkeyHour``):
    # one for the instance, whose every card book weighs it, so that a Valkey that does not answer is asked nothing by
    # any of them for a while.
    card_hour: ValkeyHour = field(init=False, repr=False)
    _ear: asyncio.Task[None] | None = field(init=False, default=None, repr=False)
    _cleanups: dict[str, bool] = field(init=False, default_factory=dict, repr=False)  # id: whether it was removed
    _cleaning: asyncio.Task[None] | None = field(init=False, default=None, repr=False)
    _unended: Paced = field(init=False, default_factory=Paced, repr=False)  # failed clean-ups, said once a minute
    # The bounds of the text recognitions this instance's spaces share, its settings' (``server_reading``), read once
    # when it is made: every space of the instance reads through the one pool they make, whatever its processors become
    # later. None where the ``ocr`` extra is not installed.
    reading: ServerReading | None = field(init=False, default=None, repr=False)

    def __post_init__(self) -> None:
        self.reading = server_reading(self.settings)
        self.spaces = Spaces(self, launch_holds=self.launch_holds, launch_mutations=self.launch_mutations)
        self.launch_holds.bind_budget(self.spaces.launch_fits)
        self.chain = ChainVerdicts(self.bus, self.master, clock=lambda: self.clock())  # the instance's clock, as it is
        known = self.master.derive(b"known")  # the same on every instance: what one found valid, another knows
        self.known_secrets = Known(self.bus, known, kind="secret")
        self.known_routes = Known(self.bus, known, kind="route")
        self.known_sessions = Known(self.bus, known, kind="session")
        self.known_codes = Known(self.bus, known, kind="code", seconds=CODE_TTL, memory=False)
        self.sign_ins.code_redeemed = self.known_codes.forget
        self.card_hour = ValkeyHour(self.bus)

    def ear_silent(self, after: float) -> bool:
        """Whether this instance listens and has heard no beat of its own (the beat publishes one every few seconds,
        R-14) for ``after`` seconds since it subscribed: its connection is open and delivers nothing."""
        return self.listening.is_set() and time.monotonic() - self.beat_heard > after

    def silenced(self) -> None:
        """The beat found the ear silent: it is cancelled, and ``listen`` does what it does for a lost connection (the
        spaces closed, what the instance kept forgotten, ``listening`` cleared), then listens again."""
        ear = self._ear
        if ear is not None and not ear.done():
            ear.cancel()

    async def end_identity(
        self, identity_id: str, run: Callable[..., Awaitable[object]], *, wait: bool = True, removed: bool = False
    ) -> str | None:
        """What a call that ends an identity ends before it answers: its space on this instance (``wait``: until it is
        closed), then, in the caller's own threads (``run``), its dashboard sessions and codes and its AWS sessions.
        When Valkey fails, the clean-up tries again at each beat; on ``removed`` it also takes every key Valkey keeps
        for it. The type of the first failure, for the caller to say; None when all ended."""

        def sessions() -> None:
            _, failures = self._end(identity_id, False)
            if failures:
                raise failures[0]  # for ``run``, which may say what its work raised

        await self.spaces.drop(identity_id, wait=wait)
        failed: str | None = None
        try:
            await run(sessions)
        except Exception as exc:  # its words can name Valkey's address: only its type goes
            failed = type(exc).__name__
        if removed or failed is not None:
            self._clean(identity_id, removed=removed)
        return failed

    def _purge(self, identity_id: str) -> bool:
        """On ``removed`` (R-21): every family of keys Valkey keeps for the identity gone, once, by the instance that
        takes the purge's lock (its change counts, its vault's and its settings', went with its row in PostgreSQL), and
        finds no mark of it done there: another instance may have purged it and let the lock go since the look before
        the lock (on 0.19.1's public CI two instances purged one identity). True when it is done, here or before; False
        when another instance purges it now (asked again at the next check).
        Whoever has Valkey's password can hold the lock or write the mark that says it is done: what is left then ends
        by its own lifetimes, a week and a day at most."""
        if self.bus.get(f"purged:{identity_id}") is not None:
            return True
        with self.bus.lock(f"purge:{identity_id}", PURGE_SECONDS) as mine:
            if not mine:
                return False
            if self.bus.get(f"purged:{identity_id}") is not None:
                return True
            self.bus.purge_families(identity_id, FAMILIES)
            self.bus.set(f"purged:{identity_id}", b"1", PURGED_SECONDS)
        return True

    def _end(self, identity_id: str, removed: bool) -> tuple[bool, list[Exception]]:
        """In a worker thread: what the identity kept in Valkey ended, its dashboard sessions and codes, its AWS
        sessions, and on ``removed`` every key it kept (``_purge``). Any instance may do it (the keys are shared), and
        each session is listed for its identity, so no scan of Valkey's keys is made. Each part is ended whatever
        another's failure (a key of the wrong type, written by hand under one of its lists, stops no other part, the
        purge least of all). Whether it is all done, and the errors met, to be said by their types alone."""
        aws = ValkeyAwsSessions(self.bus, self.master, identity_id, clock=self.clock)
        steps: list[Callable[[], object]] = [functools.partial(self.sign_ins.end, subject=identity_id), aws.drop_all]
        if removed:
            steps.append(functools.partial(self._purge, identity_id))
        done, failures = True, []
        for step in steps:
            try:
                done = step() is not False and done
            except Exception as exc:
                failures.append(exc)
        return done and not failures, failures

    def _clean(self, identity_id: str, *, removed: bool) -> None:
        """What the identity kept in Valkey ended, off the ear; a failure is tried again by the beat's check."""
        if IDENTITY_ID.fullmatch(identity_id) is None:
            return
        self._cleanups[identity_id] = self._cleanups.get(identity_id, False) or removed
        if self._cleaning is None or self._cleaning.done():
            self._cleaning = asyncio.get_running_loop().create_task(self._cleaned(), name="latet-cleanups")

    async def _cleaned(self) -> None:
        tried: set[tuple[str, bool]] = set()
        while todo := [(i, removed) for i, removed in self._cleanups.items() if (i, removed) not in tried]:
            for identity_id, removed in todo:
                tried.add((identity_id, removed))
                try:
                    done, failures = await asyncio.to_thread(self._end, identity_id, removed)
                except RuntimeError:  # the threads of the process are let go: it stops
                    return
                if failures and (count := self._unended.due()):
                    log.warning(
                        "what %s kept in Valkey could not all be ended on this instance (%s): the beat tries again%s",
                        identity_id,
                        ", ".join(type(exc).__name__ for exc in failures),  # their words can name Valkey's address
                        since(count),
                    )
                if done and self._cleanups.get(identity_id) == removed:
                    del self._cleanups[identity_id]

    async def heard(self, channel: str, message: Mapping[str, Any]) -> None:
        """A message published by an instance, this one too: what it changes here."""
        if channel == "beat":
            if message.get("instance") == self.instance:
                self.beat_heard = time.monotonic()
            return
        if channel == SIGNINS:  # a session or a person's sessions ended on an instance: dropped from this one's memory
            self.sign_ins.heard(message)
            return
        if channel == "identities":
            identity_id = message.get("id")
            if not isinstance(identity_id, str):
                return
            self.identities.forget(identity_id)
            self.sign_ins.forget(subject=identity_id)  # its sessions are looked up again: disabled, removed, revoked
            event = message.get("event")
            if event in _CLOSING:  # first, whatever follows fails
                await self.spaces.drop(identity_id, wait=False)
            elif event == "updated":
                self.spaces.updated(identity_id)
            if event in _ENDING:
                self._clean(identity_id, removed=event == "removed")
            elif event == "enabled" and self._cleanups.get(identity_id) is False:
                # A clean-up still pending from before is over: tried again now, it would end the sessions the person
                # opens from here on.
                del self._cleanups[identity_id]
            return
        if channel == "shared":
            self.shared.forget()
        await self.spaces.message(channel, message)

    async def check(self) -> None:
        """The beat's check (Task 14 runs it every few seconds): ``Spaces.check``, an identity it finds disabled, gone
        or short of a token its space was built with (its message lost) forgotten and ended as its message would have,
        and every clean-up that failed tried again."""
        for identity_id, gone in await self.spaces.check():
            self.identities.forget(identity_id)
            self._clean(identity_id, removed=gone)
        if self._cleanups and (self._cleaning is None or self._cleaning.done()):
            self._cleaning = asyncio.get_running_loop().create_task(self._cleaned(), name="latet-cleanups")
        self.spaces.kick_status()  # security/forget/cleanup scheduling precede optional D2

    def instances(self) -> list[dict[str, Any]]:
        """In a worker thread: the server's instances alive now, every worker of every machine
        (``alive_instances``). Raises what Valkey's client raises."""
        return alive_instances(self.bus)[0]

    def instances_read(self) -> tuple[list[dict[str, Any]], bool]:
        """``instances``, and whether every key was read to find them (False: the list was cut at its bound, and an
        instance may be alive and not listed), as the status says both. Raises what Valkey's client raises."""
        return alive_instances(self.bus)

    def close(self) -> None:
        """Its metrics, its edition, its spaces' threads, then its connections to Valkey and PostgreSQL (its app's
        lifespan has closed its spaces)."""
        self.launch_mutations.stop()
        self.launch_mutations.require_drained()
        self.metrics.close()  # first: no scrape asks the stores once they close, and no report reaches a closed server
        self.edition.close()  # E1's listens on Valkey in a thread of its own: it stops before the connections go
        self.spaces.shutdown()
        self.bus.close()
        self.db.close()


def _asked(bus: Bus) -> None:
    """Valkey asked once, with the server's password. Raises ValkeyUnavailable, raised once the driver's error is
    handled, so that no traceback shows its words."""
    kind = ""
    try:
        bus.client.ping()
    except Exception as exc:  # its words can name the address: only its type goes
        kind = type(exc).__name__
    if kind:
        raise ValkeyUnavailable(
            f"Valkey (valkey_url) refused this instance or did not answer in time ({kind}): check its address and its "
            "password (valkey_password_file)"
        )


def reviewer_key_of(settings: ServerSettings, master: MasterKey) -> str | None:
    """The reviewer's own key, never another setting's file, a master-key version or a server credential."""
    path = settings.reviewer_key_file
    if path is None:
        return None
    for name in ("master_key_file", "database_password_file", "valkey_password_file", "metrics_token_file"):
        other = getattr(settings, name)
        same = False
        with contextlib.suppress(OSError, ValueError):  # unusable files are refused by their own read below
            same = other is not None and path.samefile(other)
        if same:
            raise SettingRefused(f"reviewer_key_file names the file of {name}: the reviewer needs a key of its own")
    key = read_secret_file(path, "reviewer_key_file")
    if master.is_version(key):
        raise SettingRefused("reviewer_key_file holds a version of the master key: the reviewer needs a key of its own")
    if starts_a_secret(key):
        raise SettingRefused("reviewer_key_file holds a server token or API key: the reviewer needs a key of its own")
    return key


def open_server(
    settings: ServerSettings,
    *,
    clock: Callable[[], float] = time.time,
    schema: str = "latet",
    prefix: str = "latet:",
    data: Path | None = None,
    one_shot: bool = False,
) -> Server:
    """An instance of a Latet server: its master key, PostgreSQL in ``schema`` (which must be this Latet's: `latet
    server migrate` brings it there), Valkey under ``prefix``, its models in ``data`` (Latet's data folder);
    ``one_shot``: a command's that does one thing and closes it (`latet server init`), whose edition starts no work
    that would outlive it (``EditionContext.one_shot``). Raises
    MasterKeyError (no master key, or not the one the database was first started with), SchemaMismatch, DatabaseError
    (PostgreSQL cannot be reached or asked, by the type of its error), ValueError (an address or a schema the driver
    refuses, quoting none of it; more text recognitions than processors: ``server_reading``; an unusable
    ``reviewer_key_file``) or ValkeyUnavailable: the
    instance does not start, and what it opened is closed."""
    server_reading(settings)  # first: nothing is opened for an instance that would not start
    if os.environ.get("SSLKEYLOGFILE"):  # said, never where: Python's TLS writes every session's keys to that file
        log.warning(
            "SSLKEYLOGFILE is set: the keys of this instance's TLS connections (to PostgreSQL, Valkey, the providers) "
            "are written to that file, and whoever reads it reads what they carry. Unset it"
        )
    master = MasterKey.load(settings)
    reviewer_key = reviewer_key_of(settings, master)  # before any service is opened
    if "LATET_LLM_API_KEY" in os.environ:
        log.warning(
            "LATET_LLM_API_KEY is set: a Latet server does not read it; the local reviewer's key comes from "
            "reviewer_key_file (LATET_SERVER_REVIEWER_KEY_FILE)"
        )
    db = Database(
        settings.database_url,
        schema=schema,
        connect_timeout=settings.database_connect_timeout,
        max_size=settings.database_pool,
    )
    bus: Bus | None = None
    try:
        check_schema(db)
        launch_keys = check_launch_registry(db, master)
        check_master_key(db, master, clock=clock)  # before the bus: no message is signed or heard with a wrong key
        # Every message signed and checked; its calls share ``valkey_connections`` connections at most.
        bus = Bus(
            settings.valkey_url, prefix=prefix, key=master.derive(b"bus"), connections=settings.valkey_connections
        )
        _asked(bus)
        credentials = master.derive(b"credentials")
        edition = Community()  # the rules for everyone in force are the edition's: none in the Community Edition
        server = Server(
            settings, db, bus, master, Identities(db, bus, key=credentials, clock=clock),
            AdminTokens(db, key=credentials, clock=clock, default_days=settings.admin_token_days),
            AuditLog(db, key=master.derive(b"audit"), clock=clock),
            SharedSettings(db, bus, master, clock=clock, rules=edition.shared_rules),
            ValkeySignIns(bus, master, clock=clock), clock=clock, data=data or data_dir(), reviewer_key=reviewer_key,
            edition=edition, launch_prepare=_ProtectedLaunchPrepare(launch_keys.epoch.hex()),
            launch_authority=LaunchAuthority._from_keys(db, bus, launch_keys),
        )  # fmt: skip
    except BaseException:
        if bus is not None:
            bus.close()
        db.close()
        raise
    try:
        # One edition for every space on this instance: it counts people and API keys, and gives the rules for everyone.
        server.edition = server_edition(server, one_shot=one_shot)
        server.shared.rules = server.edition.shared_rules
        # A new floor (Latet Enterprise) reaches every space here through the spaces, each in its own worker: no space
        # watches the edition itself.
        server.edition.watch(server.spaces.floor_changed)
    except BaseException:
        try:
            server.close()  # all it opened: its edition, its metrics, its spaces' threads, Valkey and PostgreSQL
        except Exception as exc:  # the error that stopped the start is the one raised; this one by its type
            log.warning("an instance that did not start could not close all it opened (%s)", type(exc).__name__)
        raise
    return server


async def listen(server: Server) -> None:
    """The instance's ear: every message of ``CHANNELS`` handed to ``server.heard``, ``server.listening`` set while they
    are heard. When the connection to Valkey drops, or the beat finds the ear silent (``Server.silenced``), what was
    published meanwhile is lost: the instance closes its spaces (in the background: it listens again without waiting
    for them) and forgets what it kept, so that all is read again from PostgreSQL, and listens again after
    ``RETRY_SECONDS``. Cancelled, it stops listening, ``listening`` cleared."""
    try:
        while True:
            ear = asyncio.create_task(_hear(server), name="latet-ear")
            server._ear = ear
            try:
                await asyncio.wait([ear])
            except asyncio.CancelledError:
                ear.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await ear
                raise
            if ear.cancelled():
                log.warning("this instance's ear went silent: its spaces are closed, and it listens again")
            elif (error := ear.exception()) is not None:
                log.warning(
                    "the connection to Valkey was lost (%s): this instance's spaces are closed", type(error).__name__
                )
            else:
                log.warning("the connection to Valkey ended: this instance's spaces are closed")
            server.listening.clear()
            await server.spaces.close(wait=False)
            server.identities.forget()
            server.shared.forget()
            await asyncio.sleep(RETRY_SECONDS)
    finally:
        server.listening.clear()
        server._ear = None


async def _hear(server: Server) -> None:
    """One subscription of the ear, until its connection drops (it raises) or it is cancelled."""
    server.beat_heard = time.monotonic()  # a subscription that begins has heard nothing yet, its own beat included
    async with contextlib.aclosing(server.bus.listen(*CHANNELS, ready=server.listening)) as messages:
        async for channel, message in messages:
            try:
                await server.heard(channel, message)
            except Exception as exc:  # one message that cannot be applied stops none of the others
                log.warning(
                    "a message on the %s channel could not be applied (%s)",
                    channel.partition(":")[0],
                    type(exc).__name__,
                )


# --- the app: its gate, its beat, its routes --------------------------------------------------------------------------

ANY_HOST = ("/_latet/health", "/_latet/ready")  # a load balancer asks an instance by its own address
STARTUP_SECONDS = 10.0  # how long an instance waits to hear Valkey before it answers
BEAT_SECONDS = 10.0
ALIVE_MS = 30_000  # an instance that has not said it is alive for this long counts no dashboard
# The server's instances, by when each last beat: a sorted set of their ids alone, which the status reads
# (``Server.instances``). An id whose beats stopped this long ago leaves it; the status reads the newest alone.
INSTANCES = "instances"
INSTANCES_KEPT_MS = 10 * ALIVE_MS
INSTANCES_LISTED = 256
# Latet 0.10 and older beat with their key alone (``instance:<id>`` holding ``OLDER_BEAT``): no place among
# ``INSTANCES``, no version. The status and a migration find them by a read of the bus's own ``instance:*`` keys
# (``Bus.names``), ``INSTANCE_PAGES`` pages of a scan and ``INSTANCE_KEYS`` keys at most: never on a request's path.
OLDER_BEAT = b"1"
INSTANCE_PAGES = 10_000
INSTANCE_KEYS = 4 * INSTANCES_LISTED
FLUSH_SECONDS = 60.0  # what the log counted and has not said yet is said once a minute (``latet.server.logs.flush``)
READY_SECONDS = 1.0  # how long one look at the stores answers readiness, whoever asks (the pre-read's M2)
CROWDED_RETRY_AFTER = 2  # seconds an identity past its requests in flight is told to wait (``Retry-After``)
# WebSockets one identity holds open on an instance at most: each holds a connection to its destination, and only a turn
# being answered counts in its requests in flight.
SOCKETS_PER_IDENTITY = 64
LONG_PER_IDENTITY = 64
STREAMS_PER_IDENTITY = 4
_ENGINE = "/_latet/engine/v1/"  # the plugin's bridge, under /_latet where an identity's address leads
# The bridge's methods (``Bridge.routes``): by any other, or as a WebSocket, nothing of Latet's answers under /_latet.
_ENGINE_METHODS = frozenset({"GET", "POST", "DELETE"})
# What a computer calls under /u/<route>/_latet with the identity's own token (x-latet-token), written as it is read:
# the plugin's bridge (E0b), and the CLI's two (E0c), by POST alone.
_COMPUTER_CALLS = frozenset({"/_latet/admin/destinations", "/_latet/admin/user-name"})
# The CLI's two calls, which a computer makes at an agent's start: one at a time for each identity on an instance
# (``Retry-After: 1``), and this many in this window for each identity on the server, both counted together.
COMPUTER_CALL_LIMIT = 30
COMPUTER_CALL_WINDOW = 60.0
_UNAVAILABLE = "the server cannot answer now: try again in a moment"
# An address calls a model through Latet, which masks what goes and restores what comes back, and the plugin's bridge
# restores an agent's texts: neither writes an entry of the administration log for each restore. The refusal of an
# address whose token does not serve agents (``Grant.gateway``: a token added to an API key, Ruling T13b), on a provider
# route, a WebSocket or the bridge, and of a bridge call made with such a token, before its space is asked.
_NO_GATEWAY = "this token calls the applications API alone: an agent calls through Latet with the key's first token"
# The applications API's refusals of a token (``ServerGate._apps``): none in its one header, or a person's.
_NO_BEARER = "the applications API takes an API key's token: Authorization: Bearer"
_NOT_A_KEY = "the applications API takes an API key's token"
_CHALLENGE = ((b"www-authenticate", b"Bearer"),)
_CROWDED_KEPT = 10_000  # identities whose requests past the cap are said once a minute each, at most
# The beat's own message, in a thread no other work holds up: a beat that waited behind a slow job (or behind the
# spaces' builds, in the default executor) would make the instance's ear look silent (R-14) and close every space.
_BEATING = ThreadPoolExecutor(1, thread_name_prefix="latet-beat")
# Readiness's pings, one for each store, in threads of their own: behind the credentials' threads, which anyone can keep
# busy with credentials refused, a load balancer's probe would time out and take the instance out of rotation.
_READINESS = ThreadPoolExecutor(2, thread_name_prefix="latet-ready")
_PRUNES = Paced()  # the administration log's prunes that failed: once an hour at most, each said


_SIGN_IN = f"{UI}/login"
# What a proxy in front of the server adds to a request (the client's address, the server's own name and network, the
# proxies on the way), by name and by the start of a name: the server's own, never handed to an identity's space, which
# would send it on to the identity's destination.
_PROXY_HEADERS = frozenset(
    {b"forwarded", b"via", b"x-real-ip", b"true-client-ip", b"x-client-ip", b"x-cluster-client-ip", b"cf-connecting-ip"}
)
_PROXY_PREFIX = b"x-forwarded"


def _plain(rest: str, raw: bytes) -> bool:
    """Whether a path under an identity's ``/_latet`` is written as it is read: no escape, no empty, ``.`` or ``..``
    segment. The gate judges the very path its space's router reads, and lets through only one written so."""
    return b"%" not in raw and all(segment not in ("", ".", "..") for segment in rest.split("/")[1:])


def computer_call(rest: str, method: str | None, raw: bytes) -> bool:
    """Whether ``rest``, the path after /u/<route> (``raw`` as the client wrote it), is a call a computer makes with the
    identity's own token: the bridge, by its routes' methods, or one of the CLI's two by POST. Written otherwise (an
    escape, an empty, ``.`` or ``..`` segment), by another method, or as a WebSocket (no method): none."""
    if method is None or not _plain(rest, raw):
        return False
    if rest.startswith(_ENGINE):
        return method in _ENGINE_METHODS
    return method == "POST" and rest in _COMPUTER_CALLS


def _unproxied(headers: list[tuple[bytes, bytes]]) -> list[tuple[bytes, bytes]]:
    """``headers`` without what a proxy added to them (``_PROXY_HEADERS``), in their order."""
    return [
        (name, value)
        for name, value in headers
        if (lowered := name.lower()) not in _PROXY_HEADERS and not lowered.startswith(_PROXY_PREFIX)
    ]


def _from_another_site(scope: Scope) -> bool:
    """Whether a browser says that a page of another site made the request (``sec-fetch-site``: ``cross-site`` or
    ``same-site``, which no page can write itself). A link a person types, opens from a bookmark or from the CLI says
    ``none``, or nothing at all."""
    return any(
        name == b"sec-fetch-site" and value.lower() in (b"cross-site", b"same-site")
        for name, value in scope.get("headers") or []
    )


# What an answer under an identity's address or of the applications API says to a browser, whatever its app said: no
# script runs in it, nothing loads from it, and it has an origin of its own, never the server's (a destination's page
# relayed on the dashboard's origin, the final security review's dashboard L1). Agents and SDKs never read it.
SANDBOXED = b"default-src 'none'; sandbox"


def _cookie_kept(value: bytes, address: bytes | None, request_path: bytes) -> bool:
    """Whether an upstream's ``set-cookie`` (``value``) may reach the client of an answer under the identity's
    address ``address`` (``/u/<route key>``; None: no address, every cookie stays here): one that names no Latet
    cookie (``latet_session``, ``latet_sso``, ``latet_tutorial_…``, in any case, behind a ``__Host-`` or
    ``__Secure-``) and that a browser keeps for a path inside the address, never the dashboard's nor another
    identity's. Read as a browser reads it (RFC 6265, 5.2 and 5.3): the name before the first ``=`` (all of it without
    one: a browser keeps it nameless and sends it as that name); the path of every ``Path`` attribute, the request's
    own (5.1.4) where one does not start with ``/`` or there is none."""
    if address is None:
        return False
    pair, *attributes = value.split(b";")
    name = pair.partition(b"=")[0].strip().lower().removeprefix(b"__secure-").removeprefix(b"__host-")
    if name.startswith(b"latet") or (b"=" in pair and not name):
        return False  # a Latet name, or none before an "=": a browser sends "=latet_session=x" as latet_session's
    own = request_path.rpartition(b"/")[0] if request_path.count(b"/") > 1 else b"/"  # the request's own path (5.1.4)
    paths = []
    for attribute in attributes:
        key, _, found = attribute.partition(b"=")
        if key.strip().lower() == b"path":
            found = found.strip()
            paths.append(found if found.startswith(b"/") else own)
    return all(path == address or path.startswith(address + b"/") for path in paths or [own])


class AnswerHeaders:
    """Every answer of the server says ``x-content-type-options: nosniff`` (the pre-read's M4): no JSON answer, refusal
    or file is ever read by a browser as a page of its own. The machines' calls, the sign-in, every answer under an
    identity's address (``/u/``: the bridge's originals and fakes, the user name's fake, the models' answers restored,
    the gate's own refusals there) and the applications API's (texts masked and restored) also say ``cache-control:
    no-store``, whatever their app said: a token, a sign-in link, a session's cookie or a value is kept by no cache on
    the way, nor by the browser. No CORS header is added anywhere: nothing of the server is to be read from another
    origin.

    An answer under an identity's address relays what its destination said, and a destination can be any host a
    person adds (a page, its cookies); a browser that sends neither ``Origin`` nor ``Sec-Fetch-Site`` (a link opened
    in an old one) is not told from an agent. So those answers, and the applications API's, also say ``SANDBOXED`` as
    their one ``content-security-policy``, and an upstream's ``set-cookie`` reaches the client only where
    ``_cookie_kept`` says so: none of the applications API's, none that names a Latet cookie or leaves the identity's
    address. A WebSocket's handshake is no browser's under ``/u/`` (a browser's always says its ``Origin``, which the
    gate refuses there)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path: str = scope["path"]
        unkept = path in (SERVER_API, _SIGN_IN, APPS_API) or path.startswith((f"{SERVER_API}/", "/u/", f"{APPS_API}/"))
        relayed = path.startswith("/u/") or path == APPS_API or path.startswith(f"{APPS_API}/")
        # The path a browser asked for, as it names it (encoded), and the identity's address in it.
        asked: bytes = scope.get("raw_path") or path.encode()
        route = path.removeprefix("/u/").partition("/")[0] if path.startswith("/u/") else ""
        prefix = f"/u/{route}".encode()
        address = prefix if is_route_key(route) and (asked == prefix or asked.startswith(prefix + b"/")) else None

        async def sending(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers") or [])
                if unkept:
                    headers = [(name, value) for name, value in headers if name.lower() != b"cache-control"]
                    headers.append((b"cache-control", b"no-store"))
                if relayed:
                    headers = [
                        (name, value)
                        for name, value in headers
                        if (lowered := name.lower()) not in (b"content-security-policy", b"clear-site-data")
                        and (lowered != b"set-cookie" or _cookie_kept(value, address, asked))
                    ]
                    headers.append((b"content-security-policy", SANDBOXED))
                if not any(name.lower() == b"x-content-type-options" for name, _ in headers):
                    headers.append((b"x-content-type-options", b"nosniff"))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, sending)


class ServerGate:
    """In front of every request (the module's words): the server's own name only, but for health and readiness; an
    identity's address to its space, the dashboard's API to the space of the person signed in, everything else to the
    server's own routes. The identity's app gets ``scope["latet.identity"]`` (and, for a dashboard's session, how it was
    opened: ``scope["latet.via"]``, ``code`` or ``sso``). What the gate answers itself is marked in
    the request's scope (``REFUSED``, the scope ``RequestLog`` holds) before it answers."""

    def __init__(self, app: ASGIApp, server: Server) -> None:
        self.app, self.server = app, server
        self.hosts = url_hosts(server.settings.url)
        self.origin = server.settings.url.lower()  # as a browser names the server's own pages (the settings' form)
        # Each identity's requests to its destinations that this instance serves now (none: not there), a WebSocket's
        # turn being answered among them; and its WebSockets open.
        self._in_flight: dict[str, int] = {}
        self._sockets: dict[str, int] = {}
        self._long: dict[str, int] = {}
        self._streams: dict[str, int] = {}
        self._dashboard_in_flight: dict[str, int] = {}
        self._bridge_in_flight: dict[str, int] = {}
        self._apps_in_flight: dict[str, int] = {}
        self._crowded: OrderedDict[tuple[str, str], Paced] = OrderedDict()  # past a cap, said once a minute each
        self._unbuilt = Paced()  # a space that could not be built, for a reason none of its own: once a minute
        self._calling: set[str] = set()  # the identities whose computer's call (one of the CLI's two) is under way here

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        path: str = scope["path"]
        if path not in ANY_HOST and not self._own_name(scope):
            await self._refuse(scope, send, 403, "host not allowed")
        elif path.startswith("/u/"):
            await self._address(scope, receive, send)
        elif path == APPS_API or path.startswith(f"{APPS_API}/"):
            await self._apps(scope, receive, send)
        elif path.startswith(f"{API}/"):
            await self._dashboard(scope, receive, send)
        else:
            await self.app(scope, receive, send)

    def _own_name(self, scope: Scope) -> bool:
        """Whether the request names the server's own host, once (two Host headers name none)."""
        hosts = [value for name, value in scope.get("headers") or [] if name == b"host"]
        return len(hosts) == 1 and hosts[0].decode("latin-1").lower() in self.hosts

    async def _refuse(
        self,
        scope: Scope,
        send: Send,
        status: int,
        reason: str,
        *,
        retry_after: str | None = None,
        headers: Sequence[tuple[bytes, bytes]] = (),
    ) -> None:
        """``status``, marked as the gate's own; ``retry_after``: the seconds a limit tells its client to wait;
        ``headers``: others it says (the scheme a 401 asks for)."""
        scope[REFUSED] = True  # the log paces the 429s the gate gives apart from an upstream's (Task 13)
        said = [(b"retry-after", retry_after.encode())] if retry_after else []
        await refuse(scope, send, status, reason, headers=[*said, *headers])

    async def _address(self, scope: Scope, receive: Receive, send: Send) -> None:
        """``/u/<route key>/...``: the identity whose address it is; its proxy routes by the key alone, and under
        ``/_latet`` its computer's calls alone (``computer_call``: its bridge, and the CLI's two by POST), with its own
        token, nothing else. A web page is refused before anything is looked up (it would spend the limit of its
        visitor's address), and so is an address written otherwise than the key and a ``/``. An address this instance's
        memory does not hold is looked up one request at a time (``_route_checked``), as its token is
        (``machines.secret_grant``): one identity's flood under way when its few seconds in the memory end takes one
        lookup of each, not one for each request. What a token may do is checked here, before its space is asked: an
        address calls a model through Latet, which restores what comes back, and its bridge restores an agent's texts,
        neither with an entry of the administration log for each restore; so its token (the one it is the address of)
        serves agents and holds mask and unmask (``Grant.gateway``), or the request is refused (403), a WebSocket's and
        the bridge's too, and nothing reaches the model (Ruling T13b: a token added to an API key restores through the
        applications API alone). Each bridge call is refused as well to a token that makes it (``x-latet-token``) and
        does not serve agents, and needs of the one that does what ``grants.bridge_needs`` says, all three for a call it
        does not name (403, naming the first permission it lacks). Its space gets the address the request came by
        (``latet.space``, which holds the route key: compared, never written), which no client can set."""
        path: str = scope["path"]
        route, _, rest = path.removeprefix("/u/").partition("/")
        rest = "/" + rest
        prefix = f"/u/{route}".encode()
        raw: bytes = scope.get("raw_path") or path.encode()
        valid_address = is_route_key(route) and (raw == prefix or raw.startswith(prefix + b"/"))
        inner_raw = raw[len(prefix) :] or b"/"
        bridge = rest.startswith("/_latet")
        method = scope.get("method")
        computer = bridge and computer_call(rest, method, inner_raw)
        if valid_address and (rest == "/_k" or rest.startswith("/_k/") or inner_raw.startswith(b"/_k/")):
            await self._refuse(scope, send, 400, "request launch authority refused")
            return
        control = (
            valid_address
            and computer
            and launch_control(rest)
            and method == ("GET" if rest.endswith(("/prepare", "/hold")) else "POST")
        )
        held = rest.endswith("/hold")
        if control and not valid_launch_scope(scope, hold=held):
            invalid = JSONResponse({"error": "launch-invalid"}, status_code=400, headers={"cache-control": "no-store"})
            await invalid(scope, receive, send)
            return
        if from_a_page(scope):
            await self._refuse(scope, send, 403, "browser requests are not accepted on an identity's address")
            return
        if not valid_address:
            await self._refuse(scope, send, 403, "there is no such address")
            return
        if bridge and not computer:
            await self._refuse(scope, send, 404, "there is no such route")
            return
        await self._authenticated_address(scope, receive, send, route, rest, inner_raw, bridge, control=bool(control))

    async def _authenticated_address(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        route: str,
        rest: str,
        inner_raw: bytes,
        bridge: bool,
        *,
        control: bool = False,
    ) -> None:
        bucket = bucket_of(client_of(scope))
        server = self.server
        address = server.identities.remembered_grant(route=route)
        if address is None:
            try:
                address, limited = await server.lookups.run(
                    "route", server.known_routes.hashed(route), server.identities.generation,
                    functools.partial(self._route_checked, route, bucket),
                )  # fmt: skip
            except StoresUnavailable as exc:
                await self._refuse(scope, send, 503, _UNAVAILABLE, retry_after=exc.retry_after)
                return
            if limited:
                reason = "too many unknown addresses from this address: wait a minute"
                await self._refuse(scope, send, 429, reason, retry_after=RETRY_AFTER)
                return
            if address is None:
                await self._refuse(scope, send, 403, "there is no such address")
                return
        identity = address.identity
        if not address.gateway:  # a provider route, a WebSocket or the bridge: what comes back would be restored
            await self._refuse(scope, send, 403, _NO_GATEWAY)
            return
        if bridge:
            try:
                owner = await secret_grant(server, token_of(scope), bucket)
            except TooManyMisses:
                reason = "too many tokens refused from this address: wait a minute"
                await self._refuse(scope, send, 429, reason, retry_after=RETRY_AFTER)
                return
            except StoresUnavailable as exc:
                await self._refuse(scope, send, 503, _UNAVAILABLE, retry_after=exc.retry_after)
                return
            if owner is None or owner.identity.id != identity.id:
                await self._refuse(scope, send, 401, "unauthorized")
                return
            if not owner.gateway:  # a token added to the key, under its first token's address (Ruling T13b)
                await self._refuse(scope, send, 403, _NO_GATEWAY)
                return
            # Every call by what the token that makes it may do, denied by default: the CLI's two, which the bridge's
            # list does not name, need all three (a person's every token holds them; an API key's is refused them after,
            # whatever it holds: ``_computer``).
            if (lacking := owner.lacking(*bridge_needs(rest))) is not None:
                await self._refuse(scope, send, 403, f"this token lacks the {lacking} permission")
                return
        changes = {"path": rest, "raw_path": inner_raw, "latet.space": f"{server.settings.url}/u/{route}"}
        if bridge:
            # A launch key's carrier never reaches a bridge call: taken off every call, as a computer takes it off every
            # path (the review's Minor 3); only a provider request below carries one to its space.
            scope["headers"] = [
                (name, value) for name, value in scope.get("headers", []) if name.lower() != b"x-latet-launch-key"
            ]
        if rest in _COMPUTER_CALLS:  # computer_call let it through: by POST, with the owner's token
            await self._computer(scope, receive, send, identity, changes)
            return
        if bridge:
            await self._bridge_call(scope, receive, send, identity, changes, control)
            return
        try:
            preflight_scope({**scope, **changes})
        except EnvelopeRefused:
            await self._refuse(scope, send, 400, "request envelope refused")
            return
        headers = scope.get("headers", [])
        carrier = [value for name, value in headers if name.lower() == b"x-latet-launch-key"]
        scope["headers"] = [(name, value) for name, value in headers if name.lower() != b"x-latet-launch-key"]
        del headers
        if len(carrier) > 1 or (
            carrier
            and (
                len(carrier[0]) != 52
                or not carrier[0].isascii()
                or not canonical_launch_key(carrier[0].decode("ascii"))
            )
        ):
            carrier.clear()
            await self._refuse(scope, send, 400, "request launch authority refused")
            return

        try:
            await self._serve(scope, receive, send, identity, changes, counted=True, launch_carrier=carrier)
        finally:
            carrier.clear()

    async def _bridge_call(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        identity: Identity,
        changes: dict[str, Any],
        control: bool,
    ) -> None:
        """An authenticated bridge call, given to its space. A launch control takes one of the instance's launch-control
        slots only now, once its token is checked (the review's Minor 4): an unauthenticated client holds none while
        authentication runs. A full instance answers ``launch-capacity``: the launcher starts its agent claimed."""
        mutation = None
        if control:
            mutation = self.server.launch_mutations.reserve(self.server.spaces.launch_fits)
            if mutation is None:
                capacity = JSONResponse(
                    {"error": "launch-capacity"}, status_code=503, headers={"cache-control": "no-store"}
                )
                await capacity(scope, receive, send)
                return
            scope[LAUNCH_MUTATION] = mutation
        try:
            await self._serve(scope, receive, send, identity, changes, counted=False)
        finally:
            if mutation is not None:
                scope.pop(LAUNCH_MUTATION, None)
                mutation.end_ingress()

    async def _computer(
        self, scope: Scope, receive: Receive, send: Send, identity: Identity, changes: dict[str, Any]
    ) -> None:
        """One of the CLI's two calls, with its identity's own token: an API key has no computer, and its settings are
        the administration's (403). One at a time for each identity on this instance (429, ``Retry-After: 1``), and
        ``COMPUTER_CALL_LIMIT`` a ``COMPUTER_CALL_WINDOW`` for each on the server, both counted together in Valkey's
        limiter (429, ``Retry-After``; Valkey not answering, 503 with ``Retry-After``); an identity the limiter found
        past it is remembered so in this instance's memory until its window ends (``Server.limits``), its calls refused
        on the event loop meanwhile, no thread taken, no round trip. Each refusal is the gate's own, made before the
        space is asked; then its space, its mark released however the call ends. The space's handler reads the body
        and does the work in the server's work threads."""
        if identity.kind != "person":
            scope[REFUSED] = True
            await JSONResponse({"error": NO_COMPUTER}, status_code=403)(scope, receive, send)
            return
        key, limited = f"computer-call:{identity.id}", "too many calls of this identity's computers: wait a minute"
        if self.server.limits.refuses(key):
            await self._refuse(scope, send, 429, limited, retry_after=str(int(COMPUTER_CALL_WINDOW)))
            return
        if identity.id in self._calling:
            reason = "this identity's computer is making this call already: try again in a moment"
            await self._refuse(scope, send, 429, reason, retry_after="1")
            return
        self._calling.add(identity.id)
        try:
            try:
                left = await pre_auth(self.server.bus.slot, key, COMPUTER_CALL_LIMIT, COMPUTER_CALL_WINDOW)
            except StoresUnavailable as exc:
                await self._refuse(scope, send, 503, _UNAVAILABLE, retry_after=exc.retry_after or "1")
                return
            if left is not None:  # past its limit, for ``left`` seconds more
                self.server.limits.past(key, left)
                await self._refuse(scope, send, 429, limited, retry_after=str(int(COMPUTER_CALL_WINDOW)))
                return
            await self._serve(scope, receive, send, identity, changes, counted=False)
        finally:  # answered, refused, failed, its client gone, cancelled
            self._calling.discard(identity.id)

    async def _apps(self, scope: Scope, receive: Receive, send: Send) -> None:
        """The applications API (``/_latet/apps/v1/...``: ``latet.bridge.apps``), for an API key's token in the
        request's one ``Authorization: Bearer`` header, and never a page's to call. Refused, each before what follows: a
        WebSocket (404); a request a browser made (403), before anything is looked up, as on an identity's address (it
        would spend the limit of its visitor's address); a request without such a header (401); a token that is none or
        not found (401), looked up as every token is (``machines.secret_grant``: past its address's limit 429, a store
        that does not answer 503); a person's token (403: people use the dashboard). Every 401 says the scheme it asks
        for (``WWW-Authenticate: Bearer``). Then the key's space, the request held within ``requests_in_flight`` for
        its application requests (``_serve``), without its ``Authorization`` header and with what the token may do
        (``latet.grant``: its id, its permissions and its key's ``check_every_unmask``, which no client can set): each
        operation's permission is the space's to check."""
        if scope["type"] != "http":
            await self._refuse(scope, send, 404, "there is no such route")
            return
        if from_a_page(scope):
            await self._refuse(scope, send, 403, "browser requests are not accepted on the applications API")
            return
        token = bearer_of(scope)
        if not token:
            await self._refuse(scope, send, 401, _NO_BEARER, headers=_CHALLENGE)
            return
        try:
            grant = await secret_grant(self.server, token, bucket_of(client_of(scope)))
        except TooManyMisses:
            reason = "too many tokens refused from this address: wait a minute"
            await self._refuse(scope, send, 429, reason, retry_after=RETRY_AFTER)
            return
        except StoresUnavailable as exc:
            await self._refuse(scope, send, 503, _UNAVAILABLE, retry_after=exc.retry_after)
            return
        if grant is None:
            await self._refuse(scope, send, 401, "unauthorized", headers=_CHALLENGE)
            return
        if grant.identity.kind != "key":
            await self._refuse(scope, send, 403, _NOT_A_KEY)
            return
        headers = [(name, value) for name, value in scope.get("headers") or [] if name != b"authorization"]
        granted = {
            "token": grant.token_id,
            "permissions": sorted(grant.permissions),
            "check_every_unmask": grant.identity.check_every_unmask,
        }
        changes = {"headers": headers, "latet.grant": granted}
        await self._serve(scope, receive, send, grant.identity, changes, counted=False)

    async def _route_checked(self, route: str, bucket: str) -> tuple[Grant | None, bool]:
        """What the token whose address ``route`` is grants (its identity, its id and what it may do), checked by the
        limiter of ``bucket`` (``machines.checked``), and whether the limit refused it; one lookup at a time for each
        address (``Server.lookups``). Past its limit as this instance remembers it: refused here, no thread taken, no
        round trip, but an address found valid elsewhere, read in Valkey a batch at a time (``machines.admitted``).
        Raises StoresUnavailable."""
        server, key = self.server, miss_key(bucket)
        if (elsewhere := await admitted(server.known_routes, server.limits, route, key)) is None:
            return None, True
        return await pre_auth(
            checked, server.bus, server.known_routes, server.limits, route, key, LOOKUP_LIMIT, LOOKUP_WINDOW,
            self._route_of, elsewhere,
        )  # fmt: skip

    def _route_of(self, route: str) -> Grant | None:
        """In the gate's threads: what the token whose address ``route`` is grants, its identity enabled, its visit
        noted (in a thread of its own: ``Identities.seen``)."""
        grant = self.server.identities.grant_by_route(route)
        if grant is not None:
            self.server.identities.seen(grant.identity.id)
        return grant

    def _from_elsewhere(self, scope: Scope) -> bool:
        """Whether a page of another site made the request, as a browser says: ``sec-fetch-site`` ``cross-site`` or
        ``same-site``, or an origin other than the server's own (a browser that sends no ``sec-fetch-site`` still
        names one on a request of another origin's page)."""
        if _from_another_site(scope):
            return True
        origins = [value for name, value in scope.get("headers") or [] if name == b"origin"]
        return any(origin.decode("latin-1").lower() != self.origin for origin in origins)

    async def _dashboard(self, scope: Scope, receive: Receive, send: Send) -> None:
        """The dashboard's API: the space of the person signed in (the cookie read as the space's app reads it, from the
        first Cookie header), whose app checks the rest (``_guarded``: the origin, the header of a change). A request a
        page of another site made is refused first, nothing looked up: a sibling site can plant a session cookie of the
        server's name in its visitor's browser, and its every request would spend the limit of the visitor's address
        (the dashboard's own requests are its page's, ``same-origin``). A session this instance found open in the last
        few seconds is answered for from its memory (``_session_held``); any other is checked by the limiter tokens and
        addresses have (``machines.checked``), one lookup at a time for each session (``Server.lookups``), joined only
        within the sign-ins' generation (an end heard since: a lookup afresh)."""
        if self._from_elsewhere(scope):
            await self._refuse(scope, send, 403, "requests from another site are not accepted here")
            return
        server = self.server
        sid = cookie_parser(Headers(scope=scope).get("cookie", "")).get(COOKIE, "")
        found = self._session_held(sid) if sid else None
        if sid and found is None:
            try:
                found, limited = await server.lookups.run(
                    "session", server.known_sessions.hashed(sid), server.sign_ins.generation,
                    functools.partial(self._session_checked, sid, bucket_of(client_of(scope))),
                )  # fmt: skip
            except StoresUnavailable as exc:
                await self._refuse(scope, send, 503, _UNAVAILABLE, retry_after=exc.retry_after)
                return
            if limited:
                reason = "too many sessions refused from this address: wait a minute"
                await self._refuse(scope, send, 429, reason, retry_after=RETRY_AFTER)
                return
        if found is None:
            await self._refuse(scope, send, 401, "unauthorized")
            return
        identity, via = found
        await self._serve(scope, receive, send, identity, {"latet.via": via}, counted=False)

    def _session_held(self, sid: str) -> tuple[Identity, Via] | None:
        """On the event loop: the enabled person a dashboard session is of, from this instance's memory alone, the
        session found open and the person found in the last few seconds (``ValkeySignIns.held``, ``Identities.held``):
        no thread, no store, so that one person's flood of dashboard requests takes one lookup of the credentials'
        threads every few seconds and no more (``Server.lookups``). A session's end, a person disabled, removed or a
        token of theirs revoked, on any instance, drops what the memory holds at once (``Server.heard``). None when it
        holds neither. With how the session was opened."""
        session = self.server.sign_ins.held_session(sid)
        identity = self.server.identities.held(session[0]) if session else None
        if session is None or identity is None or identity.disabled or identity.kind != "person":
            return None
        return identity, session[1]

    async def _session_checked(self, sid: str, bucket: str) -> tuple[tuple[Identity, Via] | None, bool]:
        """The person ``sid`` is a session of, checked by the limiter of ``bucket`` (``machines.checked``), and whether
        the limit refused it. Past its limit as this instance remembers it: refused here, no thread taken, no round
        trip, but a session found valid elsewhere (opened on another instance), read in Valkey a batch at a time
        (``machines.admitted``). Raises StoresUnavailable."""
        server, key = self.server, miss_key(bucket)
        if (elsewhere := await admitted(server.known_sessions, server.limits, sid, key)) is None:
            return None, True
        return await pre_auth(
            checked, server.bus, server.known_sessions, server.limits, sid, key, LOOKUP_LIMIT, LOOKUP_WINDOW,
            self._signed_in, elsewhere,
        )  # fmt: skip

    def _signed_in(self, sid: str) -> tuple[Identity, Via] | None:
        """In the gate's threads: the enabled person a dashboard session is of, while the session lasts, and how it was
        opened."""
        session = self.server.sign_ins.session_of(sid)
        identity = self.server.identities.get(session[0]) if session else None
        if session is None or identity is None or identity.disabled or identity.kind != "person":
            return None
        return identity, session[1]

    async def _serve(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        identity: Identity,
        changes: dict[str, Any],
        *,
        counted: bool,
        launch_carrier: list[bytes] | None = None,
    ) -> None:
        """The request handed to the identity's space, as its app reads it (``changes``, its headers among them when
        they say, and whose it is), without what a proxy added to it (``_unproxied``). ``counted``: a request to the
        identity's destinations, held within ``requests_in_flight`` until it ends; the dashboard's, the bridge's and the
        applications API's requests are each held within it apart."""
        headers = changes.get("headers", scope.get("headers") or [])
        inner = {**scope, **changes, "headers": _unproxied(headers), "latet.identity": identity.id}
        if "latet.via" not in changes:  # a dashboard session's alone, as the gate found it
            inner.pop("latet.via", None)
        # Never what a client's request arrives with, but what the caller sets in ``changes``: the token's grant (the
        # applications API's ``_apps``), the address a request came by (an identity's address, ``_route``), and the
        # person working in an API key's space, which only Enterprise's hand-on into that space sets
        # (``ee.keys.KeySpace``), inside the person's own app, after this gate.
        for name in (ACTING, "latet.grant", "latet.space"):
            if name not in changes:
                inner.pop(name, None)
        held_launch = launch_hold(inner)
        limits: list[tuple[dict[str, int], int, str]] = []
        if scope["type"] == "http" and not held_launch:
            dashboard = inner["path"].startswith(f"{API}/")
            if space_long(inner):
                limits.append((self._long, LONG_PER_IDENTITY, "long connections"))
                if dashboard:
                    limits.append((self._streams, STREAMS_PER_IDENTITY, "dashboard streams"))
            elif dashboard:
                limits.append(
                    (self._dashboard_in_flight, self.server.settings.requests_in_flight, "dashboard requests")
                )
            elif inner["path"].startswith(_ENGINE):
                limits.append((self._bridge_in_flight, self.server.settings.requests_in_flight, "bridge requests"))
            elif "latet.grant" in inner:  # the applications API's (``_apps``)
                limits.append((self._apps_in_flight, self.server.settings.requests_in_flight, "application requests"))
        for counts, cap, what in limits:
            if counts.get(identity.id, 0) >= cap:
                self._crowd(identity.id, what, cap, "")
                reason = f"latet: this identity has {cap} {what} on this instance, the most it may: try again soon"
                await self._too_many(scope, send, reason, f"too many {what}: try again")
                return
        for counts, _, _ in limits:
            counts[identity.id] = counts.get(identity.id, 0) + 1
        ticket = None
        try:
            if held_launch:
                ticket = self.server.launch_holds.reserve()
                if ticket is None:
                    await self._too_many(
                        scope,
                        send,
                        "this instance has too many held launches: try again soon",
                        "too many held launches",
                    )
                    return
                inner[LAUNCH_HOLD_TICKET] = ticket
            try:
                if launch_carrier is None:
                    app = await self.server.spaces.app(identity)
                else:
                    app = await self.server.spaces.app(identity, launch_carrier=launch_carrier)
            except SpaceUnavailable:  # NotListening too: no listening space on this instance now
                await self._refuse(
                    scope, send, 503, "this identity's space is not available here now: try again in a moment"
                )
                return
            except IdentityUnavailable:  # gone or disabled, as PostgreSQL has it now
                await self._refuse(scope, send, 401, "unauthorized")
                return
            except FloorUnavailable as exc:  # the company's policy (or the person's account) cannot be read here
                await self._refuse(scope, send, 503, unavailable(exc))  # no space is built below it
                return
            except Exception as exc:  # its build failed: refused, said by its type
                if count := self._unbuilt.due():
                    log.warning(
                        "a space could not be built on this instance (%s): its request was refused%s",
                        described(exc),
                        since(count),
                    )
                await self._refuse(scope, send, 503, _UNAVAILABLE)
                return
            if held_launch or not counted:
                await app(inner, receive, send)
                return
            if scope["type"] == "websocket":
                await self._socket(scope, receive, send, app, inner, identity.id)
                return
            if (refused := self.begin(identity.id)) is not None:
                await self._too_many(scope, send, refused, "too many requests in flight: try again")
                return
            try:
                await app(inner, receive, send)
            finally:
                self.end(identity.id)
        finally:  # release synchronously, including cancellation or failure during the space lookup
            if ticket is not None:
                ticket.release_unadopted()
            self._release_surface(identity.id, limits)

    @staticmethod
    def _release_surface(identity_id: str, limits: list[tuple[dict[str, int], int, str]]) -> None:
        for counts, _, _ in limits:
            left = counts[identity_id] - 1
            if left:
                counts[identity_id] = left
            else:
                del counts[identity_id]

    def begin(self, identity_id: str) -> str | None:
        """A request of the identity's to its destinations, or a WebSocket's turn, counted in its requests in flight:
        None; past ``requests_in_flight``, the words that refuse it (said in the log once a minute for each)."""
        cap, held = self.server.settings.requests_in_flight, self._in_flight.get(identity_id, 0)
        if held >= cap:
            self._crowd(identity_id, "requests in flight", cap, "(requests_in_flight)")
            return (
                f"latet: this identity has {cap} requests in flight on this instance, the most it may: try again soon"
            )
        self._in_flight[identity_id] = held + 1
        return None

    def end(self, identity_id: str) -> None:
        """A request or a turn that ``begin`` counted has ended, however it ended."""
        left = self._in_flight.get(identity_id, 1) - 1
        if left > 0:
            self._in_flight[identity_id] = left
        else:
            self._in_flight.pop(identity_id, None)

    async def _socket(
        self, scope: Scope, receive: Receive, send: Send, app: ASGIApp, inner: dict[str, Any], identity_id: str
    ) -> None:
        """A WebSocket to the identity's destinations: ``SOCKETS_PER_IDENTITY`` open on this instance at most, each
        holding a connection to its destination, and each of its turns counted in its requests in flight while it is
        answered (``_Turns``, which ``gateway.ws`` asks), never the socket's whole life: an idle session holds no
        place."""
        held = self._sockets.get(identity_id, 0)
        if held >= SOCKETS_PER_IDENTITY:
            self._crowd(identity_id, "WebSockets open", SOCKETS_PER_IDENTITY, "")
            reason = (
                f"latet: this identity has {SOCKETS_PER_IDENTITY} WebSockets open on this instance, the most it may: "
                "close one"
            )
            await self._too_many(scope, send, reason, "too many WebSockets open: close one")
            return
        self._sockets[identity_id] = held + 1
        try:
            await app({**inner, "latet.turns": _Turns(self, identity_id)}, receive, send)
        finally:
            left = self._sockets.get(identity_id, 1) - 1
            if left > 0:
                self._sockets[identity_id] = left
            else:
                self._sockets.pop(identity_id, None)

    def _crowd(self, identity_id: str, what: str, cap: int, setting: str) -> None:
        """An identity past a cap (``what``: its requests in flight, its WebSockets open): said once a minute for each,
        with how many since the line before."""
        paced = self._crowded.pop((identity_id, what), None) or Paced()
        self._crowded[(identity_id, what)] = paced  # the latest last: the one forgotten first is the one longest quiet
        while len(self._crowded) > _CROWDED_KEPT:
            self._crowded.popitem(last=False)
        if count := paced.due():
            log.warning(
                "%s has %d %s on this instance, the most one identity may%s: more are refused%s",
                identity_id,
                cap,
                what,
                f" {setting}" if setting else "",
                since(count, times=False),
            )

    async def _too_many(self, scope: Scope, send: Send, reason: str, short: str) -> None:
        """429 with ``Retry-After`` and ``reason``, over HTTP and to a WebSocket's handshake when the server can answer
        one so (else it is closed, 4429, with ``short``: a close's reason holds 123 bytes at most)."""
        scope[REFUSED] = True
        body = json.dumps({"error": reason}, separators=(",", ":")).encode()
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            (b"retry-after", str(CROWDED_RETRY_AFTER).encode()),
        ]
        if scope["type"] == "http":
            await send({"type": "http.response.start", "status": 429, "headers": headers})
            await send({"type": "http.response.body", "body": body})
        elif "websocket.http.response" in (scope.get("extensions") or {}):
            await send({"type": "websocket.http.response.start", "status": 429, "headers": headers})
            await send({"type": "websocket.http.response.body", "body": body})
        else:
            await send({"type": "websocket.close", "code": 4429, "reason": short})


class _Turns:
    """A WebSocket's turns, each counted in its identity's requests in flight while it is answered (``latet.turns`` in
    the scope its space's app gets: ``gateway.ws`` begins one when the client asks, and ends it at the answer's last
    event, or when the socket ends). On the event loop, as the gate."""

    def __init__(self, gate: ServerGate, identity_id: str) -> None:
        self._gate, self._identity = gate, identity_id

    def begin(self) -> str | None:
        """A turn counted: None; past the cap, the words that refuse it."""
        return self._gate.begin(self._identity)

    def end(self) -> None:
        self._gate.end(self._identity)


class _Readiness:
    """Whether the instance is ready (``GET /_latet/ready``): it hears Valkey (``listening``, looked at each time), and
    PostgreSQL and Valkey answer, asked in readiness's own threads (``_READINESS``) at most once every
    ``READY_SECONDS`` whoever asks, one look at a time (the pre-read's M2: anyone who reaches the port may ask, by any
    address, and a flood costs no store more than that). Why it is not ready is said in the log, once a minute
    (``Paced``), never in the answer (S15)."""

    def __init__(self, server: Server) -> None:
        self.server = server
        self._at: float | None = None
        self._stores = (False, False)
        self._asking: asyncio.Task[tuple[bool, bool]] | None = None
        self._unready = Paced()

    async def ready(self) -> bool:
        database, valkey = await self._answered()
        listening = self.server.listening.is_set()
        if database and valkey and listening:
            return True
        if count := self._unready.due():
            log.warning(
                "not ready: database %s, valkey %s, listening %s%s",
                database,
                valkey,
                listening,
                since(count),
            )
        return False

    async def _answered(self) -> tuple[bool, bool]:
        if self._at is not None and time.monotonic() - self._at < READY_SECONDS:
            return self._stores
        if self._asking is None or self._asking.done():
            self._asking = asyncio.create_task(self._ask(), name="latet-ready")
        return await asyncio.shield(self._asking)

    async def _ask(self) -> tuple[bool, bool]:
        database, valkey = await asyncio.gather(_answers(self.server.db.ping), _answers(self.server.bus.ping))
        self._at, self._stores = time.monotonic(), (database, valkey)
        return self._stores


async def _answers(ping: Callable[[], bool]) -> bool:
    """Whether a store answers its ping, asked in readiness's own threads: whatever waits for the credentials' threads,
    a probe does not wait behind it."""
    try:
        return bool(await asyncio.get_running_loop().run_in_executor(_READINESS, ping))
    except Exception:  # not answering, however: not ready (the readiness's line says which store)
        return False


async def beat(server: Server, ready: Callable[[], Awaitable[bool]] | None = None) -> None:
    """Every ``BEAT_SECONDS`` while the instance runs, in this order: its ear is cancelled when it has heard no beat of
    its own for three beats (R-14: a connection that delivers nothing, which ``listen`` then treats as lost); whether it
    is ready is asked (``ready``, its readiness, as ``/_latet/ready`` asks it, ``READY_SECONDS`` at most; without it,
    whether it hears Valkey); it says it is alive (the dashboards it counts are counted while it is) and publishes its
    beat on ``beat``, what ``beat_said`` says of it (Task 10), in a thread of its own that no other work holds up, which
    hands it first to whoever hears it on this machine (``Server.reporting``); the spaces' check (``Server.check``) and
    the administration log's prune and chain check (once an hour, on one instance of the server) run, each as a job of
    its own, one at a time, so that neither holds up the next beat; and once a minute what the log counted and has not
    said yet is said (``latet.server.logs.flush``), and what the administration counted of its refusals and has not
    written yet is written, as a job too (``admin.Refusals.flush``). A step that fails, and a round that fails anywhere
    else, is said by its error's type, once a minute each, and the next beat comes all the same.

    A beat that wakes more than a beat late was held with the event loop, and so was the ear, which reads what was
    published meanwhile once the loop is let go: its silence is judged a beat later, never at once (two large restores
    at once held an instance's loop past three beats, and it closed every space), and the lateness is said once a
    minute."""
    jobs: dict[str, asyncio.Task[None]] = {}
    failures = {name: Paced() for name in ("beat", "check", "audit", "refusals", "round")}
    held = Paced()  # the loop held past a beat, said once a minute
    flushed = time.monotonic()
    loop = asyncio.get_running_loop()
    slept = time.monotonic() - BEAT_SECONDS  # as if it had slept one beat: on time
    judged_from = 0.0  # the ear's silence is judged from then on
    try:
        while True:
            now = time.monotonic()
            if (late := now - slept - BEAT_SECONDS) > BEAT_SECONDS:
                judged_from = now + BEAT_SECONDS
                if count := held.due():
                    log.warning(
                        "this instance's event loop was held %.1f seconds past its beat: its ear's silence is judged "
                        "a beat later%s",
                        late,
                        since(count),
                    )
            try:
                if now >= judged_from and server.ear_silent(3 * BEAT_SECONDS):
                    server.silenced()
                server.ready = await _ready_now(server, ready)
                try:
                    await loop.run_in_executor(_BEATING, _alive, server)
                except Exception as exc:  # Valkey away: the ear notices it too, and the next beat tries again
                    _failed(failures["beat"], "beat", exc)
                _start(jobs, failures, "check", server.check)
                _start(jobs, failures, "audit", lambda: asyncio.to_thread(_audit, server))
                if server.launch_authority is not None:
                    server.launch_sweep.tick(server.launch_authority, server.spaces)
                if time.monotonic() - flushed >= FLUSH_SECONDS:
                    flushed = time.monotonic()
                    logs.flush()
                    _start(jobs, failures, "refusals", lambda: asyncio.to_thread(server.refusals.flush, server.audit))
            except Exception as exc:  # whatever it was, the beat goes on
                _failed(failures["round"], "beat's round", exc)
            slept = time.monotonic()
            await asyncio.sleep(BEAT_SECONDS)
    finally:
        for task in jobs.values():
            task.cancel()
        for task in jobs.values():
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task


async def _ready_now(server: Server, ready: Callable[[], Awaitable[bool]] | None) -> bool:
    """Whether the instance is ready now, for its beat: as its readiness answers (it asks the stores once a second at
    most, whoever asks), waited for ``READY_SECONDS`` at most; without one, whether it hears Valkey."""
    if ready is None:
        return server.listening.is_set()
    try:
        return bool(await asyncio.wait_for(ready(), READY_SECONDS))
    except Exception:  # late, or failed: not ready, said so by the readiness's own line
        return False


def _text(raw: object) -> str:
    """What Valkey's client gave back, as text: an id read from a key is ASCII when it is one."""
    return raw.decode("ascii", "replace") if isinstance(raw, bytes) else str(raw)


def beat_said(server: Server) -> dict[str, Any]:
    """What an instance's beat says of it (Task 10), numbers, booleans, its version and its edition's name alone, never
    an identity, a setting or an error: its id, its worker's number (None: it runs alone), its version, its edition
    (``community`` or ``enterprise``: what Latet Enterprise's policy and central approvals weigh, ``instances_said``),
    whether its last beat found it ready, its process's memory in bytes (``instance.process_memory``: None where it
    cannot be read), its spaces open here, and what their vaults' indexes take in memory (``Spaces.index_bytes``:
    counts they keep, nothing read). A part that cannot be read is None: what the beat says never keeps it from
    beating, nor ends a worker."""
    return {
        "instance": server.instance, "worker": server.worker, "version": __version__,
        "edition": _or_none(lambda: server.edition.name), "ready": server.ready,
        "memory": _or_none(process_memory), "spaces": _or_none(server.spaces.count),
        "index": _or_none(server.spaces.index_bytes),
    }  # fmt: skip


# What the administration log is told once for the server, by the first instance to start with the release that brings
# it (``server_notes``, migration 018), whatever restarts follow. 0.16.0's: a new request member or value waits for a
# person's approval by default (`unknown_members: ask`), which every identity's settings on `check` move to with no
# approval (notes/unknown-values-design.md, section 8), so that an administrator who relied on `check` finds when it
# changed. (0.15.0's note, `unknown_members-default`, recorded the move to `check`.)
NEW_PARTS_NOTE = "unknown_members-ask"
NEW_PARTS_DEFAULTED = "setting.defaulted"
_NOTED = "INSERT INTO server_notes (name, written) VALUES (%s, %s) ON CONFLICT (name) DO NOTHING RETURNING name"


def note_new_parts_default(server: Server) -> bool:
    """0.16.0's default for new request members and values, recorded once for the server: the note's row and its entry
    of the administration log in one transaction, the entry last (both kept, or neither); False when an instance wrote
    it before. Two instances that start at once write it once: the second's row waits for the first's to commit, then
    finds it there. Each identity's settings move as its space is built (``PgSettings.move_to_ask``)."""
    with server.db.transaction() as conn:
        if conn.execute(_NOTED, (NEW_PARTS_NOTE, float(server.clock()))).fetchone() is None:
            return False
        details = {"value": "ask", "version": __version__}
        server.audit.record("server", NEW_PARTS_DEFAULTED, "unknown_members", details, conn=conn)
    return True


def move_shared_to_ask(server: Server) -> bool:
    """The shared settings' `unknown_members: check`, which every row a release before 0.16.0 wrote holds (it dumped
    each setting), moved to `ask`: a rule kept from an earlier version, in force for nobody (``shared.in_force``), that
    0.16.0's default would have the log and `latet server rules export` name as kept. Written at the first start that
    finds it, compared with the row as read (another write meanwhile: StaleSettings, and the next start looks again),
    with its `shared.changed` entry in the same transaction, as the administration's writes are recorded; then
    announced. False when there is nothing to move. Raises UnreadableShared for a row that does not open, and the
    database's errors, nothing written."""
    from latet.runtime import digest

    stored = server.shared.stored()
    if stored.unknown_members != "check":
        return False
    moved = stored.model_copy(update={"unknown_members": "ask"})
    try:
        with server.db.transaction() as conn:
            # The write first: it sets the transaction's isolation, before any statement of it.
            counter = server.shared.set(moved, actor="server", etag=digest(stored), conn=conn)
            server.audit.record("server", "shared.changed", None, {"keys": ["unknown_members"]}, conn=conn)
    except StaleSettings:
        return False
    server.shared.announce(counter)
    return True


def _or_none(read: Callable[[], object]) -> object:
    """What ``read`` answers, or None when it fails."""
    try:
        return read()
    except Exception:  # a part of a beat's telemetry: None, said nowhere
        return None


def _alive(server: Server) -> None:
    """In the beat's thread: what the beat says (``beat_said``) handed first to whoever hears it on this machine
    (``Server.reporting``: a worker's supervisor, for which a beat is the worker's life, whatever Valkey does next);
    then the instance alive for ``ALIVE_MS``, its key holding what its beat says, its id listed among the server's
    instances (``INSTANCES``, those of the last ``INSTANCES_KEPT_MS`` kept), and its beat published, for its own ear to
    hear. The key keeps its meaning for the dashboards' counts (``queue``): any value there is an instance alive."""
    said = beat_said(server)
    if server.reporting is not None:
        with contextlib.suppress(Exception):  # the supervisor's end of it: never a reason to skip Valkey
            server.reporting(said)
    bus = server.bus
    seconds, micros = bus.client.time()  # Valkey's clock: every machine lists and prunes by the same one
    now = int(seconds) * 1000 + int(micros) // 1000
    listed = bus.key(INSTANCES)
    pipe = bus.client.pipeline(transaction=False)
    pipe.set(bus.key(f"instance:{server.instance}"), json.dumps(said, separators=(",", ":")).encode(), px=ALIVE_MS)
    pipe.zadd(listed, {server.instance: now})
    pipe.zremrangebyscore(listed, "-inf", now - INSTANCES_KEPT_MS)
    pipe.pexpire(listed, INSTANCES_KEPT_MS)
    pipe.execute()
    bus.publish("beat", said)


def alive_instances(bus: Bus) -> tuple[list[dict[str, Any]], bool]:
    """The server's instances alive now, every worker of every machine, by worker then id, and whether every key of the
    bus was read to find them (False: the scan stopped at its bound, and one may be missing). Each is listed as its last
    beat said it (``workers.beat_checked``: its id, its worker's number, its version, its edition, whether it was ready,
    its memory, its spaces and its vaults' indexes, what is not a number of its kind None): the ``INSTANCES_LISTED``
    newest of the list the beats keep (``INSTANCES``), and every other key ``instance:<id>`` of the bus a scan reads
    (``Bus.names``), whose key has not expired (``ALIVE_MS``). A key that holds 0.10's beat (``OLDER_BEAT``) is an
    instance of Latet 0.10 or older, which says nothing more of itself: listed by its id, ``older`` True, nothing else
    said; one that holds an instance of Latet Enterprise's 0.10 line (``workers.legacy_beat``: ``<version> <edition
    name>``) by its id, its release and its edition. A key that holds no beat of its own instance (written by hand) is
    listed by its id alone. Nothing is changed or deleted. A beat that says what is not so is anyone's who has Valkey's
    password, as every key there: no decision is taken on it but a migration's refusal (``instance.migrate_schema``)
    and the warnings of Latet Enterprise's policy and central approvals (``instances_said``). Raises what Valkey's
    client raises."""
    newest = bus.client.zrevrange(bus.key(INSTANCES), 0, INSTANCES_LISTED - 1)
    ids = dict.fromkeys(found for one in newest if INSTANCE_ID.fullmatch(found := _text(one)))
    names, whole = bus.names("instance:", pages=INSTANCE_PAGES, most=INSTANCE_KEYS)
    for name in names:
        if INSTANCE_ID.fullmatch(found := name.removeprefix("instance:")):
            ids.setdefault(found)
    if not ids:
        return [], whole
    listed = []
    for one, raw in zip(ids, bus.client.mget([bus.key(f"instance:{one}") for one in ids]), strict=True):
        if raw is None:  # expired: not alive
            continue
        if raw == OLDER_BEAT:
            listed.append(dict.fromkeys(TELEMETRY) | {"instance": one, "older": True})
        elif (legacy := legacy_beat(raw)) is not None:  # Latet Enterprise's 0.10 line: its release and edition alone
            listed.append(dict.fromkeys(TELEMETRY) | {"instance": one, "version": legacy[0], "edition": legacy[1]})
        else:
            listed.append(beat_checked(raw, instance=one) or dict.fromkeys(TELEMETRY) | {"instance": one})
    return sorted(listed, key=lambda row: (row["worker"] is None, row["worker"] or 0, row["instance"])), whole


def _gone(server: Server) -> None:
    """In the beat's thread, after its last beat: the instance stops, so it is listed alive no more (its key and its
    place among the server's instances gone at once, rather than when its key expires)."""
    bus = server.bus
    pipe = bus.client.pipeline(transaction=False)
    pipe.delete(bus.key(f"instance:{server.instance}"))
    pipe.zrem(bus.key(INSTANCES), server.instance)
    pipe.execute()


def instances_said(server: Server) -> tuple[list[str], bool]:
    """In a worker thread: what each instance alive says of itself (``alive_instances``, as its beat says it), as
    ``<version> <edition name>``; ``1`` for one that says neither (a release before they said it: 0.10's, or an
    Enterprise instance of the 0.10 line, whose key held those words and no beat), so that what applies only on
    instances of a release and an edition (Latet Enterprise's policy, its central approvals, its synced terms) can say
    which do not, during a rolling upgrade or in a cluster that mixes editions; and whether the listing is whole
    (False: cut at its bound, an instance alive may be missing, so a count of those that do not is a lower bound,
    ``some_instances``). What Valkey raises is raised."""
    rows, whole = alive_instances(server.bus)
    said = [f"{row['version']} {row['edition']}" if row.get("version") and row.get("edition") else "1" for row in rows]
    return said, whole


def some_instances(count: int, whole: bool) -> str:
    """How many instances a warning of ``instances_said``'s says do not do something: ``1 instance does``, ``2
    instances do``, and ``at least`` before either when the listing was cut at its bound (``whole`` False), where an
    instance alive and not listed may not do it either; with none listed that does not, a cut listing still says that
    one it does not show may not (``count`` 0: the caller says nothing only of a whole listing)."""
    if not count and not whole:
        return "an instance the list of instances does not show (it was cut at its bound) may"
    some = "1 instance does" if count == 1 else f"{count} instances do"
    return some if whole else f"at least {some}"


def _audit(server: Server) -> None:
    """In a worker thread, on the one instance that takes the hour's key: the administration log pruned of what is
    older than the settings' ``audit_retention_days``, and its chain walked from its anchor whatever the prune did, the
    verdict kept sealed and stamped in ``audit:chain`` (``Server.chain``: the status and E0c's metrics read it, and
    believe it while it is fresh, never one older than they read). A prune made to fail (a row a writer of the table
    holds, past the statement's bound) is said by its error's type and stops no verdict: one that stopped would let an
    alarm on a broken chain clear by itself. A chain broken is said by the number of the entry, nothing of it."""
    bus = server.bus
    if not bus.client.set(bus.key("job:audit-prune"), server.instance, nx=True, px=3_600_000):  # one instance an hour
        return
    try:
        server.audit.prune(server.settings.audit_retention_days)
    except Exception as exc:  # said by its type, as the beat says a job's failure: a driver's words can quote a row
        if count := _PRUNES.due():
            log.warning(
                "the administration log's prune failed (%s): its chain is checked all the same, and the next hour's "
                "job prunes it%s",
                described(exc),
                since(count),
            )
    checked = server.audit.verify()
    server.chain.keep(checked)
    if not checked.ok:
        log.error("the administration log's chain is broken at entry %s", checked.broken_at)


def _failed(paced: Paced, name: str, error: BaseException) -> None:
    if count := paced.due():
        log.warning(
            "this instance's %s failed (%s): the next beat tries again%s",
            name,
            described(error),
            since(count),
        )


def _start(
    jobs: dict[str, asyncio.Task[None]],
    failures: dict[str, Paced],
    name: str,
    work: Callable[[], Awaitable[object]],
) -> None:
    """``work`` as the beat's job ``name``, unless the one before it has not ended."""
    running = jobs.get(name)
    if running is not None and not running.done():
        return

    async def job() -> None:
        try:
            await work()
        except Exception as exc:  # the next beat runs it again
            _failed(failures[name], name, exc)

    jobs[name] = asyncio.get_running_loop().create_task(job(), name=f"latet-{name}")


def _apps_body_limit(settings: ServerSettings) -> int:
    """The bytes a call of the applications API may send at most: ``apps_request_mb``, never above ``max_request_mb``
    (the security review's L2: each call's body waits in memory for its space's thread)."""
    return min(settings.apps_request_mb, settings.max_request_mb) * 1024 * 1024


def watch_stopping(server: Server, app: Starlette) -> asyncio.Task[None] | None:
    """The instance's stop, as every space's app sees it (``Spaces._started`` hands it over): ``server.stopping`` made
    anew, and set once the uvicorn server that runs the instance (``app.state.server``, which
    ``cli.main.uvicorn_server`` tells the app) has begun to stop and takes no new connection, as a daemon's
    (``latet.gateway.stopping``). The long answers of its spaces end then, and the stop's graceful timeout
    (``instance.GRACEFUL_SECONDS``) is left to the answers of providers under way. The task that watches, None where no
    uvicorn server was told (a test's app: the event is never set)."""
    server.stopping = asyncio.Event()
    uvicorn = getattr(app.state, "server", None)
    if uvicorn is None:
        return None
    return asyncio.create_task(gateway_stopping.watch(uvicorn, server.stopping), name="latet-stopping")


def create_server_app(server: Server) -> Starlette:
    """An instance's ASGI app (`latet server run` serves it, behind E0c's ``Operations``): ``RequestLog`` (outermost: it
    writes each request's line), ``AnswerHeaders``, ``BodyLimit`` with the settings' ``max_request_mb`` (and
    ``apps_request_mb`` for the applications API), then
    ``ServerGate`` in front of the server's own routes: health and readiness, the dashboard's page and its sign-in
    (which a page of another site opens for no one), the machines' calls. Its lifespan starts the instance's ear and
    beat, and closes its spaces at the end (``Server.close`` is its owner's)."""
    url = server.settings.url
    readiness = _Readiness(server)

    async def health(_: Request) -> Response:
        # Its state and nothing else (anyone who reaches the port may ask): `server` tells the dashboard's sign-in
        # page to say `latet dashboard` on a connected computer (E0c). The version is the administration's (`status`).
        # `docs`: whether it serves the documentation of its version, which the sign-in page opens from here (it
        # cannot ask /me); not identity-specific.
        return JSONResponse({"ok": True, "server": True, "docs": docs_headers(DOCS_DIR) is not None})

    async def ready(_: Request) -> Response:
        if await readiness.ready():
            return JSONResponse({"ready": True})
        return JSONResponse({"ready": False}, status_code=503)  # why is for the log and the metrics, not whoever asks

    async def root(_: Request) -> Response:
        return RedirectResponse(f"{UI}/", status_code=307)

    async def ui_root(_: Request) -> Response:
        return RedirectResponse(f"{UI}/", status_code=308)

    async def ui(request: Request) -> Response:
        return ui_file(WEB_DIR, request.path_params.get("path", ""))

    async def docs_root(_: Request) -> Response:
        return RedirectResponse(f"{DOCS}/", status_code=308)

    async def docs(request: Request) -> Response:
        # The documentation of the server's version, public as on a computer: its links on the dashboard open it here.
        return docs_file(DOCS_DIR, request.path_params.get("path", ""))

    def signed(code: str) -> str | None:
        """In the gate's threads: a session for the person the one-time code was issued to (the code spent whatever it
        answers), when they are an enabled person as PostgreSQL has them now, and the token that asked for the code is
        theirs still (revoked meanwhile, on any instance, whatever the memory of the one that issued it held: none);
        None otherwise. The token is checked again once the session is opened, and the session ended when it is gone: a
        revocation whose end of the person's sessions ran between the check and the opening leaves none. The session is
        known valid from its first request (``Server.known_sessions``)."""
        found = server.sign_ins.redeemed(code)
        subject, token = found if found is not None else ("", None)
        identity = server.identities.current(subject) if subject else None
        if identity is None or identity.disabled or identity.kind != "person":
            return None
        if token is None or not server.identities.holds_token(identity.id, token):
            return None
        sid = server.sign_ins.open(identity.id, via="code")
        if not server.identities.holds_token(identity.id, token):
            server.sign_ins.end(sid=sid)
            return None
        server.known_sessions.keep(sid)
        return sid

    def signed_in(code: str, key: str, known: bool) -> tuple[str | None, bool]:
        """In the credentials threads: a code admitted as issued takes no slot and bypasses remembered limits. Other
        codes take a slot before redeem, returned only on success; an issued code opening nothing counts one miss
        after redeem. No known set is read here, and a code is never re-kept."""
        if not known and (
            server.limits.refuses(key) or not counted(server.bus, server.limits, key, LOOKUP_LIMIT, LOOKUP_WINDOW)
        ):
            return None, True
        sid = signed(code)
        if known and sid is None:
            counted(server.bus, server.limits, key, LOOKUP_LIMIT, LOOKUP_WINDOW)
        elif not known and sid is not None:
            given_back(server.bus, key)
        return sid, False

    async def redeem(code: str, key: str, hashed: bytes) -> tuple[str | None, bool]:
        try:
            return await pre_auth(signed_in, code, key, True)
        finally:
            server.redeeming.discard(hashed)

    def redeem_done(task: asyncio.Task[tuple[str | None, bool]]) -> None:
        server._redeeming_tasks.discard(task)
        if not task.cancelled():
            task.exception()  # pre_auth already reports store failures; cancelled requesters no longer await them

    def back(request: Request, why: Literal["expired", "limited", "busy"]) -> Response:
        """A link that signs no one in, back to the dashboard's page, which says why in its reader's language: it opens
        nothing (``expired``: used, late, of no one, opened from another site), too many links were tried from its
        address (``limited``), or the server could not look it up now (``busy``). A browser shows a page, never the
        words of a JSON body; the address it is sent to holds nothing of the code. Marked as the server's own refusal:
        anyone makes one at will, and the log paces them."""
        request.scope[REFUSED] = True
        return RedirectResponse(f"{UI}/?login={why}", status_code=303, headers=_SECURITY_HEADERS)

    async def login(request: Request) -> Response:
        if _from_another_site(request.scope):  # login CSRF: a page, a mail or a chat opened a person's link in another
            # person's browser; nobody is signed in there, and the code is left for its owner
            return back(request, "expired")
        code = request.query_params.get("code", "")
        if not code:
            return back(request, "expired")
        # Issued codes have a short-lived known set of their own, with no instance memory. Admission happens once
        # on the loop; the credentials job reads no known set and returns only a slot it actually took.
        key, limited, sid = miss_key(bucket_of(client_of(request.scope))), True, None
        try:
            known = await admitted(server.known_codes, server.limits, code, key)
            if known is None:
                return back(request, "limited")
            if known:
                hashed = server.known_codes.hashed(code)
                if hashed in server.redeeming:
                    return back(request, "expired")
                server.redeeming.add(hashed)
                job = redeem(code, key, hashed)
                try:
                    task = asyncio.create_task(job)
                except BaseException:
                    job.close()
                    server.redeeming.discard(hashed)
                    raise
                server._redeeming_tasks.add(task)
                task.add_done_callback(redeem_done)
                sid, limited = await shielded(task)  # not asyncio.shield: see latet.waiting
            else:
                sid, limited = await pre_auth(signed_in, code, key, known)
        except StoresUnavailable:  # a store that did not answer, or the credentials' threads busy
            return back(request, "busy")
        if limited:  # its address past its misses: the code is not redeemed
            return back(request, "limited")
        if sid is None:
            return back(request, "expired")
        response = RedirectResponse(f"{UI}/", status_code=303, headers=_SECURITY_HEADERS)
        response.set_cookie(
            COOKIE, sid, max_age=int(SESSION_TTL), path="/_latet", httponly=True, samesite="strict",
            secure=url.startswith("https://"),
        )  # fmt: skip
        return response

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        server.listening = asyncio.Event()
        tasks = [
            asyncio.create_task(listen(server), name="latet-listen"),
            asyncio.create_task(beat(server, readiness.ready), name="latet-beat"),
        ]
        if (watching := watch_stopping(server, app)) is not None:
            tasks.append(watching)
        try:
            try:
                await asyncio.wait_for(server.listening.wait(), STARTUP_SECONDS)
            except TimeoutError:
                log.warning("Valkey's messages are not heard yet: /_latet/ready answers 503 until they are")
            started = {"instance": server.instance, "version": __version__}
            entry = server.audit.record
            await in_store(entry, "server", "server.started", None, started, then="this instance does not start")
            anyway = "this instance starts all the same"
            try:
                await in_store(move_shared_to_ask, server, then=anyway)
            except Exception as exc:  # never a reason not to serve: nothing was written, and the next start moves it
                log.warning("the shared settings' `unknown_members` is not moved to `ask` yet (%s)", type(exc).__name__)
            try:
                await in_store(note_new_parts_default, server, then=anyway)
            except Exception as exc:  # never a reason not to serve: nothing was written, and the next start writes it
                log.warning(
                    "the default for new request members and values is not in the log yet (%s)", type(exc).__name__
                )
            yield
        finally:
            server.launch_mutations.stop()
            for task in tasks:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            # Behind any beat still in its thread: no later status lists this instance alive (Task 10's M3).
            with contextlib.suppress(Exception):
                await asyncio.get_running_loop().run_in_executor(_BEATING, _gone, server)
            await server.spaces.close()
            await server.launch_mutations.drain()
            server.stopping = None

    return Starlette(
        routes=[
            Route("/_latet/health", health, methods=["GET"]),
            Route("/_latet/ready", ready, methods=["GET"]),
            Route("/", root, methods=["GET"]),
            Route(UI, ui_root, methods=["GET", "HEAD"]),
            Route(f"{UI}/login", login, methods=["GET"]),
            Route(f"{UI}/{{path:path}}", ui, methods=["GET", "HEAD"]),
            Route(DOCS, docs_root, methods=["GET", "HEAD"]),
            Route(f"{DOCS}/{{path:path}}", docs, methods=["GET", "HEAD"]),
            *machine_routes(server),
            *admin_routes(server),  # behind the same gate, body limit and log; the edition's administration in them
            *server.edition.server_routes(server),  # the edition's others: none in E1's
        ],
        middleware=[
            Middleware(RequestLog),  # outermost: the line of every request, the gate's refusals included
            Middleware(AnswerHeaders),
            Middleware(  # before anything is buffered
                BodyLimit,
                limit=server.settings.max_request_mb * 1024 * 1024,
                narrower=((APPS_API, _apps_body_limit(server.settings), "apps_request_mb"),),
            ),
            Middleware(ServerGate, server=server),
        ],
        lifespan=lifespan,
    )
