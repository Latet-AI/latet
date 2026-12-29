"""Leak canaries through Google's Gemini API end to end: a real gateway, a fake Google. No canary reaches the fake, and
every one comes back to the client restored, on the Gemini API and on Vertex, streamed, whole or as an array; a
conversation sent back leaves as the model wrote it; the API key reaches Google and no record; what Latet does not read
is refused, in Google's words."""

import base64
import json

import pytest
from starlette.testclient import TestClient

from latet.config import Config, IdentityConfig
from latet.engine.build import build
from latet.engine.vault import Vault
from latet.gateway.app import GatewayConfig, create_app
from latet.gateway.cloud import VertexUpstream
from latet.gateway.mediate import Mediator
from latet.gateway.routes import Upstream
from latet.runtime import make_runtime

from ..conftest import ROOT_KEY
from .fake_upstream import FakeUpstream

pytestmark = pytest.mark.e2e

GH_PAT = "ghp_" + "R7tK2pQ9xZ4mW8vB3nL6hJ1cF5dS0aY2eU4i"
EMAIL = "mario.rossi@acme.it"
IBAN = "IT60 X054 2811 1010 0000 0123 456"
CANARIES = (GH_PAT, EMAIL, IBAN)
PROMPT = f'deploy with key {GH_PAT}, notify {EMAIL}, pay to {IBAN} and quote "done"'
KEY = "AIzaSyFAKE-gemini-0123456789"
STREAM = "/gemini/v1beta/models/gemini-3-pro:streamGenerateContent"
PROJECT = "acme-vertex-prod"  # the owner's Vertex project, listed (a row): a project is never a model id
VERTEX = f"/vertex/v1beta1/projects/{PROJECT}/locations/us-central1/publishers/google/models/gemini-3-pro:streamGenerateContent"


@pytest.fixture(scope="module")
def upstream():
    fake = FakeUpstream().start()
    yield fake
    fake.stop()


def _routes(upstream) -> list:
    return [
        Upstream("gemini", "/gemini", upstream.url, refuses_unread=True),
        VertexUpstream(base=upstream.url, envelope_expected=frozenset({("project", PROJECT)})),
    ]


@pytest.fixture
def client(upstream):
    built = build(Config(), Vault(ROOT_KEY))
    config = GatewayConfig(port=5283, upstreams=_routes(upstream), mediator=Mediator(built.engine, built.verifier))
    with TestClient(create_app(config), base_url="http://127.0.0.1:5283") as c:
        yield c


def _body(*contents: dict) -> dict:
    return {"systemInstruction": {"parts": [{"text": "You are terse."}]}, "contents": list(contents)}


def _user(text: str) -> dict:
    return {"role": "user", "parts": [{"text": text}]}


def _events(raw: str) -> list[dict]:
    return [json.loads(line[6:]) for line in raw.splitlines() if line.startswith("data: ")]


def _parts(answers: list[dict]) -> list[dict]:
    return [part for answer in answers for part in answer["candidates"][0]["content"]["parts"]]


def _text(answers: list[dict]) -> str:
    return "".join(part.get("text", "") for part in _parts(answers))


def _call(answers: list[dict]) -> dict:
    return next(part["functionCall"] for part in _parts(answers) if "functionCall" in part)


def _never_sent(upstream) -> None:
    sent = upstream.all_received()
    for canary in CANARIES:
        assert canary not in sent


def test_a_stream_comes_back_restored_and_google_reads_no_canary(client, upstream):
    r = client.post(f"{STREAM}?alt=sse", json=_body(_user(PROMPT)), headers={"x-goog-api-key": KEY})
    assert r.status_code == 200, r.text
    answers = _events(r.text)
    assert _text(answers) == "You said: " + PROMPT
    assert _call(answers)["args"] == {"content": PROMPT}
    assert upstream.requests[-1]["headers"]["x-goog-api-key"] == KEY
    _never_sent(upstream)


def test_a_whole_answer_and_an_array_come_back_restored(client, upstream):
    whole = client.post(STREAM.replace("streamGenerateContent", "generateContent"), json=_body(_user(PROMPT)))
    assert _text([whole.json()]) == "You said: " + PROMPT and _call([whole.json()])["args"] == {"content": PROMPT}
    array = client.post(STREAM, json=_body(_user(PROMPT)))
    assert _text(array.json()) == "You said: " + PROMPT
    _never_sent(upstream)


@pytest.mark.parametrize(
    "path",
    [VERTEX, "/vertex/v1beta1/publishers/google/models/gemini-3-pro:streamGenerateContent"],
)
def test_vertex_comes_back_restored(client, upstream, path):
    r = client.post(f"{path}?alt=sse", json=_body(_user(PROMPT)), headers={"authorization": "Bearer ya29.fake"})
    assert r.status_code == 200, r.text
    assert _text(_events(r.text)) == "You said: " + PROMPT
    assert upstream.requests[-1]["path"] == path.removeprefix("/vertex")
    assert upstream.requests[-1]["headers"]["authorization"] == "Bearer ya29.fake"
    _never_sent(upstream)


def test_a_conversation_sent_back_leaves_as_the_model_wrote_it(client, upstream):
    first = client.post(f"{STREAM}?alt=sse", json=_body(_user(PROMPT)))
    masked_prompt = json.loads(upstream.received[-1])["contents"][0]["parts"][0]["text"]
    answers = _events(first.text)
    turn = {"role": "model", "parts": [{"text": _text(answers)}, {"functionCall": _call(answers)}]}
    result = {"role": "user", "parts": [{"functionResponse": {"name": "write", "response": {"output": "written"}}}]}
    client.post(f"{STREAM}?alt=sse", json=_body(_user(PROMPT), turn, result))
    sent = json.loads(upstream.received[-1])["contents"]
    assert sent[1]["parts"][0]["text"] == "You said: " + masked_prompt
    assert sent[1]["parts"][1]["functionCall"]["args"] == {"content": masked_prompt}
    _never_sent(upstream)


def test_token_counts_and_embeddings_are_masked(client, upstream):
    counted = client.post("/gemini/v1beta/models/gemini-2.5-flash:countTokens", json={"contents": [_user(PROMPT)]})
    assert counted.json() == {"totalTokens": 12}
    embedded = client.post(
        "/gemini/v1beta/models/gemini-embedding-001:embedContent", json={"content": {"parts": [{"text": PROMPT}]}}
    )
    assert embedded.status_code == 200
    _never_sent(upstream)


def test_what_latet_does_not_read_is_refused_in_googles_words(client, upstream):
    before = len(upstream.received)
    r = client.post("/gemini/v1beta/interactions", json={"model": "gemini-3-pro", "input": PROMPT})
    assert r.status_code == 400
    error = r.json()["error"]
    assert (error["code"], error["status"]) == (400, "INVALID_ARGUMENT") and error["message"].startswith("Latet")
    assert len(upstream.received) == before
    listed = client.get("/gemini/v1beta/models", headers={"x-goog-api-key": KEY})
    assert listed.status_code == 200  # no body: nothing to read


@pytest.fixture
def runtime(tmp_path, monkeypatch, upstream):
    monkeypatch.setenv("LATET_ROOT_KEY", base64.b64encode(ROOT_KEY).decode())
    rt = make_runtime(
        Config(identity=IdentityConfig(enabled=False)), data=tmp_path / "data", config_file=tmp_path / "config.yaml"
    )
    rt.gateway.upstreams = _routes(upstream)
    rt.gateway.capture_dir = tmp_path / "capture"
    yield rt
    rt.close()


def test_the_key_is_in_no_record(runtime, upstream, tmp_path):
    headers = {"user-agent": "GeminiCLI/0.64.0 (win32; x64)"}
    with TestClient(create_app(runtime.gateway), base_url="http://127.0.0.1:5283") as client:
        r = client.post(f"{STREAM}?alt=sse&key={KEY}", json=_body(_user(PROMPT)), headers=headers)
        assert r.status_code == 200
    assert upstream.requests[-1]["query"] == f"alt=sse&key={KEY}"
    runtime.recorder.drain()
    [last] = runtime.exchanges.list(limit=1)[0]
    assert last["agent"] == "gemini-cli" and last["path"] == "/{destination}/{version}/models/{model}:{operation}"
    assert KEY not in json.dumps(last)
    captured = "".join(path.read_text("utf-8") for path in (tmp_path / "capture").iterdir())
    assert captured and KEY not in captured


def test_the_protected_agents_page_knows_gemini_cli(runtime, monkeypatch):
    from .test_dashboard_e2e import API, _login

    monkeypatch.setattr("latet.integrations.agents.ALL", {})
    monkeypatch.setattr(
        "latet.integrations.agents.shutil.which", lambda name: "C:/bin/gemini.cmd" if name == "gemini" else None
    )
    monkeypatch.setattr("latet.integrations.agents._version", lambda exe: "0.64.0")
    with TestClient(create_app(runtime.gateway), base_url="http://127.0.0.1:5283") as client:
        _login(client, runtime)
        view = client.get(f"{API}/integrations").json()
    [gemini] = [agent for agent in view["agents"] if agent["id"] == "gemini"]
    assert (gemini["name"], gemini["installed"], gemini["version"], gemini["status"]) == (
        "Gemini CLI",
        True,
        "0.64.0",
        "wrapper",
    )
    assert "latet gemini" in gemini["route"]["summary"]


def test_the_protected_agents_page_gets_each_note_s_code_and_parameters_beside_its_english(
    runtime, monkeypatch, tmp_path
):
    """An agent's notes and its route's, in English as before (`notes`, for a dashboard that knows no code), and with
    their codes and parameters (`notes_coded`), which the dashboard words in the reader's language."""
    from latet.integrations.agents import ClaudeCode, Codex
    from latet.integrations.base import AgentInfo
    from latet.integrations.routes import ClaudeRoute, CodexRoute, local_note

    from .test_dashboard_e2e import API, _login

    local = "localhost:4000, on this computer: left as it is"
    monkeypatch.setattr(ClaudeCode, "detect", lambda self: AgentInfo("claude", "Claude Code", True, "2.1.4"))
    monkeypatch.setattr(ClaudeCode, "status", lambda self, **_: "applied")
    monkeypatch.setattr(
        ClaudeCode,
        "route",
        lambda self, *_, **__: ClaudeRoute("local", {}, local, note=local_note("http://localhost:4000")),
    )
    monkeypatch.setattr(Codex, "status", lambda self: "applied")
    ollama = CodexRoute(summary="OpenAI: Latet goes in front of it", notes=[local_note("http://localhost:11434/v1")])
    monkeypatch.setattr(Codex, "route", lambda self, *_, **__: ollama)
    monkeypatch.setattr("latet.integrations.agents.ALL", {"claude": ClaudeCode(), "codex": Codex()})
    monkeypatch.setattr("latet.integrations.agents.shutil.which", lambda name: f"C:/bin/{name}.cmd")
    monkeypatch.setattr("latet.integrations.agents._version", lambda exe: "0.64.0")
    monkeypatch.setattr("latet.wrappers.codex_version", lambda exe="codex": (0, 110, 0))
    monkeypatch.setattr("latet.wrappers.gemini_choice", lambda cwd=None: (None, None))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))  # no Codex Desktop
    with TestClient(create_app(runtime.gateway), base_url="http://127.0.0.1:5283") as client:
        _login(client, runtime)
        view = client.get(f"{API}/integrations").json()
    agents = {agent["id"]: agent for agent in view["agents"]}
    claude, codex, gemini = agents["claude"], agents["codex"], agents["gemini"]
    [old] = [note for note in codex["notes"] if "0.115" in note]
    assert old == "Codex older than 0.115 ignores openai_base_url: update it (`npm i -g @openai/codex`)."
    assert {"code": "codex-outdated", "params": {"version": "0.115", "command": "npm i -g @openai/codex"},
            "text": old} in codex["notes_coded"]  # fmt: skip
    assert [note["text"] for note in codex["notes_coded"]] == codex["notes"]
    for route, host, url in ((claude["route"], "localhost:4000", "http://localhost:4000"),
                             (codex["route"], "localhost:11434", "http://localhost:11434/v1")):  # fmt: skip
        [proxy] = route["notes"]
        command = f'latet config add upstreams "{{name: local-proxy, url: {url}}}"'
        assert route["notes_coded"] == [
            {"code": "local-address", "params": {"host": host, "command": command}, "text": proxy}
        ]
    assert claude["notes"] == claude["notes_coded"] == []
    [unchosen] = gemini["route"]["notes"]
    assert gemini["route"]["notes_coded"] == [
        {"code": "gemini-auth-unchosen", "params": {"command": "latet gemini"}, "text": unchosen}
    ]


def test_the_protected_agents_page_gets_each_route_and_check_coded_beside_its_english(runtime, monkeypatch):
    """The route column and the health checks, in English as before (for a dashboard that knows no code), and with
    their codes and parameters (`summary_coded`, `problem_coded`, `title_coded`, `detail_coded`), a message named in
    another nested as its own. What is not a coded message (a route that could not be read, a check group that raised)
    has code null and is shown in English; an empty summary has none."""
    from latet.doctor import checks
    from latet.integrations.agents import ClaudeCode, Codex
    from latet.integrations.base import AgentInfo
    from latet.integrations.notes import Note
    from latet.integrations.routes import CodexRoute
    from latet.service import autostart

    from .test_dashboard_e2e import API, _login

    def unread(self, *_, **__):
        raise ValueError("settings.json cannot be read")

    def check_engine():  # a group that raises: its check is named after it
        raise RuntimeError("no engine")

    port = Note("port-latet", port="5283")
    monkeypatch.setattr(checks, "check_port", lambda: [checks.Check(checks.OK, Note("check-port"), port)])
    monkeypatch.setattr(checks, "check_engine", check_engine)
    monkeypatch.setattr(autostart, "installed", lambda: False)
    refused = Note("route-refused", var="openai_base_url", host="llm.acme.com", reason=Note("destination-http"))
    problem = Note("codex-in-file", name="config.toml", problem=refused)
    monkeypatch.setattr(ClaudeCode, "detect", lambda self: AgentInfo("claude", "Claude Code", True, "2.1.4"))
    monkeypatch.setattr(ClaudeCode, "status", lambda self, **_: "applied")
    monkeypatch.setattr(ClaudeCode, "route", unread)
    monkeypatch.setattr(Codex, "detect", lambda self: AgentInfo("codex", "Codex", True, "0.118.0"))
    monkeypatch.setattr(Codex, "status", lambda self: "not applied")
    monkeypatch.setattr(Codex, "route", lambda self, *_, **__: CodexRoute(problem=problem))
    monkeypatch.setattr("latet.integrations.agents.ALL", {"claude": ClaudeCode(), "codex": Codex()})
    monkeypatch.setattr("latet.integrations.agents.shutil.which", lambda name: f"C:/bin/{name}.cmd")
    monkeypatch.setattr("latet.integrations.agents._version", lambda exe: "0.64.0")
    monkeypatch.setattr("latet.wrappers.gemini_choice", lambda cwd=None: ("gemini-api-key", "settings.json"))
    with TestClient(create_app(runtime.gateway), base_url="http://127.0.0.1:5283") as client:
        _login(client, runtime)
        view = client.get(f"{API}/integrations").json()
    said = {check["title"]: check for check in view["checks"]}
    daemon, engine, login = said["Daemon"], said["Engine"], said["Start at login"]
    assert daemon["detail"] == f"running on 127.0.0.1:{runtime.gateway.port}, masking"
    assert (daemon["title_coded"], daemon["detail_coded"]) == (
        {"code": "check-daemon", "params": {}, "text": "Daemon"},
        {"code": "daemon-running", "params": {"port": str(runtime.gateway.port)}, "text": daemon["detail"]},
    )
    assert said["Port"]["title_coded"] == {"code": "check-port", "params": {}, "text": "Port"}
    assert said["Port"]["detail_coded"] == {"code": "port-latet", "params": {"port": "5283"}, "text": str(port)}
    assert engine["detail"] == repr(RuntimeError("no engine"))
    assert (engine["title_coded"], engine["detail_coded"]) == (
        {"code": None, "params": {}, "text": "Engine"},
        {"code": None, "params": {}, "text": engine["detail"]},
    )
    assert login["detail"] == "not installed: `latet service install`"
    assert (login["title_coded"]["code"], login["detail_coded"]) == (
        "check-autostart",
        {"code": "autostart-missing", "params": {}, "text": login["detail"]},
    )
    agents = {agent["id"]: agent for agent in view["agents"]}
    claude, codex, gemini = agents["claude"]["route"], agents["codex"]["route"], agents["gemini"]["route"]
    assert claude["problem"] == repr(ValueError("settings.json cannot be read")) and claude["summary"] is None
    assert (claude["summary_coded"], claude["problem_coded"]) == (
        None,
        {"code": None, "params": {}, "text": claude["problem"]},
    )
    assert codex["problem"] == str(problem) and codex["summary"] == "" and codex["summary_coded"] is None
    assert codex["problem_coded"] == {
        "code": "codex-in-file",
        "params": {
            "name": "config.toml",
            "problem": {
                "code": "route-refused",
                "params": {
                    "var": "openai_base_url",
                    "host": "llm.acme.com",
                    "reason": {"code": "destination-http", "params": {}, "text": str(Note("destination-http"))},
                },
                "text": str(refused),
            },
        },
        "text": str(problem),
    }
    assert gemini["summary_coded"] == {"code": "gemini-api-key", "params": {}, "text": gemini["summary"]}
    assert gemini["problem"] is None and gemini["problem_coded"] is None


def test_start_at_login_installed_is_coded_for_the_dashboard_beside_its_english(runtime, monkeypatch):
    from latet.doctor import checks
    from latet.integrations.notes import Note
    from latet.service import autostart

    from .test_dashboard_e2e import API, _login

    port = Note("port-latet", port="5283")
    monkeypatch.setattr(checks, "check_port", lambda: [checks.Check(checks.OK, Note("check-port"), port)])
    monkeypatch.setattr(checks, "check_engine", lambda: [])
    monkeypatch.setattr(autostart, "installed", lambda: True)
    monkeypatch.setattr("latet.integrations.agents.ALL", {})
    monkeypatch.setattr("latet.wrappers.gemini_choice", lambda cwd=None: ("gemini-api-key", "settings.json"))
    monkeypatch.setattr("latet.integrations.agents.shutil.which", lambda name: None)
    with TestClient(create_app(runtime.gateway), base_url="http://127.0.0.1:5283") as client:
        _login(client, runtime)
        view = client.get(f"{API}/integrations").json()
    [login] = [check for check in view["checks"] if check["title"] == "Start at login"]
    assert (login["status"], login["detail"]) == ("ok", "installed")
    assert (login["title_coded"], login["detail_coded"]) == (
        {"code": "check-autostart", "params": {}, "text": "Start at login"},
        {"code": "autostart-installed", "params": {}, "text": "installed"},
    )
