"""Latet's commands run with sudo: each refuses before it does anything, as what it writes in the person's home would be
root's (``latet.sudo``). Refusing is the default, for a command added later too; ``AS_ROOT`` is what is let through.
What an earlier Latet left there so is said by the person's own command that meets it, with what gives it back."""

from __future__ import annotations

from pathlib import Path
from typing import Any, NoReturn

import typer
from typer.core import TyperGroup

from latet import sudo

AS_ROOT = frozenset(
    {
        "server",  # a server's administration: its service and its folders are root's on Linux
        "stop",  # a daemon an earlier `sudo` started is root's, and only root can end it; it writes nothing
        # A shell's profile evaluates what it prints: refused, it would set nothing, and the agents that shell starts
        # would go to their provider without Latet. It writes nothing.
        "env",
        "version",  # prints a constant
        "upgrade",  # a Latet root installed for the whole computer is root's to upgrade; it refuses any other itself
    }
)


def say_refused(command: str) -> None:
    typer.secho(f"`{command}` works in your own home: run it as yourself, without sudo.", fg="red", err=True)


def refuse_as_root(command: str) -> NoReturn:
    """Refuse ``command`` with the exit code of the other refusals of how a command is run."""
    say_refused(command)
    raise typer.Exit(2)


class Commands(TyperGroup):
    """Latet's commands, in front of which the rule stands. Made anew at each run, with the commands in it."""

    def __init__(self, **attrs: Any) -> None:
        super().__init__(**attrs)
        if sudo.in_a_persons_home():
            for name, command in self.commands.items():
                if name not in AS_ROOT:
                    _refusing(command, f"latet {name}")

    def invoke(self, ctx: Any) -> Any:
        try:
            return super().invoke(ctx)
        except Exception as exc:
            said, code = _unread_settings(exc) or _what_root_left(exc)
            if said is None:
                raise
            typer.secho(said, fg="red", err=True)
            raise typer.Exit(code) from None


def _unread_settings(exc: Exception) -> tuple[str, int] | None:
    """What a command says where config.yaml cannot be read as settings, in the words that name the place alone, and its
    exit code; None for any other reason."""
    if not isinstance(exc, ValueError):  # as the error is: every command that ends by an exit comes here too
        return None
    from latet.config import ConfigError

    return (f"{exc}.", 1) if isinstance(exc, ConfigError) else None


def _what_root_left(exc: Exception) -> tuple[str | None, int]:
    """What a command that ``exc`` stopped says where root's files did, and its exit code; None for any other reason.
    A refusal that holds the command that gives them back is said outside the box Typer would put it in, which breaks a
    long path over two lines."""
    if isinstance(exc, PermissionError) and isinstance(exc.filename, str):
        where = Path(exc.filename)
        left = sudo.left_by_root(where) or sudo.past_a_link(where)
        return (f"{exc.strerror}: {left}." if left else None), 1
    refused = getattr(exc, "message", None)  # Click's, with the exit code of its own
    words = refused if isinstance(refused, str) else str(exc) if isinstance(exc, OSError) else ""
    return (f"{words.rstrip('.')}." if sudo.GIVES_BACK in words else None), getattr(exc, "exit_code", 1)


def _refusing(command: Any, typed: str) -> None:
    """``command`` and every one in it refuse in place of their own work; their help stays. What a group does before the
    command in it goes, as that command refuses; a group that does something alone refuses for both."""
    within = command.commands if isinstance(command, TyperGroup) else {}
    alone = not within or command.invoke_without_command
    command.callback = (lambda **_: refuse_as_root(typed)) if alone else None
    for name, each in within.items():
        _refusing(each, f"{typed} {name}")
