"""`latet server approvals show|set|reopen` (Latet Enterprise, E5; reopen from 0.17.0): who decides on what lowers
protection on this server, and the record of who met each company field reopened for a person or an API key whose
record closed or reached a bound, through its administration API with an administration token (E0c's `admin_call`,
which refuses an agent's change, read from latet.cli.server at each call as latet.ee.cli reads it, never kept from when
this module was first imported). What the server said is printed escaped (E3's ``escaped``); a refusal of the server,
and a server that cannot be reached or named, exit 2."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any

import typer

from latet.cli import server as cli_server
from latet.cli.server import not_secret, server_app
from latet.ee.server_cli import escaped
from latet.server.client import ServerError
from latet.server.connection import NotConnected

server_approvals_app = typer.Typer(
    help="Who decides on what lowers protection on this Latet server (Latet Enterprise).", no_args_is_help=True
)
server_app.add_typer(server_approvals_app, name="approvals")
PATH = "ee/approvals/settings"
REOPEN = "ee/approvals/met/reopen"
_KINDS = {"person": "person", "key": "API key"}


class Decider(StrEnum):
    """Who decides: whoever's settings they are, or the company's security team."""

    SELF = "self"
    SECURITY = "security"


def _answer(method: str, body: dict[str, Any] | None, refused: str, path: str = PATH) -> dict[str, Any]:
    try:
        answer = cli_server.admin_call(method, path, body)
    except (ServerError, NotConnected) as exc:
        typer.secho(f"{refused}: {escaped(str(exc.message))}.", fg="red", err=True)
        raise typer.Exit(2) from None
    return answer if isinstance(answer, dict) else {}


def _approvals(answer: dict[str, Any]) -> dict[str, Any]:
    approvals = answer.get("approvals")
    return approvals if isinstance(approvals, dict) else {}


def _problems(answer: dict[str, Any]) -> list[str]:
    """What the server says is not right yet (instances of another release alive: the review's L5); an answer that says
    it otherwise than as texts says nothing."""
    said = answer.get("problems")
    return [str(each) for each in said if isinstance(each, str)] if isinstance(said, list) else []


def _print(approvals: dict[str, Any]) -> None:
    if approvals.get("changes") == "security":
        typer.echo("Changes that lower protection: the security team decides, on API keys' too.")
    else:
        typer.echo(
            "Changes that lower protection: whoever's settings they are decides; on an API key's, another person who "
            "controls it, or the admins."
        )
    if approvals.get("live_review") == "security":
        typer.echo("Texts of the Live Reviewer: the security team decides, and sees each text.")
    else:
        typer.echo("Texts of the Live Reviewer: whoever sends them decides.")


@server_approvals_app.command("show")
def server_approvals_show() -> None:
    """Who decides now, on a change that lowers protection and on the Live Reviewer's texts."""
    _print(_approvals(_answer("GET", None, "Not shown")))


@server_approvals_app.command("set")
def server_approvals_set(
    changes: Annotated[
        Decider | None,
        typer.Option(
            help="Who decides on a change that lowers protection: self (whoever's settings they are) or security "
            "(the security team)."
        ),
    ] = None,
    live_review: Annotated[
        Decider | None,
        typer.Option(
            "--live-review",
            help="Who decides on the Live Reviewer's texts: self (whoever sends them) or security (the security "
            "team, who then see each text).",
        ),
    ] = None,
) -> None:
    """Change who decides. Each change is kept in the server's administration log; what waits keeps its route."""
    chosen = {key: value.value for key, value in (("changes", changes), ("live_review", live_review)) if value}
    if not chosen:
        typer.secho("Nothing to change: give --changes, --live-review or both.", fg="red", err=True)
        raise typer.Exit(2)
    answer = _answer("PUT", chosen, "Not changed")
    _print(_approvals(answer))
    for problem in _problems(answer):  # as `latet server policy set` says its own
        typer.secho(escaped(problem), fg="yellow")
    if live_review is Decider.SECURITY:  # R46: people learn of it at their first text otherwise
        typer.echo(
            "Tell people first: the security team now sees each text their Live Reviewer holds. A person can turn "
            "their Live Reviewer off: pair this with --changes security, so that turning it off waits for the "
            "security team too and nobody decides alone."
        )


def _whom(requester: Any, given: str) -> str:
    """Whom the server took ``given`` for: "Emily Carter (person, u_…)"; an id that names nobody now, as it is."""
    if not isinstance(requester, dict) or not isinstance(requester.get("id"), str):
        return given
    kind, name = _KINDS.get(str(requester.get("kind"))), requester.get("name")
    if kind is None or not isinstance(name, str):
        return f"{requester['id']} (no person or API key now)"
    return f"{name} ({kind}, {requester['id']})"


def _count(said: Any) -> str:
    """A count the server said, with its thousands marked; "?" for anything else."""
    return f"{said:,}" if isinstance(said, int) and not isinstance(said, bool) else "?"


def _moment(said: Any) -> str:
    """A moment the server said in ISO 8601, in UTC to the minute; "?" for anything else."""
    try:
        moment = datetime.fromisoformat(said) if isinstance(said, str) else None
    except ValueError:
        moment = None
    if moment is None or moment.tzinfo is None:
        return "?"
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


@server_approvals_app.command("reopen")
def server_approvals_reopen(
    person_or_key: Annotated[
        str,
        typer.Argument(
            metavar="PERSON_OR_KEY",
            help="The person (their id u_…, e-mail or user name at the provider) or the API key (its id or its name, "
            "as `latet server keys list` shows); a key since deleted by its id.",
        ),
    ],
) -> None:
    """Reopen the record of who met each company field for a person or an API key whose record closed or reached a
    bound: a closed record ends within 25 hours, and the bounds count anew from now. Each reopen is kept in the
    server's administration log."""
    not_secret(person_or_key)
    answer = _answer("POST", {"requester": person_or_key}, "Not reopened", REOPEN)
    whom = _whom(answer.get("requester"), person_or_key)
    if answer.get("reopened") is not True:
        typer.echo(escaped(f"Nothing to reopen for {whom}: its record is not closed, and neither bound is reached."))
        return
    if answer.get("until") is None:
        typer.echo(escaped(f"Reopened the record of {whom}. It was not closed."))
    else:
        typer.echo(
            escaped(
                f"Reopened the record of {whom}. Its closed record, which was to end on {_moment(answer['until'])}, "
                "now ends within 25 hours: until then it still counts as having met every part."
            )
        )
    again = "" if answer.get("until") is None else " again"
    values, fields, rows = (_count(answer.get(key)) for key in ("new_values", "new_fields", "rows"))
    typer.echo(
        "Its bounds now count only the values and fields met since this reopen, old ones met again included: "
        f"{values} more values and {fields} more fields before it closes{again}. The {rows} rows it holds stay, and "
        "count until they lapse."
    )
