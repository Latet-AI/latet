"""What `latet agents status`, `latet doctor` and the dashboard's Protected agents say of the agents and of Latet: the
notes on an agent, where its requests go (the route column) and the health checks. Each is its English, as the command
line says it, with a code and the parameters (a command, an address, a version, a nested message) that the dashboard
words it with in the reader's language: `integrations.agentNotes`, `integrations.routeWords` and
`integrations.checkWords` of its five locale files, by `dashboard/src/lib/agentNotes.ts`. A dashboard that does not
know a code shows the English."""

from __future__ import annotations

from collections.abc import Iterable
from string import Formatter
from typing import Any, Self

# Each message's English, by its code, in three groups, each code in one of them only. ``{name}`` is a parameter, the
# same in every language: a command, an address, a host, a variable's or a file's name, a region, a profile, a port, a
# number, or another message (a `Note`, worded first in the same language), never English words. A command is never
# translated, and stays in backticks where the English has it so (the dashboard makes those copyable). The dashboard's
# English says each in the same words (tests/unit/test_agent_notes.py).

# The notes on an agent and on its route.
NOTES: dict[str, str] = {
    "codex-outdated": "Codex older than {version} ignores openai_base_url: update it (`{command}`).",
    "codex-version-unknown": (
        "`{check}` gave no version, and a Codex older than {version} ignores openai_base_url: check that `{check}` "
        "works, or update Codex (`{command}`)."
    ),
    "codex-desktop": "Codex Desktop found: it reads the same config.toml.",
    "opencode-desktop": (
        "OpenCode Desktop reads this configuration: `{apply}` routes it once the app is restarted; `{start}` starts "
        "the command-line OpenCode only."
    ),
    "opencode-api-keys-only": (
        "API-key providers only: OpenCode's ChatGPT sign-in plugin cannot be routed (on the roadmap)."
    ),
    "gemini-auth-unchosen": (
        "no way of reaching its model is chosen in its settings yet: `{command}` offers an API key; a run with -p "
        "needs security.auth.selectedType set first"
    ),
    "local-address": (
        "{host} is on this computer, so Latet leaves it alone; if it is a proxy to the cloud (such as LiteLLM), add it "
        "as a destination: `{command}`"
    ),
    "tutorial-agent": "The tutorial's pretend agent: it works in the sandbox only.",
}

# Where an agent's requests go, or why Latet cannot go in front of it (`latet.integrations.routes`, Gemini CLI's
# route): Claude Code's, Codex's and Gemini CLI's, the ones the dashboard shows.
ROUTES: dict[str, str] = {
    # An address whose host cannot be read, named in another message.
    "host-unreadable": "an address that cannot be read",
    "route-unreadable": (
        "{var} ({host}) is not an address Latet can read the way your agent does: write it as https://host/path, "
        "without spaces, backslashes, user or password"
    ),
    # {reason}: one of a destination's reasons below (one Latet has no code for leaves the problem in English alone).
    "route-refused": "{var} sends to {host}, and {reason}",
    # Why a destination's address is refused (`Destination` of config.py), as its check says it.
    "destination-spaces": "no spaces, control characters or backslashes in the address",
    "destination-scheme": "an https:// address, such as https://llm.acme.com",
    "destination-credentials": "no user or password in the address: the agent sends its own key",
    "destination-query": "no ?query or #fragment in the address",
    "destination-http": "a server outside your local network must be reached over https",
    "route-already-latet": "already through Latet",
    "route-local": "{host}, on this computer: left as it is",
    "route-gateway": "your company's gateway {host}: Latet goes in front of it",
    "route-anthropic": "Anthropic: Latet goes in front of it",
    "route-vertex": "Google Vertex, with your Google login: Latet goes in front of it",
    "route-foundry": "Microsoft Foundry {host}: Latet goes in front of it",
    "route-openai": "OpenAI: Latet goes in front of it",
    "claude-local-on-server": (
        "{var} sends to {host}, on this computer: with Latet on a server, Claude Code's requests go through the "
        "server; remove it from your settings, or `latet disconnect`"
    ),
    "claude-managed": (
        "your organization's managed settings send Claude Code to {host} ({var}) and nothing overrides them, so Latet "
        "cannot go in front: ask your IT to point it at Latet (Company endpoints, in the documentation)"
    ),
    # The clouds switched on at once: two of the three, or the three.
    "clouds-two": "{first} and {second} are on, and Latet cannot tell which one Claude Code uses: keep one",
    "clouds-three": (
        "{first}, {second} and {third} are on, and Latet cannot tell which one Claude Code uses: keep one"
    ),
    "foundry-unnamed": (
        "Microsoft Foundry is on, with neither ANTHROPIC_FOUNDRY_RESOURCE nor ANTHROPIC_FOUNDRY_BASE_URL"
    ),
    "bedrock-mantle": (
        "Amazon Bedrock's Mantle API is not one Latet reads yet: use Bedrock's Invoke API (CLAUDE_CODE_USE_BEDROCK) or "
        "your company's gateway"
    ),
    "bedrock-fips": (
        "Amazon Bedrock's FIPS address {host} is not supported yet, because Latet would send to the standard address, "
        "which is not a FIPS endpoint: use a Bedrock API key (AWS_BEARER_TOKEN_BEDROCK) or your company's gateway, or "
        "Bedrock's standard address if you do not need FIPS"
    ),
    "bedrock-vpc-endpoint": (
        "Amazon Bedrock through the VPC endpoint {host} is not supported yet, because Latet would have to sign for "
        "that endpoint: use Bedrock's public address, a Bedrock API key (AWS_BEARER_TOKEN_BEDROCK) or your company's "
        "gateway"
    ),
    "bedrock-region": "{region} is not an AWS region Latet can route",
    "route-bedrock-key": "Amazon Bedrock ({region}), with its API key: Latet goes in front of it",
    "route-bedrock-shell": "Amazon Bedrock ({region}), signed by Latet with this shell's AWS credentials",
    "route-bedrock-server": (
        "Amazon Bedrock ({region}): the Latet server signs with this shell's AWS credentials, which `latet claude` "
        "hands it for this session (kept sealed in its Valkey, ended when Claude Code ends, an hour after their last "
        "use at most); temporary credentials (a role, SSO, aws-vault) or a Bedrock API key keep it from holding "
        "long-lived keys"
    ),
    "route-bedrock-profile": "Amazon Bedrock ({region}), signed by Latet with AWS profile {profile}",
    "bedrock-shell-server": (
        "your AWS credentials are only in this shell's variables: start Claude Code with `latet claude`, which hands "
        "this shell's AWS credentials to the Latet server for that session, or use a Bedrock API key "
        "(AWS_BEARER_TOKEN_BEDROCK)"
    ),
    "bedrock-shell-only": (
        "your AWS credentials are only in this shell's variables, which Latet cannot read once it closes: name an AWS "
        "profile (AWS_PROFILE) to install it for good, or start Claude Code with `latet claude`"
    ),
    "bedrock-profile-server": (
        "with Latet on a server, Latet signs Amazon Bedrock's requests only with the AWS credentials of this shell "
        "(`latet claude`), or passes a Bedrock API key (AWS_BEARER_TOKEN_BEDROCK): never with an AWS profile, which "
        "would be the server's"
    ),
    # {profile}: the name as Python writes it out (in quotes), the characters that are not allowed shown as they are.
    "bedrock-profile-name": "the AWS profile name {profile} has characters Latet cannot route",
    # {error}: the TOML parser's own words, as it gives them.
    "codex-unreadable": "Codex's {name} cannot be read ({error}): fix it, then try again",
    "codex-local-on-server": (
        "{key} in Codex's {name} sends to {host}, on this computer: with Latet on a server, Codex's requests go "
        "through the server; remove it, or `latet disconnect`"
    ),
    # {problem}: why that address cannot be routed, a message of its own.
    "codex-in-file": "in Codex's {name}, {problem}",
    "codex-provider": "provider {provider} ({host}): Latet goes in front of it",
    "codex-provider-local": "provider {provider} ({host}), on this computer: left as it is",
    "gemini-api-key": "an API key: Latet goes in front of it when it is started with `latet gemini`",
    "gemini-vertex": "Vertex AI: Latet goes in front of it when it is started with `latet gemini`",
    "gemini-gateway": "a gateway: Latet goes in front of it when it is started with `latet gemini`",
    "gemini-unchosen": "Latet goes in front of it when it is started with `latet gemini`",
    "gemini-google": "it is signed in with Google ({chosen}, in {where}), an endpoint Latet does not read",
    # The tutorial's pretend agent, in its sandbox (`latet.tutorial.api`).
    "route-tutorial": "Latet, then {model}, the pretend model",
}

# The health checks of Protected agents: each one's title and detail (`latet.doctor.checks`, the dashboard's API).
CHECKS: dict[str, str] = {
    "check-daemon": "Daemon",
    "daemon-running": "running on 127.0.0.1:{port}, masking",
    "daemon-tutorial": "the tutorial's sandbox, on 127.0.0.1:{port}: nothing leaves this computer",
    "check-port": "Port",
    "port-free": "{port} is free",
    "port-latet": "{port}, in use by Latet",
    "port-free-at-risk": (
        "{port} is free, and Windows may take it when it starts: `latet reserve-port` reserves it for Latet"
    ),
    "port-latet-at-risk": (
        "{port}, in use by Latet, and Windows may take it when it starts: `latet reserve-port` reserves it for Latet"
    ),
    # {reason}: why the port cannot be used, a message of its own (below).
    "port-held-by-env": (
        "{port} is {reason}, and the port comes from LATET_PORT: set LATET_PORT to a port Windows does not hold"
    ),
    "port-held": "{port} is {reason}: `latet reserve-port` moves Latet to a free port and reserves it",
    "port-unusable": "{port} is {reason}: `latet global-install` moves Latet to a free port",
    "port-reserved": "reserved by Windows ({start}-{end})",
    "port-in-use": "in use by another program",
    "port-anothers-latet": "in use by another account's Latet",
    "port-not-allowed": "not allowed",
    "check-masking": "Masking self-test",
    # {profile}: one of the profiles below, which the dashboard names as its Rules page does.
    "engine-ok": "{count} values masked and restored ({profile} profile)",
    "engine-leaked": "{count} canary value(s) not masked",
    "engine-restore-failed": "restore did not give back the original",
    "profile-balanced": "balanced",
    "profile-max": "max",
    "profile-secrets": "secrets",
    "check-autostart": "Start at login",
    "autostart-installed": "installed",
    "autostart-missing": "not installed: `latet service install`",
    "check-server": "Server",
    "server-masking-for": "masking for {who} at {url}",
    "server-masking-you": "masking for you at {url}",
}

_ENGLISH: dict[str, str] = {**NOTES, **ROUTES, **CHECKS}  # each code in one group only (test_agent_notes.py)


class Note(str):
    """A message: its English (it is that string, wherever a string goes), its ``code`` and its ``params``, exactly the
    parameters its words name; a parameter may be a note itself."""

    code: str
    params: dict[str, str]

    def __new__(cls, code: str, /, **params: str) -> Self:
        english = _ENGLISH[code]
        named = {name for _, name, _, _ in Formatter().parse(english) if name}
        if set(params) != named:
            raise ValueError(f"the note {code} names {sorted(named)}, given {sorted(params)}")
        note = super().__new__(cls, english.format(**params))
        note.code, note.params = code, dict(params)
        return note

    def __reduce__(self) -> tuple[Any, ...]:  # a copy, or a pickle, is a note again: never its English alone
        return _note, (self.code, self.params)


def _note(code: str, params: dict[str, str]) -> Note:
    return Note(code, **params)


def _coded(message: str) -> dict[str, Any]:
    if not isinstance(message, Note):
        return {"code": None, "params": {}, "text": str(message)}
    params = {name: _coded(value) if isinstance(value, Note) else str(value) for name, value in message.params.items()}
    return {"code": message.code, "params": params, "text": str(message)}


def coded(notes: Iterable[str]) -> list[dict[str, Any]]:
    """Notes as the dashboard reads them beside their English (`notes_coded`): each with its code and parameters, a
    parameter that is a note itself as one of these; a note that has none (code None) is shown in its English."""
    return [_coded(note) for note in notes]


def coded_message(message: str | None) -> dict[str, Any] | None:
    """One message as the dashboard reads it beside its English (a route's `summary_coded`, a check's `title_coded`):
    as `coded` gives each; None when there is none (None or empty)."""
    return _coded(message) if message else None
