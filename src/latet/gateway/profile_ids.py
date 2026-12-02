"""Every request profile id the built-in profiles produce (``request_profiles``), one closed set: what a request
exception may name (``config.RequestException.profile``) and what the history's summary keeps of the profile a request
was admitted by. A WebSocket handshake's id is one of these with ``WS_SUFFIX`` (the history's alone: no exception
applies to a WebSocket in 0.11.0). A profile added to ``request_profiles`` is added here, or its exceptions are refused
and its history shows no profile; ``tests/unit/test_profile_ids.py`` holds the set against the observed calls."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

WS_SUFFIX = ".ws-envelope-1"

_GEMINI_OPERATIONS = (
    "models",
    "model",
    "generateContent",
    "streamGenerateContent",
    "countTokens",
    "embedContent",
    "batchEmbedContents",
    "cache-create",
    "cache-patch",
    "openai.completions",
    "openai.embeddings",
)

PROFILE_IDS: frozenset[str] = frozenset(
    {
        *(f"anthropic.{operation}.1" for operation in ("messages", "count_tokens", "models", "model", "hello")),
        *(
            f"openai.{operation}.1"
            for operation in ("chat", "completions", "responses", "embeddings", "models", "model")
        ),
        *(
            f"bedrock.{operation}.1"
            for operation in (
                "invoke",
                "invoke-with-response-stream",
                "count-tokens",
                "inference-profiles",
                "inference-profile",
            )
        ),
        "vertex.anthropic.rawPredict.1",
        "vertex.anthropic.streamRawPredict.1",
        "chatgpt.codex.models.1",
        "chatgpt.codex.responses.1",
        *(f"azure-openai.{operation}.1" for operation in ("chat", "embeddings", "completions", "responses")),
        *(f"foundry.{operation}.1" for operation in ("chat", "embeddings")),
        *(f"company.bedrock.{operation}.1" for operation in ("invoke", "invoke-with-response-stream", "count-tokens")),
        "company.vertex.rawPredict.1",
        "company.vertex.streamRawPredict.1",
        *(
            f"gemini.{version}.{operation}.1"
            for version in ("v1", "v1beta", "v1beta1")
            for operation in _GEMINI_OPERATIONS
        ),
    }
)


# A request profile as the dashboard names it (``profile_label``): its provider's API and the operation, each in the
# provider's own name, so that no language's words are needed; by the id's family, the longest prefix first.
_FAMILIES: tuple[tuple[str, str], ...] = (
    ("company.bedrock.", "Amazon Bedrock"),
    ("company.vertex.", "Vertex AI"),
    ("vertex.anthropic.", "Vertex AI"),
    ("chatgpt.codex.", "ChatGPT Codex"),
    ("azure-openai.", "Azure OpenAI"),
    ("foundry.", "Azure AI Foundry"),
    ("anthropic.", "Anthropic"),
    ("openai.", "OpenAI"),
    ("bedrock.", "Amazon Bedrock"),
)
_OPERATIONS: Mapping[str, str] = MappingProxyType(
    {
        "messages": "Messages API",
        "count_tokens": "Messages API count_tokens",
        "models": "Models API",
        "model": "Models API",
        "hello": "/api/hello",
        "chat": "Chat Completions API",
        "completions": "Completions API",
        "responses": "Responses API",
        "embeddings": "Embeddings API",
        "invoke": "InvokeModel",
        "invoke-with-response-stream": "InvokeModelWithResponseStream",
        "count-tokens": "CountTokens",
        "inference-profiles": "ListInferenceProfiles",
        "inference-profile": "GetInferenceProfile",
        "rawPredict": "rawPredict",
        "streamRawPredict": "streamRawPredict",
    }
)
_GEMINI: Mapping[str, str] = MappingProxyType(
    {
        "models": "models.list",
        "model": "models.get",
        "generateContent": "generateContent",
        "streamGenerateContent": "streamGenerateContent",
        "countTokens": "countTokens",
        "embedContent": "embedContent",
        "batchEmbedContents": "batchEmbedContents",
        "cache-create": "cachedContents.create",
        "cache-patch": "cachedContents.patch",
        "openai.completions": "OpenAI-compatible Chat Completions",
        "openai.embeddings": "OpenAI-compatible Embeddings",
    }
)
UNNAMED_PROFILE = "a request profile"


def profile_label(profile: str) -> str:
    """A request profile's id as a person reads it (the dashboard's cards and approvals,
    ``notes/unknown-values-design.md`` §3): its provider's API and the operation (``chatgpt.codex.responses.1``:
    ChatGPT Codex Responses API), a handshake's form as its HTTP profile's. Latet's words alone, never the request's:
    an id no built-in profile produces is ``UNNAMED_PROFILE``, never quoted."""
    if not admitted(profile, websocket=True):
        return UNNAMED_PROFILE
    if profile.endswith(WS_SUFFIX):
        profile = profile[: -len(WS_SUFFIX)]
    operation = profile.removesuffix(".1")
    if operation.startswith("gemini."):
        version, _, name = operation.removeprefix("gemini.").partition(".")
        return f"Gemini API {_GEMINI.get(name, name)} ({version})"
    for prefix, family in _FAMILIES:
        if operation.startswith(prefix):
            name = operation.removeprefix(prefix)
            return f"{family} {_OPERATIONS.get(name, name)}"
    return UNNAMED_PROFILE


def admitted(profile: object, *, websocket: bool = False) -> bool:
    """Whether ``profile`` is an id a built-in profile produces; ``websocket``: a handshake's form of one too."""
    if type(profile) is not str:
        return False
    if websocket and profile.endswith(WS_SUFFIX):
        profile = profile[: -len(WS_SUFFIX)]
    return profile in PROFILE_IDS


# The agent a `latet <agent>` launch starts, by the name its carrier gives it (``launch_carriers.CARRIERS``), as the
# agent's error names it (notes/unknown-values-design.md §7).
_LAUNCHED: Mapping[str, str] = MappingProxyType(
    {
        "claude-code": "Claude Code",
        "codex": "Codex",
        "opencode": "OpenCode",
        "gemini-cli": "Gemini CLI",
        "copilot": "Copilot CLI",
    }
)
YOUR_AGENT = "Your agent"


def agent_label(profile: str, *, launched: str | None = None) -> str:
    """The agent a request of ``profile`` (a built-in profile's id, or a handshake's form of one) is told it came from:
    the one Latet knows from the request itself, the launch it came through (``launched``: the agent a `latet <agent>`
    launch names, by its carrier's name), else ``YOUR_AGENT``; a request no built-in profile admitted names none. Never
    guessed from the profile (Ruling R23): Anthropic's API, Bedrock, Vertex, ChatGPT's Codex backend, the Gemini API,
    OpenAI's, Azure's and Foundry's each carry the calls of several agents alike. A launch records its folder alone,
    neither its key nor its record naming its agent, so that no request names one yet. Latet's own words, never the
    request's."""
    if not admitted(profile, websocket=True) or launched is None:
        return YOUR_AGENT
    return _LAUNCHED.get(launched, YOUR_AGENT)
