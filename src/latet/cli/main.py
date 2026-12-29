"""The ``latet`` command line."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

import typer

from latet import __version__

if TYPE_CHECKING:
    import uvicorn
    from starlette.applications import Starlette

    from latet.server.connection import _PreparedConnection
    from latet.server.operations import Operations

app = typer.Typer(
    name="latet",
    help="A local privacy firewall for AI agents.",
    no_args_is_help=True,
    add_completion=False,
    context_settings={"help_option_names": ["-h", "--help"]},
    # A traceback shows no frame's locals, a token, a key or a value among them: Typer's default today, written out
    # (older Typer showed them all).
    pretty_exceptions_show_locals=False,
)
_PASS = {"allow_extra_args": True, "ignore_unknown_options": True, "help_option_names": []}


LOOPBACK = ("127.0.0.1", "::1", "localhost")


def uvicorn_server(
    application: Starlette | Operations,
    host: str,
    port: int,
    log_level: str | None = "info",
    log_config: object = "default",
    *,
    tls: tuple[Path, Path] | None = None,
    forwarded_allow_ips: str | None = None,
    ws_max_size: int = 64 * 1024 * 1024,
    timeout_graceful_shutdown: int = 3,
    access_log: bool = True,
) -> uvicorn.Server:
    """The server `latet serve`, the daemon, the tutorial's sandbox and a Latet server's instance run: the gateway's
    settings for uvicorn, and the application told its server (what a shutdown route stops). ``log_config``: "default"
    is uvicorn's own, None sets no logging up (the caller does), or a logging configuration; ``log_level`` None leaves
    uvicorn's loggers to the caller too, and ``access_log`` False writes no access line.

    For a Latet server (``latet.server.instance.make_instance``): ``tls``, its own certificate and key (TLS may end at
    its load balancer instead); ``forwarded_allow_ips``, the proxies' addresses, the only ones whose X-Forwarded-For
    and X-Forwarded-Proto are believed (uvicorn then reads no FORWARDED_ALLOW_IPS variable, and the settings refuse *:
    anyone could pose as the proxy, pass the administration's HTTPS check over plain http, and forge the address the
    log and the limits see); ``ws_max_size``, the largest WebSocket message once inflated, which the server's body
    limit does not see; ``timeout_graceful_shutdown``, how long a stop waits for what is under way."""
    import uvicorn

    from latet.gateway.cloud import redact_access_log
    from latet.gateway.http_protocol import BoundedH11Protocol

    config_kwargs: dict[str, Any] = {} if log_config == "default" else {"log_config": log_config}
    if tls is not None:
        config_kwargs.update(ssl_certfile=str(tls[0]), ssl_keyfile=str(tls[1]))
    if forwarded_allow_ips is not None:
        config_kwargs.update(proxy_headers=True, forwarded_allow_ips=forwarded_allow_ips)
    server = uvicorn.Server(
        uvicorn.Config(
            application,
            host=host,
            port=port,
            log_level=log_level,
            access_log=access_log,
            http=BoundedH11Protocol,
            ws="websockets-sansio",
            ws_max_size=ws_max_size,
            ws_per_message_deflate=True,
            timeout_keep_alive=75,
            timeout_graceful_shutdown=timeout_graceful_shutdown,
            **config_kwargs,
        )
    )
    application.state.server = server
    redact_access_log()  # after uvicorn set its loggers up: a signing route's key never reaches a log
    return server


def run_server(
    port: int | None = None,
    capture: Path | None = None,
    log_level: str = "info",
    passthrough: bool = False,
    log_config: object = "default",
    host: str | None = None,
    background: bool = False,
) -> None:
    """The gateway on this computer, logged as a server's instance is (one code path, ``latet.server.logs``): one line
    per request (``RequestLog``, in front of the app), uvicorn's access lines off. ``log_config`` "default" is `latet
    serve`'s, a server's own lines on the console at ``log_level``; anything else (None: the daemon) leaves the logging
    to the caller, which set a server's up already (``daemon.configure_file_logging``)."""
    if passthrough:
        typer.secho("--passthrough was removed. Run latet serve with masking and request protection enabled.", err=True)
        raise SystemExit(2)
    from latet.server.logs import LEVELS, RequestLog, configure_logging

    if log_config == "default" and (not isinstance(log_level, str) or log_level.lower() not in LEVELS):
        typer.secho(f"The log level is {', '.join(LEVELS[:-1])} or {LEVELS[-1]}.", fg="red", err=True)
        raise SystemExit(2)
    from latet.config import data_dir, in_container, load_config

    host = host or os.environ.get("LATET_HOST") or "127.0.0.1"
    if host not in LOOPBACK:
        if not in_container():
            message = f"Latet listens on this machine only; {host} is allowed in its container image."
            typer.secho(message, fg="red", err=True)
            raise SystemExit(2)
        # In the container the published port decides who can connect: 127.0.0.1 only, on the host.
        typer.secho(f"Listening on {host} inside the container: publish the port on 127.0.0.1 only.", err=True)
    from latet.gateway.app import create_app
    from latet.runtime import make_runtime
    from latet.service import ports
    from latet.service.daemon import PID_FILE
    from latet.storage.backup import restoring

    if restoring(data_dir()):  # exit 0: a service manager does not restart it in a loop
        typer.secho("Not started: a restore is under way. Finish it, or `latet restore --abort`.", err=True)
        raise SystemExit(0)
    chosen = port or load_config().port
    state = ports.probe(chosen)
    if not state.usable or state.reason == "latet":
        what = "Latet is already running there" if state.reason == "latet" else state.reason
        typer.secho(f"Cannot listen on 127.0.0.1:{chosen}: {what}.", fg="red", err=True)
        # The daemon has nothing to do where Latet runs already (another start's daemon): no failure, which launchd and
        # systemd would start again for good. Windows starts it once, at login, and restarts nothing: as it was there.
        running = background and state.reason == "latet" and os.name != "nt"
        raise SystemExit(0 if running else 1)  # also the windowless daemon's entry point: no typer context there
    try:
        runtime = make_runtime(capture=capture)
    except (ValueError, RuntimeError, OSError) as exc:
        from latet.config import ConfigError
        from latet.logline import described

        words = str(exc) if isinstance(exc, ConfigError) else described(exc)
        typer.secho(f"Not started: {words}", fg="red", err=True)
        raise SystemExit(1) from None
    gateway = runtime.gateway
    if port:
        gateway.port = port
    application = create_app(gateway)
    application.add_middleware(RequestLog)  # outermost, as on a server: the line of every request, refusals included
    if log_config == "default":
        configure_logging("text", log_level)
    _first_start(runtime.config)  # once its log is set up: what it says goes there
    server = uvicorn_server(application, host, gateway.port, None, log_config=None, access_log=False)
    from latet.storage.folders import make_private_folder

    pid_path = make_private_folder(data_dir()) / PID_FILE
    pid_path.write_text(str(os.getpid()))
    try:
        server.run()
    finally:
        if pid_path.exists() and pid_path.read_text().strip() == str(os.getpid()):
            pid_path.unlink()
        if runtime is not None:
            runtime.close()


def _first_start(config: object) -> None:
    """At the first 0.11 start of this computer's gateway, what 0.11 stops that 0.10 sent said once in its log
    (``doctor.upgrade.first_start``), in a thread of its own: the start waits for nothing, and a failure is said by its
    type alone."""
    import logging
    import threading

    from latet.config import data_dir
    from latet.doctor import upgrade

    folder = data_dir()

    def said() -> None:
        try:
            upgrade.first_start(config, folder)  # type: ignore[arg-type]
        except Exception as exc:
            logging.getLogger("latet.doctor.upgrade").warning(
                "the upgrade's checks did not run: %s", type(exc).__name__
            )

    threading.Thread(target=said, name="latet-upgrade-checks", daemon=True).start()


@app.command()
def version() -> None:
    """Print the Latet version."""
    typer.echo(__version__)


@app.command()
def serve(
    port: Annotated[int | None, typer.Option(help="Local port to listen on (127.0.0.1 only).")] = None,
    capture: Annotated[
        Path | None, typer.Option(help="Write raw exchanges (credentials redacted) to this local directory.")
    ] = None,
    log_level: Annotated[str, typer.Option(help="The log's level: debug, info, warning or error.")] = "info",
    passthrough: Annotated[bool, typer.Option(hidden=True)] = False,
    host: Annotated[
        str | None, typer.Option(help="The address to listen on: 127.0.0.1, or 0.0.0.0 in the container image.")
    ] = None,
) -> None:
    """Run the gateway in the foreground."""
    run_server(port, capture, log_level, passthrough, host=host)


def _cannot_start(current: object) -> None:
    port = getattr(current, "port", None)
    reason = getattr(current, "reason", None)
    if reason:
        typer.secho(f"Latet cannot listen on 127.0.0.1:{port}: {reason}.", fg="red", err=True)
        if str(reason).startswith("reserved by Windows") and os.environ.get("LATET_PORT"):
            # `latet reserve-port` never moves a port that LATET_PORT sets
            typer.echo(
                "The port comes from LATET_PORT: set LATET_PORT to a port Windows does not hold (`netsh int ipv4 show "
                "excludedportrange protocol=tcp` lists the ports it holds).",
                err=True,
            )
        elif str(reason).startswith("reserved by Windows"):
            typer.echo(
                "Run `latet reserve-port`: it moves Latet to a free port and reserves that port, so that Windows "
                "cannot take it again (your agents are updated too).",
                err=True,
            )
        else:
            typer.echo("Run `latet global-install` to move it to a free port (your agents are updated too).", err=True)
    else:
        from latet.config import data_dir

        logs = data_dir() / "logs"
        exited = getattr(current, "exited", None)
        why = f"it stopped while starting (exit code {exited})" if exited is not None else "it did not answer in time"
        typer.secho(f"Latet did not start: {why}. See daemon.log and daemon.out in {logs}", fg="red", err=True)


@app.command()
def start(
    wait: Annotated[bool, typer.Option("--wait/--no-wait", help="Wait until the daemon answers.")] = True,
) -> None:
    """Start the background daemon (no-op when it is already running)."""
    from latet import wrappers
    from latet.server.connection import NotConnected
    from latet.service import daemon

    try:
        connection = wrappers.connected()
    except NotConnected as exc:  # a connection file that is refused: said, never a traceback
        typer.secho(f"Not started: {exc.message}.", fg="red", err=True)
        raise typer.Exit(2) from None
    if connection is not None:  # C-M4: nothing would use it, and status shows the server
        typer.secho(
            f"This computer is connected to {connection.url}: your agents go there, and the Latet daemon of this "
            "computer is not used. `latet status` shows the server; `latet disconnect` brings your agents back here.",
            fg="red",
            err=True,
        )
        raise typer.Exit(2)

    def slow() -> None:
        typer.echo("Latet is still starting (the first start after an install takes longer)...")

    current = daemon.start(wait=15.0 if wait else 0.0, slow=slow)
    if not current.running and (wait or current.reason):
        _cannot_start(current)
        raise typer.Exit(1)
    if current.running:
        typer.echo(f"Latet {current.version} running on 127.0.0.1:{current.port}")
    else:
        typer.echo(f"Latet is starting on 127.0.0.1:{current.port}")


@app.command()
def stop() -> None:
    """Stop the background daemon."""
    from latet.service import daemon

    if daemon.stop():
        typer.echo("Latet stopped.")
    else:
        typer.secho("Latet is still running.", fg="red", err=True)
        raise typer.Exit(1)


@app.command()
def status() -> None:
    """Show whether the local daemon runs, or whether the connected server accepts this computer's token."""
    from latet.config import load_config
    from latet.doctor.checks import FAIL, _diagnostic_connection, check_server, server_refusal
    from latet.service import daemon

    try:
        prepared = _diagnostic_connection()
    except Exception as exc:
        typer.secho(f"Connection: {server_refusal(exc)}", fg="red", err=True)
        raise typer.Exit(3) from None
    if prepared.connection is not None:
        checks = check_server(_prepared=prepared)
        for check in checks:
            typer.echo(f"{check.title}: {check.detail}")
        if any(check.status == FAIL for check in checks):
            raise typer.Exit(3)
        return
    current = daemon.status()
    if current.running:
        mode = "masking" if current.masking else "pass-through"
        typer.echo(f"running: Latet {current.version} on 127.0.0.1:{current.port} ({mode}), pid {current.pid}")
        if load_config().live_review.enabled:
            dashboards = f"{current.viewers} dashboard{'s' if current.viewers != 1 else ''} open"
            typer.echo(f"Live Reviewer: on, {current.waiting} waiting for your approval, {dashboards}")
    else:
        typer.echo("not running")
        raise typer.Exit(3)


@app.command()
def env(
    shell: Annotated[
        str | None, typer.Option(help="powershell, bash or cmd (default: this system's usual shell).")
    ] = None,
    agent: Annotated[str, typer.Option(help="generic or claude.")] = "generic",
    key_file: Annotated[Path | None, typer.Option(help="Read an API key for generic clients from this file.")] = None,
    server: Annotated[
        str | None, typer.Option(help="The API key's server (otherwise LATET_SERVER_URL or connection).")
    ] = None,
) -> None:
    """Print the environment variables that route a client through Latet."""
    from latet import wrappers

    shell = shell or ("powershell" if os.name == "nt" else "bash")
    if shell not in ("powershell", "bash", "cmd") or agent not in ("generic", "claude"):
        raise typer.BadParameter("shell: powershell, bash or cmd; agent: generic or claude")
    unasked = False
    if key_file is not None:
        from latet.server.connection import NotConnected, fingerprint_form, read_key, server_target, server_url
        from latet.server.tokens import route_key

        if agent != "generic":
            raise typer.BadParameter("--key-file is for --agent generic only")
        explicit = server or os.environ.get("LATET_SERVER_URL")
        pinned: str | None = None
        if explicit:
            try:
                address = server_url(explicit)
            except ValueError:
                raise NotConnected("--server or LATET_SERVER_URL must name a valid Latet server address") from None
            if given := os.environ.get("LATET_SERVER_FINGERPRINT"):
                try:
                    pinned = fingerprint_form(given)
                except ValueError as exc:
                    raise NotConnected(f"LATET_SERVER_FINGERPRINT: {exc}") from None
        else:
            address, pinned = server_target()
        key = read_key(key_file)
        has = _key_has_addresses(address, key, pinned)
        if has is False:
            typer.secho(
                "This token has no address for models: a token made with `latet server keys add-token`, whatever its "
                "permissions, calls the applications API alone (/_latet/apps/v1), and the server answers 403 at an "
                "address. A program or an agent calls a model through Latet with the key's first token.",
                fg="red",
                err=True,
            )
            raise typer.Exit(1)
        unasked = has is None
        values = wrappers.generic_env(base=f"{address}/u/{route_key(key)}")
    else:
        if server is not None:
            raise typer.BadParameter("--server requires --key-file")
        values = wrappers.claude_env() if agent == "claude" else wrappers.generic_env()
    # On a computer connected to a Latet server the token opens the person's space and dashboard from anywhere the
    # server is reached: never printed where a shell's profile would keep it.
    withheld = agent == "claude" and wrappers.connected() is not None
    if withheld:
        values.pop("LATET_BRIDGE_TOKEN", None)
    for key, value in values.items():
        if shell == "powershell":
            typer.echo(f'$env:{key} = "{value}"')
        elif shell == "cmd":
            typer.echo(f"set {key}={value}")
        else:
            typer.echo(f"export {key}='{value}'")
    if withheld:
        typer.echo(
            "This computer's token is not printed: `latet claude`, or `latet agents apply claude`, gives it to Claude "
            "Code.",
            err=True,
        )
    if key_file is not None:
        typer.echo("The route URLs are secrets: keep them out of shared logs and shell history.", err=True)
        if unasked:
            typer.echo(
                "The server was not reached to ask whether this token has these addresses: only a key's first token "
                "has them, and one made with `keys add-token` is answered 403 there.",
                err=True,
            )
    elif wrappers.connected() is not None:
        typer.echo(
            "These addresses hold the address of your space on the server, a secret like this computer's token: keep "
            "them out of a shell profile you sync or share.",
            err=True,
        )


def _key_has_addresses(address: str, key: str, pinned: str | None) -> bool | None:
    """Whether the server gives the API key's token ``key`` addresses for models, as its ``whoami`` answers (the
    final review's M9): False for a token made with `keys add-token`, which calls the applications API alone; None
    when the server could not be asked (the addresses are made here all the same, and the command says so). A token
    the server refuses (revoked, rotated, another server's) stops the command."""
    from latet.server.client import ServerClient, ServerError, answer_of, pin_certificate

    try:
        if pinned is not None:  # its certificate kept once it shows that fingerprint, as `latet server` keeps it
            pinned = pin_certificate(address, pinned)
    except ServerError as exc:
        if "could not be reached" in exc.message:
            return None
        typer.secho(exc.message, fg="red", err=True)  # another certificate, or an authority's: nothing is sent
        raise typer.Exit(1) from None
    try:
        with ServerClient(address, key, pinned) as client:
            answer = answer_of(client.request("GET", "whoami"))
    except ServerError as exc:
        if exc.status == 401:
            typer.secho(
                "The server refuses this token: revoked, rotated, or another server's. `latet server keys tokens KEY` "
                "lists the key's tokens.",
                fg="red",
                err=True,
            )
            raise typer.Exit(1) from None
        return None
    return isinstance(answer.get("base"), str)


def _ensure_daemon(*, _prepared: _PreparedConnection | None = None) -> None:
    from latet.server.connection import _require_selection, load_connection
    from latet.service import daemon

    if _prepared is not None:
        _require_selection(_prepared)
    connection = _prepared.connection if _prepared is not None else load_connection()
    if connection is not None:
        if _prepared is None:
            _ensure_server(connection)
        else:
            _ensure_server(connection, _prepared=_prepared)
        return
    current = daemon.start()
    if not current.running:
        _cannot_start(current)
        raise typer.Exit(1)


def _ensure_server(connection: Any, *, _prepared: _PreparedConnection | None = None) -> None:
    """A computer connected to a Latet server: the server answers, and takes this computer's token."""
    from latet import wrappers
    from latet.server.client import ServerClient, ServerError
    from latet.server.connection import _require_selection

    try:
        token = wrappers._daemon_token(_prepared) if _prepared is not None else wrappers.daemon_token()
        if _prepared is not None:
            _require_selection(_prepared)  # The legacy client TLS reader must still see these selected roots.
        with ServerClient(connection.url, token, connection.fingerprint) as client:
            client.whoami()
    except ServerError as exc:
        if exc.status == 401:  # R7: why, and what to do (`latet doctor` would say no more)
            from latet.server.connection import token_refused

            typer.secho(f"Latet's server {connection.url}: {token_refused(connection)}.", fg="red", err=True)
            raise typer.Exit(1) from None
        what = "refuses this computer's token" if exc.status == 403 else "cannot be reached"
        typer.secho(
            f"Latet's server {connection.url} {what}: {exc.message}. `latet doctor` says more.", fg="red", err=True
        )
        raise typer.Exit(1) from None


@app.command()
def dashboard(
    print_url: Annotated[bool, typer.Option("--print-url", help="Print the login link instead of opening it.")] = False,
) -> None:
    """Open the dashboard here or on the connected server: what reached the model, and how it was masked.

    On a computer connected to a server an agent cannot run it: the sign-in link opens every original masked for you
    and your settings, from wherever the server is reached.
    """
    import json
    import urllib.request
    import webbrowser

    from latet.config import data_dir, load_config
    from latet.doctor.checks import server_refusal
    from latet.server.client import ServerClient, _connection_material
    from latet.server.connection import _prepare_connection
    from latet.service.daemon import local_urlopen
    from latet.storage.keys import load_bridge_token

    try:
        prepared = _prepare_connection()
    except Exception as exc:
        typer.secho(f"Could not reach the dashboard: {server_refusal(exc)}", fg="red", err=True)
        raise typer.Exit(1) from None
    if prepared.connection is not None:  # R16: the agent check the administration CLI makes, before any credential
        from latet.cli.admin import _yourself

        _yourself(
            "latet dashboard",
            "opens your dashboard on the server, where every original masked for you can be revealed and your settings "
            "changed",
        )
    try:
        if prepared.connection is not None:
            prepared, pem = _connection_material(prepared, key=True)
            connection = prepared.connection
            assert connection is not None
            origin = connection.url
            with ServerClient(
                origin, prepared.token, connection.fingerprint, key=prepared.key, _prepared=prepared, _pem=pem
            ) as client:
                url = client.login_code()
        else:
            _ensure_daemon()
            origin = f"http://127.0.0.1:{load_config().port}"
            request = urllib.request.Request(  # noqa: S310 - the local daemon's literal loopback origin above
                f"{origin}/_latet/admin/login-code",
                data=b"{}",
                method="POST",
                headers={"x-latet-token": load_bridge_token(data_dir()), "content-type": "application/json"},
            )
            with local_urlopen(request, timeout=10) as response:
                url = json.loads(response.read())["url"]
    except Exception as exc:
        typer.secho(f"Could not reach the dashboard: {server_refusal(exc)}", fg="red", err=True)
        raise typer.Exit(1) from None
    if print_url:
        typer.echo(url)
        typer.echo("The link works once, for two minutes.", err=True)
    else:
        try:
            opened = webbrowser.open(url)
        except Exception:
            opened = False
        if not opened:
            typer.secho(
                "Could not open a browser. Run `latet dashboard --print-url` to request a login link.",
                fg="red",
                err=True,
            )
            raise typer.Exit(1)
        typer.echo(f"Dashboard opened at {origin}/_latet/ui/")


def _require(command: str) -> None:
    import shutil

    if shutil.which(command) is None:
        typer.secho(f"Cannot find `{command}`: install it, or run Latet where `{command}` runs.", fg="red", err=True)
        raise typer.Exit(127)


def _ended(refusal: Exception) -> str:
    """The daemon's words (``wrappers.DaemonError``) ending a sentence: with a period, never two (a server's words may
    end in one already)."""
    words = str(refusal)
    return words if words.endswith(".") else f"{words}."


def _route_refused(agent: str, refusal: Exception) -> None:
    """The daemon refused the agent's route (``wrappers.DaemonError``), in its words, as one sentence."""
    typer.secho(f"Latet could not set {agent}'s route: {_ended(refusal)}", fg="red", err=True)


def _say_keyless(agent: str, reason: str | None) -> None:
    """Why the agent starts without a launch key, in a sentence (``launch_session.keyless_words``)."""
    from latet.launch_session import keyless_words

    said = keyless_words(agent, reason)
    if said is not None:
        words, warn = said
        typer.secho(words, fg="yellow" if warn else None, dim=not warn, err=True)


def _launch(argv: list[str], env: dict[str, str], *, launch=None, _carrier_names: tuple[str, str] | None = None) -> int:
    from latet import wrappers

    try:
        if _carrier_names is not None:
            return wrappers.run(argv, env, launch=launch, _carrier_names=_carrier_names)
        return wrappers.run(argv, env) if launch is None else wrappers.run(argv, env, launch=launch)
    except FileNotFoundError:
        typer.secho(f"Cannot find `{argv[0]}`: install it, or run Latet where `{argv[0]}` runs.", fg="red", err=True)
        return 127


def _claude(args: list[str], exe: str = "claude") -> int:
    import os
    import secrets

    from latet import claude_bridge, wrappers
    from latet.config import load_config
    from latet.integrations.agents import ClaudeCode
    from latet.integrations.routes import claude_sources, detect_claude
    from latet.server.connection import _agent_base, _prepare_connection, _prepare_token, _require_selection

    _require(exe)
    prepared = _prepare_token(_prepare_connection())
    _require_selection(prepared)
    if prepared.connection is not None and (held := claude_bridge.platform_problem()) is not None:
        typer.secho(f"Latet: {held}.", fg="red", err=True)  # R5: said up front, nothing started
        return 2
    _ensure_daemon(_prepared=prepared)
    config = load_config()
    if prepared.connection is not None:
        from latet.projects import not_applied_here

        if (note := not_applied_here(Path.cwd())) is not None:  # R9: once, before the session starts
            typer.secho(f"Latet: {note}.", fg="yellow", err=True)
    try:  # on a server the space decides, from its own settings
        asked = config.auto_mode_review.user_name == "surrogate" or prepared.connection is not None
        surrogate = wrappers.user_name_surrogate(config, _prepared=prepared) if asked else None
    except wrappers.DaemonError as exc:
        typer.secho(f"Latet cannot give Claude Code your user name's fake: {_ended(exc)}", fg="red", err=True)
        return 2
    sessions: list[str] = []

    def session(credentials) -> str:
        _require_selection(prepared)
        sessions.append(wrappers.aws_session(credentials, config))
        _require_selection(prepared)
        wrappers.hold_aws_session(sessions[-1], config)  # the daemon drops it when this process ends, killed too
        return sessions[-1]

    def destination(url: str) -> str:
        _require_selection(prepared)
        return wrappers.destination_for(url, "claude", config, _prepared=prepared)

    try:
        _require_selection(prepared)
        route = detect_claude(
            claude_sources(os.environ, ClaudeCode().config_dir()),
            config,
            wrappers._daemon_token(prepared),
            destination,
            session,
            address=_agent_base(prepared, config),
        )
    except wrappers.DaemonError as exc:
        _route_refused("Claude Code", exc)
        return 2
    if route.problem:
        typer.secho(f"Latet cannot go in front of Claude Code: {route.problem}.", fg="red", err=True)
        return 2
    if route.note:
        typer.secho(f"Latet: {route.note}", fg="yellow", err=True)
    typer.secho(f"Claude Code: {route.summary}.", dim=True, err=True)
    said: list[str] = []
    env = wrappers.claude_env(config, user_name=surrogate, said=said, _prepared=prepared)
    env = {k: v for k, v in env.items() if k != "ANTHROPIC_BASE_URL"}
    for line in said:
        typer.secho(f"Latet: {line}.", fg="yellow", err=True)
    if (why := wrappers.untrusting("claude", _prepared=prepared)) is not None:
        typer.secho(f"Latet: {why}.", fg="yellow", err=True)
    env.update(route.env)
    binding = claude_bridge._plan_binding(
        prepared, claude_bridge._binding_path(prepared.selected.data, f"session-{secrets.token_hex(16)}.json")
    )
    if binding is not None:
        env[claude_bridge.HELPER_KEY] = binding.setting
    launch = None

    def launch_settings(mine, headers, reason):
        nonlocal launch
        from latet.launch_session import claude_headers

        if route.kind == "local":
            reason = "local-route"  # Latet is not in front of this route: there is nothing to carry
        if reason is None:
            launch, reason = wrappers.launch_session(config, prepared)
        mine["env"].pop("LATET_LAUNCH_ID", None)
        env.pop("LATET_LAUNCH_ID", None)
        if headers is not None:
            merged = claude_headers(headers, launch.key if launch is not None else None)
            mine["env"]["ANTHROPIC_CUSTOM_HEADERS"] = env["ANTHROPIC_CUSTOM_HEADERS"] = merged
        if launch is None:
            # An unverified source can bypass effective-header discovery. Still
            # scrub every header value in settings/environment that we control.
            for controlled in (mine["env"], env):
                for name in ("ANTHROPIC_CUSTOM_HEADERS", "COPILOT_PROVIDER_HEADERS"):
                    value = controlled.get(name)
                    if isinstance(value, str):
                        controlled[name] = claude_headers(value, None)
        if launch is not None:
            mine["env"]["LATET_LAUNCH_ID"] = env["LATET_LAUNCH_ID"] = launch.launch_id
        else:
            _say_keyless("claude", reason)

    try:
        settings, rest = wrappers.claude_settings_file(env, args, _prepared=prepared, _launch_setup=launch_settings)
    except (OSError, ValueError) as exc:
        if launch is not None:
            launch.close()
        typer.secho(f"Cannot read your --settings: {exc}", fg="red", err=True)
        return 2
    except BaseException:
        if launch is not None:
            launch.close()
        raise
    try:
        if binding is not None:
            claude_bridge._publish_binding(binding)
        _require_selection(prepared)
        return _launch(wrappers.claude_argv(rest, exe, settings), env, launch=launch)
    finally:
        try:
            if launch is not None:
                launch.close()
        finally:
            try:
                if binding is not None:
                    claude_bridge._remove_binding(binding.path)
            finally:
                settings.unlink(missing_ok=True)
                for one in sessions:
                    wrappers.drop_aws_session(one, config)


def _codex(args: list[str], exe: str = "codex") -> int:
    import secrets

    from latet import wrappers
    from latet.config import load_config
    from latet.integrations.agents import Codex
    from latet.integrations.merge import codex_merge
    from latet.integrations.routes import codex_texts, detect_codex
    from latet.server.connection import _agent_base, _prepare_connection, _prepare_token, _require_selection

    _require(exe)
    prepared = _prepare_token(_prepare_connection())
    _require_selection(prepared)
    try:
        profile = wrappers.codex_profile(args)[0]
        if prepared.connection is not None:
            wrappers.check_codex_session(args)
    except wrappers.CodexArgs as exc:
        typer.secho(f"Latet cannot start Codex: {exc}.", fg="red", err=True)
        return 2
    _ensure_daemon(_prepared=prepared)
    config = load_config()
    chatgpt = wrappers.codex_uses_chatgpt(exe)
    home = Codex().config_path().parent
    texts = codex_texts(home)
    base = _agent_base(prepared, config)
    try:
        route = detect_codex(
            texts,
            config,
            chatgpt,
            lambda url: wrappers.destination_for(url, "codex", config, _prepared=prepared),
            profile,
            session=True,
            address=base,
        )
    except wrappers.DaemonError as exc:
        _route_refused("Codex", exc)
        return 2
    if route.problem:
        typer.secho(f"Latet cannot go in front of Codex: {route.problem}.", fg="red", err=True)
        return 2
    for note in route.notes:
        typer.secho(f"Latet: {note}.", fg="yellow", err=True)
    live, keyless, reason, carrier_names = wrappers.codex_carrier_profiles(
        texts, profile, args, route.overrides, config, base, chatgpt
    )
    private = prepared.connection is not None or live is not None or keyless is not None
    profile_file = home / f"latet-{secrets.token_hex(8)}.config.toml" if private else None
    # Validate the ordinary argument/version rules before OPEN; the path is not
    # published yet, and contains no key. This calls the existing version probe once.
    try:
        argv, extra = wrappers.codex_argv(
            args, route.overrides, exe=exe, openai=route.openai, profile_file=profile_file
        )
        if profile_file is not None and wrappers.codex_profile(argv[1:])[0] != profile_file.name.removesuffix(
            ".config.toml"
        ):
            # Older Codex may succeed using only OPENAI_BASE_URL. Its actual
            # argv did not select this carrier; do not OPEN or publish it.
            live = keyless = None
            profile_file = None
            carrier_names = None
            reason = "older-codex"
    except (wrappers.CodexTooOld, wrappers.CodexArgs) as exc:
        typer.secho(f"Latet cannot go in front of Codex: {exc}.", fg="red", err=True)
        return 2
    said: list[str] = []
    extra.update(wrappers._extra_ca_env(prepared, "codex", said))
    typer.secho(f"Codex: {route.summary}.", dim=True, err=True)
    for line in said:
        typer.secho(f"Latet: {line}.", fg="yellow", err=True)
    if (why := wrappers.untrusting("codex", _prepared=prepared)) is not None:
        typer.secho(f"Latet: {why}.", fg="yellow", err=True)
    launch = None
    try:
        if live is not None:
            launch, reason = wrappers.launch_session(config, prepared)
        if launch is None:
            _say_keyless("codex", reason)
        else:
            assert carrier_names is not None
            extra[carrier_names[0]] = launch.key
        if profile_file is not None:
            text = live if launch is not None else keyless
            if text is None:
                original = texts.get(f"{profile}.config.toml", "") if profile else ""
                text = codex_merge(original, route.overrides)
            _require_selection(prepared)
            try:
                wrappers.codex_session_profile({}, profile, home, _text=text, _path=profile_file)
            except (OSError, ValueError, wrappers.CodexArgs):
                typer.secho("Latet cannot prepare Codex's private profile.", fg="red", err=True)
                return 2
        _require_selection(prepared)
        return _launch(argv, extra, launch=launch, _carrier_names=carrier_names if profile_file is not None else None)
    finally:
        try:
            if launch is not None:
                launch.close()
        finally:
            if profile_file is not None:
                profile_file.unlink(missing_ok=True)


def _opencode(args: list[str], exe: str = "opencode") -> int:
    from latet import wrappers
    from latet.config import load_config
    from latet.server.connection import _agent_base, _prepare_connection, _prepare_token, _require_selection

    _require(exe)
    prepared = _prepare_token(_prepare_connection())
    _require_selection(prepared)
    _ensure_daemon(_prepared=prepared)
    config = load_config()
    base = _agent_base(prepared, config)
    original = os.environ.get("OPENCODE_CONFIG_CONTENT", "{}")
    # OpenCode substitutes the {env:...} the key is named by from its verified version alone (latet.launch_carriers):
    # an older one would send the reference itself, so an older or unreadable version is given no key (P2-8a).
    version = wrappers.opencode_version(exe)
    floor = wrappers.OPENCODE_CARRIER
    reason = "carrier-unverified"
    if version is None or (floor is not None and version < floor):
        live, keyless, carrier_names = None, wrappers.opencode_routed_content(original, base), None
        reason = "unknown-opencode" if version is None else "older-opencode"
    else:
        live, keyless, carrier_names = wrappers.opencode_carrier_content(original, args, base)
    said: list[str] = []
    env = wrappers._extra_ca_env(prepared, "opencode", said)
    for line in said:
        typer.secho(f"Latet: {line}.", fg="yellow", err=True)
    if (why := wrappers.untrusting("opencode", _prepared=prepared)) is not None:
        typer.secho(f"Latet: {why}.", fg="yellow", err=True)
    launch = None
    try:
        if live is not None:
            launch, reason = wrappers.launch_session(config, prepared)
        if launch is None:
            _say_keyless("opencode", reason)
        else:
            assert carrier_names is not None
            env[carrier_names[0]] = launch.key
        env["OPENCODE_CONFIG_CONTENT"] = live if launch is not None and live is not None else keyless
        _require_selection(prepared)
        return _launch([exe, *args], env, launch=launch, _carrier_names=carrier_names)
    finally:
        if launch is not None:
            launch.close()


# What `latet gemini` tells you when Gemini CLI reaches its model in a way Latet cannot go in front of.
_GEMINI_SIGNED_IN = (
    "Latet cannot go in front of Gemini CLI signed in with Google: that sign-in goes to an endpoint Latet does not "
    "read, so nothing would be masked. Choose an API key or Vertex AI in Gemini CLI (/auth), or set "
    "security.auth.selectedType to gemini-api-key in {settings}"
)
_GEMINI_UNCHOSEN = (
    "Gemini CLI has no way of reaching its model chosen yet: choose {offered} in its dialog. A run with -p needs it "
    "chosen first: set security.auth.selectedType to {offered} in {settings}"
)


def _gemini(args: list[str], exe: str = "gemini") -> int:
    from latet import wrappers
    from latet.config import load_config
    from latet.server.connection import _agent_base, _prepare_connection, _prepare_token, _require_selection

    _require(exe)
    settings = wrappers.gemini_settings_path()
    chosen, where = wrappers.gemini_choice()
    signed_in = os.environ.get("GOOGLE_GENAI_USE_GCA") == "true"
    if (chosen is not None and chosen not in wrappers.GEMINI_THROUGH_LATET) or (chosen is None and signed_in):
        said_by = f" ({chosen}, chosen in {where})" if chosen is not None else " (GOOGLE_GENAI_USE_GCA)"
        typer.secho(_GEMINI_SIGNED_IN.format(settings=settings) + said_by + ".", fg="red", err=True)
        return 2
    prepared = _prepare_token(_prepare_connection())
    _require_selection(prepared)
    _ensure_daemon(_prepared=prepared)
    config = load_config()
    base = _agent_base(prepared, config)
    # No version is read: a Gemini CLI older than the carrier (latet.launch_carriers) drops the key, its session stays
    # claimed and `latet doctor` names its version.
    acp = wrappers.gemini_acp(args)
    verified = not acp and wrappers.gemini_carrier_verified(chosen, args, base)
    original = os.environ.get("GEMINI_CLI_CUSTOM_HEADERS", "")
    said: list[str] = []
    env = {**wrappers.generic_env(config, base), **wrappers._extra_ca_env(prepared, "gemini", said)}
    if chosen is None:  # Preserve the existing auth dialog/default behavior.
        offered = "vertex-ai" if os.environ.get("GOOGLE_GENAI_USE_VERTEXAI") == "true" else "gemini-api-key"
        env["GEMINI_DEFAULT_AUTH_TYPE"] = offered
        typer.secho(f"Latet: {_GEMINI_UNCHOSEN.format(offered=offered, settings=settings)}.", fg="yellow", err=True)
    for line in said:
        typer.secho(f"Latet: {line}.", fg="yellow", err=True)
    if (why := wrappers.untrusting("gemini", _prepared=prepared)) is not None:
        typer.secho(f"Latet: {why}.", fg="yellow", err=True)
    launch = None
    reason = "gemini-acp" if acp else "carrier-unverified"
    try:
        if verified:
            launch, reason = wrappers.launch_session(config, prepared)
        if launch is None:
            _say_keyless("gemini", reason)
        if launch is not None or "GEMINI_CLI_CUSTOM_HEADERS" in os.environ:  # an absent variable stays absent (M4)
            env["GEMINI_CLI_CUSTOM_HEADERS"] = wrappers.gemini_headers(original, None if launch is None else launch.key)
        _require_selection(prepared)
        return _launch([exe, *args], env, launch=launch)
    finally:
        if launch is not None:
            launch.close()


def _copilot(args: list[str], exe: str = "copilot") -> int:
    import os

    from latet import wrappers
    from latet.config import load_config
    from latet.integrations.routes import COPILOT_SIGNED_IN, copilot_given, detect_copilot, is_latet
    from latet.launch_session import claude_headers
    from latet.server.connection import _agent_base, _prepare_connection, _prepare_token, _require_selection

    _require(exe)
    inherited = dict(os.environ)
    if not copilot_given(inherited):
        typer.secho(f"{COPILOT_SIGNED_IN}.", fg="red", err=True)
        return 2
    prepared = _prepare_token(_prepare_connection())
    _require_selection(prepared)
    _ensure_daemon(_prepared=prepared)
    config = load_config()
    base = _agent_base(prepared, config)
    try:
        route = detect_copilot(
            inherited,
            config,
            lambda url: wrappers.destination_for(url, None, config, _prepared=prepared),
            address=base,
        )
    except wrappers.DaemonError as exc:
        _route_refused("Copilot CLI", exc)
        return 2
    if route.problem:
        typer.secho(f"Latet cannot go in front of Copilot CLI: {route.problem}.", fg="red", err=True)
        return 2
    for note in route.notes:
        typer.secho(f"Latet: {note}.", fg="yellow", err=True)
    env = {"COPILOT_PROVIDER_BASE_URL": route.base} if route.base is not None else {}
    said: list[str] = []
    env.update(wrappers._extra_ca_env(prepared, "copilot", said))
    typer.secho(f"Copilot CLI: {route.summary}.", dim=True, err=True)
    for line in said:
        typer.secho(f"Latet: {line}.", fg="yellow", err=True)
    if (why := wrappers.untrusting("copilot", _prepared=prepared)) is not None:
        typer.secho(f"Latet: {why}.", fg="yellow", err=True)
    address = route.base or inherited.get("COPILOT_PROVIDER_BASE_URL", "")
    verified = wrappers.copilot_carrier_verified(inherited, is_latet(address, config.port, base))
    launch = None
    reason = "carrier-unverified"
    try:
        if verified:
            launch, reason = wrappers.launch_session(config, prepared)
        if launch is None:
            _say_keyless("copilot", reason)
        if launch is not None or "COPILOT_PROVIDER_HEADERS" in inherited:  # an absent variable stays absent (M4)
            env["COPILOT_PROVIDER_HEADERS"] = claude_headers(
                inherited.get("COPILOT_PROVIDER_HEADERS", ""), launch.key if launch is not None else None
            )
        _require_selection(prepared)
        return _launch([exe, *args], env, launch=launch)
    finally:
        if launch is not None:
            launch.close()


@app.command(context_settings=_PASS)
def claude(ctx: typer.Context) -> None:
    """Run Claude Code through Latet, for this session only (plugin + verify-only gateway); arguments pass through."""
    raise typer.Exit(_claude(list(ctx.args)))


@app.command(context_settings=_PASS)
def codex(ctx: typer.Context) -> None:
    """Run the Codex CLI through Latet, for this session only; arguments pass through."""
    raise typer.Exit(_codex(list(ctx.args)))


@app.command(context_settings=_PASS)
def opencode(ctx: typer.Context) -> None:
    """Run OpenCode through Latet, for this session only (API-key providers); arguments pass through."""
    raise typer.Exit(_opencode(list(ctx.args)))


@app.command(context_settings=_PASS)
def gemini(ctx: typer.Context) -> None:
    """Run Gemini CLI through Latet, for this session only (an API key or Vertex AI); arguments pass through."""
    raise typer.Exit(_gemini(list(ctx.args)))


@app.command(context_settings=_PASS)
def copilot(ctx: typer.Context) -> None:
    """Run GitHub Copilot CLI through Latet, for this session only (a provider of your own); arguments pass through."""
    raise typer.Exit(_copilot(list(ctx.args)))


_AGENTS = {"claude": _claude, "codex": _codex, "opencode": _opencode, "gemini": _gemini, "copilot": _copilot}


@app.command(context_settings=_PASS)
def run(ctx: typer.Context) -> None:
    """Run a script or tool with OPENAI_BASE_URL, ANTHROPIC_BASE_URL and GOOGLE_GEMINI_BASE_URL pointing at Latet.

    For programs that read those variables, such as the OpenAI, Anthropic and Google GenAI SDKs: their
    requests go through Latet. Any other program runs as usual. `latet run claude`, `codex`, `opencode`,
    `gemini` or `copilot` is `latet claude`, `latet codex`, `latet opencode`, `latet gemini` or `latet copilot`.
    """
    from latet import wrappers

    if not ctx.args:
        typer.secho("usage: latet run <command> [args...]", err=True)
        raise typer.Exit(2)
    command, *args = ctx.args
    agent = wrappers.agent_of(command)
    if agent is not None:
        typer.secho(f"latet run {agent} is latet {agent}.", err=True)
        raise typer.Exit(_AGENTS[agent](args, command))
    _require(command)
    _ensure_daemon()
    _say_keyless("run", "carrier-unverified")
    raise typer.Exit(_launch([command, *args], wrappers.generic_env()))


def main() -> None:
    from latet.cli import admin  # noqa: F401 - registers the install and maintenance commands

    if os.name == "nt":
        for stream in (sys.stdout, sys.stderr):
            reconfigure = getattr(stream, "reconfigure", None)
            if reconfigure:
                reconfigure(encoding="utf-8", errors="replace")
    app()


if __name__ == "__main__":
    # Run as a script, this file is `__main__`: use the real module, where the other commands register.
    from latet.cli.main import main as entry

    entry()
