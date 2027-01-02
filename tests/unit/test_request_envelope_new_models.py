"""A new model in a request's path (``notes/unknown-values-design.md`` §1, model ids "in the body and in the path"): the
envelope's model step (``request_profiles._model``) names a model outside the vocabulary that keeps a family Latet reads
(``new_parts.new_path_model``: Gemini's API, Bedrock, Vertex, a first-party model read) as a new part, kind ``model``,
placed at ``path``, its name shown, under ``unknown_members: check`` and ``ask`` alike (§2: a new model asks under
``check`` too), and refuses it as ``envelope-new-model`` under ``refuse``. ``model_ids``' closed grammars are not
widened: an account's model (an ARN, an ``ft:`` model, a Vertex project), a new family, a Bedrock inference profile and
the model cursors of a list stay as they were, and a request_resources row still admits its model with no part. A
request carrying such a part waits for a person's approval: its decision blocks it (``body-new-parts-waiting``)."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from latet.config import Config, IdentityConfig, ProjectEntry
from latet.gateway import coverage, model_ids, request_audit
from latet.gateway import request_profiles as rp
from latet.gateway.body_coverage import _SAFE_CODES, UnknownMembers
from latet.gateway.cloud import BedrockUpstream, VertexUpstream
from latet.gateway.coverage import Envelope, EnvelopeRefused, inventory
from latet.gateway.new_parts import NewPart
from latet.gateway.prepared import Prepared
from latet.gateway.routes import DEFAULT_UPSTREAMS, Upstream

from .test_request_coverage import counts, gateway

MODES: tuple[UnknownMembers, ...] = ("check", "ask", "refuse")
WAITS: tuple[UnknownMembers, ...] = ("check", "ask")
GEMINI = Upstream("gemini", "/gemini", "https://generativelanguage.googleapis.com")
ANTHROPIC = Upstream("anthropic", "/anthropic", "https://api.anthropic.com")
OPENAI = Upstream("openai", "/openai", "https://api.openai.com")
CHATGPT = next(route for route in DEFAULT_UPSTREAMS if route.name == "chatgpt")
# A destination of a company's own, whose cloud paths are read as Bedrock's and Vertex's (``_company_cloud``).
COMPANY = Upstream("company", "/company", "https://models.company.invalid")
PROJECT = frozenset({("project", "acme-project")})
VERTEX = "/vertex/v1/projects/acme-project/locations/us-east5/publishers/anthropic/models/{model}:rawPredict"
# Outside the vocabulary, in the families it reads: gemini-4-pro, the plan's example, is in Gemini's grammar now.
NEW_GEMINI = "gemini-4-ultra"
NEW_CLAUDE = "claude-nova-1"
BEDROCK_ARN = "arn%3Aaws%3Abedrock%3Aus-east-1%3A123456789012%3Aapplication-inference-profile%2Fabc123def456"
# A new Claude on Bedrock whose name is 64 characters, the id 86: past what a card shows as word-like.
LONG_BEDROCK = "us-gov.anthropic.claude" + "-abcdefghijkl" * 4 + "-12345-v1:0"


def _admit(upstream: Upstream, method: str, path: str, mode: UnknownMembers, **options: Any) -> rp.Admission:
    query = options.pop("query", b"")
    headers = tuple((k.encode("latin-1"), v.encode("latin-1")) for k, v in options.pop("headers", ()))
    body = b"" if method == "GET" else b"{}"
    envelope = Envelope("http", method, path.encode(), query, headers, body, upstream.name)
    admission = rp.admit(inventory(envelope), upstream, unknown_members=mode)
    # A model part is approved by its name alone (Ruling R19): every one shows it.
    assert all(part.shown is not None for part in admission.new_parts if part.kind == "model")
    return admission


def _refused(upstream: Upstream, method: str, path: str, mode: UnknownMembers, **options: Any) -> str:
    with pytest.raises(EnvelopeRefused) as caught:
        _admit(upstream, method, path, mode, **options)
    return caught.value.code


def _part(shown: str, kind: str) -> NewPart:
    return NewPart("model", "path", "", "string", shown, len(shown), f"path.{kind}")


def test_a_new_gemini_model_in_the_path():
    """Its call and its model read alike: a part under ``check`` and ``ask``, ``envelope-new-model`` under ``refuse``;
    a model the vocabulary holds gives none. Neither the admission's repr nor the part's names the model."""
    assert model_ids.path_model("google", "gemini-4-pro")
    assert _admit(GEMINI, "POST", "/gemini/v1beta/models/gemini-4-pro:generateContent", "ask").new_parts == ()
    for method, path in (
        ("POST", f"/gemini/v1beta/models/{NEW_GEMINI}:generateContent"),
        ("POST", f"/gemini/v1/models/{NEW_GEMINI}%3AstreamGenerateContent"),
        ("GET", f"/gemini/v1beta/models/{NEW_GEMINI}"),
    ):
        for mode in WAITS:
            admission = _admit(GEMINI, method, path, mode)
            assert admission.new_parts == (_part(NEW_GEMINI, "google"),), (method, path, mode)
            assert admission.profile.family == "gemini" and "{model}" in admission.profile.template
            assert NEW_GEMINI not in repr(admission) and NEW_GEMINI not in repr(admission.new_parts)
        assert _refused(GEMINI, method, path, "refuse") == "envelope-new-model"


@pytest.mark.parametrize(
    ("upstream", "path", "shown", "kind"),
    [
        (BedrockUpstream(), "/bedrock/us-east-1/model/us.anthropic.claude-nova-1-v1%3A0/invoke",
         "us.anthropic.claude-nova-1-v1:0", "bedrock"),
        # The newest form, with no version; another geography of model_ids.BEDROCK_GEOGRAPHIES.
        (BedrockUpstream(), "/bedrock/us-east-1/model/anthropic.claude-nova-1/invoke-with-response-stream",
         "anthropic.claude-nova-1", "bedrock"),
        (BedrockUpstream(), "/bedrock/ap-northeast-1/model/jp.anthropic.claude-nova-1-v1%3A0/count-tokens",
         "jp.anthropic.claude-nova-1-v1:0", "bedrock"),
        (VertexUpstream(envelope_expected=PROJECT), VERTEX.format(model=NEW_CLAUDE), NEW_CLAUDE, "vertex"),
        # Shown as they are though no word-like value (Ruling R19): Vertex's dated snapshot, a long Bedrock id. The
        # grammars that read them are bounded and hold no free text.
        (VertexUpstream(envelope_expected=PROJECT), VERTEX.format(model=f"{NEW_CLAUDE}@20261201"),
         f"{NEW_CLAUDE}@20261201", "vertex"),
        (BedrockUpstream(), f"/bedrock/us-east-1/model/{LONG_BEDROCK.replace(':', '%3A')}/invoke", LONG_BEDROCK,
         "bedrock"),
        (COMPANY, "/company/model/eu.anthropic.claude-nova-1-v2%3A0/invoke", "eu.anthropic.claude-nova-1-v2:0",
         "bedrock"),
        (Upstream("company", "/company", "https://models.company.invalid", envelope_expected=PROJECT),
         "/company/v1/projects/acme-project/locations/us-east5/publishers/anthropic/models/claude-nova-1:rawPredict",
         NEW_CLAUDE, "vertex"),
    ],
)  # fmt: skip
def test_new_bedrock_and_vertex_models_in_the_path(upstream, path, shown, kind):
    for mode in WAITS:
        admission = _admit(upstream, "POST", path, mode)
        assert admission.new_parts == (_part(shown, kind),), mode
        assert "{model}" in admission.profile.template
    assert _refused(upstream, "POST", path, "refuse") == "envelope-new-model"


@pytest.mark.parametrize(
    ("upstream", "path", "shown", "kind"),
    [
        (ANTHROPIC, f"/anthropic/v1/models/{NEW_CLAUDE}", NEW_CLAUDE, "anthropic"),
        (OPENAI, "/openai/v1/models/gpt-6.3-nova", "gpt-6.3-nova", "openai"),
    ],
)
def test_a_new_model_read_on_a_first_party_api(upstream, path, shown, kind):
    for mode in WAITS:
        assert _admit(upstream, "GET", path, mode).new_parts == (_part(shown, kind),)
    assert _refused(upstream, "GET", path, "refuse") == "envelope-new-model"


@pytest.mark.parametrize(
    ("upstream", "method", "path"),
    [
        (BedrockUpstream(), "POST", f"/bedrock/us-east-1/model/{BEDROCK_ARN}/invoke"),
        # A Bedrock inference profile is never a new model, whatever its name.
        (BedrockUpstream(), "GET", "/bedrock/us-east-1/inference-profiles/us.anthropic.claude-nova-1-v1%3A0"),
        # An unlisted project refuses first, whatever model it names.
        (VertexUpstream(), "POST", VERTEX.format(model=NEW_CLAUDE)),
        (COMPANY, "POST", VERTEX.replace("/vertex/", "/company/").format(model=NEW_CLAUDE)),
        (OPENAI, "GET", "/openai/v1/models/ft:gpt-4o:acme:custom"),
        # A new family or vendor stays a release.
        (GEMINI, "POST", "/gemini/v1beta/models/gemma-4-27b:generateContent"),
        (OPENAI, "GET", "/openai/v1/models/chatgpt-6o-latest-nova"),
    ],
)
def test_account_models_stay_resources(upstream, method, path):
    for mode in MODES:
        assert _refused(upstream, method, path, mode) == "envelope-resource", mode


def test_a_request_resources_row_still_admits_with_no_part():
    gemini = Upstream(GEMINI.name, GEMINI.prefix, GEMINI.base_url, envelope_expected=frozenset({("model", NEW_GEMINI)}))
    bedrock = BedrockUpstream(envelope_expected=frozenset({("model", "us.anthropic.claude-nova-1-v1:0")}))
    for mode in MODES:
        admission = _admit(gemini, "POST", f"/gemini/v1beta/models/{NEW_GEMINI}:generateContent", mode)
        assert admission.new_parts == ()
        admission = _admit(bedrock, "POST", "/bedrock/us-east-1/model/us.anthropic.claude-nova-1-v1%3A0/invoke", mode)
        assert admission.new_parts == ()


def test_cursors_stay_closed():
    """A model list's cursors and Codex's routing hint read the vocabulary's closed grammars alone (§1): a new model
    there is refused as before, in every mode, and no part is made."""
    for mode in MODES:
        for cursor in ("after_id", "before_id"):
            query = f"{cursor}={NEW_CLAUDE}".encode()
            assert _refused(ANTHROPIC, "GET", "/anthropic/v1/models", mode, query=query) == "envelope-query-value"
        assert _admit(ANTHROPIC, "GET", "/anthropic/v1/models", mode, query=b"after_id=claude-opus-4-6").new_parts == ()
        hint = [("x-codex-routing-hint", "model=gpt-6.3-nova")]
        path = "/backend-api/codex/responses"
        assert _refused(CHATGPT, "POST", path, mode, headers=hint) == "envelope-header-value"


def test_the_new_code_is_in_every_table():
    numbers = request_audit._REASON_CODES
    assert coverage.ENVELOPE_STATUSES["envelope-new-model"] == 400 == EnvelopeRefused("envelope-new-model").status
    assert "envelope-new-model" in _SAFE_CODES
    assert numbers["envelope-new-model"] not in {
        number for code, number in numbers.items() if code != "envelope-new-model"
    }
    assert EnvelopeRefused("envelope-new-model").agent_message() == "request envelope refused (envelope-new-model)"


# --- through the gateway: blocked while it waits ---------------------------------------------------------------------

GEMINI_BODY = json.dumps({"contents": [{"role": "user", "parts": [{"text": "hello"}]}]})


@pytest.mark.parametrize("method", ["POST", "GET"])
@pytest.mark.parametrize("mode", MODES)
def test_a_new_path_model_is_never_sent_while_it_waits(mode, method):
    """Under ``check`` and ``ask`` its request waits, blocked at its decision, its agent told so in Latet's words
    (``forward.waiting_words``); under ``refuse`` its admission refuses it. Nothing is sent, and the answer never names
    the model; a model the vocabulary holds goes on as before."""
    from latet.gateway.forward import waiting_words

    upstream = Upstream(GEMINI.name, GEMINI.prefix, GEMINI.base_url)
    target = f"/gemini/v1beta/models/{NEW_GEMINI}" + (":generateContent" if method == "POST" else "")
    with gateway(upstream=upstream) as (client, transport, made, mediator):
        mediator.unknown_members = mode
        body = GEMINI_BODY if method == "POST" else None
        response = client.request(method, target, content=body, headers={"content-type": "application/json"})
        assert response.status_code == 400 and counts(made)[1] == 0 and transport.sent == []
        words = (
            "request envelope refused (envelope-new-model)"
            if mode == "refuse"
            else waiting_words("Your agent", 1, security=False)
        )
        assert words in response.text and NEW_GEMINI not in response.text
        known = target.replace(NEW_GEMINI, "gemini-2.5-flash")
        response = client.request(method, known, content=body, headers={"content-type": "application/json"})
        assert counts(made)[1] == 1 and len(transport.sent) == 1, response.text


@pytest.fixture
def runtime(tmp_path: Path) -> Iterator[Any]:
    from latet.runtime import make_runtime

    made = []

    def make(**settings: Any) -> Any:
        settings = {"unknown_members": "check", **settings}  # 0.15.0's rule, chosen on 0.16.0 (revision 1)
        config = Config(identity=IdentityConfig(enabled=False), ner="off", settings_revision=1, **settings)
        folder = tmp_path / f"rt-{len(made)}"
        made.append(make_runtime(config, data=folder, config_file=folder / "config.yaml"))
        return made[-1]

    yield make
    for rt in made:
        rt.close()


def test_a_project_that_refuses_refuses_its_envelope_s_new_model(runtime, tmp_path):
    """The admission reads the settings' way (here ``check``), the request's project only once its preparation knows
    it: a project set to ``refuse`` refuses the part its admission found as ``envelope-new-model``, another folder's
    request waits (nothing refuses it as it is prepared: its decision blocks it). The parts are carried in
    ``Prepared.new_parts``."""
    shop, other = tmp_path / "shop", tmp_path / "other"
    shop.mkdir()
    other.mkdir()
    rt = runtime(projects=[ProjectEntry(path=str(shop), unknown_members="refuse")])
    part = _part(NEW_GEMINI, "google")
    found = {}
    for folder in (shop, other):
        body = {"contents": [{"role": "user", "parts": [{"text": f"hello from {folder.name}"}]}]}
        prepared = rt.mediator.prepare_http(
            GEMINI,
            "POST",
            f"/gemini/v1beta/models/{NEW_GEMINI}:generateContent",
            {"x-latet-project": str(folder), "content-type": "application/json"},
            json.dumps(body).encode(),
            (),
            envelope_parts=(part,),
        )
        found[folder.name] = (prepared.block_reason, prepared.envelope_refusal, prepared.unknown_members)
        assert prepared.new_parts == (part,)
    assert not next(field for field in dataclasses.fields(Prepared) if field.name == "new_parts").repr
    assert found == {
        "shop": ("request envelope refused (envelope-new-model)", "envelope-new-model", "refuse"),
        "other": (None, None, "check"),
    }
