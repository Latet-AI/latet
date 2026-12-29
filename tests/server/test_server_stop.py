"""A Latet server's instance that stops tells each of its spaces' apps, through the server app's own lifespan
(``create_server_app``), told its uvicorn server as `latet server run` tells it: the instance's event, which it watches
once, whatever the number of its spaces, and on which each space's app ends its long answers. Without PostgreSQL and
Valkey: ``tests/unit/server/test_server_stop.py``, and ``tests/e2e/test_server_stop_e2e.py`` on a real uvicorn server."""

import asyncio
from types import SimpleNamespace

import pytest

from latet.server.app import create_server_app

pytestmark = pytest.mark.server


def _watching() -> list[asyncio.Task]:
    return [task for task in asyncio.all_tasks() if task.get_name() == "latet-stopping" and not task.done()]


async def test_every_space_of_an_instance_is_stopping_once_the_instance_is(server):
    people = [server.identities.add_person(name)[0] for name in ("Emily Carter", "Daniel Okafor")]
    app = create_server_app(server)
    uvicorn = app.state.server = SimpleNamespace(should_exit=False, servers=[])  # what `uvicorn_server` tells it
    async with app.router.lifespan_context(app):
        stopping = server.stopping
        assert isinstance(stopping, asyncio.Event)
        for person in people:
            await server.spaces.runtime(person)
        apps = [server.spaces._spaces[person.id].app for person in people]
        assert all(space.state.stopping is stopping for space in apps)  # type: ignore[attr-defined]
        assert len(_watching()) == 1  # the instance's alone: a space's app watches nothing of its own
        await asyncio.sleep(0.3)
        assert not stopping.is_set()
        uvicorn.should_exit = True  # a signal, or the Windows service: uvicorn begins to stop
        await asyncio.wait_for(stopping.wait(), 1)
    assert server.stopping is None and _watching() == []
