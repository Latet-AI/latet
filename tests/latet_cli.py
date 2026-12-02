"""The `latet` command line as the tests run it: the app with every command registered, and a shell that is no agent's
(the one that runs the tests may be)."""

from __future__ import annotations

import os
from typing import Any


def latet_app() -> Any:
    """The `latet` app, the administration's commands registered."""
    import latet.cli.admin  # noqa: F401 - registers the commands
    from latet.cli.main import app

    return app


def no_agent(monkeypatch: Any) -> None:
    """The tests' shell is no agent's: every variable by which an agent is told apart taken out of it."""
    from latet.cli.agent import MARKERS, PREFIXES

    for name in ("AGENT", *(n for markers in MARKERS.values() for n in markers)):
        monkeypatch.delenv(name, raising=False)
    for name in list(os.environ):
        if name.startswith(tuple(PREFIXES)):
            monkeypatch.delenv(name, raising=False)
