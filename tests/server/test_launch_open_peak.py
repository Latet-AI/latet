"""The most a launch's OPEN takes at once on a server, against what it is charged."""

from __future__ import annotations

import asyncio

import pytest

from latet.server.launch_mutations import MUTATION_BYTES
from latet.server.tokens import route_key

from ..retained import traced
from .protected import largest_open, protected_server
from .test_launch_server_adapter import _prove_owned_launch_namespaces as _prove_owned_launch_namespaces
from .test_launch_short_graph import _registration, _windows_registration

pytestmark = pytest.mark.server


@pytest.mark.parametrize("path", ["posix", "drive", "unc"])
async def test_the_most_an_open_takes_at_once_is_within_its_charge(
    owned_launch_namespaces, settings, tmp_path, monkeypatch, path
):
    """The longest folder an OPEN takes, four bytes to a character, against the most folders a config has, with the
    largest headers, its token and its route looked up as an instance that remembers neither does: from its request's
    first line to its answer's last, all that is live at once is paid for."""
    body, projects = _registration() if path == "posix" else _windows_registration(unc=path == "unc", duplicate=False)
    assert len(body) == 8192
    async with (
        protected_server(owned_launch_namespaces, settings, tmp_path / "models", monkeypatch, projects) as found,
        asyncio.timeout(60),
    ):
        app, token, route, server = found.app, found.token, found.route, found.server
        statuses = []

        async def receive():
            return {"type": "http.request", "body": bytes(bytearray(body)), "more_body": False}  # made as it arrives

        async def send(message):
            if message["type"] == "http.response.start":
                statuses.append(message["status"])

        def forgotten():
            """What an instance remembers of a token for some seconds, and of its being valid for an hour: taken away
            before each request, so that what is measured does not depend on how soon it follows the one before."""
            server.identities.forget()
            server.known_secrets.forget(token)
            server.known_routes.forget(route_key(token))

        for _ in range(2):
            forgotten()
            await app(largest_open(route, token), receive, send)  # untraced: what the server makes once is no request's
        peaks = []
        for _ in range(3):
            forgotten()
            with traced() as memory:
                await app(largest_open(route, token), receive, send)
                peaks.append(memory.peak())
    assert statuses == [200] * 5 and max(peaks) <= MUTATION_BYTES, peaks
