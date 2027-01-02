"""A body sent to one of Latet's own routes is JSON, and JSON has no NaN and no infinity: Python's parser reads both, so
each route refuses them (400) as it refuses anything else that is not JSON, by the one parser of ``http_inputs``."""

import contextlib

import httpx
import pytest

from latet.config import Config, IdentityConfig
from latet.gateway.app import create_app
from latet.http_inputs import json_body, json_object
from latet.runtime import make_runtime

from ..conftest import ROOT_KEY

API = "/_latet/api/v1"
ADMIN = "/_latet/admin"
ENGINE = "/_latet/engine/v1"
# The names Python's json reads beside JSON's own, and a number no float holds, which it reads as an infinity.
NOT_JSON = ("NaN", "Infinity", "-Infinity", "1e999", "-1e999")


@pytest.fixture
def runtime(tmp_path):
    config = Config(identity=IdentityConfig(enabled=False))
    rt = make_runtime(config, data=tmp_path / "data", config_file=tmp_path / "config.yaml", root_key=ROOT_KEY)
    yield rt
    rt.close()


@contextlib.asynccontextmanager
async def _signed_in(rt):
    """A client of ``rt``'s app, signed in to its dashboard."""
    app = create_app(rt.gateway)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url=f"http://127.0.0.1:{rt.gateway.port}") as client:
            code = rt.gateway.dashboard.issue_code()
            assert (await client.get(f"/_latet/ui/login?code={code}", follow_redirects=False)).status_code == 303
            yield client


# One route of each family of a computer's Latet, with a body it takes: the same body with one more member whose value
# is not JSON is refused. ``%s`` is where that member goes.
DAEMON = [
    pytest.param(f"{API}/playground", '{"text": "hello"%s}', id="dashboard"),
    pytest.param(f"{API}/approvals/approve-all", '{"project": "none"%s}', id="dashboard-approve-all"),
    pytest.param(f"{ADMIN}/known", '{"values": ["hello"]%s}', id="command-line"),
    pytest.param(f"{ENGINE}/mask", '{"session": "s1", "items": [{"text": "hello"}]%s}', id="plugin-mask"),
    pytest.param(f"{ENGINE}/rehydrate", '{"session": "s1", "items": ["hello"]%s}', id="plugin-rehydrate"),
    pytest.param(f"{ENGINE}/scope", '{"session": "s1"%s}', id="plugin-scope"),
]


@pytest.mark.parametrize(("path", "body"), DAEMON)
async def test_a_body_that_holds_nan_or_an_infinity_is_refused(runtime, path, body):
    headers = {"x-latet-ui": "1", "x-latet-token": runtime.gateway.bridge_token, "content-type": "application/json"}
    async with _signed_in(runtime) as client:
        taken = await client.post(path, content=body % "", headers=headers)
        refused = [
            await client.post(path, content=body % f', "more": [{number}]', headers=headers) for number in NOT_JSON
        ]
    assert taken.status_code == 200, taken.text
    assert [answer.status_code for answer in refused] == [400] * len(NOT_JSON)


async def test_an_empty_body_is_read_as_each_route_read_it(runtime):
    """The plugin's routes and the dashboard's read an empty body as an empty object."""
    headers = {"x-latet-ui": "1", "x-latet-token": runtime.gateway.bridge_token}
    async with _signed_in(runtime) as client:
        approved = await client.post(f"{API}/approvals/approve-all", headers=headers)
        masked = await client.post(f"{ENGINE}/mask", headers=headers)
    assert (approved.status_code, masked.status_code) == (200, 200)


@pytest.mark.parametrize("number", NOT_JSON)
def test_the_parser_refuses_what_json_has_no_name_for(number):
    for body in (number, f"[{number}]", f'{{"n": {number}}}'):
        with pytest.raises(ValueError, match=r"not JSON|too large for a float"):
            json_body(body.encode())
        assert json_object(body.encode()) is None
        assert json_object(body.encode(), empty_is_object=True, well_formed=True) is None


def test_the_parser_reads_json():
    sent = b'{"n": 1e300, "m": -0.5, "text": "NaN", "list": [1, null, true]}'
    expected = {"n": 1e300, "m": -0.5, "text": "NaN", "list": [1, None, True]}
    assert json_body(sent) == json_object(sent) == json_object(sent, well_formed=True) == expected
    assert json_object(b"") is None and json_object(b"", empty_is_object=True) == {}
    assert json_object(b"[1]") is None and json_object(b"[" * 100_000) is None


def test_half_of_a_character_is_mended_only_where_the_texts_are_read():
    """The plugin's calls and the applications' hold texts a detector reads, which fails on half of a character."""
    half, mended = json_object(rb'{"k": "done \ud83d"}'), json_object(rb'{"k": "done \ud83d"}', well_formed=True)
    assert half == {"k": "done " + chr(0xD83D)} and mended == {"k": "done \N{REPLACEMENT CHARACTER}"}
