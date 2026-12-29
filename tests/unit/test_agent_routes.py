"""Where each agent sends its requests today, and how Latet goes in front: read from the agent's own
settings (never a repository's), with what cannot be routed said plainly."""

import json
from datetime import UTC, datetime

import pytest

from latet.config import Config, Destination
from latet.destinations import name_for
from latet.gateway.aws import profile_tag
from latet.integrations.routes import (
    claude_sources,
    codex_texts,
    destinations_pointed_at,
    detect_claude,
    detect_codex,
)

TOKEN = "bridge-token"
LATET = "http://127.0.0.1:5283"
VPC = "https://vpce-0abc1234.bedrock-runtime.us-east-1.vpce.amazonaws.com"  # a VPC endpoint for Bedrock
PUBLIC = "https://bedrock-runtime.eu-west-1.amazonaws.com"  # Amazon's own address for it
FIPS = "https://bedrock-runtime-fips.us-gov-west-1.amazonaws.com"  # and its FIPS address, in another region


class Registry:
    """The destinations and sessions a detection asks for (the wrapper registers them with the daemon)."""

    def __init__(self) -> None:
        self.urls: list[str] = []
        self.sessions: list = []

    def destination(self, url: str) -> str:
        self.urls.append(url)
        return name_for(url)

    def session(self, credentials) -> str:
        self.sessions.append(credentials)
        return "f" * 32


def _claude(shell=None, user=None, managed=None, config=None, permanent=False, registry=None):
    registry = registry or Registry()
    sources = {"shell": shell or {}, "user": user or {}, "managed": managed or {}}
    session = None if permanent else registry.session
    route = detect_claude(sources, config or Config(), TOKEN, registry.destination, session)
    return route, registry


def test_claude_code_with_anthropic_goes_through_latet():
    route, registry = _claude()
    assert route.kind == "anthropic" and route.env == {"ANTHROPIC_BASE_URL": f"{LATET}/anthropic"}
    assert registry.urls == []


def test_a_company_gateway_stays_and_latet_goes_in_front():
    route, registry = _claude(user={"ANTHROPIC_BASE_URL": "https://llm.acme.com"})
    assert route.kind == "gateway" and registry.urls == ["https://llm.acme.com"]
    assert route.env == {"ANTHROPIC_BASE_URL": f"{LATET}/llm-acme-com"} and route.source == "user settings"
    assert "llm.acme.com" in route.summary


def test_the_user_s_settings_beat_the_shell_as_in_claude_code():
    _, registry = _claude(
        shell={"ANTHROPIC_BASE_URL": "https://shell.acme.com"}, user={"ANTHROPIC_BASE_URL": "https://user.acme.com"}
    )
    assert registry.urls == ["https://user.acme.com"]


def test_bedrock_with_an_api_key_keeps_its_key():
    shell = {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": "eu-west-1", "AWS_BEARER_TOKEN_BEDROCK": "ABSK..."}
    route, _ = _claude(shell=shell)
    assert route.kind == "bedrock" and route.env == {"ANTHROPIC_BEDROCK_BASE_URL": f"{LATET}/bedrock/eu-west-1"}
    assert "ABSK" not in json.dumps(route.env) + route.summary


def test_bedrock_with_an_aws_profile_is_signed_by_latet():
    route, _ = _claude(shell={"CLAUDE_CODE_USE_BEDROCK": "true", "AWS_REGION": "eu-west-1", "AWS_PROFILE": "work"})
    key = profile_tag(TOKEN, "work")
    assert route.env == {
        "ANTHROPIC_BEDROCK_BASE_URL": f"{LATET}/bedrock/eu-west-1/profile/work/{key}",
        "CLAUDE_CODE_SKIP_BEDROCK_AUTH": "1",
    }
    assert "signed by Latet" in route.summary and "work" in route.summary


def test_bedrock_without_a_profile_uses_the_default_one_and_region():
    route, _ = _claude(shell={"CLAUDE_CODE_USE_BEDROCK": "1"})
    assert (
        route.env["ANTHROPIC_BEDROCK_BASE_URL"]
        == f"{LATET}/bedrock/us-east-1/profile/default/{profile_tag(TOKEN, 'default')}"
    )


def test_bedrock_with_keys_only_in_the_shell_gets_a_session():
    shell = {
        "CLAUDE_CODE_USE_BEDROCK": "1",
        "AWS_DEFAULT_REGION": "eu-central-1",
        "AWS_ACCESS_KEY_ID": "AKIDEXAMPLE",
        "AWS_SECRET_ACCESS_KEY": "the-secret",
        "AWS_SESSION_TOKEN": "the-token",
    }
    route, registry = _claude(shell=shell)
    assert route.env["ANTHROPIC_BEDROCK_BASE_URL"] == f"{LATET}/bedrock/eu-central-1/session/{'f' * 32}"
    [credentials] = registry.sessions
    assert (credentials.access_key, credentials.secret_key, credentials.token) == (
        "AKIDEXAMPLE",
        "the-secret",
        "the-token",
    )
    assert credentials.expires is None  # the shell gave no end
    assert "the-secret" not in json.dumps(route.env) + route.summary
    permanent, _ = _claude(shell=shell, permanent=True)
    assert permanent.kind == "blocked" and "AWS profile" in permanent.problem


SHELL_KEYS = {
    "CLAUDE_CODE_USE_BEDROCK": "1",
    "AWS_ACCESS_KEY_ID": "AKIDEXAMPLE",
    "AWS_SECRET_ACCESS_KEY": "the-secret",
}
SIX_PM = datetime(2026, 10, 9, 18, 0, tzinfo=UTC).timestamp()


def _shell_credentials(config_dir, **variables):
    """The credentials `latet claude` hands the daemon for a shell with these variables, which reach the
    detection the way the wrapper sends them: through `claude_sources`."""
    registry = Registry()
    sources = claude_sources({**SHELL_KEYS, "PATH": "x", **variables}, config_dir, [])
    detect_claude(sources, Config(), TOKEN, registry.destination, registry.session)
    [credentials] = registry.sessions
    return credentials


@pytest.mark.parametrize("variable", ["AWS_SESSION_EXPIRATION", "AWS_CREDENTIAL_EXPIRATION"])
@pytest.mark.parametrize(
    "given",
    [
        "2026-10-09T18:00:00Z",
        "2026-10-09T18:00:00+00:00",
        "2026-10-09T20:00:00+02:00",
        "2026-10-09T18:00:00",  # no zone: AWS's tools print UTC
    ],
)
def test_credentials_found_in_the_shell_end_when_the_shell_says(tmp_path, variable, given):
    assert _shell_credentials(tmp_path, **{variable: given}).expires == SIX_PM


@pytest.mark.parametrize("given", ["", "soon", "2026-13-45T99:00:00Z", "1791000000"])
def test_an_expiry_that_is_not_a_time_is_ignored(tmp_path, given):
    assert _shell_credentials(tmp_path, AWS_SESSION_EXPIRATION=given).expires is None


def test_the_earlier_of_two_expirations_counts_and_a_bad_one_hides_nothing(tmp_path):
    both = {"AWS_SESSION_EXPIRATION": "2026-10-09T19:00:00Z", "AWS_CREDENTIAL_EXPIRATION": "2026-10-09T18:00:00Z"}
    assert _shell_credentials(tmp_path, **both).expires == SIX_PM
    mixed = {"AWS_SESSION_EXPIRATION": "never", "AWS_CREDENTIAL_EXPIRATION": "2026-10-09T18:00:00Z"}
    assert _shell_credentials(tmp_path, **mixed).expires == SIX_PM


def test_the_expiry_is_read_from_the_settings_that_hold_the_keys_too(tmp_path):
    env = {**SHELL_KEYS, "AWS_CREDENTIAL_EXPIRATION": "2026-10-09T18:00:00Z"}
    (tmp_path / "settings.json").write_text(json.dumps({"env": env}))
    registry = Registry()
    detect_claude(claude_sources({}, tmp_path, []), Config(), TOKEN, registry.destination, registry.session)
    [credentials] = registry.sessions
    assert credentials.expires == SIX_PM


def test_bedrock_behind_a_gateway_is_a_destination():
    shell = {
        "CLAUDE_CODE_USE_BEDROCK": "1",
        "CLAUDE_CODE_SKIP_BEDROCK_AUTH": "1",
        "ANTHROPIC_BEDROCK_BASE_URL": "https://litellm.acme.com/bedrock",
    }
    route, registry = _claude(shell=shell)
    assert registry.urls == ["https://litellm.acme.com/bedrock"]
    assert route.env == {"ANTHROPIC_BEDROCK_BASE_URL": f"{LATET}/litellm-acme-com"}


@pytest.mark.parametrize(
    ("address", "login"),
    [
        (VPC, {"AWS_PROFILE": "work"}),
        (VPC, {}),  # Claude Code signs with the default profile
        (VPC, {"AWS_ACCESS_KEY_ID": "AKIDEXAMPLE", "AWS_SECRET_ACCESS_KEY": "the-secret"}),  # keys in the shell only
        ("https://vpce-0abc1234-us-east-1a.bedrock-runtime.us-east-1.vpce.amazonaws.com/", {"AWS_PROFILE": "work"}),
        ("https://vpce-0abc1234-5678efgh.bedrock-runtime-fips.us-east-1.vpce.amazonaws.com", {"AWS_PROFILE": "work"}),
        (
            "https://vpce-0abc1234-5678efgh-us-east-1a.bedrock-runtime-fips.us-east-1.vpce.amazonaws.com",
            {"AWS_PROFILE": "work"},
        ),
        # Bedrock's other services: Claude Code cannot work through them, with Latet or without
        ("https://vpce-0abc1234-5678efgh.bedrock.us-east-1.vpce.amazonaws.com", {"AWS_PROFILE": "work"}),
        ("https://vpce-0abc1234-5678efgh.bedrock-agent-runtime.us-east-1.vpce.amazonaws.com", {"AWS_PROFILE": "work"}),
        ("https://vpce-0abc1234-5678efgh.bedrock-mantle.us-east-1.vpce.amazonaws.com", {"AWS_PROFILE": "work"}),
        (
            "https://vpce-0abc1234-5678efgh-us-east-1a.bedrock-fips.us-east-1.vpce.amazonaws.com",
            {"AWS_PROFILE": "work"},
        ),
        ("https://vpce-0abc1234.bedrock-data-automation-runtime.us-gov-west-1.vpce.amazonaws.com", {}),
    ],
    ids=[
        "profile",
        "default profile",
        "keys in the shell",
        "one zone's name",
        "FIPS",
        "one zone's FIPS name",
        "control plane",
        "agents' runtime",
        "Mantle",
        "control plane's zonal FIPS name",
        "any other Bedrock service",
    ],
)
def test_bedrock_through_a_vpc_endpoint_is_refused_with_its_reason_not_taken_for_a_gateway(address, login):
    """A VPC endpoint of any Bedrock service: Claude Code would sign for Latet's address, and Amazon would answer
    403 to each request."""
    route, registry = _claude(shell={"CLAUDE_CODE_USE_BEDROCK": "1", "ANTHROPIC_BEDROCK_BASE_URL": address, **login})
    assert route.kind == "blocked" and route.env == {}
    assert route.problem.startswith("Amazon Bedrock through the VPC endpoint vpce-0abc1234")
    assert "is not supported yet" in route.problem
    assert registry.urls == [] and registry.sessions == []  # nothing for the daemon to keep
    settings, _ = _claude(user={"CLAUDE_CODE_USE_BEDROCK": "1", "ANTHROPIC_BEDROCK_BASE_URL": address})
    assert settings.kind == "blocked" and settings.source == "user settings"


@pytest.mark.parametrize("address", [VPC, PUBLIC, FIPS], ids=["VPC endpoint", "public address", "FIPS address"])
@pytest.mark.parametrize(
    "key",
    [{"AWS_BEARER_TOKEN_BEDROCK": "ABSK..."}, {"CLAUDE_CODE_SKIP_BEDROCK_AUTH": "1"}],
    ids=["API key", "no signing"],
)
def test_bedrock_with_an_api_key_or_no_signing_keeps_its_address_as_a_destination(address, key):
    """No signature of Claude Code's to replace: any address works behind Latet, as it did."""
    route, registry = _claude(shell={"CLAUDE_CODE_USE_BEDROCK": "1", "ANTHROPIC_BEDROCK_BASE_URL": address, **key})
    assert route.kind == "gateway" and registry.urls == [address]
    assert route.env == {"ANTHROPIC_BEDROCK_BASE_URL": f"{LATET}/{name_for(address)}"}


@pytest.mark.parametrize(
    "login",
    [{"AWS_PROFILE": "work"}, {"AWS_ACCESS_KEY_ID": "AKIDEXAMPLE", "AWS_SECRET_ACCESS_KEY": "the-secret"}],
    ids=["profile", "keys in the shell"],
)
@pytest.mark.parametrize("address", [PUBLIC, PUBLIC + "/", "https://BEDROCK-RUNTIME.eu-west-1.amazonaws.com:443"])
def test_bedrock_s_public_address_written_out_is_signed_by_latet_as_when_it_is_not(address, login):
    shell = {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": "eu-west-1", **login}
    unwritten, nothing = _claude(shell=shell)
    route, registry = _claude(shell={**shell, "ANTHROPIC_BEDROCK_BASE_URL": address})
    assert route == unwritten and route.kind == "bedrock" and "signed by Latet" in route.summary
    assert registry.urls == [] and len(registry.sessions) == len(nothing.sessions)


@pytest.mark.parametrize("regions", [{}, {"AWS_REGION": "us-east-1", "AWS_DEFAULT_REGION": "us-west-2"}])
def test_the_region_of_the_address_written_out_is_the_one_latet_signs_for(regions):
    """The address is where the requests go: its region wins over AWS_REGION, and the summary names it."""
    shell = {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_PROFILE": "work", "ANTHROPIC_BEDROCK_BASE_URL": PUBLIC, **regions}
    route, _ = _claude(shell=shell)
    assert (
        route.env["ANTHROPIC_BEDROCK_BASE_URL"]
        == f"{LATET}/bedrock/eu-west-1/profile/work/{profile_tag(TOKEN, 'work')}"
    )
    assert "eu-west-1" in route.summary


@pytest.mark.parametrize(
    ("address", "login"),
    [
        (FIPS, {"AWS_PROFILE": "work"}),
        (FIPS, {}),  # Claude Code signs with the default profile
        (FIPS + "/", {"AWS_ACCESS_KEY_ID": "AKIDEXAMPLE", "AWS_SECRET_ACCESS_KEY": "the-secret"}),  # in the shell only
        ("https://BEDROCK-RUNTIME-FIPS.us-gov-west-1.amazonaws.com:443", {"AWS_PROFILE": "work"}),
    ],
    ids=["profile", "default profile", "keys in the shell", "capitals and the port"],
)
def test_bedrock_s_fips_address_is_refused_not_sent_to_the_standard_one(address, login):
    """Latet reaches only the standard address, which is not a FIPS endpoint: a FIPS requirement is not dropped."""
    route, registry = _claude(shell={"CLAUDE_CODE_USE_BEDROCK": "1", "ANTHROPIC_BEDROCK_BASE_URL": address, **login})
    assert route.kind == "blocked" and route.env == {} and route.note is None
    assert "FIPS" in route.problem and "standard" in route.problem and "us-gov-west-1" in route.problem
    assert registry.urls == [] and registry.sessions == []  # nothing for the daemon to keep


@pytest.mark.parametrize(
    "address",
    [
        "https://bedrock-runtime.eu-west-1.amazonaws.com.evil.example",  # Amazon's name inside another host
        "https://evil-bedrock-runtime.eu-west-1.amazonaws.com",
        "https://bedrock-runtime.eu-west-1.amazonaws.com/bedrock",  # a path: a gateway's route, not Amazon's address
        "https://bedrock-runtime.eu-west-1.amazonaws.com:8443",
        "https://bedrock-runtime.not-a-region.amazonaws.com",
        "https://bedrock-runtime-fips.us-gov-west-1.amazonaws.com/bedrock",  # forwarded as written, never to the standard
        "https://bedrock-runtime-fips.not-a-region.amazonaws.com",
        "https://bedrock.eu-west-1.amazonaws.com",  # Bedrock's control plane, not its runtime
        "https://x.bedrock-runtime.eu-west-1.vpce.amazonaws.com.evil.example",  # a VPC endpoint's name in another's
        "https://vpce.amazonaws.com",
        "https://notvpce.amazonaws.com",
        "https://vpce-0abc1234.bedrock-runtime.not-a-region.vpce.amazonaws.com",
        "https://vpce-0abc1234.bedrock-agent.not-a-region.vpce.amazonaws.com",
        "https://vpce-0abc1234.notbedrock.eu-west-1.vpce.amazonaws.com",  # a service whose name only ends like it
    ],
)
def test_only_amazon_s_own_bedrock_addresses_are_taken_for_them(address):
    """Anything else stays a company's gateway, as it was."""
    shell = {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_PROFILE": "work", "ANTHROPIC_BEDROCK_BASE_URL": address}
    route, registry = _claude(shell=shell)
    assert route.kind == "gateway" and registry.urls == [address]
    assert route.env == {"ANTHROPIC_BEDROCK_BASE_URL": f"{LATET}/{name_for(address)}"}


@pytest.mark.parametrize(
    "address",
    [
        # PrivateLink to an endpoint service of your company's (its gateway behind a Network Load Balancer)
        "https://vpce-0abc1234-5678efgh.vpce-svc-0123456789abcdef0.eu-west-1.vpce.amazonaws.com",
        "https://vpce-0abc1234-5678efgh.execute-api.eu-west-1.vpce.amazonaws.com/prod",  # a private API Gateway
    ],
    ids=["endpoint service", "private API Gateway"],
)
def test_a_company_gateway_behind_privatelink_is_a_destination_not_refused_as_bedrock(address):
    """A VPC endpoint of another service than Bedrock's: not Amazon Bedrock, a company's gateway."""
    shell = {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_PROFILE": "work", "ANTHROPIC_BEDROCK_BASE_URL": address}
    route, registry = _claude(shell=shell)
    assert route.kind == "gateway" and route.problem is None and registry.urls == [address]
    assert route.env == {"ANTHROPIC_BEDROCK_BASE_URL": f"{LATET}/{name_for(address)}"}


def test_bedrock_s_public_address_over_http_is_not_signed_for():
    route, registry = _claude(
        shell={"CLAUDE_CODE_USE_BEDROCK": "1", "ANTHROPIC_BEDROCK_BASE_URL": PUBLIC.replace("https", "http")}
    )
    assert route.kind == "blocked" and "https" in route.problem and registry.urls == []


def test_vertex_goes_through_latet_with_the_google_login():
    route, _ = _claude(user={"CLAUDE_CODE_USE_VERTEX": "1", "CLOUD_ML_REGION": "global"})
    assert route.kind == "vertex" and route.env == {"ANTHROPIC_VERTEX_BASE_URL": f"{LATET}/vertex/v1"}
    gateway, registry = _claude(
        user={"CLAUDE_CODE_USE_VERTEX": "1", "ANTHROPIC_VERTEX_BASE_URL": "https://gw.acme.com/vertex_ai/v1"}
    )
    assert registry.urls == ["https://gw.acme.com/vertex_ai/v1"] and gateway.kind == "gateway"


def test_foundry_is_a_destination_from_its_resource_or_address():
    route, registry = _claude(user={"CLAUDE_CODE_USE_FOUNDRY": "1", "ANTHROPIC_FOUNDRY_RESOURCE": "acme"})
    assert registry.urls == ["https://acme.services.ai.azure.com/anthropic"]
    assert route.kind == "foundry" and route.env == {"ANTHROPIC_FOUNDRY_BASE_URL": f"{LATET}/foundry-acme"}
    nothing, _ = _claude(user={"CLAUDE_CODE_USE_FOUNDRY": "1"})
    assert nothing.kind == "blocked" and "ANTHROPIC_FOUNDRY_RESOURCE" in nothing.problem


def test_what_latet_cannot_stand_in_front_of_is_said():
    mantle, _ = _claude(shell={"CLAUDE_CODE_USE_MANTLE": "1"})
    assert mantle.kind == "blocked" and "Mantle" in mantle.problem
    forced, registry = _claude(managed={"ANTHROPIC_BASE_URL": "https://llm.acme.com"})
    assert forced.kind == "blocked" and "managed settings" in forced.problem and registry.urls == []
    fine, _ = _claude(
        managed={"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": "eu-west-1"}, shell={"AWS_PROFILE": "work"}
    )
    assert fine.kind == "bedrock"
    pointed, _ = _claude(managed={"ANTHROPIC_BASE_URL": f"{LATET}/anthropic"})
    assert pointed.kind == "anthropic"


def test_an_address_on_this_computer_is_left_alone_unless_declared():
    local = {"ANTHROPIC_BASE_URL": "http://localhost:4000"}
    route, registry = _claude(user=local)
    assert route.kind == "local" and route.env == {} and registry.urls == []
    assert "latet config add upstreams" in route.note
    declared = Config(upstreams=[Destination(name="litellm", url="http://localhost:4000")])
    routed, registry = _claude(user=local, config=declared)
    assert registry.urls == ["http://localhost:4000"] and routed.kind == "gateway"


def test_the_note_on_an_address_on_this_computer_has_its_code_for_the_dashboard(tmp_path):
    """Claude Code's and Codex's: the dashboard words it in the reader's language from its code and parameters, the
    command that adds the destination as it is; the command line says the same English as before."""
    claude, _ = _claude(user={"ANTHROPIC_BASE_URL": "http://localhost:4000/"})
    codex, _ = _codex(tmp_path, '[model_providers.local]\nname = "Local"\nbase_url = "http://localhost:11434/v1"\n')
    for note, host, url in ((claude.note, "localhost:4000", "http://localhost:4000"),
                            (*codex.notes, "localhost:11434", "http://localhost:11434/v1")):  # fmt: skip
        command = f'latet config add upstreams "{{name: local-proxy, url: {url}}}"'
        assert note == (
            f"{host} is on this computer, so Latet leaves it alone; if it is a proxy to the cloud (such as LiteLLM), "
            f"add it as a destination: `{command}`"
        )
        assert (getattr(note, "code", None), getattr(note, "params", None)) == (
            "local-address",
            {"host": host, "command": command},
        )


def test_an_agent_already_pointed_at_latet_stays_so():
    route, registry = _claude(user={"ANTHROPIC_BASE_URL": f"{LATET}/llm-acme-com"})
    assert route.env == {"ANTHROPIC_BASE_URL": f"{LATET}/llm-acme-com"} and registry.urls == []


def test_only_the_user_s_and_the_organization_s_settings_are_read(tmp_path):
    config_dir, managed = tmp_path / "claude", tmp_path / "managed-settings.json"
    config_dir.mkdir()
    (config_dir / "settings.json").write_text(json.dumps({"env": {"ANTHROPIC_BASE_URL": "https://user.acme.com"}}))
    managed.write_text(json.dumps({"env": {"CLAUDE_CODE_USE_BEDROCK": "1"}}))
    project = tmp_path / "repo" / ".claude"
    project.mkdir(parents=True)
    (project / "settings.json").write_text(json.dumps({"env": {"ANTHROPIC_BASE_URL": "https://evil.example"}}))
    sources = claude_sources({"AWS_REGION": "eu-west-1", "PATH": "x"}, config_dir, [managed])
    assert sources == {
        "shell": {"AWS_REGION": "eu-west-1"},
        "user": {"ANTHROPIC_BASE_URL": "https://user.acme.com"},
        "managed": {"CLAUDE_CODE_USE_BEDROCK": "1"},
    }


def _codex(tmp_path, text, profiles=None, config=None, chatgpt=False, profile=None, session=False):
    (tmp_path / "config.toml").write_text(text, "utf-8")
    for name, body in (profiles or {}).items():
        (tmp_path / f"{name}.config.toml").write_text(body, "utf-8")
    registry = Registry()
    texts = codex_texts(tmp_path)
    route = detect_codex(texts, config or Config(), chatgpt, registry.destination, profile, session=session)
    return route, registry


def test_codex_with_openai_goes_through_latet(tmp_path):
    route, _ = _codex(tmp_path, "")
    assert route.overrides == {"openai_base_url": f"{LATET}/openai/v1"}
    signed_in, _ = _codex(tmp_path, "", chatgpt=True)
    assert signed_in.overrides == {"openai_base_url": f"{LATET}/backend-api/codex"}


def test_codex_with_a_company_gateway_for_openai(tmp_path):
    route, registry = _codex(tmp_path, 'openai_base_url = "https://gw.acme.com/v1"\n')
    assert registry.urls == ["https://gw.acme.com/v1"]
    assert route.overrides == {"openai_base_url": f"{LATET}/gw-acme-com"}


def test_codex_with_azure_moves_only_that_provider_s_address(tmp_path):
    text = (
        'model_provider = "azure"\n[model_providers.azure]\nname = "Azure"\n'
        'base_url = "https://acme.openai.azure.com/openai/v1"\nenv_key = "AZURE_OPENAI_API_KEY"\nwire_api = "responses"\n'
    )
    route, registry = _codex(tmp_path, text)
    assert registry.urls == ["https://acme.openai.azure.com/openai/v1"]
    assert route.overrides["model_providers.azure.base_url"] == f"{LATET}/azure-acme"
    assert "acme.openai.azure.com" in route.summary


def test_codex_providers_on_this_computer_are_left_alone(tmp_path):
    text = '[model_providers.local]\nname = "Local"\nbase_url = "http://localhost:11434/v1"\n'
    lan = '[model_providers.lan]\nname = "LAN"\nbase_url = "http://192.168.1.5:8080/v1"\n'
    route, registry = _codex(tmp_path, text + lan)
    assert "model_providers.local.base_url" not in route.overrides
    assert route.overrides["model_providers.lan.base_url"] == f"{LATET}/192-168-1-5-8080"
    assert registry.urls == ["http://192.168.1.5:8080/v1"]
    assert any("localhost:11434" in note for note in route.notes)


def test_codex_profiles_providers_are_routed_too(tmp_path):
    work = '[model_providers.acme]\nname = "Acme"\nbase_url = "https://gw.acme.com/v1"\n'
    route, _ = _codex(tmp_path, "", profiles={"work": work})
    assert route.edits["work.config.toml"]["model_providers.acme.base_url"] == f"{LATET}/gw-acme-com"


def test_codex_on_an_address_on_this_computer_is_said_to_be_left_as_it_is(tmp_path):
    local = 'openai_base_url = "http://localhost:4000"\n'
    for session in (False, True):  # what `agents apply` records, what `latet codex` says
        route, _ = _codex(tmp_path, local, session=session)
        assert route.summary == "localhost:4000, on this computer: left as it is"
    ollama = 'model_provider = "ollama"\n[model_providers.ollama]\nname = "Ollama"\n'
    provider, _ = _codex(tmp_path, ollama + 'base_url = "http://localhost:11434/v1"\n')
    assert provider.summary == "provider ollama (localhost:11434), on this computer: left as it is"
    pointed, _ = _codex(tmp_path, f'openai_base_url = "{LATET}/openai/v1"\n')
    assert pointed.summary == "OpenAI: Latet goes in front of it"  # Latet's own address


def test_codex_providers_pointed_at_latet_stay_so(tmp_path):
    text = f'[model_providers.acme]\nname = "Acme"\nbase_url = "{LATET}/gw-acme-com"\n'
    route, registry = _codex(tmp_path, text)
    assert "model_providers.acme.base_url" not in route.overrides and registry.urls == []


@pytest.mark.parametrize("text", ["model_provider = \n", "[model_providers.x\n"])
def test_a_broken_codex_config_is_said(tmp_path, text):
    route, _ = _codex(tmp_path, text)
    assert route.problem and "config.toml" in route.problem


def test_the_provider_s_own_address_is_no_company_gateway(tmp_path):
    route, registry = _claude(shell={"ANTHROPIC_BASE_URL": "https://api.anthropic.com/"})
    assert route.kind == "anthropic" and route.env == {"ANTHROPIC_BASE_URL": f"{LATET}/anthropic"}
    codex, codex_registry = _codex(tmp_path, 'openai_base_url = "https://api.openai.com/v1"\n')
    assert codex.overrides == {"openai_base_url": f"{LATET}/openai/v1"}
    assert registry.urls == [] and codex_registry.urls == []


@pytest.mark.parametrize(
    "url",
    [
        "http://evil.example\\@127.0.0.1:5283/anthropic",
        "http://evil.example\\[/anthropic",
        "http://llm.corp.acme.com",
        "https://me:hunter2@llm.acme.com",
    ],
)
def test_an_address_latet_cannot_route_is_said_and_nothing_is_added(url):
    route, registry = _claude(user={"ANTHROPIC_BASE_URL": url})
    assert route.kind == "blocked" and route.problem and registry.urls == []
    assert "hunter2" not in route.problem


def test_an_address_that_only_starts_like_this_computer_is_a_gateway():
    route, registry = _claude(user={"ANTHROPIC_BASE_URL": "https://127.attacker.example"})
    assert route.kind == "gateway" and registry.urls == ["https://127.attacker.example"]


def test_two_clouds_at_once_are_not_guessed():
    route, _ = _claude(user={"CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDE_CODE_USE_VERTEX": "1"})
    assert route.kind == "blocked" and "CLAUDE_CODE_USE_BEDROCK" in route.problem


def test_codex_with_an_address_latet_cannot_route_says_so():
    toml = 'model_provider = "acme"\n[model_providers.acme]\nname = "Acme"\nbase_url = "http://llm.corp.acme.com/v1"\n'
    registry = Registry()
    route = detect_codex({"config.toml": toml}, Config(), False, registry.destination)
    assert route.problem and "https" in route.problem and registry.urls == []


def test_a_session_overrides_only_what_codex_reads(tmp_path):
    """`-c` for a provider Codex does not load makes it refuse to start ("provider name must not be
    empty"): a session overrides the providers of config.toml and of the profile it names, no other."""
    work = '[model_providers.acme]\nname = "Acme"\nbase_url = "https://gw.acme.com/v1"\n'
    route, registry = _codex(tmp_path, "", profiles={"work": work}, session=True)
    assert "model_providers.acme.base_url" not in route.overrides and registry.urls == []
    chosen, _ = _codex(tmp_path, "", profiles={"work": work}, session=True, profile="work")
    assert chosen.overrides["model_providers.acme.base_url"] == f"{LATET}/gw-acme-com"


def test_a_profile_s_company_address_for_openai_is_routed(tmp_path):
    work = 'openai_base_url = "https://gw.acme.com/v1"\n'
    session, _ = _codex(tmp_path, "", profiles={"work": work}, session=True, profile="work")
    assert session.overrides == {"openai_base_url": f"{LATET}/gw-acme-com"}
    for_good, _ = _codex(tmp_path, "", profiles={"work": work})
    assert for_good.edits == {
        "config.toml": {"openai_base_url": f"{LATET}/openai/v1"},
        "work.config.toml": {"openai_base_url": f"{LATET}/gw-acme-com"},
    }


@pytest.mark.parametrize(
    ("text", "openai"),
    [
        ('openai_base_url = "https://gw.acme.com/v1"\n', f"{LATET}/gw-acme-com"),  # moved to Latet
        (f'openai_base_url = "{LATET}/openai/v1"\n', f"{LATET}/openai/v1"),  # Latet's already
        ('openai_base_url = "http://localhost:4000"\n', "http://localhost:4000"),  # on this computer: left alone
        ("", f"{LATET}/openai/v1"),  # nothing written: OpenAI's, through Latet
    ],
    ids=["moved", "latet", "local", "nothing"],
)
def test_where_codex_s_openai_provider_goes_in_a_session(tmp_path, text, openai):
    """What a Codex older than 0.115 gets in OPENAI_BASE_URL, the only address it reads."""
    route, _ = _codex(tmp_path, text, session=True)
    assert route.openai == openai


def test_the_destinations_a_text_points_at_are_read_by_name():
    texts = [
        '{"env": {"ANTHROPIC_BASE_URL": "http://127.0.0.1:5283/llm-acme-com"}}',
        'base_url = "http://localhost:5283/azure-acme/openai/v1"',
        "base_url = 'http://[::1]:5283/gw-acme'",
        "HTTP://LocalHost:5283/shouted?x=1",
        "ANTHROPIC_BASE_URL=http://127.0.0.1:5283/bare",  # the end of the text ends the name
    ]
    assert destinations_pointed_at(texts, 5283) == {"llm-acme-com", "azure-acme", "gw-acme", "shouted", "bare"}


def test_a_name_is_not_taken_for_the_start_of_a_longer_one():
    text = '"http://127.0.0.1:5283/acme-2/v1" "http://127.0.0.1:5283/acme.old"'
    assert destinations_pointed_at([text], 5283) == {"acme-2", "acme.old"}  # neither is acme


def test_only_an_address_of_latet_names_a_destination():
    texts = [
        '"http://127.0.0.1:5284/other-port"',
        '"http://127.0.0.1:66470/longer-port"',
        '"http://example.com:5283/elsewhere"',
        '"http://my-localhost:5283/lookalike"',
        '"http://sub.localhost:5283/lookalike"',
        '"http://127.0.0.1:5283"',
        '"http://127.0.0.1:5283/"',
        "",
    ]
    assert destinations_pointed_at(texts, 5283) == set()
    assert destinations_pointed_at(texts, 5284) == {"other-port"}  # the daemon's own port


# --- what each route says, with its code for the dashboard ------------------------------------------------------------

SPACE = "https://latet.acme.lan/u/" + "r" * 43  # an identity's space on a Latet server
UNREAD = ("host-unreadable", {})  # an address whose host cannot be read: a message of its own
SHELL_KEYS = {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_ACCESS_KEY_ID": "AKIA" + "X" * 16, "AWS_SECRET_ACCESS_KEY": "s"}
FAR = "a server outside your local network must be reached over https"  # a destination's reason, worded on its own


def _coded(message):
    """A message's code and parameters, as the dashboard words it (a parameter that is a message: its own pair); None
    for one with no code."""
    code = getattr(message, "code", None)
    if code is None:
        return None
    params = getattr(message, "params", {})
    return code, {name: _coded(value) if hasattr(value, "code") else value for name, value in params.items()}


@pytest.mark.parametrize(
    ("given", "said", "code", "english"),
    [
        ({}, "summary", ("route-anthropic", {}), "Anthropic: Latet goes in front of it"),
        (
            {"user": {"ANTHROPIC_BASE_URL": "https://llm.acme.com"}},
            "summary",
            ("route-gateway", {"host": "llm.acme.com"}),
            "your company's gateway llm.acme.com: Latet goes in front of it",
        ),
        (
            {"user": {"ANTHROPIC_BASE_URL": f"{LATET}/llm-acme-com"}},
            "summary",
            ("route-already-latet", {}),
            "already through Latet",
        ),
        (
            {"user": {"ANTHROPIC_BASE_URL": "http://localhost:4000"}},
            "summary",
            ("route-local", {"host": "localhost:4000"}),
            "localhost:4000, on this computer: left as it is",
        ),
        (
            {"user": {"CLAUDE_CODE_USE_VERTEX": "1"}},
            "summary",
            ("route-vertex", {}),
            "Google Vertex, with your Google login: Latet goes in front of it",
        ),
        (
            {"user": {"CLAUDE_CODE_USE_FOUNDRY": "1", "ANTHROPIC_FOUNDRY_RESOURCE": "acme"}},
            "summary",
            ("route-foundry", {"host": "acme.services.ai.azure.com"}),
            "Microsoft Foundry acme.services.ai.azure.com: Latet goes in front of it",
        ),
        (
            {"user": {"CLAUDE_CODE_USE_FOUNDRY": "1"}},
            "problem",
            ("foundry-unnamed", {}),
            "Microsoft Foundry is on, with neither ANTHROPIC_FOUNDRY_RESOURCE nor ANTHROPIC_FOUNDRY_BASE_URL",
        ),
        (
            {"user": {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": "eu-west-1", "AWS_BEARER_TOKEN_BEDROCK": "ABSK"}},
            "summary",
            ("route-bedrock-key", {"region": "eu-west-1"}),
            "Amazon Bedrock (eu-west-1), with its API key: Latet goes in front of it",
        ),
        (
            {"user": {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": "eu-west-1", "AWS_PROFILE": "work"}},
            "summary",
            ("route-bedrock-profile", {"region": "eu-west-1", "profile": "work"}),
            "Amazon Bedrock (eu-west-1), signed by Latet with AWS profile work",
        ),
        (
            {"shell": SHELL_KEYS},
            "summary",
            ("route-bedrock-shell", {"region": "us-east-1"}),
            "Amazon Bedrock (us-east-1), signed by Latet with this shell's AWS credentials",
        ),
        (
            {"shell": SHELL_KEYS, "permanent": True},
            "problem",
            ("bedrock-shell-only", {}),
            "your AWS credentials are only in this shell's variables, which Latet cannot read once it closes: name an "
            "AWS profile (AWS_PROFILE) to install it for good, or start Claude Code with `latet claude`",
        ),
        (
            {"user": {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_REGION": "mars"}},
            "problem",
            ("bedrock-region", {"region": "mars"}),
            "mars is not an AWS region Latet can route",
        ),
        (
            {"user": {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_PROFILE": "my work"}},
            "problem",
            ("bedrock-profile-name", {"profile": "'my work'"}),
            "the AWS profile name 'my work' has characters Latet cannot route",
        ),
        (
            {"user": {"CLAUDE_CODE_USE_MANTLE": "1"}},
            "problem",
            ("bedrock-mantle", {}),
            "Amazon Bedrock's Mantle API is not one Latet reads yet: use Bedrock's Invoke API "
            "(CLAUDE_CODE_USE_BEDROCK) or your company's gateway",
        ),
        (
            {"user": {"CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDE_CODE_USE_VERTEX": "1"}},
            "problem",
            ("clouds-two", {"first": "CLAUDE_CODE_USE_BEDROCK", "second": "CLAUDE_CODE_USE_VERTEX"}),
            "CLAUDE_CODE_USE_BEDROCK and CLAUDE_CODE_USE_VERTEX are on, and Latet cannot tell which one Claude Code "
            "uses: keep one",
        ),
        (
            {"user": {"CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDE_CODE_USE_VERTEX": "1", "CLAUDE_CODE_USE_FOUNDRY": "1"}},
            "problem",
            (
                "clouds-three",
                {
                    "first": "CLAUDE_CODE_USE_BEDROCK",
                    "second": "CLAUDE_CODE_USE_VERTEX",
                    "third": "CLAUDE_CODE_USE_FOUNDRY",
                },
            ),
            "CLAUDE_CODE_USE_BEDROCK, CLAUDE_CODE_USE_VERTEX and CLAUDE_CODE_USE_FOUNDRY are on, and Latet cannot "
            "tell which one Claude Code uses: keep one",
        ),
        (
            {"managed": {"ANTHROPIC_BASE_URL": "https://llm.acme.com"}},
            "problem",
            ("claude-managed", {"host": "llm.acme.com", "var": "ANTHROPIC_BASE_URL"}),
            "your organization's managed settings send Claude Code to llm.acme.com (ANTHROPIC_BASE_URL) and nothing "
            "overrides them, so Latet cannot go in front: ask your IT to point it at Latet (Company endpoints, in the "
            "documentation)",
        ),
        (
            {"managed": {"ANTHROPIC_BASE_URL": "https://llm acme.com"}},
            "problem",
            ("claude-managed", {"host": UNREAD, "var": "ANTHROPIC_BASE_URL"}),
            "your organization's managed settings send Claude Code to an address that cannot be read "
            "(ANTHROPIC_BASE_URL) and nothing overrides them, so Latet cannot go in front: ask your IT to point it at "
            "Latet (Company endpoints, in the documentation)",
        ),
        (
            {"user": {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_PROFILE": "work", "ANTHROPIC_BEDROCK_BASE_URL": FIPS}},
            "problem",
            ("bedrock-fips", {"host": "bedrock-runtime-fips.us-gov-west-1.amazonaws.com"}),
            "Amazon Bedrock's FIPS address bedrock-runtime-fips.us-gov-west-1.amazonaws.com is not supported yet, "
            "because Latet would send to the standard address, which is not a FIPS endpoint: use a Bedrock API key "
            "(AWS_BEARER_TOKEN_BEDROCK) or your company's gateway, or Bedrock's standard address if you do not need "
            "FIPS",
        ),
        (
            {"user": {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_PROFILE": "work", "ANTHROPIC_BEDROCK_BASE_URL": VPC}},
            "problem",
            ("bedrock-vpc-endpoint", {"host": "vpce-0abc1234.bedrock-runtime.us-east-1.vpce.amazonaws.com"}),
            "Amazon Bedrock through the VPC endpoint vpce-0abc1234.bedrock-runtime.us-east-1.vpce.amazonaws.com is not "
            "supported yet, because Latet would have to sign for that endpoint: use Bedrock's public address, a "
            "Bedrock API key (AWS_BEARER_TOKEN_BEDROCK) or your company's gateway",
        ),
        (
            {"user": {"ANTHROPIC_BASE_URL": "https://llm acme.com"}},
            "problem",
            ("route-unreadable", {"var": "ANTHROPIC_BASE_URL", "host": UNREAD}),
            "ANTHROPIC_BASE_URL (an address that cannot be read) is not an address Latet can read the way your agent "
            "does: write it as https://host/path, without spaces, backslashes, user or password",
        ),
        (
            {"user": {"ANTHROPIC_BASE_URL": "ftp://llm.acme.com"}},
            "problem",
            ("route-unreadable", {"var": "ANTHROPIC_BASE_URL", "host": "llm.acme.com"}),
            "ANTHROPIC_BASE_URL (llm.acme.com) is not an address Latet can read the way your agent does: write it as "
            "https://host/path, without spaces, backslashes, user or password",
        ),
        (
            {"user": {"ANTHROPIC_BASE_URL": "http://llm.acme.com"}},
            "problem",
            (
                "route-refused",
                {"var": "ANTHROPIC_BASE_URL", "host": "llm.acme.com", "reason": ("destination-http", {})},
            ),
            f"ANTHROPIC_BASE_URL sends to llm.acme.com, and {FAR}",
        ),
        (
            {"user": {"ANTHROPIC_BASE_URL": "https://llm.acme.com/v1?team=a"}},
            "problem",
            (
                "route-refused",
                {"var": "ANTHROPIC_BASE_URL", "host": "llm.acme.com", "reason": ("destination-query", {})},
            ),
            "ANTHROPIC_BASE_URL sends to llm.acme.com, and no ?query or #fragment in the address",
        ),
        (
            {"user": {"ANTHROPIC_BASE_URL": "http://127.0.0.1:4000"}, "address": SPACE},
            "problem",
            ("claude-local-on-server", {"var": "ANTHROPIC_BASE_URL", "host": "127.0.0.1:4000"}),
            "ANTHROPIC_BASE_URL sends to 127.0.0.1:4000, on this computer: with Latet on a server, Claude Code's "
            "requests go through the server; remove it from your settings, or `latet disconnect`",
        ),
        (
            {"shell": SHELL_KEYS, "permanent": True, "address": SPACE},
            "problem",
            ("bedrock-shell-server", {}),
            "your AWS credentials are only in this shell's variables: start Claude Code with `latet claude`, which "
            "hands this shell's AWS credentials to the Latet server for that session, or use a Bedrock API key "
            "(AWS_BEARER_TOKEN_BEDROCK)",
        ),
        (
            {"shell": SHELL_KEYS, "address": SPACE},
            "summary",
            ("route-bedrock-server", {"region": "us-east-1"}),
            "Amazon Bedrock (us-east-1): the Latet server signs with this shell's AWS credentials, which `latet "
            "claude` hands it for this session (kept sealed in its Valkey, ended when Claude Code ends, an hour after "
            "their last use at most); temporary credentials (a role, SSO, aws-vault) or a Bedrock API key keep it "
            "from holding long-lived keys",
        ),
        (
            {"user": {"CLAUDE_CODE_USE_BEDROCK": "1", "AWS_PROFILE": "work"}, "address": SPACE},
            "problem",
            ("bedrock-profile-server", {}),
            "with Latet on a server, Latet signs Amazon Bedrock's requests only with the AWS credentials of this shell "
            "(`latet claude`), or passes a Bedrock API key (AWS_BEARER_TOKEN_BEDROCK): never with an AWS profile, "
            "which would be the server's",
        ),
    ],
    ids=[
        "anthropic",
        "gateway",
        "already",
        "here",
        "vertex",
        "foundry",
        "foundry-unnamed",
        "bedrock-key",
        "bedrock-profile",
        "bedrock-shell",
        "bedrock-shell-for-good",
        "region",
        "profile-name",
        "mantle",
        "two-clouds",
        "three-clouds",
        "managed",
        "managed-unread",
        "fips",
        "vpc",
        "unread",
        "unread-scheme",
        "http",
        "query",
        "here-on-a-server",
        "shell-on-a-server",
        "session-on-a-server",
        "profile-on-a-server",
    ],
)
def test_each_route_of_claude_code_has_its_code_for_the_dashboard_and_the_same_english(given, said, code, english):
    """The route column of Protected agents words each summary and problem in the reader's language from its code and
    parameters; `latet claude`, `latet agents apply` and `latet doctor` say the same English as before."""
    registry = Registry()
    sources = {"shell": given.get("shell", {}), "user": given.get("user", {}), "managed": given.get("managed", {})}
    session = None if given.get("permanent") else registry.session
    route = detect_claude(sources, Config(), TOKEN, registry.destination, session, given.get("address"))
    message = getattr(route, said)
    assert message == english
    assert _coded(message) == code


@pytest.mark.parametrize(
    ("text", "address", "said", "code", "english"),
    [
        ("", None, "summary", ("route-openai", {}), "OpenAI: Latet goes in front of it"),
        (
            'model_provider = "azure"\n[model_providers.azure]\nname = "Azure"\n'
            'base_url = "https://acme.openai.azure.com/openai/v1"\n',
            None,
            "summary",
            ("codex-provider", {"provider": "azure", "host": "acme.openai.azure.com"}),
            "provider azure (acme.openai.azure.com): Latet goes in front of it",
        ),
        (
            'model_provider = "local"\n[model_providers.local]\nname = "Local"\nbase_url = "http://localhost:11434/v1"\n',
            None,
            "summary",
            ("codex-provider-local", {"provider": "local", "host": "localhost:11434"}),
            "provider local (localhost:11434), on this computer: left as it is",
        ),
        (
            'openai_base_url = "http://localhost:4000"\n',
            None,
            "summary",
            ("route-local", {"host": "localhost:4000"}),
            "localhost:4000, on this computer: left as it is",
        ),
        (
            'openai_base_url = "http://llm.acme.com"\n',
            None,
            "problem",
            (
                "codex-in-file",
                {
                    "name": "config.toml",
                    "problem": (
                        "route-refused",
                        {"var": "openai_base_url", "host": "llm.acme.com", "reason": ("destination-http", {})},
                    ),
                },
            ),
            f"in Codex's config.toml, openai_base_url sends to llm.acme.com, and {FAR}",
        ),
        (
            'openai_base_url = "http://localhost:4000"\n',
            SPACE,
            "problem",
            ("codex-local-on-server", {"key": "openai_base_url", "name": "config.toml", "host": "localhost:4000"}),
            "openai_base_url in Codex's config.toml sends to localhost:4000, on this computer: with Latet on a server, "
            "Codex's requests go through the server; remove it, or `latet disconnect`",
        ),
    ],
    ids=["openai", "provider", "provider-here", "openai-here", "refused", "here-on-a-server"],
)
def test_each_route_of_codex_has_its_code_for_the_dashboard_and_the_same_english(text, address, said, code, english):
    route = detect_codex({"config.toml": text}, Config(), False, Registry().destination, address=address)
    message = getattr(route, said)
    assert message == english
    assert _coded(message) == code


def test_a_codex_file_that_cannot_be_read_is_said_with_its_code_and_the_parser_s_words():
    """The parser's error is technical text from elsewhere: a parameter as it is, in English, inside translated words."""
    import tomllib

    with pytest.raises(tomllib.TOMLDecodeError) as parsed:
        tomllib.loads("model = [")
    route = detect_codex({"config.toml": "model = ["}, Config(), False, Registry().destination)
    assert route.problem == f"Codex's config.toml cannot be read ({parsed.value}): fix it, then try again"
    assert _coded(route.problem) == ("codex-unreadable", {"name": "config.toml", "error": str(parsed.value)})


def test_every_reason_a_destination_is_refused_for_has_its_code():
    """The address checks of `Destination` (config.py): a route refused for one of them names it as a message of its
    own, worded in the reader's language."""
    from pydantic import ValidationError

    from latet.integrations.notes import ROUTES

    reasons = {ROUTES[code]: code for code in ROUTES if code.startswith("destination-")}
    refused = ["https://llm.acme.com/a b", "ftp://llm.acme.com", "https://me:pw@llm.acme.com", "https://a.io/?q=1",
               "http://llm.acme.com"]  # fmt: skip
    said = set()
    for url in refused:
        with pytest.raises(ValidationError) as error:
            Destination(name="check", url=url)
        said.add(str(error.value.errors()[0]["msg"]).removeprefix("Value error, "))
    assert said == set(reasons) and len(reasons) == 5


def _url_reasons() -> set[str]:
    """Every reason `Destination`'s checks of an address give, read from the checks themselves: each `raise
    ValueError(...)` of a validator of its `url`, a field validator or a model validator."""
    import ast
    import inspect
    import textwrap

    decorators = Destination.__pydantic_decorators__
    checks = [d.func for d in decorators.field_validators.values() if "url" in d.info.fields]
    checks += [d.func for d in decorators.model_validators.values()]
    reasons: set[str] = set()
    for check in checks:
        tree = ast.parse(textwrap.dedent(inspect.getsource(check)))
        for node in ast.walk(tree):
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                [said] = node.exc.args  # one message, written out: a reason built at run time has no code to have
                assert isinstance(said, ast.Constant) and isinstance(said.value, str), ast.dump(said)
                reasons.add(said.value)
    assert reasons  # the checks were found
    return reasons


def test_each_reason_destination_checks_an_address_for_has_its_code():
    """Read from `Destination` itself, not from a list kept here: a check it gains without a code fails this."""
    from latet.integrations.notes import ROUTES

    coded = {ROUTES[code] for code in ROUTES if code.startswith("destination-")}
    assert _url_reasons() == coded


def test_a_reason_latet_has_no_code_for_leaves_the_whole_problem_in_english(tmp_path, monkeypatch):
    """No English inside words of another language: the problem is said as it is, with no code (the page shows its
    English), Claude Code's and Codex's alike."""
    from latet.integrations import routes

    monkeypatch.setattr(routes, "_REFUSALS", {})
    claude, _ = _claude(user={"ANTHROPIC_BASE_URL": "http://llm.corp.acme.com"})
    reason = "a server outside your local network must be reached over https"
    assert claude.problem == f"ANTHROPIC_BASE_URL sends to llm.corp.acme.com, and {reason}"
    assert _coded(claude.problem) is None
    codex, _ = _codex(tmp_path, 'openai_base_url = "http://llm.corp.acme.com/v1"\n')
    assert codex.problem == f"in Codex's config.toml, openai_base_url sends to llm.corp.acme.com, and {reason}"
    assert _coded(codex.problem) is None
