"""The Latet gateway ASGI application."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol
from urllib.parse import urlsplit

import httpx
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket

from latet import __version__
from latet.gateway import stopping, ws
from latet.gateway.aws import AwsCredentialStore
from latet.gateway.capture import Capture
from latet.gateway.cloud import CLOUD_UPSTREAMS
from latet.gateway.forward import Forwarder, make_client
from latet.gateway.launch_keys import LaunchControls, LaunchPrepare, LocalLaunchKeys
from latet.gateway.local_launch import LocalLaunchDispatch, LocalLaunchIngress
from latet.gateway.mediate import Mediator
from latet.gateway.parts_service import NewParts
from latet.gateway.recorder import Recorder
from latet.gateway.request_audit import RequestAudit
from latet.gateway.routes import DEFAULT_UPSTREAMS, RouteTable, Upstream
from latet.gateway.security import LocalOnlyMiddleware, url_hosts
from latet.server.egress import EgressRefused
from latet.server.shared import personal_destination_problem

log = logging.getLogger(__name__)

DEFAULT_PORT = 5283
_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]
_OWN = "/_latet"  # Latet's own paths: no destination's (a destination's name begins with a letter or a digit)

if TYPE_CHECKING:
    from latet.server.launch_requests import ServerLaunchRequests


Pin = Callable[[str], Awaitable[tuple[str, str, dict[str, Any]]]]


class ForgetValues(Protocol):
    """``OnServer.forget``: values taken out of the identity's vault in its store, the administration log's entry
    (``action``, by ``actor``: the identity itself when None) in the same transaction."""

    def __call__(
        self,
        values: Sequence[str],
        details: Mapping[str, Any],
        address: str | None,
        *,
        action: str = ...,
        actor: str | None = ...,
    ) -> Awaitable[tuple[list[str], int, int | None]]: ...


@dataclass(frozen=True)
class OnServer:
    """An identity's space on a Latet server: the server's address (the Host its requests name), and the identity, the
    only one whose requests the server hands to this app (``scope["latet.identity"]``). ``audit`` writes an entry of
    the server's administration log with the identity as its actor and its target (``await audit(action, details,
    client's address)``, in the server's log threads, never the space's: it raises when the entry is not written),
    which the applications API writes each unmask in before it answers; the server sets it as it builds the space.
    ``kind``: the identity's, a person's or an API key's, whose space alone has the applications API. ``forget`` takes
    values out of the identity's vault in its store, by the values themselves (``await forget(values, details,
    client's address)``, Task 11b), with the administration log's ``apps.forgotten`` entry (``details`` and the counts)
    in the same transaction (another ``action`` and ``actor`` where they are given: a key's space in Latet Enterprise),
    in the server's threads of forgets: the ids forgotten, how many of the values the vault does not hold, and the
    generation its new fakes are drawn in from then on (None: unchanged); it raises
    ``server.vault.NotRecorded`` when the entry was not written (nothing forgotten), and an error a store that did not
    answer raises otherwise. The space's memory is the caller's to drop (``StoredVault.forgotten``). ``record`` takes
    the ``apps`` event of each scan and mask the applications API answers (counts, the key, its token's id: E4), the
    server's edition's ``record``, which never waits. Two are the same space by the server and the identity alone."""

    url: str
    identity: str
    audit: Callable[[str, Mapping[str, Any], str | None], Awaitable[None]] | None = field(
        default=None, compare=False, repr=False
    )
    kind: Literal["person", "key"] = field(default="person", compare=False)
    forget: ForgetValues | None = field(default=None, compare=False, repr=False)
    # A server's: what the applications API records of each scan and mask it answers (E4's `apps` events: counts, the
    # key, its token's id), the server's edition's `record`; it never waits. None: nothing is recorded.
    record: Callable[[Mapping[str, Any]], None] | None = field(default=None, compare=False, repr=False)


@dataclass
class GatewayConfig:
    port: int = DEFAULT_PORT
    upstreams: list[Upstream] = field(default_factory=lambda: [*DEFAULT_UPSTREAMS, *CLOUD_UPSTREAMS])
    capture_dir: Path | None = None
    mediator: Mediator | None = None
    bridge_token: str | None = None
    recorder: Recorder | None = None
    dashboard: Any = None  # latet.api.rest.Dashboard: its routes() are mounted under /_latet
    unreadable: int = 0  # vault values this root key cannot open (another key's): `latet doctor`
    destinations: list[Upstream] = field(default_factory=list)  # your settings' `upstreams`
    aws: AwsCredentialStore | None = None  # credentials for the Bedrock requests Latet signs
    # Makes the client the upstreams are reached with (None: make_client's); the tutorial's gives its pretend model.
    client: Callable[[], httpx.AsyncClient] | None = None
    # The only routes, whatever the settings say (no destination is added to them): the tutorial's pretend model.
    fixed_routes: list[Upstream] | None = None
    tutorial: bool = False  # the tutorial's sandbox: its health answer says so, and a stopped request's error
    routes: RouteTable | None = None  # set by create_app: the table the running app routes by
    on_server: OnServer | None = None  # an identity's space on a Latet server
    # On a server, the destinations of the identity's own, the shared ones being the administrator's: their address is
    # checked again when the server connects to them.
    personal_names: set[str] = field(default_factory=set)
    request_resources: tuple[tuple[str, str, str, str], ...] = field(default=(), repr=False)
    # Your approved request exceptions (``config.RequestException``), and the clock their lifetime is judged by as a
    # request is decided (``Runtime.exception_clock``: PostgreSQL's on a server). None: this computer's.
    request_exceptions: tuple[Any, ...] = field(default=(), repr=False)
    exception_clock: Callable[[], datetime] | None = field(default=None, repr=False)
    # On a server, RC-REC-3's read (``Spaces.exceptions_fresh``): the decision's clock and the settings' counts in one
    # statement, the space's settings read again when PostgreSQL's are ahead. None: this computer's clock alone.
    exception_fresh: Callable[[], Awaitable[tuple[datetime, bool]]] | None = field(default=None, repr=False)
    request_audit: RequestAudit | None = field(default=None, repr=False)  # SAME Runtime-owned optional visibility
    # How: ``latet.server.egress.pin`` on a server (the identity's lookups counted for it), None on a computer.
    pin: Pin | None = None
    # Where a computer's two calls do their work on a server (the user name's fake, a destination its agent names): the
    # server's work threads (``latet.server.machines.in_work``, which raises for whatever the work raised), handed over
    # by the server as it builds the space; None on a computer, whose daemon takes a worker thread.
    work: Callable[[Callable[[], Any]], Awaitable[Any]] | None = None
    launch_keys: LocalLaunchKeys | None = field(default=None, repr=False)  # Runtime owns; a computer bridge borrows
    launch_prepare: LaunchPrepare | None = field(default=None, repr=False)
    launch_controls: LaunchControls | None = field(default=None, repr=False)
    protected_launch: ServerLaunchRequests | None = field(default=None, repr=False)
    # The approved new parts and their cards (``parts_service.NewParts``: ``Runtime.new_parts`` on a computer, a
    # space's on a server): what a request whose new parts wait is judged by, and opens or joins a card of. None: none
    # kept, and each such request waits with no card.
    new_parts: NewParts | None = field(default=None, repr=False)
    # On a server, the event its instance sets once the uvicorn server that runs it has begun to stop and takes no new
    # connection (``latet.server.app.watch_stopping``), handed by the server as it builds the space: the app's
    # ``state.stopping``. None: the app makes its own.
    stopping: asyncio.Event | None = field(default=None, repr=False)


def _checking(pin: Pin | None, on_server: OnServer | None) -> Pin | None:
    """``pin`` judging first what a destination's address says by itself (in clear, the server itself by its machine's
    names or by its own address, an address that cannot be used): what the forwarder and the WebSocket relay connect to
    for a destination of the identity's own. Raises EgressRefused: nothing is sent. None on a computer."""
    if pin is None:
        return None
    server = on_server.url if on_server is not None else None

    async def checked(url: str) -> tuple[str, str, dict[str, Any]]:
        if (problem := personal_destination_problem(url, server=server)) is not None:
            try:
                host = urlsplit(url).hostname or "its address"
            except ValueError:
                host = "its address"
            raise EgressRefused(f"{host}: {problem}")
        return await pin(url)

    return checked


async def _clock_fresh(config: GatewayConfig) -> tuple[datetime, bool]:
    """RC-REC-3 on a computer, whose own settings are always the ones in force: its clock alone (the runtime's, which
    a test may set), read in a worker thread."""
    clock = config.exception_clock or (lambda: datetime.now(UTC))
    return await asyncio.to_thread(clock), False


def _fresh_of(config: GatewayConfig) -> Callable[[], Awaitable[tuple[datetime, bool]]]:
    """The read a request that may be decided by a stored exception makes first, chosen once as the gateway is built
    (Revision 9: one code path, its differences injected): this computer's clock, unless its builder gave one (a
    server's space gives RC-REC-3's statement, ``Spaces.exceptions_fresh``). Each request calls what is given now: a
    space gives its read once its app is made."""
    if config.exception_fresh is None:
        config.exception_fresh = partial(_clock_fresh, config)
    return lambda: config.exception_fresh()  # type: ignore[misc]


async def _cards_waiting(config: GatewayConfig) -> dict[str, int] | None:
    """``{waiting}``: how many cards of ``config.new_parts`` (as it is now) wait (``CardBook.count``), as a computer's
    health says it to `latet doctor`; None where no new parts are kept, or the cards cannot be read now (said by its
    type alone: the health still answers)."""
    parts = config.new_parts
    if parts is None:
        return None
    try:
        return {"waiting": await parts.cards.count()}
    except Exception as exc:
        log.warning("the cards that wait could not be counted (%s)", type(exc).__name__)
        return None


async def _no_count() -> None:
    """What a server's space's health says of the cards that wait: no count (they are its identity's to see, in their
    dashboard, and the administration counts them: `latet server status`)."""
    return None


def create_app(config: GatewayConfig | None = None) -> Starlette:
    config = config or GatewayConfig()
    on_server = config.on_server
    fixed = config.fixed_routes
    routes = config.routes = RouteTable(
        fixed if fixed is not None else [*config.upstreams, *config.destinations],
        config.request_resources,
        config.request_exceptions if fixed is None else (),
    )
    capture = Capture(config.capture_dir)
    fresh = _fresh_of(config)
    state: dict[str, Forwarder] = {}
    pin = _checking(config.pin, on_server)
    # Chosen once, as the app is built (Revision 9: the request path asks no machine): whose requests these are, a
    # server's identity (the cards of new parts they open are its own), "" on a computer; and what the health says of
    # the cards that wait (notes/unknown-values-design.md §7): a computer's count, none in a server's space.
    requester = on_server.identity if on_server is not None else ""
    cards_waiting = partial(_cards_waiting, config) if on_server is None else _no_count

    def personal() -> set[str]:  # read at each request: the settings change
        return config.personal_names

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        if config.mediator is not None:  # known from the start: what a worker thread tells the dashboards goes there
            config.mediator.loop = asyncio.get_running_loop()
        # Set once the server that runs it has begun to stop and no longer listens (``latet.gateway.stopping``): the
        # answers that last as long as their client stays end then. A space's on a Latet server is its instance's,
        # which the instance watches (``config.stopping``); never set where no server was told (``uvicorn_server``
        # tells it): a test's app.
        app.state.stopping = config.stopping if config.stopping is not None else asyncio.Event()
        server = getattr(app.state, "server", None)
        async with AsyncExitStack() as clients:
            client = await clients.enter_async_context((config.client or make_client)())
            # A destination of the identity's own: a client of its own, which takes no proxy and no credential of the
            # server's environment, follows no redirect, and pools its connections apart from the shared destinations'
            # (one app, and so one client, for each identity: a connection never serves another identity).
            direct = None
            if pin is not None:
                own = config.client() if config.client is not None else make_client(trust_env=False)
                direct = await clients.enter_async_context(own)
            state["forwarder"] = Forwarder(
                routes, capture, client, config.mediator, config.recorder, config.aws,
                config.bridge_token if on_server is None else None,  # a server's AWS profiles are not its identities'
                tutorial=config.tutorial, pin=pin, personal=personal, direct=direct, request_audit=config.request_audit,
                exception_fresh=fresh, new_parts=config.new_parts, requester=requester,
            )  # fmt: skip
            pruning: asyncio.Task[None] | None = None
            if config.recorder is not None and config.recorder.enabled:  # a history is also pruned by the clock
                pruning = asyncio.create_task(config.recorder.prune_when_due(), name="latet-prune")
            watching: asyncio.Task[None] | None = None
            if server is not None:
                watching = asyncio.create_task(stopping.watch(server, app.state.stopping), name="latet-stopping")
            try:
                yield
            finally:
                for task in (pruning, watching):
                    if task is not None:
                        task.cancel()
                        with suppress(asyncio.CancelledError):
                            await task
                if config.new_parts is not None:  # the counts its cards hold in memory written as it stops
                    try:
                        await config.new_parts.cards.flush()
                    except Exception as exc:
                        log.warning("the counts of the cards that wait were not written: %s", type(exc).__name__)
        if config.mediator is not None:
            await config.mediator.close_retired()
            if config.mediator.reviewer is not None:
                await config.mediator.reviewer.aclose()
        if config.recorder is not None:
            if on_server is not None:  # one space of many closing: the event loop serves the others meanwhile
                await asyncio.to_thread(config.recorder.drain, 5)
            else:
                config.recorder.drain(timeout=5)

    async def health(_: Request) -> Response:
        answer: dict[str, Any] = {
            "name": "latet",
            "version": __version__,
            "capture": capture.enabled,
            "masking": config.mediator is not None,
            # The Live Reviewer's queue: how many batches wait, and how many dashboards watch them.
            "live": {
                "waiting": len(config.mediator.approvals.batches),
                "viewers": config.mediator.approvals.viewers,
            }
            if config.mediator is not None
            else None,
            "vault": {"unreadable": config.unreadable},
            # The cards that wait for your approval (notes/unknown-values-design.md §7: `latet doctor` says how many):
            # a count alone, null where none are kept or they cannot be read now. On a server none: the space's cards
            # are its identity's to see, in their dashboard, and the administration counts them (`latet server status`).
            "new_parts": await cards_waiting(),
        }
        if config.tutorial:  # the sign-in page says to start `latet tutorial` again, not `latet dashboard`
            answer["tutorial"] = True
        # Whether this install serves its own documentation: the sign-in page, which cannot ask /me, opens it from here.
        answer["docs"] = config.dashboard is not None and config.dashboard.has_docs()
        return JSONResponse(answer)

    # Under /_latet only Latet's own routes answer: what reaches the catch-all routes there (a method or a WebSocket no
    # route of Latet's serves) is never proxied nor relayed, before anything of it is read, on a computer as on a
    # server.
    async def proxy(request: Request) -> Response:
        if request.scope["path"].startswith(_OWN):
            return JSONResponse({"error": "there is no such route"}, status_code=404)
        return await state["forwarder"].handle(request)

    async def proxy_ws(websocket: WebSocket) -> None:
        if websocket.scope["path"].startswith(_OWN):
            await websocket.close(code=4404)
            return
        await ws.relay(
            websocket,
            routes,
            capture,
            config.mediator,
            config.recorder,
            config.tutorial,
            pin=pin,
            personal=personal,
            request_audit=config.request_audit,
            # Its frames take approved new parts, judged as a request over HTTP is (design §5): by the same clock.
            new_parts=config.new_parts,
            parts_fresh=fresh,
            requester=requester,
        )

    bridge_routes: list[Route] = []
    if config.mediator is not None and config.bridge_token:
        from latet.bridge.api import Bridge

        bridge = Bridge(
            config.mediator,
            config.bridge_token,
            config.recorder,
            config.aws,
            on_server,
            request_audit=config.request_audit,
            launch_keys=config.launch_keys,
            launch_prepare=config.launch_prepare,
            launch_controls=config.launch_controls,
            plugin_bindings=config.protected_launch.plugins if config.protected_launch is not None else None,
        )
        bridge_routes = bridge.routes()
    # The applications API, in an API key's space on a server alone (its token, which the server's gate checks): a
    # computer has none, nor a person's space.
    apps_routes: list[Route] = []
    if config.mediator is not None and on_server is not None and on_server.kind == "key":
        from latet.bridge.apps import Apps

        apps_routes = Apps(config.mediator, on_server).routes()

    async def shutdown(request: Request) -> Response:
        import hmac

        token = config.bridge_token or ""
        given = request.headers.get("x-latet-token", "")
        if not token or "origin" in request.headers or not hmac.compare_digest(given, token):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        server = getattr(request.app.state, "server", None)
        if server is not None:
            server.should_exit = True
        return JSONResponse({"stopping": True})

    shutdown_route = [Route("/_latet/admin/shutdown", shutdown, methods=["POST"])] if on_server is None else []
    hosts = url_hosts(on_server.url) if on_server is not None else None
    return Starlette(
        routes=[
            Route("/_latet/health", health, methods=["GET"]),
            *bridge_routes,
            *apps_routes,
            *(config.dashboard.routes() if config.dashboard is not None else []),
            *shutdown_route,
            WebSocketRoute("/{path:path}", proxy_ws),
            Route("/{path:path}", proxy, methods=_METHODS),
        ],
        middleware=[
            *([Middleware(LocalLaunchIngress, owner=config.launch_keys)] if on_server is None else []),
            Middleware(LocalOnlyMiddleware, port=config.port, hosts=hosts),
            *([Middleware(LocalLaunchDispatch)] if on_server is None else []),
        ],
        lifespan=lifespan,
    )
