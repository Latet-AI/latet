"""Install and maintenance commands: global-install and global-uninstall, doctor, agents, service, ner,
reload, upgrade."""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, NoReturn, TypeGuard

import typer

from latet import sudo
from latet.cli.as_root import refuse_as_root
from latet.cli.main import app

if TYPE_CHECKING:
    from latet.config import AutoModeReview, Config, Profile
    from latet.integrations.agents import ClaudeCode, Codex, OpenCode
    from latet.integrations.base import Record
    from latet.releases import Folders, Release
    from latet.server.connection import _PreparedConnection
    from latet.service.daemon import Status
    from latet.storage.upgrade_copies import Copy

agents_app = typer.Typer(help="Configure agents to go through Latet (global mode).", no_args_is_help=True)
service_app = typer.Typer(help="Start Latet at login.", no_args_is_help=True)
ner_app = typer.Typer(help="Optional local detection of names and addresses.", no_args_is_help=True)
app.add_typer(agents_app, name="agents")
app.add_typer(service_app, name="service")
app.add_typer(ner_app, name="ner")

_SYMBOLS = {"ok": ("OK  ", "green"), "warn": ("WARN", "yellow"), "fail": ("FAIL", "red")}
_AGENTS_PRINT = "`docker exec latet latet agents print` shows how to point your agents at it."


def settings_here(group: str, command: str | None = None) -> None:
    """Connected settings live in the person's server space; only the explicit file/schema/send exceptions run here."""
    from latet.server.connection import _prepare_connection

    prepared = _prepare_connection()
    if (group, command) in (("rules", "test"), ("config", "schema"), ("identity", "send")):
        return
    if prepared.connection is not None:
        typer.secho(
            f"This computer uses {prepared.connection.url}: change these settings with `latet dashboard`.",
            fg="red",
            err=True,
        )
        raise typer.Exit(2)


def _yourself(command: str, why: str = "takes protection away from your agents") -> None:
    """Refuse a command that takes protection away when an agent runs it: you run it yourself. ``why``: what the
    command does that is yours to decide."""
    from latet.cli.agent import agent_name

    agent = agent_name()
    if agent is not None:
        typer.secho(
            f"`{command}` {why}: run it yourself, in a terminal of your own (it was run by {agent}).",
            fg="red",
            err=True,
        )
        raise typer.Exit(2)


def _records_trusted() -> None:
    """Refuse unavailable history before any configuration, plugin or service side effect, even disconnected."""
    from latet.integrations.base import RecordsUnavailable, records_preflight

    try:
        records_preflight(write=True)
    except RecordsUnavailable as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(1) from None


def _host_only(what: str, then: str | None = _AGENTS_PRINT) -> None:
    """Commands that run on this machine, on its agents, services or browser: not from inside the container.
    ``then``: what to do instead, as a line (None: nothing to add)."""
    from latet.config import in_container

    if in_container():
        typer.secho(f"{what} runs on your computer, not in the container.", fg="red", err=True)
        if then:
            typer.echo(then, err=True)
        raise typer.Exit(2)


def _reload_daemon() -> bool:
    """Ask a running daemon to rebuild its rules (new model, edited config file). One that refuses says why."""
    answer = _reload_answer()
    if answer is not None and "error" in answer:
        say_refusal(answer)
        return False
    return answer is not None


def _admin(method: str, path: str, body: dict | None = None, timeout: float = 60) -> dict | None:
    """The running daemon's answer to one of the CLI's own calls (None: it did not answer; what has the port in its
    place is said)."""
    from latet.service import daemon

    try:
        return daemon.call(method, path, None if method == "GET" else body or {}, timeout=timeout)
    except daemon.CallError as exc:
        if exc.status is None:
            if (current := daemon.status()).another:
                taken = f"127.0.0.1:{current.port} is {current.reason or 'in use by another program'}"
                typer.secho(f"{taken}.", fg="yellow", err=True)
            return None
        refused = {"error": exc.answer.get("error") or f"HTTP {exc.status}", "status": exc.status}
        reason = exc.answer.get("reason")
        if isinstance(reason, str) and re.fullmatch(r"[a-z_]{1,64}", reason):  # a code, never words to print
            refused["reason"] = reason
        floor = exc.answer.get("floor")
        if exc.status == 409 and _floor_reasons(floor):  # a change below what the company set: the settings it names
            refused["floor"] = floor
        return refused


# What a refusal below the company's floor names at most: its reasons, each a setting in a few words.
_FLOOR_REASONS = 64
_FLOOR_REASON_CHARS = 200


def _floor_reasons(floor: Any) -> TypeGuard[list[str]]:
    """Whether ``floor`` is what a refusal below the company's floor names: a few short reasons (a setting each)."""
    return (
        isinstance(floor, list)
        and 0 < len(floor) <= _FLOOR_REASONS
        and all(isinstance(reason, str) and 0 < len(reason) <= _FLOOR_REASON_CHARS for reason in floor)
    )


def refuse(reasons: list[str]) -> NoReturn:
    """A change below what the company set: said, escaped (the daemon's words, which a terminal must not act on), and
    exit code 2 (nothing waits for approval)."""
    from latet.floor import refusal
    from latet.server.client import printable

    typer.secho(refusal([printable(reason) for reason in reasons]) + ".", fg="red", err=True)
    raise typer.Exit(2)


def _reloaded() -> dict | None:
    """The running daemon's answer to a reload, as it gave it (None: it did not answer, it is not running). One that
    refused the reload holds ``error``, why in words that hold no value (``_refusal``), and nothing else. One below
    what the company set is said and exits 2 (``refuse``)."""
    answer = _admin("POST", "/_latet/admin/reload")
    if answer is not None and "error" in answer:
        floor = answer.get("floor")
        if answer.get("status") == 409 and _floor_reasons(floor):
            refuse(floor)  # below what the company set: refused by the daemon, nothing waits
        return {"error": _refusal(answer)}
    return answer


# A reload refused because config.reviewed.json could not be written (``settings_unrecorded``), in the CLI's own words.
_UNRECORDED = (
    "Latet could not write config.reviewed.json, where it keeps the settings you approved (another program, such as an "
    "antivirus or OneDrive, may be holding it): nothing applied; reload again in a moment"
)


def _roots_failure(answer: dict) -> str | None:
    """Whose the daemon is that failed at a change, where it is root's (``daemon.whose``): in a folder that is the
    person's again it cannot record one, whatever else its words suppose."""
    from latet.service import daemon

    status = answer.get("status")
    return daemon.whose(daemon.status()) if isinstance(status, int) and status >= 500 else None


def _refusal(answer: dict) -> str:
    """Why the daemon refused a reload, as the CLI says it, which an agent that ran the command reads and sends on: the
    daemon's own words for settings it cannot read (400), which name places and never what the file holds; for any
    other refusal its status alone, since those words are not the reload's own and could hold anything (another program
    may answer on the port)."""
    status, words = answer.get("status"), answer.get("error")
    if status == 400 and isinstance(words, str) and words.startswith("cannot read the configuration: "):
        return words
    if status == 401:
        return "it is another data directory's daemon (it did not take this one's token)"
    if status == 503 and answer.get("reason") == "repositories_unchecked":  # the CLI's own words, never the answer's
        return (
            "the repositories Latet has seen could not all be read now (a share that does not answer, a refused "
            "permission), and the change could lower their protection: nothing applied; reload again once they can "
            "be read"
        )
    if (whose := _roots_failure(answer)) is not None:
        return f"nothing applied, as {whose}"
    if status == 503 and answer.get("reason") == "settings_unrecorded":  # the CLI's own words, never the answer's
        return _UNRECORDED
    if isinstance(status, int) and status >= 500:
        return f"it answered {status}: its daemon.log says where it failed"
    return f"it answered {status}" if isinstance(status, int) else "it answered with an error"


def say_refusal(answer: dict) -> None:
    """A reload the daemon refused (``_reloaded``), said as such: it is running, and applied nothing."""
    typer.secho(f"The daemon did not reload: {answer['error']}.", fg="red", err=True)


def say_notices(answer: dict) -> None:
    """What the daemon's load of config.yaml left out (an allow pattern RE2 cannot compile), each by its place."""
    from latet.config import config_path

    for notice in answer.get("notices") or []:
        typer.secho(f"{config_path().name}: {notice}.", fg="yellow")


def _reload_answer() -> dict | None:
    """The running daemon's answer to a reload (None: it did not answer). A change that lowers
    protection does not apply at once: at your own terminal you are asked; otherwise it waits for you
    in the dashboard. ``applied`` says whether it applied. A reload the daemon refused holds ``error``
    (``_reloaded``): nothing applied."""
    answer = _reloaded()
    if answer is None or "error" in answer:
        return answer
    say_notices(answer)
    pending = answer.get("pending")
    if pending:
        answer["applied"] = settle_change(pending)
    return answer


def settle_change(pending: dict) -> bool:
    """Ask you about a change that lowers protection (at your own terminal), or say it waits for you
    in the dashboard. True when it applied."""
    from latet.cli.agent import at_your_terminal
    from latet.gateway.approvals import lowered_lines, waiting_lines

    header, *reasons = lowered_lines(pending)
    typer.secho(header, fg="yellow")
    for reason in reasons:
        typer.echo(reason)
    if at_your_terminal():
        approve = typer.confirm("Apply it?", default=False)
        answer = _admin(
            "POST", f"/_latet/admin/changes/{pending['id']}", {"action": "approve" if approve else "reject"}
        )
        if answer is None or "error" in answer:
            why = _roots_failure(answer or {}) or (answer or {}).get("error", "the daemon did not answer")
            typer.secho(f"Not applied: {why}.", fg="red")
            return False
        if not approve:
            typer.echo("Not applied: config.yaml is as it was.")
        return approve
    for line in waiting_lines(pending):
        typer.echo(line)
    return False


def wait_for_change(change_id: str, timeout: float = 600) -> str | None:
    """How a change that waits for you ended: approved, rejected, stale, superseded; None: no answer."""
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        answer = _admin("GET", f"/_latet/admin/changes/{change_id}", timeout=10)
        if answer is not None and not answer.get("waiting", True):
            return answer.get("state")
        time.sleep(2)
    return None


def print_recognizer_problems(problems: list[dict]) -> None:
    for problem in problems:
        for error in problem.get("errors", []):
            typer.secho(f"  recognizer {problem['name']} turned off: {error}", fg="red")
        for warning in problem.get("warnings", []):
            typer.secho(f"  recognizer {problem['name']}: {warning}", fg="yellow")


@app.command()
def reload() -> None:
    """Apply the configuration file to the running daemon, without a restart."""
    settings_here("reload")
    answer = _reload_answer()
    if answer is None:
        typer.secho("The daemon is not running (or did not answer): `latet start`.", fg="yellow")
        raise typer.Exit(1)
    if "error" in answer:
        say_refusal(answer)
        raise typer.Exit(1)
    if not answer.get("applied", True):
        raise typer.Exit(3)
    typer.echo("Rules reloaded.")
    if answer.get("recognizers"):
        print_recognizer_problems(answer["recognizers"])
        typer.echo("`latet rules test` explains each one.")


def _install_ner(yes: bool) -> bool:
    from latet.config import data_dir
    from latet.engine.detectors import ner
    from latet.models import ModelError, install

    if not ner.runtime_available():
        typer.echo("Local name detection needs the `ner` extra (ONNX Runtime and a tokenizer), which this Latet")
        typer.echo("was installed without. `latet upgrade` installs the latest release with it.")
        return False
    spec = ner.MODEL
    typer.echo(f"Model: {spec.repo} ({spec.license} license, {spec.homepage})")
    typer.echo(f"Download: {spec.size / 1e6:.0f} MB from huggingface.co, once; it then runs on this machine only.")
    if not yes and not typer.confirm("Download it now?", default=True):
        return False
    with typer.progressbar(length=spec.size, label="Downloading") as bar:
        seen = [0]

        def advance(done: int, _total: int) -> None:
            bar.update(done - seen[0])
            seen[0] = done

        try:
            install(data_dir(), progress=advance)
        except (ModelError, OSError) as exc:
            typer.secho(f"Download failed: {exc}", fg="red", err=True)
            return False
    typer.echo("Installed and verified.")
    if _reload_daemon():
        typer.echo("The running daemon now detects names and addresses.")
    return True


@ner_app.command("install")
def ner_install(
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask before downloading.")] = False,
) -> None:
    """Download the local name and address model (once; it then works offline)."""
    if not _install_ner(yes):
        raise typer.Exit(1)


@ner_app.command("status")
def ner_status() -> None:
    """Show whether local name detection is available and in use."""
    from latet.config import data_dir, load_config
    from latet.engine.detectors import ner

    config = load_config()
    runtime = ner.runtime_available()
    installed = ner.is_installed(data_dir())
    typer.echo(f"runtime (the `ner` extra): {'installed' if runtime else 'missing'}")
    typer.echo(f"model: {'installed' if installed else 'not downloaded'} ({ner.model_dir(data_dir())})")
    active = runtime and installed and config.ner == "auto" and config.profile.value != "secrets"
    where = "everywhere" if config.profile.value == "max" else "in your prompts and attachments"
    state = f"yes, {where}" if active else "no"
    typer.echo(f"in use: {state} (setting `ner: {config.ner}`, profile {config.profile.value})")


@ner_app.command("remove")
def ner_remove() -> None:
    """Delete the downloaded model."""
    from latet.config import data_dir
    from latet.models import remove

    typer.echo("Model removed." if remove(data_dir()) else "No model to remove.")
    _reload_daemon()


@app.command()
def doctor() -> None:
    """Check the daemon, the plugin bridge, masking and the agent integrations."""
    from latet.doctor.checks import run_all

    worst = "ok"
    for check in run_all():
        label, color = _SYMBOLS[check.status]
        typer.secho(f"[{label}] ", fg=color, nl=False)
        typer.echo(f"{check.title}: {check.detail}")
        if check.status == "fail" or (check.status == "warn" and worst == "ok"):
            worst = check.status
    raise typer.Exit(1 if worst == "fail" else 0)


def _targets(names: list[str] | None) -> list:
    from latet.integrations.agents import ALL

    if not names or names == ["all"]:
        return [a for a in ALL.values() if a.detect().installed]
    unknown = [n for n in names if n not in ALL]
    if unknown:
        raise typer.BadParameter(f"unknown agent(s): {', '.join(unknown)} (choose from {', '.join(ALL)})")
    return [ALL[n] for n in names]


@agents_app.command("status")
def agents_status() -> None:
    """Show which agents are installed and whether they go through Latet."""
    from latet.config import load_config
    from latet.integrations.agents import ALL, ClaudeCode, Codex

    for agent in ALL.values():
        info = agent.detect()
        state = agent.status() if info.installed else "not installed"
        typer.echo(f"{info.name:12s} {info.version or '':28s} {state}")
        if info.installed and isinstance(agent, (ClaudeCode, Codex)):
            route = agent.route(load_config())
            typer.echo(f"{'':12s} route: {route.problem or route.summary}")
        for note in info.notes:
            typer.echo(f"{'':12s} note: {note}")


@agents_app.command("apply")
def agents_apply(
    names: Annotated[list[str] | None, typer.Argument(help="claude, codex, opencode (default: all installed).")] = None,
    keep_classifier_context: Annotated[
        bool, typer.Option(help="Claude Code: keep auto mode's server-side review (sends paths and OS user).")
    ] = False,
) -> None:
    """Route the agents through Latet (backed up, revertible with `agents revert`).

    Each agent is set up on its own: one that fails is said with the reason, the others are applied, and
    the command then exits with code 1.
    """
    from latet.integrations.agents import ClaudeOptions

    _host_only("`agents apply`")
    _records_trusted()
    options = ClaudeOptions(disable_classifier_context=not keep_classifier_context)

    def failed(no: NotApplied) -> None:  # what it wrote before is recorded, for the undo
        undo = f"`latet agents revert {no.agent.id}` undoes what it changed."
        typer.secho(f"{no.agent.name}: not applied ({no.why}); {undo}{no.back}", fg="red", err=True)

    _, not_applied = apply_agents(
        _targets(names),
        lambda claude: claude.apply(options),
        said=lambda agent: typer.echo(f"{agent.name}: applied"),
        failed=failed,
    )
    if not_applied:
        raise typer.Exit(1)


@dataclass(frozen=True, slots=True)
class NotApplied:
    """An agent that could not be applied: why, and the sentence that gives back what an earlier `sudo` left in its way
    ("" where nothing was)."""

    agent: Any
    why: str
    back: str = ""


def apply_agents(
    agents: Iterable[Any],
    claude: Callable[[ClaudeCode], Record],
    *,
    said: Callable[[Any], None],
    failed: Callable[[NotApplied], None],
    left: bool = True,
) -> tuple[list[Any], list[NotApplied]]:
    """Each agent applied for good on its own (``claude``: Claude Code, with its options) and said with ``said``, then
    with what it has to say itself. One Latet cannot stand in front of is left as it is, and said (``left`` False: that
    is a failure too). One that fails for whatever reason is said with ``failed``, and the others go on. The agents
    applied, and those that failed."""
    from latet.integrations.agents import ClaudeCode, RouteProblem

    done: list[Any] = []
    not_applied: list[NotApplied] = []
    for agent in agents:
        record = None
        try:
            if isinstance(agent, ClaudeCode):
                record = claude(agent)
            else:
                agent.apply()
        except Exception as exc:
            if left and isinstance(exc, RouteProblem):
                typer.secho(f"{agent.name}: left as it is ({exc})", fg="yellow")
                continue
            not_applied.append(_not_applied(agent, exc))
            failed(not_applied[-1])
            continue
        said(agent)
        if record is not None:
            _warn_surrogate(record.data)
        say_applied(agent)
        done.append(agent)
    return done, not_applied


def _not_applied(agent: Any, exc: Exception) -> NotApplied:
    """Why ``agent`` could not be applied: the words of Latet's own refusals; the type of any other error, with the file
    it names."""
    from latet.integrations.agents import PluginRefused, RouteProblem, SettingsUnread
    from latet.integrations.base import RecordsUnavailable
    from latet.logline import described
    from latet.server.connection import NotConnected

    if isinstance(exc, NotConnected):
        return NotApplied(agent, exc.message)
    if isinstance(exc, RouteProblem | PluginRefused | SettingsUnread | RecordsUnavailable):
        return NotApplied(agent, str(exc))
    if not isinstance(exc, OSError) or not exc.filename:
        return NotApplied(agent, described(exc))
    back = sudo.left_by_root(Path(str(exc.filename)))
    return NotApplied(agent, f"{described(exc)}: {_file_written(str(exc.filename))}", f" {back}." if back else "")


def _file_written(name: str) -> str:
    """The file an error names, or for ``write_atomic``'s temporary file (``.<name>.<pid>.tmp``, gone once the write
    failed) the file it was to become."""
    path = Path(name)
    temporary = re.fullmatch(r"\.(.+)\.\d+\.tmp", path.name)
    return str(path.with_name(temporary[1])) if temporary else name


def say_applied(agent: Any) -> None:
    """What an agent just applied for good has to say, a line each: on a computer connected to a Latet server, where
    this computer's token or the space's address now is (or why not), and why the agent will not reach a server whose
    self-signed certificate it reads from nowhere."""
    from latet import wrappers

    for line in getattr(agent, "said", []):
        typer.secho(f"  {line}", fg="yellow")
    if (why := wrappers.untrusting(agent.id, for_good=True)) is not None:
        typer.secho(f"  {why}.", fg="yellow")


def _warn_surrogate(applied: dict) -> None:
    """``auto_mode_review.user_name: surrogate`` needs the daemon to tell the surrogate (on a computer connected to a
    Latet server, the space's settings decide)."""
    from latet import wrappers
    from latet.config import load_config

    if wrappers.connected() is not None:
        return
    if load_config().auto_mode_review.user_name == "surrogate" and not applied.get("user_name_surrogate"):
        typer.secho(
            "  Claude Code keeps your real user name: the daemon did not give its surrogate. "
            "Run `latet start`, then `latet agents apply claude`.",
            fg="yellow",
        )


def _parse_review(value: str) -> AutoModeReview:
    """``--auto-mode-review``: `block`, `allow-identity`, or the details to let through, such as
    `user_name,paths` (`user_name=surrogate` for the surrogate user name)."""
    from pydantic import ValidationError

    from latet.config import REVIEW_DETAILS, AutoModeReview

    hint = (
        f"block, allow-identity, or details to allow among {', '.join(REVIEW_DETAILS)} "
        "(comma-separated; user_name=surrogate for a surrogate user name)"
    )
    value = value.strip()
    if value in ("block", "allow-identity"):
        return AutoModeReview.model_validate(value)
    choices: dict[str, str] = {}
    for item in value.split(","):
        name, _, choice = item.strip().partition("=")
        name = name.strip().replace("-", "_")
        if name not in REVIEW_DETAILS:
            raise typer.BadParameter(hint, param_hint="--auto-mode-review")
        choices[name] = choice.strip() or "allow"
    try:
        return AutoModeReview.model_validate(choices)
    except ValidationError:
        raise typer.BadParameter(hint, param_hint="--auto-mode-review") from None


class NotAllApplied(Exception):
    """Agents ``refresh_applied`` could not apply again, each said already with its own words: their names, and those
    of the agents it did apply again."""

    def __init__(self, names: list[str], done: list[str]) -> None:
        super().__init__(", ".join(names))
        self.names, self.done = names, done


def refresh_applied(skip: set[str] | None = None) -> list[str]:
    """Apply again what is applied, with the same choices (a new port, a new plugin version, a connection to a Latet
    server), each agent on its own: one whose route Latet can no longer stand in front of is left as it is, one that
    fails (its own tool gone, a connection's folder or helper binding refused) is said with the words of its refusal,
    and the others go on (R8). What each has to say (where this computer's token now is, ...) is said. Raises
    NotAllApplied, once every agent was tried, when one failed."""

    def failed(no: NotApplied) -> None:
        again = f"`latet agents apply {no.agent.id}`{'.' if no.back else ''}{no.back}"
        typer.secho(f"{no.agent.name}: not applied again ({no.why}): {again}", fg="yellow")

    done, not_applied = apply_agents(_applied_before(skip), _as_before, said=lambda agent: None, failed=failed)
    names = [agent.name for agent in done]
    if not_applied:
        raise NotAllApplied([no.agent.name for no in not_applied], names)
    return names


def _applied_before(skip: set[str] | None) -> list[Any]:
    """The agents Latet's records say are applied, but those of ``skip``."""
    from latet.integrations.agents import ALL
    from latet.integrations.base import load_records

    return [ALL[each] for each in load_records() if each in ALL and each not in (skip or set())]


def _as_before(claude: ClaudeCode) -> Record:
    return claude.apply(claude.applied_options())


def refreshed(said: str, skip: set[str] | None = None) -> bool:
    """What is applied, applied again (``refresh_applied``), each agent said with ``said``; one that failed is said in
    its own words there, and here with what applies it. Whether all were."""
    failed: list[str] = []
    try:
        names = refresh_applied(skip=skip)
    except NotAllApplied as exc:
        names, failed = exc.done, exc.names
    for name in names:
        typer.echo(f"{name}: {said}")
    if failed:
        typer.secho(f"Not applied again: {', '.join(failed)}. `latet agents apply` applies them.", fg="yellow")
    return not failed


@agents_app.command("refresh", hidden=True)
def agents_refresh() -> None:
    """Apply again what is applied, with the same choices (after an upgrade: the new plugin)."""
    if not refreshed("refreshed"):
        raise typer.Exit(1)


@agents_app.command("revert")
def agents_revert(
    names: Annotated[list[str] | None, typer.Argument(help="claude, codex, opencode (default: all).")] = None,
) -> None:
    """Undo what `agents apply` changed (byte for byte when the files were not edited since).

    An agent that could not be undone, or whose settings still lead to Latet with no record here that Latet
    changed them, is named with its file, which is left as it is, and the command exits 1.
    """
    _yourself("latet agents revert")
    _records_trusted()
    from latet.integrations.agents import ALL

    if not _undo([ALL[n] for n in names] if names else list(ALL.values())):
        raise typer.Exit(1)


def _undo(agents: Iterable[Any]) -> bool:
    """Each of ``agents`` undone, and said. Whether none is left going through Latet: False where one could not be
    undone (``_undone``), or where its settings lead to Latet with no record of it here (merged by hand for a
    container, or written with another data folder). That is looked at last: it needs config.yaml, which the undo does
    not, and raises ``ConfigError`` where that cannot be read."""
    from latet.config import data_dir
    from latet.integrations.agents import still_led
    from latet.integrations.base import load_records

    recorded, every = set(load_records()), True
    unrecorded: list[tuple[Any, str]] = []
    for agent in agents:
        outcome = _undone(agent)
        if outcome is None:
            every = False
        elif agent.id in recorded:
            typer.echo(f"{agent.name}: {outcome}")
        else:
            unrecorded.append((agent, outcome))
    for agent, outcome in unrecorded:
        if (file := still_led(agent)) is not None:
            every = False
            outcome = (
                f"its settings still lead to Latet, in {file}, and {data_dir()} has no record that Latet changed them: "
                "take Latet out of that file by hand"
            )
        typer.echo(f"{agent.name}: {outcome}")
    return every


def _undone(agent: Any) -> str | None:
    """What undoing ``agent`` did. None, once it is said, where it failed: a settings file that cannot be read stays as
    it is (Claude Code's with Latet's plugin), and the same undo takes Latet out once the file is corrected."""
    from latet.integrations.agents import SettingsUnread

    try:
        return agent.revert()
    except Exception as exc:
        no, again = _not_applied(agent, exc), f"`latet agents revert {agent.id}`"
        then = (
            f"; {again} then undoes it"
            if isinstance(exc, SettingsUnread)
            else f": once that is corrected, {again} undoes it"
        )
        typer.secho(f"{agent.name}: not undone ({no.why}){then}{'.' if no.back else ''}{no.back}", fg="red", err=True)
        return None


@service_app.command("install")
def service_install() -> None:
    """Start Latet automatically at login (no administrator rights needed)."""
    from latet.service import autostart

    _host_only("`service install`")

    try:
        installed = autostart.install()
    except autostart.NotInstalled as problem:
        typer.secho(f"{problem}.", fg="red", err=True)
        raise typer.Exit(1) from None
    typer.echo(f"installed: {installed.where}")
    if installed.note:
        typer.echo(installed.note)


@service_app.command("uninstall")
def service_uninstall() -> None:
    """Stop starting Latet at login."""
    _yourself("latet service uninstall")
    from latet.service import autostart

    typer.echo(autostart.uninstall())


@app.command("global-uninstall")
def global_uninstall() -> None:
    """Take Latet out of your agents for good: what `latet global-install` did, undone.

    Every agent's settings go back as they were, byte for byte; Latet no longer starts at login;
    the daemon stops. Your rules stay in config.yaml, for `latet claude` and the others.

    An agent whose settings still lead to Latet, with no record here that Latet changed them, is named with its
    file, which is left as it is, and the command exits 1.

    The command also exits 1 when a settings file that Latet changed can no longer be read: Claude Code's
    settings.json or OpenCode's opencode.json that is not valid JSON, a config.toml of Codex's that is not valid
    TOML. It names the file, leaves it as it is (with Latet's plugin, for Claude Code), and undoes the rest. Once
    you have corrected the file, `latet agents revert` takes Latet out of it. Where Latet's own config.yaml cannot
    be read, the agents are undone all the same, and the daemon, whose port is in that file, is not stopped. A
    daemon that was asked to stop and has not ended is another reason to exit 1.
    """
    from latet.cli.main import stopped
    from latet.config import ConfigError, load_config
    from latet.integrations.agents import ALL
    from latet.service import autostart

    _yourself("latet global-uninstall")
    _records_trusted()
    every, unread, ended = False, None, True
    try:
        every = _undo(ALL.values())
        load_config()  # the daemon's port
    except ConfigError as exc:  # said at the end: the rest does without it
        unread = exc
    typer.echo(f"autostart: {autostart.uninstall()}")
    if unread is not None:
        typer.echo("daemon: not stopped, as its port is in config.yaml")
    else:
        said, ended = stopped()
        typer.echo(f"daemon: {said}")
    _offer_to_unreserve()
    if unread is not None:
        raise unread
    if not (every and ended):
        raise typer.Exit(1)


def _offer_to_unreserve() -> None:
    """The ports Latet reserved on Windows, taken away on a yes (one administrator's confirmation): all else of the
    uninstall is done by now, so a no, a declined dialog or an error leaves it done."""
    from latet.service import reservation

    try:
        found = reservation.read_record()
    except reservation.RecordUnreadable as exc:  # what Windows holds of Latet's is not known: netsh shows it
        reserve.unreadable_record(exc, failed=False)
        return
    if not found:
        return
    named, them = reserve._named(found)
    if not reserve._console() or not typer.confirm(
        f"Latet reserved {named} on this computer. Take {them} away too? "
        "Windows asks for an administrator's confirmation once.",
        default=True,
    ):
        typer.echo(f"Still reserved: {named}. To take {them} away later: `latet reserve-port --remove`.")
        return
    reserve._remove(uninstalling=True)


@app.command()
def upgrade(
    to: Annotated[
        str | None, typer.Option("--to", metavar="VERSION", help="Install this release (0.9.9) instead of the latest.")
    ] = None,
) -> None:
    """Install the latest release of Latet from GitHub, with local name detection and the text in images.

    First it stops the daemon. Once the daemon has ended, it copies what a new version may migrate, your vault,
    history and settings, into a folder of Latet's data folder (`backups/before-<version>-<time>`; the three
    newest copies are kept): a copy that cannot be made stops the upgrade with nothing changed, the daemon
    started again. After the install it starts the daemon again. On Windows,
    which replaces no file of a program that runs, it installs the release in a window of its own once the
    command has ended. Where name detection and the text in images cannot be installed, a Latet that has
    neither is installed without them; one that has them is left as it was. The other extras this Latet was
    installed with stay (a server's `server`), as uv's record of that install names them. A Latet uv installed
    in folders other than the ones it installs in now (a server's, with UV_TOOL_DIR) is left as it is: the
    command stops before anything changes and says the command to run instead.

    With sudo it upgrades only a Latet root installed for the whole computer. It stops your daemon first, and leaves
    the rest of what is yours to you: it takes no copy, sets up no agent and starts no daemon.

    With --to it installs that release instead; an older one only when you run it yourself, never an agent.
    Going back to a version a copy was taken under, it offers to put that copy back, and says how many values
    the vault has learnt since, which would be lost. At the version installed it takes no copy.
    """
    _host_only("`upgrade` (pull the new image instead)")
    with_sudo = sudo.in_a_persons_home()
    if with_sudo and not sudo.installed_for_everyone():
        refuse_as_root("latet upgrade")
    import latet
    from latet import releases
    from latet.engine.detectors import ner
    from latet.service import daemon
    from latet.vision import models

    if to is not None and releases.older(to, latet.__version__):
        # An older Latet lacks the fixes of the releases after it: yours to choose, never an agent's.
        _yourself("latet upgrade --to", "installs an older Latet, which can take protection away from your agents")
    uv = shutil.which("uv")
    if uv is None:
        typer.secho("uv not found: upgrade with your installer, then run `latet agents apply`.", fg="yellow")
        raise typer.Exit(1)
    # uv takes away every extra the new requirement does not name: it names those this Latet was installed with (a
    # server's `server`), and, installed without name detection and the text in images, Latet would lose what it has.
    keep = releases.installed_extras()
    had = not keep.isdisjoint(releases.EXTRAS) or ner.runtime_available() or models.runtime_available()
    uvs_home = sudo.leave_the_home if with_sudo else contextlib.nullcontext
    with uvs_home():
        there = _installed_elsewhere(uv)  # uv would install a second Latet in its own folder, and leave this one
    try:
        release = releases.latest() if to is None else releases.tagged(to)
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--to") from None
    except releases.ReleaseError as exc:
        what = "the latest release" if to is None else f"the release {to}"
        typer.secho(f"Could not look up {what}: {exc}.", fg="red")
        if there is not None:
            typer.echo(f"The releases and their wheels are at {releases.PAGE}.")
            _upgrade_there(*there, releases.named(keep, "<the release's wheel>"))
        source = releases.named(keep | set(releases.EXTRAS), "<its wheel>")
        typer.echo(
            f"Nothing changed. The releases are at {releases.PAGE}: to install one by hand, run the installer with "
            f'LATET_SOURCE set to "{source}" (see Troubleshooting, The latest release cannot be looked up).'
        )
        raise typer.Exit(1) from None
    if there is not None:
        _upgrade_there(*there, releases.named(keep, release.wheel))
    typer.echo(f"Latet {release.version}, from {release.wheel}")
    back = _copy_to_put_back(release.version) if to is not None and not with_sudo else None
    aside = None  # the files as they were, where a copy was put back in their place
    if with_sudo:
        typer.echo(
            "With sudo this takes no copy of your vault, history and settings: to have one, stop it now (Ctrl+C) and "
            "run `latet backup` as yourself first."
        )
    if back is not None:
        aside = _put_back(back, release.version)
    else:
        # The copy once nothing writes the files, and only then: a daemon that does not end leaves none behind, which
        # each try would add, pushing out one that leads back. At the version installed nothing is migrated, and a
        # copy would push out one too. One that cannot be made, or is interrupted (Ctrl+C), stops here, the daemon
        # running again.
        was = daemon.status()
        ran = daemon.there(was)
        if not daemon.stop_and_wait(was):
            typer.secho("The daemon did not stop: nothing installed. Try again.", fg="red")
            raise typer.Exit(1)
        if release.version != latet.__version__ and not with_sudo:
            try:
                _copy_before(release.version)
            except BaseException:
                if ran:
                    _start_again()
                raise
    if _running_files_stay():
        _upgrade_in_a_window(uv, release, had, keep)
        return
    install = [uv, "tool", "install", "--upgrade", "--python", releases.PYTHONS]
    with uvs_home():
        done = subprocess.run([*install, release.requirement(keep=keep)], check=False)  # noqa: S603
    off = False  # installed without name detection and the text in images
    if done.returncode != 0 and not had:
        typer.secho(
            "Name detection and the text in images cannot be installed here: installing Latet without them.",
            fg="yellow",
        )
        with uvs_home():
            done = subprocess.run([*install, release.requirement(extras=False, keep=keep)], check=False)  # noqa: S603
        off = True
    if done.returncode != 0:
        if not with_sudo:
            _start_again()
        if had:
            typer.secho(
                "The upgrade failed: uv could not install it with name detection and the text in images, which "
                "this Latet has. Latet is as it was.",
                fg="red",
            )
        else:
            typer.secho("The upgrade failed: Latet is as it was.", fg="red")
        if with_sudo:
            typer.echo("Your daemon is stopped: as yourself, without sudo, run `latet start`.")
        if aside is not None:
            typer.echo(f"The copy's vault, history and settings are in place; yours as they were are in {aside.folder}")
        raise typer.Exit(1)
    # The new version re-applies the integrations (the new plugin, the same choices): this process
    # still runs the old code.
    if not with_sudo:
        new = shutil.which("latet")
        if new is not None:
            subprocess.run([new, "agents", "refresh"], check=False)  # noqa: S603
            subprocess.run([new, "start"], check=False)  # noqa: S603
        else:
            daemon.start()
    typer.echo(f"Latet {release.version} installed.")
    if with_sudo:
        typer.echo(
            "As yourself, without sudo, run `latet agents refresh` and `latet start`. Anyone else who uses Latet on "
            "this computer runs `latet stop` first, then the same."
        )
    if off:
        typer.secho(
            "Off: name detection and the text in images, which uv could not install here. `latet upgrade` tries again.",
            fg="yellow",
        )


def _start_again() -> None:
    """The daemon an upgrade stopped started again, the upgrade stopping with nothing installed; said when it does not
    come back, as the agents' requests then fail until it runs."""
    from latet.service import daemon

    current = daemon.start()
    if not current.running:
        settled = f"{current.said}. Once that is settled, " if current.said else ""
        typer.secho(f"The daemon did not start again: {settled}run `latet start`.", fg="yellow")


def _amount(size: int) -> str:
    """A size as a person reads it: 18 KB, 412 MB, 3.1 GB."""
    for unit, scale in (("GB", 1024**3), ("MB", 1024**2)):
        if size >= scale:
            return f"{size / scale:.1f} {unit}" if size < 10 * scale else f"{size // scale} {unit}"
    return f"{max(1, size // 1024)} KB"


def _copy_before(installing: str, spare: Copy | None = None) -> Copy | None:
    """The copy of what ``installing`` may migrate (``storage.upgrade_copies``), said in one line; None when there is
    nothing to copy yet. The older copies go once it is whole, so that three at most are kept with it (``spare``, the
    copy being put back, among them). One with no room for it on the disk beside the copies there, with room for the
    install, or that cannot be made stops the upgrade: nothing has changed then, no copy deleted."""
    import sqlite3

    import latet
    from latet.config import config_path, data_dir
    from latet.logline import described
    from latet.storage import upgrade_copies

    data, config = data_dir(), config_path()
    keep = upgrade_copies.KEEP if spare is None else upgrade_copies.KEEP - 1
    try:
        with upgrade_copies.locked(data):  # one at a time with the daemon's work on the copies
            needed, free = upgrade_copies.room(data, config)
            if free < needed:
                typer.secho(
                    f"No room for a copy of your vault, history and settings before the upgrade: it needs "
                    f"{_amount(needed)} free on that disk, with room for the install, and has {_amount(free)}: "
                    f"nothing changed. Make room, or delete older copies in {data / upgrade_copies.FOLDER}.",
                    fg="red",
                )
                raise typer.Exit(1)
            copy = upgrade_copies.take(data, config, latet.__version__, installing)
            with contextlib.suppress(OSError):  # one that cannot be deleted stays, beside the new one
                upgrade_copies.prune(data, keep, spare)
    except (OSError, sqlite3.Error, upgrade_copies.CopyError) as exc:
        why = str(exc) if isinstance(exc, upgrade_copies.CopyError | sqlite3.Error) else described(exc)
        typer.secho(
            f"Could not copy your vault, history and settings before the upgrade ({why}): nothing changed.", fg="red"
        )
        raise typer.Exit(1) from None
    if copy is not None:
        amount = _amount(upgrade_copies.size(copy))
        typer.echo(f"Your vault, history and settings as they are now ({amount}) are copied in {copy.folder}")
    return copy


def _values(count: int) -> str:
    return "1 value" if count == 1 else f"{count} values"


def _copy_to_put_back(version: str) -> Copy | None:
    """Going back to ``version`` (``--to``): the newest copy taken while it was installed, when you choose at a terminal
    of your own to put it back; None to keep your data as it is, the default."""
    import latet
    from latet.cli import agent
    from latet.config import data_dir
    from latet.storage import upgrade_copies

    if version == latet.__version__:
        return None
    data = data_dir()
    found = next((copy for copy in upgrade_copies.copies(data) if copy.installed == version), None)
    if found is None:
        return None
    lost = upgrade_copies.learnt_since(found, data)
    learnt = (
        f"the {_values(lost)} the vault has learnt since would be lost"
        if lost is not None
        else "the values the vault has learnt since cannot be counted (a vault cannot be read), and would be lost"
    )
    typer.echo(f"A copy was taken under Latet {version} on {found.created}, before {found.installing}: {found.folder}")
    typer.echo(
        f"Put back, its vault, history and settings take the place of yours: {learnt} (yours are copied first). "
        f"Kept, your data stays as it is: Latet {version} reads it where {latet.__version__} only added to it."
    )
    if not agent.at_your_terminal(strict=True):
        typer.echo(
            f"Your data stays as it is: a copy is put back only when you choose it at a terminal of your own "
            f"(`latet upgrade --to {version}` there)."
        )
        return None
    return found if typer.confirm("Put that copy back?", default=False) else None


def _put_back(copy: Copy, installing: str) -> Copy | None:
    """``copy`` put back before ``installing`` is installed: the daemon stopped, your files as they are now copied first
    (the upgrade's own copy, taken once nothing writes them, which it returns), then the copy's swapped in their place
    (``upgrade_copies.put_back``: on a failure yours go back, and what is in place is said). What fails starts the
    daemon again and stops the upgrade, nothing installed."""
    from latet.config import config_path, data_dir
    from latet.logline import described
    from latet.service import daemon
    from latet.storage import upgrade_copies

    was = daemon.status()
    ran = daemon.there(was)
    if not daemon.stop_and_wait(was):
        typer.secho("The daemon did not stop: nothing was put back, nothing installed. Try again.", fg="red")
        raise typer.Exit(1)
    try:
        aside = _copy_before(installing, spare=copy)
    except BaseException:  # interrupted (Ctrl+C) too
        if ran:
            _start_again()
        raise
    try:
        upgrade_copies.put_back(copy, data_dir(), config_path())
    except (OSError, upgrade_copies.CopyError) as exc:
        why = str(exc) if isinstance(exc, upgrade_copies.CopyError) else described(exc)
        where = f" A copy of your files as they were is in {aside.folder}." if aside is not None else ""
        typer.secho(f"The copy could not be put back ({why}): nothing installed.{where}", fg="red")
        if ran:
            _start_again()
        raise typer.Exit(1) from None
    typer.echo(f"Put back: the vault, history and settings of {copy.created}, from {copy.folder}")
    return aside


def _installed_elsewhere(uv: str) -> tuple[Folders, Path] | None:
    """The folders uv installed the Latet that runs in, and the tool folder uv installs in now, where the two differ
    (a server installed with UV_TOOL_DIR=/opt/latet/tools, as Server operations says): `latet upgrade` would install a
    second Latet in uv's folder and leave this one as it is. None where they are the same, where uv cannot say, or where
    uv did not install this Latet (pip's: uv installs a copy of its own, as Troubleshooting says)."""
    from latet import releases

    folders = releases.tool_folders()
    if folders is None:
        return None
    try:
        said = subprocess.run(  # noqa: S603
            [uv, "tool", "dir"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    lines = said.stdout.strip().splitlines() if said.returncode == 0 and said.stdout else []
    if not lines:
        return None
    tools = Path(lines[-1].strip())
    return None if _same_folder(folders.tools, tools) else (folders, tools)


def _same_folder(one: Path, other: Path) -> bool:
    try:
        return os.path.samefile(one, other)
    except OSError:  # one of them is not there
        return os.path.normcase(os.path.realpath(one)) == os.path.normcase(os.path.realpath(other))


def _install_command(folders: Folders, requirement: str, windows: bool | None = None) -> str:
    """The uv command that installs ``requirement`` in ``folders``, as the shell of this system takes it (PowerShell on
    Windows)."""
    import shlex

    from latet import releases

    windows = sys.platform == "win32" if windows is None else windows
    quote = _powershell_quoted if windows else shlex.quote
    named = [
        (variable, quote(str(folder)))
        for variable, folder in (
            ("UV_TOOL_DIR", folders.tools),
            ("UV_TOOL_BIN_DIR", folders.commands),
            ("UV_PYTHON_INSTALL_DIR", folders.pythons),
        )
        if folder is not None
    ]
    variables = "".join(f"$env:{name} = {value}; " if windows else f"{name}={value} " for name, value in named)
    return f"{variables}uv tool install --upgrade --python {quote(releases.PYTHONS)} {quote(requirement)}"


# What ends a single-quoted string in PowerShell: the apostrophe and the typographic single quotes, each doubled to
# stay in it (as PowerShell's own EscapeSingleQuotedStringContent does).
_POWERSHELL_QUOTES = re.compile(
    "['\N{LEFT SINGLE QUOTATION MARK}\N{RIGHT SINGLE QUOTATION MARK}"
    "\N{SINGLE LOW-9 QUOTATION MARK}\N{SINGLE HIGH-REVERSED-9 QUOTATION MARK}]"
)


def _powershell_quoted(text: str) -> str:
    """``text`` in PowerShell's single quotes, which expand nothing."""
    return "'" + _POWERSHELL_QUOTES.sub(lambda quote: quote.group(0) * 2, text) + "'"


def _upgrade_there(folders: Folders, tools: Path, requirement: str) -> None:
    """`latet upgrade` stopped, nothing changed, for a Latet installed in folders uv does not install in now: the
    command to upgrade it in them instead."""
    typer.secho(
        f"This Latet is installed in {folders.tools}, and uv installs its tools in {tools}: `latet upgrade` would "
        "install a second Latet there and leave this one as it is. Nothing changed.",
        fg="red",
    )
    stop = (
        ", once Latet is stopped (Windows replaces no file of a program that runs)" if sys.platform == "win32" else ""
    )
    typer.echo(f"Upgrade this one with the command it was installed with, in its own folders{stop}:")
    typer.echo("")
    typer.echo(f"    {_install_command(folders, requirement)}")
    typer.echo("")
    typer.echo(
        "On a server, then run `latet server migrate --check` and restart its service (Server operations, "
        "Upgrading a Latet installed as a host service)."
    )
    raise typer.Exit(1)


def _running_files_stay() -> bool:
    """Whether this system replaces no file of a program that runs (Windows): `latet upgrade` runs from the Latet it
    replaces, so there it hands the upgrade to a window of its own."""
    return sys.platform == "win32"


def _upgrade_in_a_window(uv: str, release: Release, had: bool, keep: frozenset[str]) -> None:
    """The upgrade, on Windows: ``upgrade.ps1``, copied out of the folder it replaces, in a new window, which waits for
    this command and its launcher to end before uv replaces their files (run from here, uv could not remove that
    folder and left it half gone). It is given the requirements whole, with the extras ``keep``."""
    from latet import releases

    script = Path(tempfile.gettempdir()) / f"latet-upgrade-{os.getpid()}.ps1"
    script.write_bytes((Path(__file__).parent / "upgrade.ps1").read_bytes())
    command = [
        "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
        "-WaitFor", f"{os.getpid()},{os.getppid()}", "-Uv", uv, "-Pythons", releases.PYTHONS,
        "-Full", release.requirement(keep=keep), "-Plain", release.requirement(extras=False, keep=keep),
        "-Had", "1" if had else "0", "-Latet", shutil.which("latet") or "latet", "-Version", release.version,
    ]  # fmt: skip
    subprocess.Popen(command, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))  # noqa: S603
    typer.echo(
        f"Latet {release.version} is installed in a new window once this command has ended: Windows replaces no file "
        "of the Latet that runs it. That window starts Latet again, and says how it went."
    )


def _no_answer(asked: Status) -> None:
    """The install ended, nothing changed, where what ``asked`` was about is a Latet, one's own or root's, that does not
    answer."""
    from latet.service import daemon

    if daemon.unanswered(asked):
        said = (
            f"Latet, process {asked.pid}, is on 127.0.0.1:{asked.port} and does not answer: it may be busy. In a "
            "moment, run `latet global-install` again; `latet stop` asks it to end"
        )
    elif daemon.roots_there(asked):
        said = (
            f"root's Latet, started by an earlier `sudo`, is still on 127.0.0.1:{asked.port} and does not answer: "
            f"`sudo kill {asked.pid}` ends it, and then run `latet global-install` again"
        )
    else:
        return
    typer.secho(f"Nothing changed: {said}.", fg="red", err=True)
    raise typer.Exit(1)


def _install_port(current: int, option: str | None) -> tuple[int, str | None]:
    """The port global-install keeps, and why it moves: the current one when it can be used, else a
    free one (the agents follow), past every administered range but those Latet reserved. Root's old daemon that does
    not answer there is no reason to move, as the port is free once it has ended; nor is a Latet, whoever runs it, that
    was busy as the port was looked at and answers the second time. One's own that is still busy then is left where it
    is, whatever port is asked for: on another one a second Latet would start on the same data folder."""
    from latet.service import daemon, ports, reservation

    if option not in (None, "auto"):
        try:
            wanted = int(option)
        except ValueError:
            raise typer.BadParameter("a port number, or auto", param_hint="--port") from None
        if wanted != current and daemon.unanswered(asked := daemon.status(current)):
            _no_answer(asked)
        state = ports.probe(wanted)
        if state.usable:
            return wanted, None
        reason = state.reason
        if reason.startswith("in use"):
            asked = daemon.status(wanted)
            if asked.running:
                return wanted, None
            _no_answer(asked)
            if daemon.may_be_roots(asked):
                reason = (
                    "in use, and what holds it does not answer: it may be root's Latet, started by an earlier `sudo` "
                    f"and busy now, or another program. {daemon.shows_who(wanted)} shows which"
                )
        typer.secho(f"Port {wanted} is {reason}.", fg="red", err=True)
        raise typer.Exit(1)
    state = ports.probe(current)
    if state.usable:
        return current, None
    if state.reason.startswith("in use"):
        asked = daemon.status(current)
        if asked.running:
            return current, None
        _no_answer(asked)
    try:
        free = ports.choose(current, ours=reservation.recorded())
    except ports.NoFreePortError:
        typer.secho(f"Port {current} is {state.reason}, and no port above it up to 49151 is free.", fg="red", err=True)
        typer.echo(
            "Pick one with `latet global-install --port <number>` (`netsh int ipv4 show excludedportrange "
            "protocol=tcp` lists the ports Windows holds). On Windows, `latet reserve-port` then reserves the port "
            "Latet runs on, so that Windows cannot take it."
        )
        raise typer.Exit(1) from None
    return free.port, f"{free.port}: {current} is {state.reason}, and your agents move with it"


def _install_regions(config: Config, option: str | None) -> list[str]:
    """The countries whose ID numbers to recognise: the option; else what config.yaml says; else this
    machine's country with the United States and the UK."""
    from pydantic import ValidationError

    from latet.config import ID_REGIONS, Config, config_path, load_yaml, system_country

    if option is not None:
        try:
            return Config(id_regions=[r for r in option.replace(" ", ",").split(",") if r]).id_regions
        except ValidationError:
            hint = f"country codes among {', '.join(ID_REGIONS)}"
            raise typer.BadParameter(hint, param_hint="--id-regions") from None
    written = load_yaml(config_path().read_text("utf-8")) if config_path().exists() else None
    country = system_country() or ""
    if (isinstance(written, dict) and "id_regions" in written) or country not in ID_REGIONS:
        return list(config.id_regions)
    return list(dict.fromkeys([country, "US", "GB"]))


@app.command("global-install")
def global_install(
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="Apply it without asking (an agent or a script, once the user agreed).")
    ] = False,
    profile: Annotated[str | None, typer.Option(help="balanced, max or secrets.")] = None,
    identity: Annotated[
        bool | None,
        typer.Option("--identity/--no-identity", help="Mask this machine's user names, host name and git author."),
    ] = None,
    agents: Annotated[
        str | None,
        typer.Option(
            help="The agents to route: claude, codex, opencode (comma-separated), or none. Not given: every "
            "installed one."
        ),
    ] = None,
    ner_model: Annotated[
        bool | None,
        typer.Option("--ner/--no-ner", help="Download the local name and address model (needs the ner extra)."),
    ] = None,
    ocr_models: Annotated[
        bool | None,
        typer.Option("--ocr/--no-ocr", help="Download the text recognition models for images (needs the ocr extra)."),
    ] = None,
    auto_mode_review: Annotated[
        str | None,
        typer.Option(
            help="Claude Code's auto mode reviewer: block, allow-identity, or the details to let through "
            "(user_name, paths, host_name, git_author; user_name=surrogate gives it a fake user name)."
        ),
    ] = None,
    start_at_login: Annotated[
        bool | None, typer.Option("--autostart/--no-autostart", help="Start Latet when you log in (default: yes).")
    ] = None,
    open_dashboard: Annotated[
        bool | None, typer.Option("--dashboard/--no-dashboard", help="Open the dashboard at the end.")
    ] = None,
    port: Annotated[
        str | None,
        typer.Option(help="The daemon's port, or auto: keep it, or move to a free one if it cannot be used."),
    ] = None,
    id_regions: Annotated[
        str | None,
        typer.Option(
            help="Countries whose ID and tax numbers to recognise, comma-separated (such as IT,DE,US); "
            "the default adds this machine's country."
        ),
    ] = None,
) -> None:
    """Route your agents through Latet for good: every session, in the terminal and in the IDE.

    It shows everything it would change, then asks once: the agents it routes (their settings backed
    up first), Latet started at login, the profile and the countries, what is masked as your
    identity, Claude Code's auto mode reviewer, and the port. `latet global-uninstall` takes it all
    away. The options choose otherwise than the defaults, such as `--agents claude --no-autostart`.
    Run by an agent or a script, it needs --yes, once the user agreed: without a terminal of yours it
    changes nothing. An agent that cannot be set up does not stop the rest: the agents that failed are
    listed at the end with the reason, and the command exits with code 1.
    """
    from latet.cli.agent import at_your_terminal
    from latet.config import load_config
    from latet.integrations.agents import ALL

    _host_only("`global-install`")
    _records_trusted()

    chosen: set[str] | None = None
    if agents is not None:
        chosen = {a.strip().lower() for a in agents.split(",") if a.strip() and a.strip().lower() != "none"}
        unknown = chosen - set(ALL)
        if unknown:
            raise typer.BadParameter(f"unknown agent(s): {', '.join(sorted(unknown))}", param_hint="--agents")
    from latet.server.connection import _prepare_connection, _prepare_token, _require_selection

    prepared = _prepare_connection()
    _require_selection(prepared)
    if prepared.connection is not None:
        prepared = _prepare_token(prepared)
        _require_selection(prepared)
        _global_install_on_server(prepared, yes, chosen)
        return
    config = load_config()
    plan = _install_plan(
        config,
        chosen,
        profile=profile,
        identity=identity,
        ner_model=ner_model,
        ocr_models=ocr_models,
        auto_mode_review=auto_mode_review,
        start_at_login=start_at_login,
        port=port,
        id_regions=id_regions,
    )
    _say_install_plan(plan)
    if not yes:
        if not at_your_terminal():
            typer.secho(
                "Nothing changed: run it in a terminal of your own, or add --yes once the user agreed.", fg="yellow"
            )
            raise typer.Exit(2)
        if not typer.confirm("Apply it?", default=False):
            typer.echo("Nothing changed.")
            raise typer.Exit(1)

    _install_apply(config, plan, port=port, ner_model=ner_model, ocr_models=ocr_models, open_dashboard=open_dashboard)


@dataclass(frozen=True)
class _InstallPlan:
    """What `latet global-install` would change on this computer, computed before it asks: the rows and notes it
    shows, and what it applies."""

    rows: list[tuple[str, str]]
    notes: list[str]
    selected: list[ClaudeCode | Codex | OpenCode]  # the agents it routes
    new_port: int
    chosen_profile: Profile
    regions: list[str]
    masked: bool  # whether your identity is masked
    review: AutoModeReview
    autostart_on: bool


def _install_plan(
    config: Config,
    chosen: set[str] | None,
    *,
    profile: str | None,
    identity: bool | None,
    ner_model: bool | None,
    ocr_models: bool | None,
    auto_mode_review: str | None,
    start_at_login: bool | None,
    port: str | None,
    id_regions: str | None,
) -> _InstallPlan:
    """What `latet global-install` would change with the options given (None where one is not), computed without
    asking or changing anything: a row for each agent (``_install_agents``), then for each setting. A wrong option is
    refused here, before anything is shown."""
    from latet.config import Profile, data_dir, detect_identity
    from latet.engine.detectors import ner
    from latet.integrations.agents import ClaudeCode
    from latet.vision import models as ocr_models_spec

    review = _parse_review(auto_mode_review) if auto_mode_review is not None else config.auto_mode_review
    try:
        chosen_profile = Profile(profile) if profile is not None else config.profile
    except ValueError:
        raise typer.BadParameter("balanced, max or secrets", param_hint="--profile") from None
    new_port, moved = _install_port(config.port, port)
    regions = _install_regions(config, id_regions)
    saved = config.identity
    written = bool(
        saved.usernames or saved.username or saved.hostname or saved.hostnames or saved.full_name or saved.emails
    )
    shown = saved if written else detect_identity()
    masked = saved.enabled if identity is None else identity
    autostart_on = True if start_at_login is None else start_at_login

    # What it would change, one row each.
    rows, notes, selected = _install_agents(config, chosen)
    rows.append(("Start at login", "yes" if autostart_on else "no"))
    if chosen_profile == Profile.SECRETS:
        rows.append(("Profile", "secrets: secrets and your own terms only"))
    else:
        countries = "every country" if chosen_profile == Profile.MAX else ", ".join(regions)
        strict = config.model_copy(update={"profile": chosen_profile}).data_mode() == "strict"
        rows.append(
            ("Profile", f"{chosen_profile.value}, ID numbers of {countries}" + (", strict data mode" if strict else ""))
        )
    if masked:
        details = [
            *shown.usernames, *([shown.username] if shown.username else []), shown.hostname, *shown.hostnames,
            shown.full_name,
        ]  # fmt: skip
        who = ", ".join(dict.fromkeys(d for d in [*details, *shown.emails] if d)) or "-"
        how = "as saved in config.yaml" if written else "detected each time Latet starts"
        rows.append(("Your identity", f"masked: {who} ({how})"))
    else:
        rows.append(("Your identity", "not masked (--identity masks it)"))
    if any(isinstance(agent, ClaudeCode) for agent in selected):
        allowed = sorted(review.allowed())
        if allowed:
            rows.append(("Auto mode reviewer", f"is sent your {', '.join(d.replace('_', ' ') for d in allowed)}"))
        else:
            rows.append(
                ("Auto mode reviewer", "your user name and paths stay local: auto mode cannot approve by itself")
            )
    if chosen_profile != Profile.SECRETS and not ner.is_installed(data_dir()):
        if not ner.runtime_available():
            rows.append(("Names and addresses", "need the ner extra: `latet upgrade` installs it"))
        elif ner_model:
            rows.append(("Names and addresses", "found by a local model, downloaded now (about 1.6 GB)"))
        else:
            rows.append(("Names and addresses", "no local model (--ner downloads it, about 1.6 GB)"))
    ocr_size = f"about {ocr_models_spec.size() / 1e6:.0f} MB"
    if chosen_profile == Profile.MAX:
        rows.append(("Text in images", "requests that carry images are not sent (the max profile)"))
    elif not ocr_models_spec.installed(data_dir()):
        if not ocr_models_spec.runtime_available():
            rows.append(("Text in images", "needs the ocr extra: `latet upgrade` installs it"))
        elif ocr_models:
            rows.append(("Text in images", f"read and masked by local models, downloaded now ({ocr_size})"))
        else:
            rows.append(
                (
                    "Text in images",
                    f"not read: a request that carries an image is refused (--ocr downloads the models, {ocr_size})",
                )
            )
    rows.append(("Port", moved or str(new_port)))
    from latet.service import ports as service_ports

    if service_ports.reservation(new_port) == "at-risk":
        notes.append(
            f"Windows may take port {new_port} when it starts, and Latet then cannot start until the next restart: "
            "`latet reserve-port` reserves it for Latet."
        )
    return _InstallPlan(rows, notes, selected, new_port, chosen_profile, regions, masked, review, autostart_on)


def _install_agents(
    config: Config, chosen: set[str] | None
) -> tuple[list[tuple[str, str]], list[str], list[ClaudeCode | Codex | OpenCode]]:
    """A row for each agent: routed and how (its settings backed up first), left as it is and why, or not installed;
    the notes their routes add, and the agents it routes."""
    from latet.integrations.agents import ALL, ClaudeCode, Codex

    rows: list[tuple[str, str]] = []
    notes: list[str] = []
    selected = []
    for agent in ALL.values():
        info = agent.detect()
        if not info.installed:
            rows.append((info.name, "not installed" + (", skipped" if chosen and agent.id in chosen else "")))
            continue
        version = (info.version or "").replace(f"({info.name})", "").strip()  # "2.1.294 (Claude Code)"
        label = f"{info.name} {version}" if version else info.name
        if chosen is not None and agent.id not in chosen:
            rows.append((label, "left as it is"))
            continue
        if isinstance(agent, ClaudeCode):
            route = agent.route(config)
            if route.problem:  # Latet cannot stand in front of it: said, and left as it is
                rows.append((label, f"left as it is: {route.problem}"))
                continue
            rows.append((label, f"the Latet plugin, in every session; {route.summary} (its settings backed up first)"))
            notes += [route.note] if route.note else []
        elif isinstance(agent, Codex):
            codex_route = agent.route(config)
            if refused := codex_route.problem or agent.outdated():
                rows.append((label, f"left as it is: {refused}"))
                continue
            rows.append((label, f"{codex_route.summary} (its settings backed up first)"))
            notes += codex_route.notes
        else:
            if refused := agent.unroutable(config):
                rows.append((label, f"left as it is: {refused}"))
                continue
            rows.append((label, "its settings point at Latet (backed up first)"))
        selected.append(agent)
    return rows, notes, selected


def _say_install_plan(plan: _InstallPlan) -> None:
    """The plan, a row each, before `latet global-install` asks."""
    typer.secho("latet global-install", bold=True)
    typer.echo("It routes your agents through Latet for good: every session, in the terminal and in the IDE,")
    typer.echo("without `latet claude`. What it changes:")
    typer.echo()
    width = max(len(name) for name, _ in plan.rows)
    for name, what in plan.rows:
        typer.echo(f"  {name:<{width}}  {what}")
    for note in plan.notes:
        typer.echo(f"  Note: {note}")
    typer.echo()
    typer.echo("`latet global-uninstall` takes all of it away: your agents' settings back as they were, byte")
    typer.echo("for byte, no start at login, the daemon stopped. Your rules stay in config.yaml, for `latet claude`.")
    typer.echo()


def _install_apply(
    config: Config,
    plan: _InstallPlan,
    *,
    port: str | None,
    ner_model: bool | None,
    ocr_models: bool | None,
    open_dashboard: bool | None,
) -> None:
    """The plan applied, once the person agreed: config.yaml saved, the models downloaded, the agents routed, Latet
    started at login and the daemon started (again), on the port the plan keeps. An agent that fails stops none of it:
    it is listed at the end, and the command exits 1. So it does where the agents set up earlier cannot be read."""
    from latet.config import Profile, data_dir, save_config
    from latet.engine.detectors import ner
    from latet.integrations.agents import ClaudeCode, ClaudeOptions
    from latet.integrations.base import RecordsUnavailable
    from latet.service import autostart, daemon
    from latet.vision import models as ocr_models_spec

    old_port = config.port
    if plan.new_port != old_port and port not in (None, "auto") and daemon.status(old_port).running:
        daemon.stop()  # the daemon moves too: started again below, on the new port
    config.port = plan.new_port
    config.profile = plan.chosen_profile
    config.id_regions = plan.regions
    config.identity = config.identity.model_copy(update={"enabled": plan.masked})  # empty: detected at every start
    config.auto_mode_review = plan.review
    typer.echo(f"saved {save_config(config)}")
    if daemon.status().running:  # the daemon that stays; one stopped for a port move is not running
        # It takes the settings just saved before an agent registers a destination with it: it would add the
        # destination to the older settings it holds and save those over config.yaml. What lowers protection
        # waits there; the last reload below is the one that asks about it.
        _admin("POST", "/_latet/admin/reload")
    if ner_model and plan.chosen_profile != Profile.SECRETS and not ner.is_installed(data_dir()):
        _install_ner(yes=True)
    if ocr_models and plan.chosen_profile != Profile.MAX and not ocr_models_spec.installed(data_dir()):
        from latet.cli.ocr import install_ocr

        install_ocr(yes=True)

    def routed(agent: Any) -> None:
        if isinstance(agent, ClaudeCode):
            typer.echo(f"{agent.name}: done. With Latet in the path it turns off Remote Control; claude.ai")
            typer.echo("  connectors (Gmail, Calendar...) keep receiving masked values only.")
        else:
            typer.echo(f"{agent.name}: done")

    # Always the client-side review: it travels in requests Latet checks (the server-side one rides along every
    # request in a field nothing can see).
    options = ClaudeOptions(disable_classifier_context=True)
    on_old_port: set[str] = set()  # the agents that go there until they are applied again
    if config.port != old_port:
        with contextlib.suppress(RecordsUnavailable):  # said below
            on_old_port = {agent.id for agent in _applied_before(None)}
    done, not_applied = apply_agents(
        plan.selected, lambda claude: claude.apply(options, config), said=routed, failed=_say_not_applied
    )
    earlier: list[Any] | None = []
    if config.port != old_port:  # agents set up earlier still point at the old port
        try:
            earlier = _applied_before({agent.id for agent in done} | {no.agent.id for no in not_applied})
        except RecordsUnavailable as exc:
            earlier = None
            typer.secho(
                f"Agents set up earlier may still point at port {old_port}, and Latet cannot read which they are. "
                f"{exc} `latet agents apply` applies them.",
                fg="red",
                err=True,
            )
        not_applied += apply_agents(
            earlier or [],
            _as_before,
            said=lambda agent: typer.echo(f"{agent.name}: now on port {config.port}"),
            failed=_say_not_applied,
        )[1]
    if plan.autostart_on:
        try:
            note = autostart.install().note
        except autostart.NotInstalled as problem:
            typer.secho(f"start at login: {problem}. `latet service install` tries again.", fg="yellow")
        else:
            if note:
                typer.echo(note)
    running = daemon.status().running
    try:
        current = daemon.start()
    except Exception:  # said past here (a folder of root's, with what gives it back): what comes last goes before it
        if not_applied:
            typer.echo()
            _list_not_applied(not_applied, on_old_port, old_port)
        raise
    if running and current.running:
        reloaded = _reload_answer()  # the running daemon takes the new rules (what lowers protection is asked about)
        if reloaded is not None and "error" in reloaded:
            say_refusal(reloaded)
    typer.echo()
    typer.echo(f"daemon: {'running' if current.running else 'NOT running'} on 127.0.0.1:{current.port}")
    if current.said:
        typer.secho(f"Latet did not start: {current.said}.", fg="red", err=True)
    typer.echo("`latet doctor` checks everything, `latet dashboard` shows what reaches the model, and")
    typer.echo("`latet global-uninstall` takes it all away.")
    if not_applied:
        typer.echo()
        _list_not_applied(not_applied, on_old_port, old_port)
    if current.running and open_dashboard:
        from latet.cli.main import dashboard

        dashboard()
    if not_applied or earlier is None:
        raise typer.Exit(1)


def _say_not_applied(no: NotApplied) -> None:
    """An agent `latet global-install` could not apply, when it happens: what gives a file back is said at the end."""
    typer.secho(f"{no.agent.name}: not applied ({no.why})", fg="red", err=True)


def _list_not_applied(not_applied: list[NotApplied], on_old_port: Collection[str] = (), old_port: int = 0) -> None:
    """The agents `latet global-install` could not apply, at its end, each with why, and what to do. Those of
    ``on_old_port`` still go to ``old_port``, which Latet has left."""
    from latet.service import ports

    typer.secho("Not applied:", fg="red", err=True)
    for no in not_applied:
        typer.echo(f"  {no.agent.name}: {no.why}{'.' if no.back else ''}{no.back}", err=True)
    which = " ".join(no.agent.id for no in not_applied)
    them = "it" if len(not_applied) == 1 else "they"
    there = [no.agent.name for no in not_applied if no.agent.id in on_old_port]
    direct = [no.agent.name for no in not_applied if no.agent.id not in on_old_port]
    if direct:
        names = " and ".join(direct) if there else "it" if len(direct) == 1 else "they"
        may = "is applied, it may go to its provider"
        if len(direct) > 1:
            may = "are applied, they may go to their providers"
        typer.echo(f"Until {names} {may} without Latet.", err=True)
    for name in there:
        holds = ports.probe(old_port).reason
        where = f"which is {holds}: do not use it" if holds.startswith("in use") else "where its requests fail"
        typer.echo(f"{name} still goes to port {old_port}, {where} until it is applied.", err=True)
    typer.echo(
        f"`latet agents apply {which}` tries again; `latet agents revert {which}` undoes what {them} changed.", err=True
    )


def _global_install_on_server(prepared: _PreparedConnection, yes: bool, chosen: set[str] | None) -> None:
    """global-install on a computer connected to a Latet server: its agents only, to the server. Start at login, the
    port, the profile, the identity and the models are the server's business."""
    from latet.cli.agent import at_your_terminal
    from latet.config import load_config
    from latet.integrations.agents import ALL, ClaudeCode, ClaudeOptions, Codex
    from latet.server.connection import _require_selection

    _require_selection(prepared)
    connection = prepared.connection
    assert connection is not None
    config = load_config()
    rows: list[tuple[str, str]] = []
    selected = []
    for agent in ALL.values():
        _require_selection(prepared)
        info = agent.detect()
        _require_selection(prepared)
        if not info.installed or (chosen is not None and agent.id not in chosen):
            continue
        route = None
        if isinstance(agent, ClaudeCode):
            route = agent.route(config, _prepared=prepared)
        elif isinstance(agent, Codex):
            route = agent.route(config)
        _require_selection(prepared)
        refused = route.problem if route is not None else None
        if isinstance(agent, Codex):
            refused = refused or agent.outdated()
        if refused:
            rows.append((info.name, f"left as it is: {refused}"))
            continue
        said = route.summary if route is not None else "its settings point at the server"
        if isinstance(agent, ClaudeCode):
            from latet import claude_bridge

            if (held := claude_bridge.platform_problem()) is not None:  # R5: said up front, before the question
                said = f"{said}; {held}"
        rows.append((info.name, said))
        selected.append(agent)
    typer.secho("latet global-install", bold=True)
    typer.echo(f"This computer is connected to {connection.url}, as {_printable(connection.user_name)}: your agents go")
    typer.echo("there in every session, and your settings are there (`latet dashboard`). What it changes:")
    for name, what in rows or [("Agents", "none installed")]:
        typer.echo(f"  {name}: {what}")
    if not yes:
        if not at_your_terminal():
            typer.secho(
                "Nothing changed: run it in a terminal of your own, or add --yes once the user agreed.", fg="yellow"
            )
            raise typer.Exit(2)
        if not typer.confirm("Apply it?", default=False):
            typer.echo("Nothing changed.")
            raise typer.Exit(1)

    # Another data folder selected meanwhile stops the command, whether an agent was applied or failed.
    def in_turn() -> Iterator[Any]:
        for agent in selected:
            _require_selection(prepared)
            yield agent

    def done(agent: Any) -> None:
        _require_selection(prepared)
        typer.echo(f"{agent.name}: done")

    def failed(no: NotApplied) -> None:
        _require_selection(prepared)
        _say_not_applied(no)

    options = ClaudeOptions(disable_classifier_context=True)
    _, not_applied = apply_agents(
        in_turn(), lambda claude: claude.apply(options, config, _prepared=prepared), said=done, failed=failed
    )
    if not_applied:
        _list_not_applied(not_applied)
        raise typer.Exit(1)


def _printable(text: str) -> str:
    """A name the server gave, as a terminal may show it (its control characters escaped)."""
    from latet.server.client import printable

    return printable(text)


from latet.cli import (  # noqa: E402, F401 - registers their commands
    backup,
    connect,
    host,
    leak,
    llm,
    ocr,
    project,
    repositories,
    reserve,
    rules,
    server,
    tutorial,
)

try:  # the Enterprise Edition's commands when its code is there: `latet server license`, `latet policy`, each part's
    from latet.ee import cli as _ee_cli  # noqa: F401 - registers them
except ModuleNotFoundError as exc:  # the Community Edition alone: src/latet/ee/ is not there
    if exc.name != "latet.ee":
        raise
