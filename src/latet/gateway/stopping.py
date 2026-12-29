"""A server's stop as its app sees it: the answers that last as long as their client stays (a launch's hold, an AWS
session's hold, a dashboard's stream) and the plugin's poll held while you have not decided end as soon as the server
has begun to stop and takes no new connection, so that the stop does not wait for them, and a client that asks again at
once finds no one listening, as when the server is gone (it waits, and asks the server that starts next). An answer
from a provider still under way is given uvicorn's graceful timeout, as before.

uvicorn reads its ``should_exit``, the flag that a signal, ``latet stop`` (the shutdown route) and the Windows service
set, every tenth of a second. Once it is set, uvicorn closes its listeners and the connections that wait for a request,
waits up to ``timeout_graceful_shutdown`` seconds for the answers under way to end, cancels those that did not (and logs
each as an exception in the application, with its traceback), and tells the app only then (the lifespan's shutdown).
The app looks as often, from the lifespan of the gateway (``latet.gateway.app``), at that flag and at the listeners
(``Server.servers``): it looks on a clock of its own, and may see the flag before uvicorn does. On a Latet server the
instance looks, from its app's lifespan (``latet.server.app.watch_stopping``), and every space's app is given what it
sees: each instance stops on its own, and what its spaces share with the others (an AWS session, a launch) stays for the
instance their client reaches next."""

from __future__ import annotations

import asyncio
from typing import Any

from starlette.types import Scope

TICK = 0.1  # seconds between two looks at the server's flag: as often as uvicorn's own loop looks


def app_stopping(scope: Scope) -> asyncio.Event | None:
    """The event set once the server that runs the request's app has begun to stop and no longer listens (the app's
    ``state.stopping``); None where the request names no app that has one (a test's own)."""
    event = getattr(getattr(scope.get("app"), "state", None), "stopping", None)
    return event if isinstance(event, asyncio.Event) else None


async def watch(server: Any, stopping: asyncio.Event) -> None:
    """``stopping`` set once ``server`` (a ``uvicorn.Server``) has begun to stop and no longer listens."""
    while not stopped(server):  # noqa: ASYNC110 - uvicorn's, changed by a signal, another thread or its loop
        await asyncio.sleep(TICK)
    stopping.set()


def stopped(server: Any) -> bool:
    """Whether ``server`` was told to stop and takes no new connection: none of its listeners serves (none yet, before
    it started listening)."""
    return bool(server.should_exit) and not any(listener.is_serving() for listener in getattr(server, "servers", ()))
