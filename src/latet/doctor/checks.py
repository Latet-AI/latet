"""``latet doctor``: is everything wired up, and does masking work end to end on this machine?"""

from __future__ import annotations

import contextlib
import datetime
import json
import os
import re
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from latet.config import data_dir, load_config
from latet.gateway.aws import cli_folders, find_aws_cli
from latet.integrations.notes import CHECKS, Note

if TYPE_CHECKING:
    from latet.integrations.agents import ClaudeCode
    from latet.server.connection import _PreparedConnection

OK, WARN, FAIL = "ok", "warn", "fail"
# Windows' own range that holds a port, as `PortState.reason` says it.
_HELD = re.compile(r"reserved by Windows \((\d+)-(\d+)\)")


@dataclass
class Check:
    status: str
    title: str  # the port's, the masking self-test's and the dashboard's own checks: a `Note`, with its code
    detail: str = ""


def _diagnostic_connection() -> _PreparedConnection:
    """This computer's connection as `latet doctor` and `latet status` read it: none when there is no connection file
    (local Latet: nothing of a connection is admitted, R1); else admitted, its refusal said in words that name the
    folder, why and the fix."""
    from latet.server import connection

    selected = connection._selected_connection()
    if connection.connection_present(selected) and (problem := connection.connection_folder_problem()):
        raise connection.NotConnected(f"this computer's connection is unavailable: {problem}")
    prepared = connection._PreparedConnection(selected, connection._load_connection(selected))
    connection._require_selection(prepared)
    return prepared


def server_refusal(exc: Exception) -> str:
    """Controlled server words, Latet's own of its settings and of its daemon's port, or an unexpected exception's type
    alone; never an exception's raw value."""
    from latet.config import ConfigError
    from latet.server.client import ServerError, printable
    from latet.server.connection import NotConnected
    from latet.service.daemon import CallError

    if isinstance(exc, NotConnected):
        return printable(exc.message, 2000)
    if isinstance(exc, ConfigError | CallError):  # they name places, never what is there
        return printable(str(exc), 2000)
    if isinstance(exc, ServerError):
        detail = "; ".join([printable(exc.message), *(printable(item) for item in exc.details)])
        if exc.retry_after is not None:
            detail += f"; retry after {exc.retry_after} seconds"
        return detail
    return type(exc).__name__


def check_server(now: datetime.datetime | None = None, *, _prepared: _PreparedConnection | None = None) -> list[Check]:
    from latet.engine.reviewer import certificate
    from latet.server.client import ServerClient, ServerError, _connection_credential, _connection_pin, printable

    try:
        prepared = _prepared if _prepared is not None else _diagnostic_connection()
    except Exception as exc:
        return [Check(FAIL, "Connection", server_refusal(exc))]
    connection = prepared.connection
    if connection is None:
        return []
    out = [Check(OK, "Server", f"{connection.url}; {printable(connection.user_name)} ({connection.user})")]
    pem = None
    try:
        pem = _connection_pin(prepared)
        prepared = _connection_credential(prepared)
        with ServerClient(
            connection.url, prepared.token, connection.fingerprint, _prepared=prepared, _pem=pem
        ) as client:
            answer = client.whoami()
        if (
            not isinstance(answer, dict)
            or answer.get("id") != connection.user
            or answer.get("kind") != "person"
            or not isinstance(answer.get("version"), str)
            or not 1 <= len(answer["version"]) <= 500
            or not isinstance(answer.get("name"), str)
            or len(answer["name"]) > 1000
        ):
            raise ServerError(0, "the server's identity answer is not a matching personal identity and version")
        out.append(
            Check(OK, "Server token", f"accepted; {printable(answer['name'])}; Latet {printable(answer['version'])}")
        )
        from latet.server.connection import _prepare_key, key_missing

        if _prepare_key(prepared).key is None:  # R16: the agents work; the dashboard and the identity need it
            out.append(Check(WARN, "Computer key", key_missing(connection)))
    except ServerError as exc:
        if exc.status == 401:  # R7: why the server may refuse it, and what to do
            from latet.server.connection import token_refused

            out.append(Check(FAIL, "Server token", token_refused(connection)))
        else:
            out.append(Check(FAIL, "Server connection", server_refusal(exc)))
    except Exception as exc:
        out.append(Check(FAIL, "Server connection", server_refusal(exc)))
    if pem is not None:
        try:
            until = certificate.expires(pem)
            current = now or datetime.datetime.now(datetime.UTC)
            state = FAIL if until <= current else WARN if until <= current + datetime.timedelta(days=30) else OK
            out.append(Check(state, "Server certificate", f"expires {until.date().isoformat()}"))
        except Exception as exc:
            out.append(Check(FAIL, "Server certificate", f"expiry unavailable ({type(exc).__name__})"))
    return out


def check_folders() -> list[Check]:
    """Who else Latet trusts on the parent folders of its data folder, beyond you, SYSTEM, the Administrators and
    TrustedInstaller (R29): the accounts LATET_TRUSTED_ACCOUNTS names, with where it is set in the registry (R30), and
    each of its entries that trusts nothing; a value this terminal's environment alone holds, which Latet does not read;
    the direct members of the Administrators group whose entry on one of those folders it accepted; and, on a
    computer not connected to a Latet server, each of those folders another account may change, which Latet goes on
    past (R28), with the ways out."""
    import sys

    from latet.server.connection import connection_present
    from latet.storage import folders

    out: list[Check] = []
    variable, here = folders.TRUSTED_ACCOUNTS, os.environ.get(folders.TRUSTED_ACCOUNTS, "").strip()
    if sys.platform != "win32":
        if here:
            detail = f"{variable} is set, and changes nothing here: on Linux and macOS Latet's folder checks are by "
            out.append(Check(WARN, "Trusted accounts", detail + "owner and mode"))
    else:
        named, unresolved = folders.trusted_accounts()  # R30: the registry's environments, never this process's
        for item in named:
            detail = f"{folders.account_name(item.sid)} may change the parent folders of Latet's data folder, as the "
            out.append(Check(OK, "Trusted accounts", detail + f"Administrators may ({variable} in {item.where})"))
        out += [Check(WARN, "Trusted accounts", words) for words in unresolved]
        if here and here not in {text.strip() for _, text in folders.trusted_values()[0]}:
            detail = (
                f"{variable} is set in this terminal's environment alone, where Latet does not read it (a "
                "repository's settings or an agent's session could set it there): set it for your account with "
                f'`setx {variable} "DOMAIN\\name"`, or in the system settings, then open a new terminal'
            )
            out.append(Check(WARN, "Trusted accounts", detail))
    data = _data_folder()
    parents: list[tuple[Path, os.stat_result]] = []
    for parent in reversed(data.parents):
        try:
            parents.append((parent, parent.lstat()))
        except OSError:
            break
    members = dict.fromkeys(sid for parent, _ in parents for sid in folders.members_trusted(parent))
    for sid in members:
        detail = f"{folders.account_name(sid)}, a direct member of the Administrators group, may change the parent "
        out.append(Check(OK, "Administrators' members", detail + "folders of Latet's data folder, as the group may"))
    if not connection_present():
        out += [
            Check(WARN, "Data folder", words)
            for parent, found in parents
            if (words := folders.namespace_warning(parent, found)) is not None
        ]
    return out


def _settings_folder_problem(folder: Path) -> str | None:
    """Why another account could change Claude Code's settings folder, in words that name the fix; None when only you
    can. On POSIX: owned by you, written by nobody else and, on macOS, no access-list entry that lets another account
    in. A folder others may only read and go into (macOS makes ~/.claude 0755) shows them no file that is yours alone,
    as `latet agents apply claude` writes settings.json (0600): the file's own mode says what they read. On Windows:
    its access list, as for a secret's folder."""
    from latet.storage import folders

    if os.name == "nt":
        return folders.private_folder_problem(folder)
    found = os.stat(folder)
    if found.st_uid != os.getuid() or found.st_mode & 0o022:
        return folders.private_folder_problem(folder)
    if sys.platform == "darwin":
        try:
            if folders._darwin_allows(folder, found):
                return (
                    f"{folder} has an access-list entry that lets another account in (`ls -led {folder}` shows it): "
                    f"`chmod -N {folder}`"
                )
        except OSError:
            return f"the access list of {folder} cannot be read"
    return None


def _record_here(agent: Any, record: Any) -> bool:
    """Whether Latet's record of an agent names the settings file it reads now: one Latet wrote under another
    CLAUDE_CONFIG_DIR, CODEX_HOME or XDG_CONFIG_HOME put nothing in these. A record that names no file counts."""
    from latet.integrations.agents import ClaudeCode

    current = agent.settings_path() if isinstance(agent, ClaudeCode) else agent.config_path()
    here = os.path.normcase(os.path.abspath(current))
    return not record.files or any(os.path.normcase(os.path.abspath(f.path)) == here for f in record.files)


def _claude_settings(agent: ClaudeCode) -> tuple[Check, dict[str, Any] | None]:
    from latet.integrations import agents, base
    from latet.storage.folders import private_folder_problem

    title = "Claude Code credentials"
    path = agent.settings_path()

    def unknown(reason: str) -> tuple[Check, None]:
        return Check(FAIL, title, f"unknown: {reason}; use a private settings folder"), None

    def exposed(problem: str, then: str) -> tuple[Check, None]:
        """Others may read the file: exposed once Latet applied Claude Code there (its token or route may be in it);
        before, Claude Code's own file (macOS makes the folder 0755, Claude Code the file 0644), never read."""
        record = base.load_records().get(agent.id)
        if record is not None and _record_here(agent, record):
            return Check(FAIL, title, f"exposed: {problem}"), None
        return Check(WARN, title, f"not read: {problem} ({then})"), None

    try:
        if not base._namespace(path.parent):
            return Check(OK, title, "absent: no settings file"), {}
        if (problem := _settings_folder_problem(path.parent)) is not None:
            return exposed(problem, "Latet keeps nothing of its own there yet")
        found = base._metadata(path)
        if found is None:
            return Check(OK, title, "absent: no settings file"), {}
        base._plain_path(path)
        if not stat.S_ISREG(found.st_mode):
            return unknown("settings is not a regular file")
        applying = "`latet agents apply claude` makes it yours alone"
        if os.name == "nt" and private_folder_problem(path) is not None:
            return exposed(f"{path}'s access list lets another account read it: {applying}", applying)
        if os.name != "nt" and found.st_uid != os.getuid():
            return Check(FAIL, title, f"exposed: {path} belongs to another account"), None
        # On POSIX nobody else reaches a file in a folder they cannot go into (`chmod 700` on the folder)
        if os.name != "nt" and found.st_mode & 0o077 and os.stat(path.parent).st_mode & 0o011:
            mode = stat.S_IMODE(found.st_mode)
            return exposed(f"other accounts can read {path} (mode {mode:04o}): `chmod 600 {path}`", applying)
        if agents._roaming(path.parent) is not None:
            return unknown("the settings folder may roam")
        # Use the reviewed desktop-record ceiling; no second doctor-specific byte policy. Its folder was checked above,
        # by the rule for an agent's settings (macOS's ~/.claude, 0755, passes), not by the stricter one for Latet's own
        # secrets, which would refuse it
        raw = base._checked_bytes(path, base.RECORD_BYTES + 1, folder_checked=True)
        if len(raw) > base.RECORD_BYTES:
            return unknown("settings exceeds the bounded diagnostic snapshot")
        own = json.loads(raw.decode("utf-8"), object_pairs_hook=base._unique_object)
        if not isinstance(own, dict):
            return unknown("settings is not an object")
        env = own.get("env", {})
        if not isinstance(env, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in env.items()):
            return unknown("settings env is not a string mapping")
    except (base.RecordsUnavailable, OSError, ValueError, RecursionError):
        return unknown("settings cannot be safely inspected")
    present = bool(env.get("LATET_BRIDGE_TOKEN")) or any(
        "/u/" in value
        for key, value in env.items()
        if key
        in (
            "ANTHROPIC_BASE_URL",
            "ANTHROPIC_BEDROCK_BASE_URL",
            "ANTHROPIC_VERTEX_BASE_URL",
            "ANTHROPIC_FOUNDRY_BASE_URL",
        )
    )
    return Check(
        WARN if present else OK, title, "present: treat the token and route as secrets" if present else "absent"
    ), own


def _bridge_ping(port: int, token: str) -> bool:
    from latet.service import daemon

    address = f"http://127.0.0.1:{port}"
    try:
        return daemon.call("GET", "/_latet/engine/v1/ping", timeout=3, address=address, token=token).get("ok") is True
    except daemon.CallError:
        return False


def _stopped() -> Check:
    """The daemon not running: a failure once an agent goes through Latet for good or Latet starts at login; before
    that (right after the installer) a warning, as the wrappers start it themselves. One that refused to start is a
    failure either way: no wrapper starts it before what it said is settled."""
    from latet.integrations.agents import ALL
    from latet.integrations.base import RecordsUnavailable, load_records
    from latet.service import autostart, daemon

    refused, how = daemon.last_refusal(), "`latet start`"
    if refused is not None:
        how = f"at its last start, on {refused[0]}, it said: {refused[1]}. Once that is settled, `latet start`"
    try:
        routed = [
            ALL[key].name for key, record in load_records().items() if key in ALL and _record_here(ALL[key], record)
        ]
    except (RecordsUnavailable, OSError):
        return Check(FAIL, "Daemon", f"not running: {how}")
    if routed:
        who = f"{', '.join(routed[:-1])} and {routed[-1]} go" if len(routed) > 1 else f"{routed[0]} goes"
        return Check(FAIL, "Daemon", f"not running, and {who} through it: {how}")
    if autostart.installed():
        return Check(FAIL, "Daemon", f"not running, though it starts at login: {how}")
    if refused is not None:
        return Check(FAIL, "Daemon", f"not running: {how}")
    return Check(WARN, "Daemon", "not running: `latet start`, or `latet claude` (and the other wrappers) start it")


def check_daemon() -> list[Check]:
    from latet.service import autostart, daemon
    from latet.storage.keys import load_bridge_token

    config = load_config()
    current = daemon.status(config.port)
    out = []
    if current.running:
        mode = "masking" if current.masking else "PASS-THROUGH (not masking)"
        out.append(Check(OK if current.masking else FAIL, "Daemon", f"running on 127.0.0.1:{config.port}, {mode}"))
        token = load_bridge_token(data_dir())
        bridged = _bridge_ping(config.port, token)
        out.append(Check(OK if bridged else FAIL, "Plugin bridge", "token accepted" if bridged else "token rejected"))
        if current.unreadable:
            what = f"{current.unreadable} value{'s' if current.unreadable != 1 else ''}"
            out.append(
                Check(
                    WARN,
                    "Vault",
                    f"{what} sealed with another root key cannot be read: was the key replaced? `latet restore` "
                    "puts a backup's key back",
                )
            )
    else:
        out.append(_stopped())
    from latet.config import in_container

    if in_container():
        out.append(Check(OK, "Start at login", "the container's restart policy starts it"))
    else:
        out.append(
            Check(
                OK if autostart.installed() else WARN,
                "Start at login",
                "installed" if autostart.installed() else "not installed: `latet service install`",
            )
        )
    return out


def _port_reason(reason: str) -> Note | None:
    """Why the port cannot be used, as a message of its own (`PortState.reason`), Windows' range by its numbers; None
    for a reason this Latet does not know."""
    if (held := _HELD.fullmatch(reason)) is not None:
        return Note("port-reserved", start=held[1], end=held[2])
    code = {
        "in use by another program": "port-in-use",
        "in use by another account's Latet": "port-anothers-latet",
        "not allowed": "port-not-allowed",
    }.get(reason)
    return Note(code) if code is not None else None


def check_port() -> list[Check]:
    from latet.service import ports

    state = ports.probe(load_config().port)
    title, port = Note("check-port"), str(state.port)
    if state.usable:
        latet = state.reason == "latet"
        if ports.reservation(state.port) == "at-risk":
            return [Check(WARN, title, Note("port-latet-at-risk" if latet else "port-free-at-risk", port=port))]
        return [Check(OK, title, Note("port-latet" if latet else "port-free", port=port))]
    if state.reason.startswith("reserved by Windows") and os.environ.get("LATET_PORT"):
        code = "port-held-by-env"  # `latet reserve-port` never moves a port that LATET_PORT sets
    elif state.reason.startswith("reserved by Windows"):
        code = "port-held"
    else:
        code = "port-unusable"
    reason = _port_reason(state.reason)
    said = Note(code, port=port, reason=reason or state.reason)
    # A reason it does not know: its English alone, never English words as a parameter of a message in another language.
    return [Check(FAIL, title, said if reason is not None else str(said))]


def _profile(profile: str) -> str:
    """A masking profile as a message of its own, which the dashboard names as its Rules page does; one Latet has no
    code for, as it is."""
    code = f"profile-{profile}"
    return Note(code) if code in CHECKS else str(profile)


def check_engine() -> list[Check]:
    """Mask a canary text with the real configuration and restore it, in process."""
    from latet.engine.build import build
    from latet.engine.rehydrate import restore_text, restores_for
    from latet.engine.types import SlotKind
    from latet.engine.vault import Vault
    from latet.runtime import resolve_identity

    config = load_config()
    vault = Vault(os.urandom(32))
    built = build(config, vault, resolve_identity(config))
    token = "ghp_" + "Z9yX8wV7uT6sR5qP4oN3mL2kJ1iH0gF9eD8c"
    canary = f"API_TOKEN={token}\nOWNER=jane.doe@example-corp.it\nIBAN=IT60X0542811101000000123456\n"
    masked = built.masker.mask(canary, SlotKind.TOOL_RESULT)
    leaked = [v for v in (token, "jane.doe@example-corp.it", "IT60X0542811101000000123456") if v in masked.text]
    restored, _ = restore_text(masked.text, restores_for(vault.entities()))
    title = Note("check-masking")
    if leaked:
        return [Check(FAIL, title, Note("engine-leaked", count=str(len(leaked))))]
    if restored != canary:
        return [Check(FAIL, title, Note("engine-restore-failed"))]
    said = Note("engine-ok", count=str(len(masked.replacements)), profile=_profile(config.profile))
    return [Check(OK, title, said)]


def check_agents() -> list[Check]:
    from latet.integrations.agents import ALL, UNREADABLE, WRAPPED, ClaudeCode, Codex
    from latet.integrations.base import records_preflight
    from latet.server.connection import _prepare_token, _require_selection

    records_preflight()
    prepared = _prepare_token(_diagnostic_connection())
    out = []
    for agent in ALL.values():
        _require_selection(prepared)
        own = None
        if isinstance(agent, ClaudeCode):
            exposure, own = _claude_settings(agent)
            out.append(exposure)
            if own is None:
                continue
        info = agent.detect()
        if not info.installed:
            continue
        state = agent.status(_settings=own, _prepared=prepared) if isinstance(agent, ClaudeCode) else agent.status()
        status = OK if state == "applied" else WARN
        detail = f"{info.version or ''} - {state}".strip(" -")
        fix = {"applied": "", UNREADABLE: ": correct its settings file"}.get(state, ": `latet agents apply`")
        out.append(Check(status, info.name, detail + fix))
        out += [Check(WARN, info.name, note) for note in info.notes if "older" in note or "cannot" in note]
        if isinstance(agent, ClaudeCode) and state == "applied":
            out += user_name_checks(agent)
            if prepared.connection is not None:
                out += helper_checks(prepared, own or {})
        if isinstance(agent, (ClaudeCode, Codex)):
            out += route_checks(agent, _settings=own, _prepared=prepared)
    for wrapped in WRAPPED.values():  # protected when started with Latet's command: said how, and what stops it
        info = wrapped.detect()
        if not info.installed:
            continue
        route = wrapped.route()
        out.append(Check(OK, info.name, f"{info.version or ''} - started with `latet {wrapped.id}`".strip(" -")))
        if route.problem:
            out.append(Check(WARN, f"{info.name} route", route.problem))
        out += [Check(OK, f"{info.name} route", note) for note in route.notes]
    return out


# Where Claude Code goes: a value of these in the shell is overridden by one in its settings.
_SHELL_ROUTE = (
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_BEDROCK_BASE_URL",
    "ANTHROPIC_VERTEX_BASE_URL",
    "ANTHROPIC_FOUNDRY_BASE_URL",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_USE_FOUNDRY",
    "AWS_REGION",
    "AWS_PROFILE",
)


def route_checks(
    agent: Any, *, _settings: dict[str, Any] | None = None, _prepared: _PreparedConnection | None = None
) -> list[Check]:
    """Where an agent goes, as its settings say: what Latet cannot stand in front of, a shell that now
    says otherwise, and what signing for Bedrock needs."""
    from latet.integrations.agents import ClaudeCode
    from latet.integrations.base import load_records, records_preflight
    from latet.server.connection import _prepare_token, _require_selection

    records_preflight()
    prepared = _prepared if _prepared is not None else _prepare_token(_diagnostic_connection())
    _require_selection(prepared)
    title = f"{agent.name} route"
    if not isinstance(agent, ClaudeCode):
        route = agent.route(load_config())
        if route.problem:
            return [Check(WARN, title, route.problem)]
        return [Check(OK, title, route.summary), *(Check(OK, title, note) for note in route.notes)]
    if _settings is None:
        exposure, _settings = _claude_settings(agent)
        if _settings is None:
            return [exposure]
    route = agent.route(load_config(), _settings=_settings.get("env", {}), _prepared=prepared, _diagnostic=True)
    if route.problem:
        return [Check(WARN, title, route.problem)]
    out = [Check(OK, title, route.summary + (f"; {route.note}" if route.note else ""))]
    settings = _settings.get("env", {}) if _settings is not None else {}
    record = load_records().get(agent.id)
    previous = (record.data.get("previous") if record is not None else None) or {}
    written = (record.data.get("written") if record is not None else None) or {}
    for var in _SHELL_ROUTE:
        shell = os.environ.get(var)
        # Latet wrote this one in front of the shell's own address: the settings file had no value for it
        ours = var in previous and previous[var] is None and written.get(var) == settings.get(var)
        if shell is not None and var in settings and settings[var] != shell and not ours:
            detail = f"your shell sets {var}, but Claude Code's settings set it too, and they win: change it "
            out.append(Check(WARN, title, detail + "there, or run `latet agents apply claude` again"))
    applied = (record.data.get("route") or {}).get("summary") if record is not None else None
    if applied and applied != route.summary:
        detail = f"Claude Code's settings say {applied}; your settings and shell now say {route.summary}"
        out.append(Check(WARN, title, detail + ": `latet agents apply claude`"))
    if "/profile/" in route.env.get("ANTHROPIC_BEDROCK_BASE_URL", ""):
        if find_aws_cli() is None:
            detail = "Latet signs for Bedrock with an AWS profile, and the AWS CLI is not on your PATH nor in "
            detail += f"{cli_folders()}: Latet reads only keys written in ~/.aws, and an SSO login needs the AWS CLI "
            detail += "(https://aws.amazon.com/cli/)"
            out.append(Check(WARN, title, detail))
        own = _settings
        if isinstance(own, dict) and ("awsCredentialExport" in own or "awsAuthRefresh" in own):
            detail = "Claude Code's awsCredentialExport and awsAuthRefresh are not used while Latet signs: it reads "
            out.append(Check(WARN, title, detail + "the AWS profile itself"))
    return out


def helper_checks(prepared: _PreparedConnection, settings: dict[str, Any]) -> list[Check]:
    """Claude Code applied for good on a connected computer: whether its plugin can reach the server, through the
    helper binding `latet agents apply claude` made (R5). Outside Windows none is made in this version; on Windows the
    binding must be there and match this installation and connection (an upgrade or a new connection changes it).
    Nothing to say when its settings hold no token (kept out on purpose: `latet claude` gives one per session)."""
    from latet import claude_bridge

    title = "Claude Code helper"
    if (held := claude_bridge.platform_problem()) is not None:
        return [Check(FAIL, title, held)]
    env = settings.get("env")
    if not isinstance(env, dict) or not env.get("LATET_BRIDGE_TOKEN"):
        return []
    problem = claude_bridge.binding_problem(prepared)
    return [Check(FAIL, title, problem)] if problem else [Check(OK, title, "bound to this installation and server")]


def check_project(cwd: Path | None = None) -> list[Check]:
    """On a connected computer, a latet.yaml in the working folder's project that the server does not apply (R9)."""
    from latet.projects import not_applied_here

    note = not_applied_here(cwd or Path.cwd())
    return [Check(WARN, "Project", note)] if note else []


def user_name_checks(agent: ClaudeCode) -> list[Check]:
    """``auto_mode_review.user_name: surrogate`` reaches Claude Code's settings with `agents apply`."""
    from latet.integrations.base import load_records, records_preflight

    records_preflight()
    wanted = load_config().auto_mode_review.user_name == "surrogate"
    record = load_records().get(agent.id)
    given = bool(record is not None and record.data.get("user_name_surrogate"))
    if wanted and not given:
        detail = "it has your real user name, not its surrogate (auto_mode_review.user_name: surrogate)"
    elif given and not wanted:
        detail = "it still has your user name's surrogate in USERNAME and USER"
    else:
        return []
    return [Check(WARN, agent.name, f"{detail}: `latet agents apply claude`, then restart Claude Code")]


def _data_folder() -> Path:
    """Latet's data folder as this process reads it (LATET_DATA_DIR, or the system's), made absolute."""
    return data_dir() if data_dir().is_absolute() else Path.cwd() / data_dir()


def _approved_settings() -> Any:
    """The settings you approved last (config.reviewed.json): those the daemon runs while a change waits. None when
    there are none yet, or they cannot be read."""
    from latet.state.local import LocalSettings

    return LocalSettings(None, _data_folder()).reviewed()


def check_exceptions() -> list[Check]:
    """Your request exceptions (D3, R-100), as the daemon runs them (Minor 3): those you approved last, which run while
    a change waits, each permanent one listed by its id and its scope's category (never its description or what it
    names), one suspended by a profile revision, expired or expiring said so; and each one config.yaml holds that you
    have not approved, said to wait for you (Latet's stamps are taken as approved only with your approval behind
    them, so one written with them is waiting too, never permanent)."""
    from latet.gateway import request_policy

    written = load_config()
    approved = _approved_settings()
    running = approved.request_exceptions if approved is not None else []
    kept = {row.id: row for row in running if row.id is not None}
    waiting = [row for row in written.request_exceptions if row.id is None or kept.get(row.id) != row]
    if not running and not waiting:
        return []
    unstamped = {
        "id": None, "granted": None, "revision": None, "body_revision": None, "issuer": None, "approver": None,
        "approver_id": None,
    }  # fmt: skip
    config = written.model_copy(
        update={"request_exceptions": [*running, *(row.model_copy(update=unstamped) for row in waiting)]}
    )
    out: list[Check] = []
    rows = request_policy.listed(config, request_policy._now(), company=False)  # a computer's: no floor
    for row in rows:
        name = row["id"] or "(not approved yet)"
        where = f"{row['destination']}, {row['scope']}"
        if row["state"] == "permanent":
            out.append(Check(WARN, f"Permanent request exception {name}", f"{where}: never expires"))
        elif row["state"] in ("needs approval again (profile revised)", "pending", "forbidden"):
            out.append(Check(WARN, f"Request exception {name}", row["state"]))
        elif row["state"] in ("expired", "expiring"):
            out.append(Check(WARN, f"Request exception {name}", f"{where}: {row['state']} {row['ends']}"))
    active = sum(row["state"] in ("active", "expiring", "permanent") for row in rows)
    out.append(Check(OK, "Request exceptions", f"{active} in force"))
    return out


def check_coverage() -> list[Check]:
    """What Latet refuses of this computer's requests (``doctor.coverage``): those of projects with Latet off, and those
    of your history that asked for a call it does not support, by category and count; and the launchers whose requests
    were decided as claimed, by agent and version. Never a value, a folder or a command line. A request that carries an
    image no one reads is ``check_ocr``'s."""
    from latet.doctor import coverage

    found = [*coverage.findings(load_config()), *coverage.launches()]
    if not found:
        said = "no project is off, and your history shows no call Latet does not support"
        return [Check(OK, "Refused requests", said)]
    return [
        Check(WARN, finding.title, finding.detail + (f": {'; '.join(finding.lines)}" if finding.lines else ""))
        for finding in found
    ]


_NEW_MEMBERS = {
    "check": "`unknown_members: check`: a field no request profile names yet is read and checked, and sent when "
    "nothing in it would be masked",
    "ask": "`unknown_members: ask`: new request members and values wait for your approval in the dashboard (ask)",
    "refuse": "`unknown_members: refuse`: a request with a field no request profile names yet, or a new value, is "
    "refused, a field of text alone on Claude Code, Bedrock and Vertex included",
}
# Said once after the upgrade to 0.16.0, while `ask` runs: what it changed, and how to have `check` again. Once said
# (or once seen while another value runs), the marker file in the data folder keeps it from being said again.
_NEW_PARTS_DEFAULT = (
    "; the default since 0.16.0, to which the upgrade moved settings on `check` (before, such a request was read and "
    "checked): `unknown_members: check` in config.yaml has it read and checked again, once you approve it"
)
NEW_PARTS_TOLD = "new-parts-told"
# The same, on a server's machine (`latet doctor` there reads no settings): what the first start of 0.16.0 did.
_NEW_PARTS_SERVER = (
    "the default since 0.16.0 is `unknown_members: ask`, new request members and values held until approved: each "
    "identity's settings on `check` moved to it as its space was first built, which the administration log records "
    "once (`setting.defaulted`); `latet server status` says the value in force, and an identity's settings may set "
    "`check` again, a loosening approved as any other"
)


def _cards_waiting(port: int) -> int | None:
    """How many cards wait for your approval, as the running daemon counts them (its health); None when it does not
    run, or does not say."""
    from latet.service import daemon

    current = daemon.status(port)
    cards = getattr(current, "cards", None) if current.running else None
    return cards if type(cards) is int else None


def _cards_said(count: int) -> str:
    if count == 0:
        return "; no card waits"
    cards = "1 card waits" if count == 1 else f"{count} cards wait"
    return f"; {cards} for your approval in the dashboard, under Approvals"


def _told_once(folder: Path) -> bool:
    """Whether the upgrade to 0.16.0 is yet to be told for the data folder ``folder``: True the first time it is asked,
    the marker file (``NEW_PARTS_TOLD``) then written there; True again next time if it cannot be looked at or written
    (no such folder yet, or none this account may read or write in), never a failure of the doctor's checks."""
    told = folder / NEW_PARTS_TOLD
    with contextlib.suppress(OSError):  # unreadable, missing or not writable: said again next time
        if told.exists():
            return False
        told.write_bytes(b"")
    return True


def check_unknown_members() -> list[Check]:
    """How the daemon reads a request member no request profile names (``unknown_members``, 0.15.0), or a new value: as
    the settings you approved last say, which it runs, else as config.yaml does; and what config.yaml says otherwise,
    which waits for you (a looser value, down ``protection.MODE_RANK``) or applies once the daemon reads it (a stricter
    one). Once after the upgrade to 0.16.0, while `ask` runs, that it is the default since 0.16.0, to which settings on
    `check` moved, and how to have `check` again (design §8). Beside the mode, how many cards wait for your approval, as
    the running daemon counts them (design §7), a warning while one does: an agent's request is stopped until you
    decide. A computer has no company floor. (A server's machine reads no settings in `latet doctor`: `latet server
    status` says the server's value, and the administration log the server's move, `setting.defaulted`.)"""
    from latet.protection import MODE_RANK, effective_unknown_members

    config = load_config()
    written = effective_unknown_members(config, None)
    approved = _approved_settings()
    running = effective_unknown_members(approved, None) if approved is not None else written
    detail = _NEW_MEMBERS[running]
    if _told_once(_data_folder()) and running == "ask":
        detail += _NEW_PARTS_DEFAULT
    if written != running:
        detail += (
            f"; config.yaml's `{written}` waits for your approval"
            if MODE_RANK[written] < MODE_RANK[running]
            else f"; config.yaml's `{written}` applies once the daemon reads it (`latet reload`)"
        )
    waiting = _cards_waiting(config.port)
    if waiting is not None:
        detail += _cards_said(waiting)
    return [Check(WARN if waiting else OK, "New request members", detail)]


def check_recognizers() -> list[Check]:
    """Your own recognizers: each one loads, and its examples pass (`latet rules test` for details)."""
    from latet.engine.build import recognizers_for

    config = load_config()
    if not config.recognizers:
        return []
    _, statuses = recognizers_for(config)
    out = [Check(FAIL, f"Recognizer {s.name}", f"turned off: {e}") for s in statuses for e in s.errors]
    out += [Check(WARN, f"Recognizer {s.name}", w) for s in statuses for w in s.warnings]
    if not out:
        active = sum(1 for s in statuses if s.state == "active")
        out.append(Check(OK, "Recognizers", f"{active} active, examples pass"))
    elif any(c.status == FAIL for c in out):
        out.append(Check(WARN, "Recognizers", "run `latet rules test` to see why"))
    return out


def check_instructions(cwd: Path | None = None) -> list[Check]:
    """The CLAUDE.md files Claude Code loads here: values in them that would stop its auto mode reviews."""
    from latet.engine.build import build
    from latet.engine.vault import Vault
    from latet.instructions import describe, findings, instruction_files
    from latet.projects import Projects
    from latet.runtime import resolve_identity

    folder = cwd or Path.cwd()
    files = instruction_files(folder)
    if not files:
        return []
    config = load_config()
    vault = Vault(os.urandom(32))
    identity = resolve_identity(config)
    # The rules in effect in this folder's project: its latet.yaml and your own settings for it.
    project = Projects(config, vault, identity).resolve(str(folder))
    if not project.enabled:
        return [Check(OK, "CLAUDE.md", f"Latet is off in {project.name}: nothing is stopped there")]
    masker = build(project.config.model_copy(update={"ner": "off"}), vault, identity).masker
    found = findings(files, masker)
    if not found:
        return [Check(OK, "CLAUDE.md", f"{len(files)} here, nothing in them that stops auto mode's reviews")]
    return [Check(WARN, "CLAUDE.md", line) for line in describe(found)]


def check_reviewer() -> list[Check]:
    """The local reviewer, when it is on: its server answers, has the model, and room for a review."""
    import asyncio

    from latet.engine.reviewer.client import ReviewError
    from latet.engine.reviewer.probe import sees_images
    from latet.engine.reviewer.reviewer import client_for

    config = load_config().llm_review
    if not config.enabled:
        return []
    found: list[Check] = []
    if config.certificate:
        from latet.config import data_dir
        from latet.engine.reviewer.certificate import check

        state = check(data_dir(), config.certificate)
        if state is not None and state[0] == "fail":
            return [Check(FAIL, "Local reviewer", f"{config.url}: {state[1]}")]
        if state is not None:
            found.append(Check(WARN, "Local reviewer", state[1]))

    async def probe() -> tuple[list[str], dict | None]:
        client = client_for(config, timeout=10)
        try:
            return await client.models(), await client.props()
        finally:
            await client.aclose()

    stop = config.on_failure == "stop"
    try:
        models, props = asyncio.run(probe())
    except ReviewError as exc:
        after = "requests are stopped until it answers" if stop else "requests leave masked by the detectors alone"
        return [Check(FAIL if stop else WARN, "Local reviewer", f"{config.url}: {exc}; {after}")]
    model = config.model or (models[0] if models else None)
    if config.model and config.model not in models:
        return [Check(FAIL, "Local reviewer", f"{config.url} has no model {config.model} (it has {', '.join(models)})")]
    if model is None:
        return [Check(FAIL, "Local reviewer", f"{config.url} lists no model")]
    slots = int((props or {}).get("total_slots") or 1)
    n_ctx = ((props or {}).get("default_generation_settings") or {}).get("n_ctx")
    detail = f"{config.url}, model {model}, {slots} slot{'s' if slots != 1 else ''}"
    out = [Check(OK, "Local reviewer", detail), *found]
    if config.in_clear():
        out.append(
            Check(
                WARN,
                "Local reviewer",
                "the original texts cross your network unencrypted (http): give the server a certificate and "
                "use https, `latet llm trust` trusts a self-signed one",
            )
        )
    if isinstance(n_ctx, int) and n_ctx < 4096:
        out.append(Check(WARN, "Local reviewer", f"each slot has {n_ctx} tokens of context; a review needs about 4096"))
    if config.images:
        vision = sees_images(props)
        if vision is False:
            out.append(
                Check(
                    FAIL,
                    "Local reviewer",
                    f"llm_review.images is on, but model {model} does not see images: start llama.cpp with its "
                    "--mmproj file, or turn llm_review.images off",
                )
            )
        elif vision is None:
            out.append(
                Check(
                    WARN,
                    "Local reviewer",
                    "llm_review.images is on; the server does not say whether its model sees images (llama.cpp "
                    "does): try it from the dashboard",
                )
            )
    return out


def check_live_review() -> list[Check]:
    """The Live Reviewer, when it is on: a dashboard is open to approve what waits."""
    from latet.service import daemon

    if not load_config().live_review.enabled:
        return []
    current = daemon.status()
    if not current.running:
        return [Check(WARN, "Live Reviewer", "on; the daemon is not running")]
    waiting = f"{current.waiting} waiting" if current.waiting else "nothing waiting"
    if current.viewers == 0:
        detail = f"on, {waiting}, and no dashboard is open: new texts wait until you run `latet dashboard`"
        return [Check(WARN, "Live Reviewer", detail)]
    return [Check(OK, "Live Reviewer", f"on, {waiting}, {current.viewers} dashboard(s) open")]


def check_ocr() -> list[Check]:
    """The text in images: read and masked when the models are installed, and they read a sample."""
    import time

    from latet.vision import models
    from latet.vision.policy import image_policy

    config = load_config()
    policy = image_policy(config)
    if policy.blocks:
        why = "the max profile" if policy.because == "profile" else "`images: block`"
        return [Check(OK, "Text in images", f"requests that carry images are not sent ({why})")]
    if config.ocr == "off":
        return [Check(WARN, "Text in images", "not read (`ocr: off`): a request that carries an image is refused")]
    if not models.runtime_available() or not models.installed(data_dir()):
        need = "`latet ocr install`" if models.runtime_available() else "the ocr extra, then `latet ocr install`"
        return [
            Check(WARN, "Text in images", f"not read: a request that carries an image is refused ({need} reads it)")
        ]
    from PIL import Image, ImageDraw, ImageFont

    from latet.vision.ocr import OnnxOcr

    ocr = OnnxOcr(*models.folders(data_dir()))
    if not ocr.wait_ready(30):
        return [Check(FAIL, "Text in images", f"the models do not load: {ocr.error or 'timed out'}")]
    sample = Image.new("RGB", (520, 64), "white")
    ImageDraw.Draw(sample).text((12, 12), "Latet 4217 Niccolo", font=ImageFont.load_default(32), fill="black")
    started = time.monotonic()
    text = ocr.read(sample).text
    took = (time.monotonic() - started) * 1000
    if "4217" not in text or "Latet" not in text:
        return [Check(FAIL, "Text in images", f"the models read the sample wrong ({text!r})")]
    return [Check(OK, "Text in images", f"read and masked; a sample read in {took:.0f} ms")]


def check_ner() -> list[Check]:
    """Local name detection: where names and addresses are looked for, or what it needs."""
    from latet.engine.detectors import ner

    config = load_config()
    if config.profile.value == "secrets":
        return [Check(OK, "Names", "not looked for (the secrets profile)")]
    if config.ner == "off":
        return [Check(OK, "Names", "not looked for (`ner: off`)")]
    if not ner.runtime_available():
        return [Check(OK, "Names", "not looked for: they need the ner extra, then `latet ner install`")]
    if not ner.is_installed(data_dir()):
        return [Check(OK, "Names", "not looked for: `latet ner install` downloads the model (about 1.6 GB, once)")]
    where = "everywhere" if config.profile.value == "max" else "in your prompts and attachments"
    return [Check(OK, "Names", f"looked for {where}")]


@dataclass(frozen=True)
class _ServerMachine:
    config: Path | None = None
    problem: str | None = None


def _server_machine_selected() -> _ServerMachine | None:
    from latet.server import service
    from latet.server.settings import _VARIABLES

    if explicit := os.environ.get("LATET_SERVER_CONFIG"):
        return _ServerMachine(Path(explicit))
    # URL also selects a remote administration target on an ordinary personal computer.
    environment = any(os.environ.get(variable) for key, variable in _VARIABLES.items() if key != "url")
    fallback = _ServerMachine() if environment else None
    try:
        kind = service.platform()
        if kind == "windows":
            base = service.windows_folder()
            try:
                found = base.lstat()
            except FileNotFoundError:
                return fallback
            if not stat.S_ISDIR(found.st_mode) or getattr(found, "st_file_attributes", 0) & 0x400:
                return _ServerMachine(problem="the server folder is not a plain directory")
            config = base / "server.yaml"
        elif kind == "linux":
            config = service.LINUX_CONFIG
        else:
            return fallback
        try:
            found = config.lstat()
        except FileNotFoundError:
            # An existing Windows service root remains a machine even when its config is missing.
            return _ServerMachine(config) if kind == "windows" else fallback
        if not stat.S_ISREG(found.st_mode) or getattr(found, "st_file_attributes", 0) & 0x400:
            return _ServerMachine(problem="the server configuration is not a plain file")
        return _ServerMachine(config)
    except Exception as exc:
        return _ServerMachine(problem=f"default server metadata unavailable ({type(exc).__name__})")


def check_server_folder() -> list[Check]:
    """Inspect the Windows service directories without repairing them or reading their files."""
    from latet.server import service

    if service.platform() != "windows":
        return []
    base = service.windows_folder()
    out: list[Check] = []
    for path, writable, title in (
        (base, False, "Server folder"),
        (base / "data", True, "Server data folder"),
        (base / "logs", True, "Server logs folder"),
    ):
        try:
            problem = service.folder_problem(path, writable=writable)
        except Exception as exc:
            problem = f"metadata unavailable ({type(exc).__name__})"
        out.append(Check(FAIL if problem else OK, title, problem or "service access is private"))
    return out


def check_server_machine(*, _selection: _ServerMachine | None = None) -> list[Check]:
    """Selected machine settings and secret metadata only; never instantiate validated server settings."""
    from pydantic import TypeAdapter, ValidationError

    from latet.server import service

    out = check_server_folder()
    if "SSLKEYLOGFILE" in os.environ:
        out.append(Check(WARN, "Server SSLKEYLOGFILE", "set: TLS session keys may be written to a file"))
    if _selection is not None and _selection.problem is not None:
        out.append(Check(FAIL, "Server settings", _selection.problem))
        return out
    try:
        values = service.configuration_values(_selection.config if _selection is not None else None)
    except Exception as exc:
        out.append(Check(FAIL, "Server settings", f"settings cannot be safely inspected ({type(exc).__name__})"))
        return out
    out.append(Check(OK, "Server settings", "selected server-machine settings inspected"))
    # Once after the upgrade, as a computer's doctor says it (design section 8): its marker in the data folder of the
    # account that runs the doctor, never in the service's own folders, whose every entry the service's installation
    # checks (a file in them, with the access its folder gives, makes `latet server service install` refuse the
    # folder: Ruling R44). Told once for each account.
    if _told_once(_data_folder()):
        out.append(Check(OK, "New request members", _NEW_PARTS_SERVER))
    boolean = TypeAdapter(bool)
    for key, detail in (
        ("database_private_network", "on: PostgreSQL relies on private network isolation instead of checked TLS"),
        ("valkey_private_network", "on: Valkey relies on private network isolation instead of checked TLS"),
        ("valkey_unauthenticated", "on: Valkey authentication is not required"),
    ):
        try:
            enabled = boolean.validate_python(values.get(key, False))
        except ValidationError:
            out.append(Check(FAIL, f"Server {key}", "setting is not a boolean"))
        else:
            if enabled:
                out.append(Check(WARN, f"Server {key}", detail))
    for key in (
        "master_key_file",
        "database_password_file",
        "valkey_password_file",
        "metrics_token_file",
        "reviewer_key_file",
        "key",
    ):
        value = values.get(key)
        if value is None:
            continue
        problem = "setting does not name a file"
        if isinstance(value, str) and value:
            try:
                problem = service.secret_file_problem(Path(value))
            except Exception as exc:
                problem = f"metadata unavailable ({type(exc).__name__})"
        out.append(Check(FAIL if problem else OK, f"Server {key}", problem or "secret file access is private"))
    return out


# What `latet doctor` checks on a computer that runs its own daemon, in this order, by name: each is this module's
# function of that name when the doctor runs (``run_all``), never one bound when it was imported.
COMPUTER_GROUPS = (
    "check_daemon",
    "check_port",
    "check_engine",
    "check_recognizers",
    "check_exceptions",
    "check_unknown_members",
    "check_coverage",
    "check_ner",
    "check_ocr",
    "check_reviewer",
    "check_live_review",
    "check_agents",
    "check_instructions",
)


def run_all() -> list[Check]:
    from latet.config import ConfigError
    from latet.integrations.base import RecordsUnavailable, records_preflight
    from latet.server.connection import NotConnected, _require_selection

    try:
        prepared = _diagnostic_connection()
    except NotConnected as exc:
        return [Check(FAIL, "Connection", server_refusal(exc))]
    try:
        records_preflight()
    except RecordsUnavailable as exc:  # Latet's own data folder, connected or not: never said as a connection's
        return [Check(FAIL, "Data folder", str(exc))]
    try:
        checks = check_folders()
    except Exception as exc:  # a broken check must not hide the others
        checks = [Check(FAIL, "Folders", type(exc).__name__)]
    machine = None
    if prepared.connection is not None:
        checks += check_server(_prepared=prepared)
        if any(check.status == FAIL for check in checks):
            return checks
        groups = (check_agents, check_project, check_instructions)
    elif (machine := _server_machine_selected()) is not None:
        groups = (check_server_machine,)
    else:
        groups = tuple(globals()[name] for name in COMPUTER_GROUPS)
    for group in groups:
        try:
            _require_selection(prepared)
            checks += check_server_machine(_selection=machine) if group is check_server_machine else group()
        except ConfigError as exc:  # config.yaml cannot be read, which most of them do: said once
            if (unread := Check(FAIL, "Settings", server_refusal(exc))) not in checks:
                checks.append(unread)
        except Exception as exc:  # a broken check must not hide the others
            checks.append(Check(FAIL, group.__name__.removeprefix("check_").title(), type(exc).__name__))
    return checks
