"""A Latet server with launch controls and one API key, for the tests that drive a launch's requests through the server's
own ASGI app."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import NamedTuple
from urllib.parse import urlsplit

import httpx
from starlette.types import ASGIApp

from latet.config import Config, ProjectEntry
from latet.server.app import Server, create_server_app, listen, open_server
from latet.server.db import Database, migrate
from latet.server.master import MasterKey, root_key
from latet.server.space_settings import PgSettings
from latet.server.tokens import route_key

from .support import DATABASE, URL
from .test_launch_server_adapter import _clean_owned_namespaces, _wait_tasks


class Protected(NamedTuple):
    server: Server
    app: ASGIApp
    client: httpx.AsyncClient  # sends the key's token
    issuer: str
    token: str
    route: str  # the key's own bridge


def largest_open(route: str, token: str) -> dict[str, object]:
    """The scope of a launch's OPEN under ``route`` with the most headers one may have (``valid_launch_scope``)."""
    path, parsed = route + "/launches", urlsplit(URL)
    headers = [(b"host", parsed.netloc.encode("ascii")), (b"x-latet-token", token.encode("ascii"))]
    headers.extend((f"x-test-{index}".encode("ascii"), b"x") for index in range(29))
    remaining = 4096 - sum(len(name) + len(value) for name, value in headers) - len(b"x-test-pad")
    headers.append((b"x-test-pad", b"x" * remaining))
    assert len(headers) == 32 and sum(len(name) + len(value) for name, value in headers) == 4096
    return {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": parsed.scheme,
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "root_path": "",
        "headers": headers,
        "client": ("127.0.0.1", 43210),
        "server": (parsed.hostname, parsed.port or 443),
    }


@asynccontextmanager
async def protected_server(
    namespaces, settings, data, monkeypatch, projects: Sequence[ProjectEntry] = ()
) -> AsyncIterator[Protected]:
    """The server in ``namespaces`` (``owned_launch_namespaces``), its key's space built and its settings'
    ``projects`` given; closed once every task and thread of it has ended, its schema and keys removed."""
    schema, prefix = namespaces
    settings = settings.model_copy(update={"database_pool": 4, "valkey_connections": 4})
    database = Database(DATABASE, schema=schema, min_size=0, max_size=1)
    try:
        migrate(database, master=MasterKey.load(settings))
    finally:
        database.close()
    server = open_server(settings, schema=schema, prefix=prefix, data=data)
    workers, closing = set(), set()
    close_later = server.spaces._close_later

    def closed_later(spaces, words=None):
        workers.update(space.worker for space in spaces if space.worker is not None)
        close_later(spaces, words)
        closing.update(server.spaces._closing)

    monkeypatch.setattr(server.spaces, "_close_later", closed_later)
    listener = None
    try:
        server.shared.set(Config(ocr="off", history="off"), actor="server")
        identity, token = server.identities.add_key("launch fixture")
        storage = PgSettings(
            server.db,
            server.shared,
            identity.id,
            root_key(server.db, server.master, identity.id, clock=server.clock),
            kind="key",
        )
        configured = storage.prepare(storage.load().model_copy(update={"ner": "off", "projects": list(projects)}))
        storage.save(configured)
        storage.save_reviewed(configured)
        app = create_server_app(server)
        listener = asyncio.create_task(listen(server))
        await server.listening.wait()
        route = f"/u/{route_key(token)}/_latet/engine/v1"
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=URL, trust_env=False, headers={"x-latet-token": token}
        ) as client:
            ping = await client.get(route + "/ping")
            assert ping.status_code == 200 and ping.json()["ok"] is True
            await _wait_tasks(set(server.spaces._index_tasks))
            yield Protected(server, app, client, identity.id, token, route)
    finally:
        server.launch_mutations.stop()
        if listener is not None:
            listener.cancel()
            await _wait_tasks({listener}, allow_cancelled=True)
        await _wait_tasks(set(server.spaces._building.values()))
        await _wait_tasks(set(server.spaces._index_tasks))
        await server.launch_mutations.drain()
        await server.spaces.close(wait=False)
        await _wait_tasks(closing | server.spaces._closing)
        await _wait_tasks(workers, allow_cancelled=True)
        if server.spaces._spaces or server.spaces._building or server.spaces._closing or server._ear is not None:
            raise RuntimeError("the server still has work of its own")
        server.close()
        _clean_owned_namespaces(schema, prefix, key_limit=64)
