"""What an agent sends that Latet does not know yet, through a computer's real runtime under ``unknown_members: ask``
(``notes/unknown-values-design.md`` §3 to §5; Task 9 of ``notes/unknown-values-plan.md``): each request waits, sends
nothing and opens a card; once the card is approved in the runtime's ``NewParts`` the same request passes. Codex over
HTTP with a new reasoning effort, Chat with a new model, Claude Code with a text field no profile names (D6), Hermes
with a new cache key form, Gemini with a new model in its path; and twenty retries of one request make one card."""

from __future__ import annotations

import json
from typing import Any

import pytest

from ..request_coverage import BEARER, CHAT, CODEX, EMAIL, INPUTS, Case, computer_cell, gemini, run_case
from ..request_recorder import RecordingWSUpstream
from ..unit.test_request_codex_body import CODEX_HEADERS, codex_body
from ..unit.test_request_hermes import HEADERS as HERMES_HEADERS
from ..unit.test_request_hermes import hermes_body

pytestmark = pytest.mark.e2e

WAITING = "body-new-parts-waiting"


@pytest.fixture
async def cell(tmp_path):
    upstream = RecordingWSUpstream().start()
    try:
        async with computer_cell(tmp_path, upstream, unknown_members="ask") as made:
            yield made
    finally:
        upstream.stop()


def _waits(observation: dict[str, Any]) -> None:
    assert observation["client"]["status"] == 400, observation["client"]
    assert observation["counts"]["send"] == 0 and observation["upstream"] == []
    assert [record["block_reason"] for record in observation["records"]] == [WAITING]


def _passes(observation: dict[str, Any]) -> None:
    assert observation["client"]["status"] == 200, observation["client"]
    assert observation["counts"]["send"] == 1


async def _cards(cell: Any) -> list[Any]:
    runtime = await cell.runtime()
    return await runtime.new_parts.cards.cards(viewer="", history_on=True)


async def _approved(cell: Any) -> None:
    """Every card that waits approved, as you approve it from the dashboard."""
    runtime = await cell.runtime()
    for card in await _cards(cell):
        decided = await runtime.new_parts.decide_card(card.id, approve=True, decider="", issuer="owner")
        assert decided.state == "approved", decided


async def _waits_then_passes(cell: Any, case: Case, kinds: list[str]) -> None:
    _waits(await run_case(cell, case))
    [card] = await _cards(cell)
    assert [part.kind for part in card.parts] == kinds and card.waiting_for == "you"
    await _approved(cell)
    _passes(await run_case(cell, case))
    runtime = await cell.runtime()
    [raw] = runtime.gateway.recorder._rc_records  # the history's record: what it passed by, by category alone
    assert "approved" in raw.summary["passes"], raw.summary["passes"]


def _effort(value: str) -> bytes:
    body = codex_body()
    body["reasoning"]["effort"] = value
    return json.dumps(body).encode()


async def test_codex_over_http_with_a_new_effort(cell):
    case = Case("codex-effort", (), "POST", CODEX, tuple(CODEX_HEADERS.items()), _effort("ultra"))
    await _waits_then_passes(cell, case, ["value"])


async def test_chat_with_a_new_model(cell):
    body = {"model": "gpt-6.3-nova", "messages": [{"role": "user", "content": f"write to {EMAIL}"}]}
    case = Case("chat-model", (), "POST", CHAT, BEARER, json.dumps(body).encode())
    await _waits_then_passes(cell, case, ["model"])
    sent = (await run_case(cell, case))["upstream"]
    assert EMAIL not in json.dumps(sent)  # approved, and masked as any other request


async def test_claude_code_with_a_text_field_no_profile_names(cell):
    body = {
        "model": INPUTS.anthropic,
        "max_tokens": 16,
        "messages": [{"role": "user", "content": "write the release notes"}],
        "x_codename": "orion",
    }
    case = Case("claude-code-d6", (), "POST", "/anthropic/v1/messages", INPUTS.claude_code(), json.dumps(body).encode())
    await _waits_then_passes(cell, case, ["member"])


async def test_hermes_with_a_new_cache_key_form(cell):
    key = "pcx_" + "0f" * 16
    headers = tuple((name, value) for name, value in HERMES_HEADERS if name != "host")
    case = Case("hermes-cache-key", (), "POST", CODEX, headers, json.dumps(hermes_body(prompt_cache_key=key)).encode())
    _waits(await run_case(cell, case))
    [card] = await _cards(cell)
    [part] = card.parts
    assert (part.kind, part.shown, part.example) == ("cache-key", "pcx_<hex:32>", "pcx_0f0f\N{HORIZONTAL ELLIPSIS}")
    await _approved(cell)
    _passes(await run_case(cell, case))


async def test_gemini_with_a_new_model_in_its_path(cell):
    target = "/gemini/v1beta/models/gemini-4-ultra:generateContent?key=AIza-rc"
    case = Case("gemini-path-model", (), "POST", target, (("content-type", "application/json"),), gemini("hello"))
    await _waits_then_passes(cell, case, ["model"])


async def test_twenty_retries_make_one_card(cell):
    """Review Focus 1: an agent that retries the same blocked request twenty times opens one card, whose counts rise;
    its record is written once in the minute, never once per retry."""
    runtime = await cell.runtime()
    backend = runtime.new_parts.cards._backend
    writes: list[int] = []
    real = backend.write_cards

    async def counted(change: Any) -> int:
        writes.append(1)
        return await real(change)

    backend.write_cards = counted
    case = Case("codex-retries", (), "POST", CODEX, tuple(CODEX_HEADERS.items()), _effort("ultra"))
    for _ in range(20):
        _waits(await run_case(cell, case))
    [card] = await _cards(cell)
    assert card.parts[0].requests == 20 and len(writes) == 1
    await _approved(cell)
    _passes(await run_case(cell, case))
