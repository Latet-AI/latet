"""Claude Code, Codex and OpenCode integrations (global mode)."""

from __future__ import annotations

import contextlib
import errno
import functools
import hashlib
import itertools
import json
import os
import shutil
import subprocess
import sys
import time
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError
from tomlkit.exceptions import TOMLKitError

from latet import __version__, wrappers
from latet.config import Config, data_dir, load_config, save_config, write_atomic
from latet.destinations import add_destination
from latet.integrations import jsonc, merge
from latet.integrations.base import (
    AgentInfo,
    FileEdit,
    Record,
    RecordsUnavailable,
    backup,
    checked_backup,
    edit_text,
    load_records,
    read_bytes,
    records_preflight,
    restore,
    save_records,
    write_agent_file,
)
from latet.integrations.notes import Note
from latet.integrations.routes import (
    BASE_VARS,
    ROUTE_VARS,
    ClaudeRoute,
    CodexRoute,
    Registrar,
    _host,
    claude_sources,
    codex_texts,
    detect_claude,
    detect_codex,
    is_latet,
    settings_env,
)
from latet.logline import described
from latet.storage.folders import private_folder_problem

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Concatenate

    from latet.server.connection import _PreparedConnection

# Kept with the route in the record, so that `revert` keeps a value you set since: the certificates Claude Code is
# given for a server whose self-signed certificate this computer pinned.
_CERTIFICATES = "NODE_EXTRA_CA_CERTS"
# What updates Codex, as its notes say it.
_CODEX_UPDATE = "npm i -g @openai/codex"
# An agent's status when its settings file cannot be read (a mistake left by a hand edit, say).
UNREADABLE = "unreadable"


class RouteProblem(RuntimeError):
    """Latet cannot stand in front of where the agent goes: why, and what to do."""


class PluginRefused(RuntimeError):
    """The claude CLI did not take Latet's plugin: the command that says why. Its own words are not quoted, as an agent
    that applies Latet reads them too, and they may name anything."""

    def __init__(self, command: str, *names: str) -> None:
        typed = " ".join([command, *names])
        super().__init__(f"{command} failed: `{typed}` says why")


class SettingsUnread(RuntimeError):
    """An agent's settings file is not what Latet can read, and so edit: which, and what is wrong with it, never what
    it holds."""

    def __init__(self, settings: Path, wrong: str = " is not valid JSON") -> None:
        super().__init__(f"{settings}{wrong}: correct it")


def _save(record: Record) -> None:
    """``record`` saved among Latet's records of what it applied."""
    records = load_records()
    records[record.integration] = record
    save_records(records)


def _recording(record: Record) -> Callable[[FileEdit], None]:
    """For ``edit_text``: each edit added to ``record``, and the record saved, before the file is written. An apply cut
    short then leaves an undo for each file it wrote; a file it did not write does not match the record, and its undo
    takes out Latet's own values alone."""

    def recorded(edit: FileEdit) -> None:
        record.files.append(edit)
        _save(record)

    return recorded


def _never_undone_alone[A: ClaudeCode | Codex | OpenCode, **P](
    apply: Callable[Concatenate[A, P], Record],
) -> Callable[Concatenate[A, P], Record]:
    """For an ``apply``, which undoes an agent applied before and then applies it: where it fails once that is undone,
    the files are put back as they led to Latet, with their record, so that none goes straight to its provider."""

    @functools.wraps(apply)
    def applied(agent: A, /, *args: P.args, **kwargs: P.kwargs) -> Record:
        was = load_records().get(agent.id)
        held: dict[Path, bytes | None] = {}
        for edit in was.files if was is not None else []:
            held[Path(edit.path)] = None
            with contextlib.suppress(OSError):  # one it may not read is not undone either
                held[Path(edit.path)] = read_bytes(Path(edit.path))
        try:
            return apply(agent, *args, **kwargs)
        except BaseException:  # Ctrl+C too
            if was is not None:
                _put_back(was, held)
            raise

    return applied


def _put_back(was: Record, held: dict[Path, bytes | None]) -> None:
    """``was`` the record again, and its files with the bytes ``held``; what else an apply wrote before it failed is
    undone. Each on its own: the failure said is the apply's."""
    with contextlib.suppress(Exception):
        now = load_records().get(was.integration)
        for edit in now.files if now is not None else []:
            if Path(edit.path) not in held:
                restore(edit)
    for path, data in held.items():
        with contextlib.suppress(Exception):
            if data is None or read_bytes(path) == data:
                continue
            if path.exists():
                write_agent_file(path, data)
            else:  # it may hold the bridge token
                write_atomic(path, data, private=True)
    with contextlib.suppress(Exception):
        if load_records().get(was.integration) != was:
            _save(was)


def _backup_env(path: Path) -> dict[str, str]:
    try:
        data = json.loads(checked_backup(path))
    except (ValueError, RecursionError):
        raise RecordsUnavailable("Integration records unavailable (malformed prior settings backup).") from None
    env = data.get("env") if isinstance(data, dict) else None
    return {k: str(v) for k, v in env.items() if k in ROUTE_VARS} if isinstance(env, dict) else {}


def register_destination(url: str, agent: str, config: Config) -> str:
    """A destination for an address an agent's settings name: added by the daemon when it runs (in use at
    once), else written to config.yaml for the daemon to read when it starts. That is for no daemon at all,
    or an older one without the route (404). One that answers and refuses may not be this Latet (another
    token, another program on the port): it is not gone round, and the agent is left as it is. On a computer
    connected to a Latet server the identity's space adds it, or nothing does: its destinations are the server's."""
    try:
        return wrappers.destination_for(url, agent, config)
    except wrappers.DaemonError as exc:
        if wrappers.server_base() is not None:  # the server keeps the identity's destinations, never this computer
            said = f"the Latet server did not add {url} ({exc.status or 'no answer'}: {exc})"
            raise RouteProblem(said) from None
        if exc.status == 503:  # not recorded as approved (config.reviewed.json held): the daemon's words say why
            raise RouteProblem(f"Latet did not add {url}: {exc}") from None
        if exc.status not in (None, 404):  # None: no daemon runs; 404: an older one, without the route
            raise RouteProblem(
                f"what answers on port {config.port} refused to add {url} ({exc.status}: {exc}): is it the "
                "Latet of this computer? `latet doctor` shows what is on the port"
            ) from None
    current = load_config()
    try:
        current, name, added = add_destination(current, url, agent)  # type: ignore[arg-type]
    except ValidationError as exc:
        reason = exc.errors(include_url=False, include_context=False, include_input=False)[0]["msg"]
        raise RouteProblem(f"{url} cannot be a destination: {reason}") from None
    if added:
        save_config(current)
    return name


def _registering(config: Config, agent: str) -> Registrar:
    """Destinations' names, each one added (by the daemon, else in config.yaml): for what is applied."""
    return lambda url: register_destination(url, agent, config)


def _naming(config: Config, agent: str) -> Registrar:
    """Destinations' names without adding any: for what a summary or a check says."""
    return lambda url: add_destination(config, url, agent)[1]  # type: ignore[arg-type]


def _linked(path: Path, root: Path) -> Path | None:
    """The first of ``path`` and its folders, up to ``root`` (the agent's own settings folder), that is a link or a
    junction, or None: on a computer connected to a Latet server, an agent's file that would hold this computer's token
    or the address of its space is never written through one, which other places may share (a dotfiles repository)."""
    current = path
    while True:
        try:
            if current.is_symlink() or current.is_junction():
                return current
        except OSError:
            return current
        if current == root or current.parent == current:
            return None
        current = current.parent


def _left_as_it_is(agent: str, link: Path, command: str) -> RouteProblem:
    return RouteProblem(
        f"{link} is a link, which other places may share (a repository of dotfiles, say), and {agent}'s settings would "
        f"hold the address of your space on the server there, a secret like this computer's token: Latet leaves "
        f"{agent} as it is; `{command}` keeps working"
    )


def _token_kept_out(settings: Path) -> str | None:
    """Why Claude Code's settings.json may not hold this computer's token for its server, in words of its own; None
    when it may (the user's ruling accepts the token there, not where others read it): a plain file (neither it nor its
    folder a link: refused before, ``_linked``), in a folder that is the person's alone (on POSIX owned by them and
    writable by nobody else; on Windows its access list), and on Windows a profile that does not roam (it would carry
    the file to a profile server and the person's other computers)."""
    folder = settings.parent
    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if settings.exists() and not settings.is_file():
            return f"{settings} is not a plain file"
    except OSError as exc:
        return f"{settings} cannot be read ({exc.strerror or described(exc)})"
    if (problem := private_folder_problem(folder)) is not None:
        return problem
    return _roaming(folder)


def _roaming(folder: Path) -> str | None:
    """Why ``folder`` may be carried to other computers by a Windows profile that roams, or None: the ``ProfileList``
    entry whose ``ProfileImagePath`` holds it has a ``CentralProfile`` (a folder in no profile does not roam)."""
    if sys.platform != "win32":
        return None
    import winreg

    target = os.path.normcase(os.path.abspath(folder))
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList"
        ) as root:
            for index in itertools.count():
                try:
                    sid = winreg.EnumKey(root, index)
                except OSError:  # no more entries
                    return None
                with winreg.OpenKey(root, sid) as entry:
                    try:
                        image = str(winreg.QueryValueEx(entry, "ProfileImagePath")[0])
                    except OSError:
                        continue
                    home = os.path.normcase(os.path.abspath(os.path.expandvars(image)))
                    if target != home and not target.startswith(home.rstrip("\\") + "\\"):
                        continue
                    try:
                        central = str(winreg.QueryValueEx(entry, "CentralProfile")[0] or "")
                    except OSError:
                        central = ""
                    return "your Windows profile roams, and the file with it, to other computers" if central else None
    except OSError as exc:
        return f"Latet cannot tell whether your Windows profile roams ({described(exc)})"
    return None


def _token_said(settings: Path, server: str, kept_out: str | None) -> str:
    if kept_out is None:
        return (
            f"{settings} now holds this computer's token for {server}: any program Claude Code runs can read it; never "
            "sync or commit the file; `latet disconnect` removes it."
        )
    return (
        f"{settings} does not hold this computer's token: {kept_out}. Sessions started without `latet claude` are "
        "stopped by the plugin until it can; `latet claude` keeps working, its token in a file of Latet's own."
    )


def _address_said(path: Path, server: str) -> str:
    return (
        f"{path} now holds the address of your space on {server}, a secret like this computer's token: never sync or "
        "commit it."
    )


def _version(exe: str) -> str | None:
    path = shutil.which(exe)
    if not path:
        return None
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=20, check=False)  # noqa: S603
    except (OSError, subprocess.SubprocessError):
        return None
    return (out.stdout or out.stderr).strip().splitlines()[0] if (out.stdout or out.stderr).strip() else None


@dataclass
class ClaudeOptions:
    # Claude Code attaches a `safeguards` field (home directory, working directory, OS user name,
    # git state) for server-side auto-mode review; no hook can mask it. Disabling it turns off the
    # server-side classifier review of auto mode.
    disable_classifier_context: bool = True
    # claude.ai connectors (Gmail, Calendar...) receive tool arguments through Anthropic's servers.
    disable_claudeai_connectors: bool = False
    disable_nonessential_traffic: bool = False
    extra_env: dict[str, str] = field(default_factory=dict)


def _json_text(settings: Path) -> str:
    """What Claude Code's ``settings`` holds ("" where it is not there), once it reads as the JSON object it is, and so
    do the parts of it that Latet writes in."""
    try:
        text = settings.read_text("utf-8") if settings.exists() else ""
        data = json.loads(text) if text.strip() else {}
    except (ValueError, RecursionError):
        raise SettingsUnread(settings) from None  # the error it replaces holds the whole text
    if not isinstance(data, dict):
        raise SettingsUnread(settings, " is not a JSON object")
    for key in ("env", "enabledPlugins", "extraKnownMarketplaces"):
        if not isinstance(data.get(key, {}), dict):
            raise SettingsUnread(settings, f': its "{key}" is not a JSON object')
    return text


def _undone(record: Record, surgical: Callable[[str, FileEdit], str], form: str, *, check: bool = False) -> list[str]:
    """What undoing each file of ``record`` did (``restore``, with ``surgical`` for one edited since). One that cannot
    be undone leaves no other as it is: the first failure is raised once all were tried, ``SettingsUnread`` for a file
    that is not ``form``. The same undo then finishes, as a file undone already holds nothing of Latet's. ``check``:
    nothing is written, and that failure is raised."""
    outcomes: list[str] = []
    failed: Exception | None = None
    for edit in record.files:
        try:
            outcomes.append(restore(edit, lambda text, e=edit: surgical(text, e), check=check))
        except (ValueError, RecursionError, TOMLKitError):  # it may quote the file: replaced, not chained
            failed = failed or SettingsUnread(Path(edit.path), f" is not valid {form}")
        except Exception as exc:
            failed = failed or exc
    if failed is not None:
        raise failed
    return outcomes


class ClaudeCode:
    id = "claude"
    name = "Claude Code"

    def __init__(self) -> None:
        self.said: list[str] = []  # what the last apply has to say, a line each (where the token is, ...)

    def config_dir(self) -> Path:
        return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")

    def settings_path(self) -> Path:
        return self.config_dir() / "settings.json"

    def detect(self) -> AgentInfo:
        exe = shutil.which("claude")
        return AgentInfo(
            self.id, self.name, exe is not None, _version("claude") if exe else None, str(self.settings_path())
        )

    def env_for(
        self,
        options: ClaudeOptions,
        config: Config,
        user_name: str | None = None,
        said: list[str] | None = None,
        *,
        _prepared: _PreparedConnection | None = None,
    ) -> dict[str, str]:
        env = wrappers.claude_env(
            config,
            disable_classifier_context=options.disable_classifier_context,
            user_name=user_name,
            said=said,
            _prepared=_prepared,
        )
        if options.disable_claudeai_connectors:
            env["ENABLE_CLAUDEAI_MCP_SERVERS"] = "false"
        if options.disable_nonessential_traffic:
            env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
        env.update(options.extra_env)
        return env

    def marketplace_dir(self) -> Path:
        return data_dir() / "claude-marketplace"

    def prepare_marketplace(self) -> Path:
        """A local marketplace holding this version's plugin (Claude Code caches by version)."""
        from latet.storage.folders import make_private_folder

        root = self.marketplace_dir()
        make_private_folder(root.parent)  # the data folder, when this makes it, is the person's alone
        target = root / "plugins" / "latet"
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(
            wrappers.plugin_dir(),
            target,
            ignore=shutil.ignore_patterns("types", "node_modules", "tests", "tsconfig.json"),
        )
        manifest = target / ".claude-plugin" / "plugin.json"
        data = json.loads(manifest.read_text("utf-8"))
        data["version"] = __version__
        manifest.write_text(json.dumps(data, indent=2), "utf-8")
        market = {
            "name": "latet",
            "owner": {"name": "Latet"},
            "plugins": [
                {
                    "name": "latet",
                    "source": "./plugins/latet",
                    "description": "Masks secrets and personal data before Claude Code sends them.",
                    "version": __version__,
                }
            ],
        }
        (root / ".claude-plugin").mkdir(parents=True, exist_ok=True)
        (root / ".claude-plugin" / "marketplace.json").write_text(json.dumps(market, indent=2), "utf-8")
        return root

    def _claude(self, *args: str) -> dict:
        exe = shutil.which("claude")
        if exe is None:
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), "claude")
        out = subprocess.run([exe, *args, "--json"], capture_output=True, text=True, timeout=120, check=False)  # noqa: S603
        lines = [ln for ln in out.stdout.strip().splitlines() if ln.strip().startswith("{")]
        result: dict = json.loads(lines[-1]) if lines else {"outcome": "error", "message": out.stderr.strip()}
        result["returncode"] = out.returncode
        return result

    def original_env(self, *, _settings: dict[str, str] | None = None) -> dict[str, str]:
        """Your settings' route variables as the undo would leave them: Latet's own out, what they replaced back, and
        a value you changed since kept (``merge.claude_unmerge``, as ``revert`` uses it)."""
        record = load_records().get(self.id)
        current = settings_env(self.settings_path()) if _settings is None else _settings
        if record is None:
            return current
        previous = record.data.get("previous")
        if previous is None:  # an install older than this: its backup holds the values it replaced
            saved = record.files[0].backup if record.files else None
            previous = _backup_env(Path(saved)) if saved else {}
        text = json.dumps({"env": current})
        left = json.loads(merge.claude_unmerge(text, record.data.get("env", []), previous, record.data.get("written")))
        env = left.get("env") or {}
        return {k: str(v) for k, v in env.items() if k in ROUTE_VARS}

    def route(
        self,
        config: Config,
        register: Registrar | None = None,
        *,
        _prepared: _PreparedConnection | None = None,
        _settings: dict[str, str] | None = None,
        _diagnostic: bool = False,
    ) -> ClaudeRoute:
        """Where Claude Code goes for good, read past Latet's own values; ``register`` None: destinations
        are only named, none is added."""
        from latet.server.connection import _agent_base, _prepare_connection, _prepare_token, _require_selection

        prepared = _prepared if _prepared is not None else _prepare_token(_prepare_connection())
        _require_selection(prepared)
        sources = claude_sources(os.environ, self.config_dir(), _user=_settings)
        sources["user"] = self.original_env(_settings=_settings)
        _require_selection(prepared)
        token = "" if _diagnostic and prepared.connection is None else wrappers._daemon_token(prepared)
        naming = register or _naming(config, "claude")
        return detect_claude(sources, config, token, naming, None, _agent_base(prepared, config))

    @_never_undone_alone
    def apply(
        self,
        options: ClaudeOptions | None = None,
        config: Config | None = None,
        *,
        _prepared: _PreparedConnection | None = None,
    ) -> Record:
        """Claude Code routed through Latet for good: the plugin, and its settings' env block. On a computer connected
        to a Latet server, the token goes into settings.json only where nobody else reads it (``_token_kept_out``),
        said in ``said`` either way, and the certificates it is given hold the person's own as they are now."""
        from latet import claude_bridge
        from latet.server.connection import _prepare_connection, _prepare_token, _require_selection

        records_preflight(write=True)
        options = options or ClaudeOptions()
        config = config or load_config()
        self.said = []
        prepared = _prepared if _prepared is not None else _prepare_connection()
        _require_selection(prepared)
        connection = prepared.connection
        if connection is not None and (link := _linked(self.settings_path(), self.config_dir())) is not None:
            raise _left_as_it_is("Claude Code", link, "latet claude")  # nothing written, the undo included
        _json_text(self.settings_path())  # refused before anything is undone or written
        if _prepared is None:
            prepared = _prepare_token(prepared)
        _require_selection(prepared)
        registering = _registering(config, "claude")

        def register(url: str) -> str:
            _require_selection(prepared)
            result = registering(url)
            _require_selection(prepared)
            return result

        already = self.id in load_records()
        # Asked before undo, so a refused route preserves the previous successful install and binding.
        if already and (ahead := self.route(config, register, _prepared=prepared)).problem:
            raise RouteProblem(ahead.problem)
        descriptor = claude_bridge._binding_path(prepared.selected.data)
        platform = claude_bridge.platform_problem() if connection is not None else None  # R5: Windows alone
        eligible = connection is not None and platform is None and _token_kept_out(self.settings_path()) is None
        binding = claude_bridge._plan_binding(prepared, descriptor) if eligible else None
        if already:
            _require_selection(prepared)
            self.revert()
        route = self.route(config, register, _prepared=prepared)
        if route.problem:
            raise RouteProblem(route.problem)
        try:  # on a server the space decides, from its own settings
            asked = config.auto_mode_review.user_name == "surrogate" or connection is not None
            _require_selection(prepared)
            surrogate = wrappers.user_name_surrogate(config, _prepared=prepared) if asked else None
            _require_selection(prepared)
        except wrappers.DaemonError as exc:
            raise RouteProblem(f"Latet cannot give Claude Code your user name's fake ({exc})") from None
        _require_selection(prepared)
        claude_bridge._remove_binding(
            descriptor
        )  # Before the first bundle/plugin/settings effect, even after a partial apply.
        notes: list[str] = []
        env = {
            k: v
            for k, v in self.env_for(options, config, surrogate, notes, _prepared=prepared).items()
            if k != "ANTHROPIC_BASE_URL"
        }
        env.update(route.env)  # Anthropic, or the company's endpoint, through Latet (or as it is, when local)
        settings = self.settings_path()
        kept_out = _token_kept_out(settings) if connection is not None and platform is None else None
        if kept_out is not None:  # the route and the plugin, and the token where nobody else reads it, or nowhere
            env.pop("LATET_BRIDGE_TOKEN", None)
            binding = None
        if connection is not None and binding is None:  # no token where no helper binding can use it (R5)
            env.pop("LATET_BRIDGE_TOKEN", None)
        if binding is not None:
            env[claude_bridge.HELPER_KEY] = binding.setting
        _require_selection(prepared)
        previous = merge.claude_previous(_json_text(settings), env)
        _require_selection(prepared)
        backup_path, sha_before = backup(settings)  # the user's file, before anything touches it
        edit = FileEdit(str(settings), backup_path, sha_before, None)  # its sha_after once the env block is planned
        applied = {
            "env": sorted(env),
            "options": asdict(options),
            "user_name_surrogate": surrogate is not None,
            # What it replaced (a company's ANTHROPIC_BASE_URL), to give it back on undo even after you
            # edited the file; and its own route values, to leave one you changed since.
            "previous": {k: v for k, v in previous.items() if not k.startswith("LATET_")},
            "written": {
                k: v for k, v in env.items() if k in ROUTE_VARS or k in (_CERTIFICATES, claude_bridge.HELPER_KEY)
            },
            "route": {"kind": route.kind, "summary": route.summary},
        }
        record = Record(self.id, time.time(), [edit], applied)
        # Recorded before each step, so that an apply cut short leaves an undo for what it did: until settings.json
        # holds what the record says, the undo removes the plugin and takes out Latet's values alone.
        _require_selection(prepared)
        _save(record)
        # 1. The plugin, from a local marketplace (the claude CLI edits settings.json itself).
        _require_selection(prepared)
        market = self.prepare_marketplace()
        _require_selection(prepared)
        add = self._claude("plugin", "marketplace", "add", str(market))
        if add.get("outcome") != "ok" and "already" not in str(add.get("message", "")).lower():
            raise PluginRefused("claude plugin marketplace add", f'"{market}"')
        self._claude("plugin", "marketplace", "update", "latet")
        install = self._claude("plugin", "install", "latet@latet")
        if install.get("outcome") != "ok" and "already" not in str(install.get("message", "")).lower():
            raise PluginRefused("claude plugin install", "latet@latet")
        self._claude("plugin", "update", "latet@latet")
        # 2. The env block: ANTHROPIC_BASE_URL and the bridge settings.
        _require_selection(prepared)
        final = merge.claude_merge(_json_text(settings), env).encode("utf-8")
        edit.sha_after = hashlib.sha256(final).hexdigest()
        _require_selection(prepared)
        _save(record)
        settings.parent.mkdir(parents=True, exist_ok=True)
        if connection is not None or not settings.is_symlink():
            # the route and the bridge token (it opens the daemon's engine): the person's alone, whatever mode it had
            # (Claude Code writes it 0644)
            write_atomic(settings, final.decode("utf-8"), private=True)
        else:  # a dotfiles link on this computer: written through, and what it names made private (POSIX)
            write_agent_file(settings, final)
            if os.name != "nt":
                os.chmod(settings, 0o600)
        if binding is not None:
            claude_bridge._publish_binding(binding)
        if connection is not None and platform is not None:
            self.said.append(f"{platform}. {settings} does not hold this computer's token.")
        elif connection is not None:
            self.said.append(_token_said(settings, connection.url, kept_out))
        self.said.extend(notes)
        if connection is not None and env.get(_CERTIFICATES) and _bundles_theirs(Path(env[_CERTIFICATES])):
            self.said.append(
                f"The certificates Claude Code is given ({env[_CERTIFICATES]}) hold yours as they are now, then the "
                "server's: one you remove later stays until the next `latet agents apply claude`."
            )
        return record

    def applied_options(self) -> ClaudeOptions | None:
        """The options of the current integration, to apply the same again (after an upgrade)."""
        record = load_records().get(self.id)
        if record is None:
            return None
        known = {k: v for k, v in (record.data.get("options") or {}).items() if k in ClaudeOptions.__dataclass_fields__}
        return ClaudeOptions(**known)

    def revert(self) -> str:
        from latet import claude_bridge

        records_preflight(write=True)
        records = load_records()
        record = records.get(self.id)
        claude_bridge._remove_binding(claude_bridge._binding_path(data_dir()))
        if record is None:
            return "not applied"
        edit = record.files[0]
        saved = checked_backup(Path(edit.backup)) if edit.backup is not None else None
        settings = Path(edit.path)
        current = settings.read_bytes() if settings.exists() else None
        untouched = current is not None and hashlib.sha256(current).hexdigest() == edit.sha_after
        if not untouched:
            _json_text(settings)  # refused before the plugin is removed: what is Latet's in it cannot be taken out
        if shutil.which("claude"):
            self._claude("plugin", "uninstall", "latet@latet")
            self._claude("plugin", "marketplace", "remove", "latet")
        if untouched:
            if edit.backup:
                write_agent_file(settings, saved if saved is not None else b"")
                outcome = "restored"
            else:
                settings.unlink(missing_ok=True)
                outcome = "removed"
        elif settings.exists():
            previous = record.data.get("previous")
            if previous is None and edit.backup:  # an older install: what it replaced is in its backup
                previous = _backup_env(Path(edit.backup))
            found = _json_text(settings)  # read again: the claude CLI writes in it
            text = merge.claude_unmerge(found, record.data.get("env", []), previous, record.data.get("written"))
            data = json.loads(text)
            data.get("enabledPlugins", {}).pop("latet@latet", None)
            data.get("extraKnownMarketplaces", {}).pop("latet", None)
            for key in ("enabledPlugins", "extraKnownMarketplaces"):
                if key in data and not data[key]:
                    data.pop(key)
            # One an apply cut short never wrote, or emptied since, holds nothing of Latet's: left as it is.
            if data != (json.loads(found) if found.strip() else {}):
                write_agent_file(settings, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
            outcome = "edited since: removed Latet settings only"
        else:
            outcome = "missing"
        records.pop(self.id)
        save_records(records)
        return outcome

    def status(self, *, _settings: dict[str, Any] | None = None, _prepared: _PreparedConnection | None = None) -> str:
        from latet.server.connection import _agent_base, _require_selection

        if _prepared is not None:
            _require_selection(_prepared)
        settings = self.settings_path()
        if _settings is None and not settings.exists():
            return "not applied"
        try:
            data = json.loads(settings.read_text("utf-8")) if _settings is None else _settings
            env, plugins = data.get("env", {}), data.get("enabledPlugins", {})
        except (OSError, ValueError, AttributeError):  # a hand edit left a mistake in it
            return UNREADABLE
        if not isinstance(env, dict) or not isinstance(plugins, dict):
            return UNREADABLE
        plugin = plugins.get("latet@latet")
        port = load_config().port
        record = load_records().get(self.id)
        local = record is not None and (record.data.get("route") or {}).get("kind") == "local"
        server = _agent_base(_prepared) if _prepared is not None else wrappers.server_base()
        if plugin and (local or any(is_latet(str(env.get(var, "")), port, server) for var in BASE_VARS)):
            return "applied"
        if plugin or any(env.get(var) for var in BASE_VARS):
            return "partial"
        return "not applied"


def _bundles_theirs(path: Path) -> bool:
    """Whether the certificates Latet wrote for an agent hold the person's own beside the server's pin (one)."""
    try:
        return path.read_text("utf-8").count("-----BEGIN CERTIFICATE-----") > 1
    except OSError:
        return False


class Codex:
    id = "codex"
    name = "Codex"

    def __init__(self) -> None:
        self.said: list[str] = []

    def config_path(self) -> Path:
        return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"

    def detect(self) -> AgentInfo:
        exe = shutil.which("codex")
        info = AgentInfo(
            self.id, self.name, exe is not None, _version("codex") if exe else None, str(self.config_path())
        )
        version = wrappers.codex_version() if exe else None
        if version is not None and version < (0, 115, 0):
            info.notes.append(Note("codex-outdated", version="0.115", command=_CODEX_UPDATE))
        elif exe and version is None:  # treated as one that may be that old (``outdated``)
            info.notes.append(
                Note("codex-version-unknown", check="codex --version", version="0.115", command=_CODEX_UPDATE)
            )
        desktop = Path(os.environ.get("LOCALAPPDATA", "")) / "OpenAI" / "Codex"
        if os.name == "nt" and desktop.exists():
            info.notes.append(Note("codex-desktop"))
        return info

    def outdated(self) -> str | None:
        """Why `codex` does not read the addresses Latet would write in its files, or may not: a Codex older than
        0.115 reads only OPENAI_BASE_URL, and one whose version cannot be read may be that old. None when it reads
        them, or when no `codex` is installed (Codex Desktop reads the same files)."""
        version = wrappers.codex_version()
        if version is None and shutil.which("codex") is not None:
            return (
                "`codex --version` gave no version, and a Codex older than 0.115 ignores openai_base_url in "
                "config.toml: check that `codex --version` works and try again, or update Codex "
                f"(`{_CODEX_UPDATE}`)"
            )
        if version is None or version >= (0, 115, 0):
            return None
        return (
            f"Codex {'.'.join(map(str, version))} ignores openai_base_url in config.toml: update it "
            f"(`{_CODEX_UPDATE}`), or start it with `latet codex`"
        )

    def original_texts(self) -> dict[str, str]:
        """config.toml and the profiles' files as they were before Latet wrote its addresses."""
        record = load_records().get(self.id)
        texts = codex_texts(self.config_path().parent)
        if record is None:
            return texts
        edits = record.data.get("edits") or {}
        for edit in record.files:
            name = Path(edit.path).name
            info = edits.get(name)
            text = texts.get(name, "")
            with contextlib.suppress(ValueError, TOMLKitError):  # one it cannot read stays: the route says why
                texts[name] = (
                    merge.codex_unmerge(text, info["previous"], info["overrides"])
                    if info
                    else merge.codex_unmerge(text)
                )
        return texts

    def route(self, config: Config, chatgpt: bool | None = None, register: Registrar | None = None) -> CodexRoute:
        """Where Codex goes for good, read past Latet's own addresses; ``register`` None: destinations
        are only named, none is added."""
        if chatgpt is None:
            chatgpt = wrappers.codex_uses_chatgpt()
        naming = register or _naming(config, "codex")
        return detect_codex(self.original_texts(), config, chatgpt, naming, address=wrappers.base_url(config))

    @_never_undone_alone
    def apply(self, config: Config | None = None, chatgpt: bool | None = None) -> Record:
        """Codex routed through Latet for good, in the files that write its addresses. On a computer connected to a
        Latet server they hold the address of the identity's space, a secret like the token: private on POSIX, and
        said in ``said``."""
        records_preflight(write=True)
        config = config or load_config()
        self.said = []
        home = self.config_path().parent
        if (connection := wrappers.connected()) is not None:  # no file of its own written through a link
            for path in (home, *(home / name for name in codex_texts(home))):
                if (link := _linked(path, home)) is not None:
                    raise _left_as_it_is("Codex", link, "latet codex")
        if (outdated := self.outdated()) is not None:  # its files would say Latet, and it would go around it
            raise RouteProblem(outdated)
        if chatgpt is None:  # asked once: the route is worked out twice when this is a re-apply
            chatgpt = wrappers.codex_uses_chatgpt()
        register = _registering(config, "codex")
        records = load_records()
        if self.id in records:
            # Asked before the undo, so the install stays whole when the daemon refuses, or when Latet can no
            # longer stand in front of the route (a file it cannot read, an address over http...): undone, Codex
            # would go around Latet. Otherwise this route is dropped: the files are read again once undone.
            if (ahead := self.route(config, chatgpt, register)).problem:
                raise RouteProblem(ahead.problem)
            self.revert(whole=True)
        route = self.route(config, chatgpt, register)
        if route.problem:
            raise RouteProblem(route.problem)
        by_file = {name: keys for name, keys in route.edits.items() if keys}  # a profile's in its own file
        edits: dict[str, dict] = {}
        data = {
            "edits": edits,
            "route": {"summary": route.summary},
            "openai_base_url": route.edits.get("config.toml", {}).get("openai_base_url"),
        }
        record = Record(self.id, time.time(), [], data)
        for name, overrides in by_file.items():
            path = home / name
            previous = merge.codex_previous(path.read_text("utf-8") if path.exists() else "", overrides)
            edits[name] = {"overrides": overrides, "previous": previous}
            change = lambda text, o=overrides: merge.codex_merge(text, o)  # noqa: E731
            edit_text(path, change, private=connection is not None, before=_recording(record))
            if connection is not None:
                self.said.append(_address_said(path, connection.url))
        if not record.files:  # nothing to write: applied all the same
            _save(record)
        return record

    def revert(self, *, whole: bool = False) -> str:
        """``whole``: nothing is undone where one of the files cannot be."""
        records_preflight(write=True)
        records = load_records()
        record = records.get(self.id)
        if record is None:
            return "not applied"
        edits = record.data.get("edits") or {}

        def unmerged(text: str, edit: FileEdit) -> str:
            info = edits.get(Path(edit.path).name)
            if info is None:  # an older install: only its openai_base_url
                return merge.codex_unmerge(text)
            return merge.codex_unmerge(text, info["previous"], info["overrides"])

        if whole:
            _undone(record, unmerged, "TOML", check=True)
        outcomes = _undone(record, unmerged, "TOML")
        records.pop(self.id)
        save_records(records)
        return ", ".join(outcomes) or "nothing to undo"

    def status(self) -> str:
        """Applied when every address Codex may use goes through Latet (or stays on this computer)."""
        home = self.config_path().parent
        texts = codex_texts(home)
        address = wrappers.base_url()
        route = detect_codex(texts, load_config(), False, _naming(load_config(), "codex"), address=address)
        if route.problem is None and not any(route.edits.values()):
            return "applied"
        here = wrappers.server_base() or "127.0.0.1"
        return "partial" if any(here in text for text in texts.values()) else "not applied"


def _opencode_desktop_paths(platform: str, local: str | None, home: Path) -> list[Path]:
    """Where OpenCode Desktop's installer puts the app: on Windows in the person's programs folder, on macOS among the
    applications. None looked for elsewhere."""
    if platform == "win32":
        return [Path(local) / "Programs" / "@opencode-aidesktop" / "OpenCode.exe"] if local else []
    if platform == "darwin":
        return [Path("/Applications/OpenCode.app"), home / "Applications" / "OpenCode.app"]
    return []


def _opencode_desktop() -> Path | None:
    """OpenCode Desktop on this computer, or None."""
    paths = _opencode_desktop_paths(sys.platform, os.environ.get("LOCALAPPDATA"), Path.home())
    return next((path for path in paths if path.exists()), None)


class OpenCode:
    id = "opencode"
    name = "OpenCode"
    PROVIDERS = merge.OPENCODE_PROVIDERS

    def __init__(self) -> None:
        self.said: list[str] = []

    def config_path(self) -> Path:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "opencode"
        for name in ("opencode.jsonc", "opencode.json"):
            if (base / name).exists():
                return base / name
        return base / "opencode.jsonc"

    def detect(self) -> AgentInfo:
        exe = shutil.which("opencode")
        app = None if exe else _opencode_desktop()  # the app reads the same configuration as the command line
        version = _version("opencode") if exe else ("desktop app" if app else None)
        info = AgentInfo(self.id, self.name, exe is not None or app is not None, version, str(self.config_path()))
        if app is not None:
            info.notes.append(Note("opencode-desktop", apply="latet agents apply opencode", start="latet opencode"))
        info.notes.append(Note("opencode-api-keys-only"))
        return info

    def original_text(self) -> str:
        """The config file as the undo would leave it: Latet's addresses out, what they replaced back."""
        path = self.config_path()
        text = path.read_text("utf-8") if path.exists() else ""
        record = load_records().get(self.id)
        if record is None:
            return text
        return merge.opencode_unmerge(text, record.data.get("previous"), record.data.get("written"))

    def unroutable(self, config: Config) -> str | None:
        """Why Latet cannot stand in front of OpenCode, or None: a provider's ``baseURL`` that is not Latet's (a
        gateway), which Latet's own would replace, sending OpenCode's requests to the provider itself; or a config file
        it cannot read."""
        server = wrappers.server_base()
        try:
            found = merge.opencode_previous(self.original_text())
        except (OSError, ValueError) as exc:  # a mistake left by a hand edit, say: the parser names only its place
            why = described(exc) if isinstance(exc, OSError) else str(exc)
            return f"OpenCode's {self.config_path().name} cannot be read ({why}): fix it, then try again"
        for provider, url in found.items():
            if isinstance(url, str) and not is_latet(url, config.port, server):
                return (
                    f"provider.{provider}.options.baseURL in OpenCode's {self.config_path().name} sends to "
                    f"{_host(url)}: Latet sends OpenCode's requests to the provider itself, around that address; "
                    "remove it to route OpenCode through Latet"
                )
        return None

    @_never_undone_alone
    def apply(self, config: Config | None = None) -> Record:
        """OpenCode routed through Latet for good, in its config file. On a computer connected to a Latet server it
        holds the address of the identity's space: private on POSIX, and said in ``said``."""
        records_preflight(write=True)
        config = config or load_config()
        self.said = []
        path = self.config_path()
        root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        if (connection := wrappers.connected()) is not None and (link := _linked(path, root)) is not None:
            raise _left_as_it_is("OpenCode", link, "latet opencode")  # nothing written, the undo included
        # Asked before the undo, so that a re-apply refused leaves the install whole.
        if (problem := self.unroutable(config)) is not None:
            raise RouteProblem(problem)
        if self.id in load_records():
            self.revert()
        previous = merge.opencode_previous(path.read_text("utf-8") if path.exists() else "")
        overrides = wrappers.opencode_overrides(config)["provider"]
        urls = {provider: overrides[provider]["options"]["baseURL"] for provider in self.PROVIDERS}
        # What it replaced, given back on undo, and its own addresses, to keep one you changed since.
        data = {"providers": list(self.PROVIDERS), "previous": previous, "written": urls}
        record = Record(self.id, time.time(), [], data)

        def change(text: str) -> str:
            return merge.opencode_merge(text, urls)

        edit_text(path, change, private=connection is not None, before=_recording(record))
        if connection is not None:
            self.said.append(_address_said(path, connection.url))
        return record

    def revert(self) -> str:
        records_preflight(write=True)
        records = load_records()
        record = records.get(self.id)
        if record is None:
            return "not applied"

        previous, written = record.data.get("previous"), record.data.get("written")
        outcomes = _undone(record, lambda text, _: merge.opencode_unmerge(text, previous, written), "JSON")
        records.pop(self.id)
        save_records(records)
        return ", ".join(outcomes)

    def status(self) -> str:
        path = self.config_path()
        if not path.exists():
            return "not applied"
        try:
            data = jsonc.loads(path.read_text("utf-8"))
            urls = [data.get("provider", {}).get(p, {}).get("options", {}).get("baseURL", "") for p in self.PROVIDERS]
        except (OSError, ValueError, AttributeError):  # a hand edit left a mistake in it
            return UNREADABLE
        port, server = load_config().port, wrappers.server_base()
        if all(isinstance(u, str) and is_latet(u, port, server) for u in urls):
            return "applied"
        return "partial" if any(urls) else "not applied"


@dataclass
class GeminiRoute:
    """How Gemini CLI reaches its model, as its settings say, and whether Latet goes in front of it."""

    summary: str = ""
    problem: str | None = None
    notes: list[Note] = field(default_factory=list)


class GeminiCli:
    """Gemini CLI, which Latet protects when it is started with `latet gemini`: it takes its base URL only from the
    environment and from one `.env` file (the first it finds from the working folder up, so a project's own hides the
    one in your home), and no setting holds it. An edit for good would leave it unprotected in every project with a
    `.env` of its own, without a word: none is made (``WRAPPED``, not ``ALL``)."""

    id = "gemini"
    name = "Gemini CLI"

    def detect(self) -> AgentInfo:
        exe = shutil.which("gemini")
        return AgentInfo(
            self.id,
            self.name,
            exe is not None,
            _version("gemini") if exe else None,
            str(wrappers.gemini_settings_path()),
        )

    def status(self) -> str:
        return "wrapper"

    def route(self, config: Config | None = None) -> GeminiRoute:
        chosen, where = wrappers.gemini_choice()
        if chosen in wrappers.GEMINI_THROUGH_LATET:  # each way its own words, in the dashboard's languages
            how = {"gemini-api-key": "gemini-api-key", "vertex-ai": "gemini-vertex", "gateway": "gemini-gateway"}
            return GeminiRoute(Note(how[chosen]))
        if chosen is None:
            note = Note("gemini-auth-unchosen", command="latet gemini")
            return GeminiRoute(Note("gemini-unchosen"), notes=[note])
        return GeminiRoute(problem=Note("gemini-google", chosen=chosen, where=str(where)))


ALL = {"claude": ClaudeCode(), "codex": Codex(), "opencode": OpenCode()}


def still_led(agent: ClaudeCode | Codex | OpenCode) -> Path | None:
    """The first file of ``agent``'s settings that sends it to Latet (an address of Latet's anywhere in it) or turns
    Latet's plugin on, whoever wrote it. None where there is none, or where it cannot be read."""
    read = tomllib.loads if isinstance(agent, Codex) else jsonc.loads
    files = [agent.settings_path() if isinstance(agent, ClaudeCode) else agent.config_path()]
    if isinstance(agent, Codex):  # its profiles too
        files = [files[0].parent / name for name in codex_texts(files[0].parent)]
    server = None
    with contextlib.suppress(Exception):  # a connection that cannot be read names no address
        server = wrappers.server_base()
    port = load_config().port

    def leads(value: Any) -> bool:
        if isinstance(value, dict):
            return bool(value.get("latet@latet")) or any(map(leads, value.values()))
        if isinstance(value, list):
            return any(map(leads, value))
        return isinstance(value, str) and is_latet(value, port, server)

    for file in files:
        with contextlib.suppress(OSError, ValueError):
            if leads(read(file.read_text("utf-8"))):
                return file
    return None


# Agents Latet protects when they are started with its command, which it never edits for good.
WRAPPED = {"gemini": GeminiCli()}
